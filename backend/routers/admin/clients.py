"""Gestione clienti: elenco con statistiche, cancellazione e note tecniche."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import func
from backend.database import get_db
from backend.models.booking import Booking
from backend.models.users import User
from backend.models.client_note import ClientNote
from backend.models.package import Package
from backend.models.package_request import PackageRequest
from backend.schemas.client_note import ClientNoteCreate, ClientNoteResponse
from backend.routers.admin import get_admin
from backend.services.timezone_service import formatta_data_ora_rome
from backend.services.booking_service import libera_slot_prenotazione
from backend.services.pagination_service import pagina_e_offset, busta_paginazione
from backend.services.incasso_service import movimenti_incasso
from typing import List

router = APIRouter()


# ─── LISTA CLIENTI ───────────────────────────────────────────
@router.get("/clienti")
def get_clienti(
    admin: str = Depends(get_admin),
    db: Session = Depends(get_db),
    pagina: int = 1,
    per_pagina: int = 20
):
    """Elenca i clienti paginati, con sessioni prenotate e totale speso.

    Le statistiche sono calcolate con poche query sull'intera pagina (due
    aggregate più i movimenti di incasso), non con una query per cliente:
    quest'ultima soluzione costerebbe una query in più per ogni riga mostrata.
    """
    pagina, per_pagina, offset = pagina_e_offset(pagina, per_pagina)

    totale = db.query(User).count()

    clienti = db.query(User).order_by(User.id) \
        .offset(offset) \
        .limit(per_pagina) \
        .all()

    id_clienti_pagina = [c.id for c in clienti]

    # Il filtro sugli id della pagina evita di calcolare le statistiche
    # per l'intero archivio clienti quando ne vengono mostrati venti.
    stats_prenotazioni = dict(
        db.query(
            Booking.user_id,
            func.count(Booking.id)
        ).filter(
            Booking.user_id.in_(id_clienti_pagina),
            # Come la dashboard: le cancellate non sono sessioni, i no-show
            # sì (voce 62).
            Booking.status != "cancelled",
        )
        .group_by(Booking.user_id).all()
    )
    # Stessa definizione di incasso di dashboard e analytics
    # (services/incasso_service.py), limitata ai clienti della pagina: prima
    # qui si sommavano tutte le prenotazioni, cancellate e no-show compresi,
    # e nessun pacchetto. Dall'82c-4 toglie anche i rimborsi dei pacchetti
    # annullati: il totale non scende sotto zero, perché il rimborso non
    # supera il prezzo.
    totale_speso = {}
    for m in movimenti_incasso(db, user_ids=id_clienti_pagina):
        totale_speso[m.user_id] = totale_speso.get(m.user_id, 0) + m.cents
    conteggio_note = dict(
        db.query(
            ClientNote.user_id,
            func.count(ClientNote.id)
        ).filter(ClientNote.user_id.in_(id_clienti_pagina))
        .group_by(ClientNote.user_id).all()
    )

    risultato = [
        {
            "id": c.id,
            "nome": c.nome,
            "email": c.email,
            "categoria": c.categoria,
            "discord": c.discord_tag,
            # Un cliente senza prenotazioni non compare nei raggruppamenti:
            # il default copre quel caso.
            "sessioni_totali": stats_prenotazioni.get(c.id, 0),
            "totale_speso_euro": totale_speso.get(c.id, 0) / 100,
            "note_totali": conteggio_note.get(c.id, 0),
            # Ora italiana come tutto il resto del pannello. Il valore nel
            # database è UTC naive: mostrarlo grezzo lo sfalsava di un'ora
            # d'inverno e di due d'estate rispetto agli orari di sessione
            # qui accanto, già convertiti.
            "registrato_il": formatta_data_ora_rome(c.created_at)[0]
        }
        for c in clienti
    ]

    return busta_paginazione(risultato, totale, pagina, per_pagina)

# ─── CANCELLAZIONE CLIENTE (diritto all'oblio, Art. 17 GDPR) ─
@router.delete("/clienti/{user_id}")
def elimina_cliente(
    user_id: int,
    admin: str = Depends(get_admin),
    db: Session = Depends(get_db)
):
    """Cancella definitivamente un cliente e tutti i dati collegati.

    Rimuove recensioni, prenotazioni, note, richieste di pacchetto e
    pacchetti. Le prenotazioni
    ancora confermate vengono prima liberate, così ore vendute ed eventi sul
    calendario non restano occupati.

    Implementa il diritto alla cancellazione dichiarato nell'informativa
    privacy: è un'azione irreversibile, senza conferma lato server.
    """
    cliente = db.query(User).filter(User.id == user_id).first()
    if not cliente:
        raise HTTPException(status_code=404, detail="Cliente non trovato")

    # joinedload evita una query per prenotazione nel ciclo sottostante.
    prenotazioni = db.query(Booking).options(joinedload(Booking.review)).filter(Booking.user_id == user_id).all()
    for p in prenotazioni:
        if p.status == "confirmed":
            libera_slot_prenotazione(p, db)
        # La recensione referenzia la prenotazione: va eliminata prima,
        # altrimenti il vincolo di chiave esterna blocca la cancellazione.
        if p.review:
            db.delete(p.review)
        db.delete(p)

    # Senza questo flush l'ordine SCRITTO qui sopra non è l'ordine ESEGUITO:
    # db.delete() accoda soltanto (l'SQL parte al commit), mentre il bulk
    # delete delle righe sotto va al database subito. Con autoflush=False
    # (backend/database.py) i pacchetti verrebbero quindi cancellati mentre
    # le prenotazioni li referenziano ancora, e su MySQL il vincolo
    # fk_bookings_package_id rifiuta con l'errore 1451: 500 al pannello e
    # cliente NON cancellato, proprio sull'endpoint del diritto all'oblio.
    # Il flush manda ora le cancellazioni accodate, nell'ordine di dipendenza.
    db.flush()

    # I pacchetti si possono rimuovere solo ora: erano referenziati dalle
    # prenotazioni, eliminate al passo precedente, e dalle richieste attivate,
    # che quindi vanno via prima di loro (voce 82b-1: con l'ordine inverso
    # MySQL rifiuta con il 1451). Le richieste vanno cancellate comunque, anche
    # quelle in attesa: lasciate lì, db.delete(cliente) qui sotto farebbe
    # scrivere all'ORM NULL nel loro user_id, che è NOT NULL (1048 su MySQL).
    db.query(ClientNote).filter(ClientNote.user_id == user_id).delete()
    db.query(PackageRequest).filter(PackageRequest.user_id == user_id).delete()
    db.query(Package).filter(Package.user_id == user_id).delete()

    nome_cliente = cliente.nome
    db.delete(cliente)
    db.commit()
    return {"message": f"Cliente {nome_cliente} e tutti i dati collegati sono stati eliminati"}


@router.get("/clienti/{user_id}/note", response_model=List[ClientNoteResponse])
def get_note_cliente(
    user_id: int,
    admin: str = Depends(get_admin),
    db: Session = Depends(get_db)
):
    """Restituisce lo storico delle note di un cliente, dalla più vecchia."""
    cliente = db.query(User).filter(User.id == user_id).first()
    if not cliente:
        raise HTTPException(status_code=404, detail="Cliente non trovato")

    return db.query(ClientNote).filter(
        ClientNote.user_id == user_id
    ).order_by(ClientNote.created_at.asc()).all()

@router.post("/clienti/{user_id}/note", response_model=ClientNoteResponse)
def crea_nota_cliente(
    user_id: int,
    nota: ClientNoteCreate,
    admin: str = Depends(get_admin),
    db: Session = Depends(get_db)
):
    """Aggiunge una nota allo storico di un cliente.

    Le note si accumulano: questa non sostituisce le precedenti.
    """
    cliente = db.query(User).filter(User.id == user_id).first()
    if not cliente:
        raise HTTPException(status_code=404, detail="Cliente non trovato")

    # Una nota di soli spazi non è una nota valida.
    if not nota.nota.strip():
        raise HTTPException(status_code=400, detail="La nota non può essere vuota")

    db_nota = ClientNote(user_id=user_id, nota=nota.nota.strip())
    db.add(db_nota)
    db.commit()
    db.refresh(db_nota)
    return db_nota
