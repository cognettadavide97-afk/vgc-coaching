"""Gestione clienti: elenco con statistiche, cancellazione, note tecniche e
correzione dell'email."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from backend.database import get_db
from backend.models.booking import Booking
from backend.models.users import User
from backend.models.client_note import ClientNote
from backend.models.package import Package
from backend.models.package_request import PackageRequest
from backend.schemas.client_note import ClientNoteCreate, ClientNoteResponse
from backend.schemas.users import CorrezioneEmail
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


# ─── CORREZIONE DELL'EMAIL (voce 82g) ────────────────────────
@router.patch("/clienti/{user_id}/email")
def correggi_email_cliente(
    user_id: int,
    correzione: CorrezioneEmail,
    admin: str = Depends(get_admin),
    db: Session = Depends(get_db)
):
    """Sostituisce l'email di un cliente, su sua richiesta.

    Il caso del 18/12: la conferma di una prenotazione è tornata indietro con
    550 (casella chiusa). L'email salvata al primo login Discord non cambia
    più da sola, perché i login successivi ritrovano il cliente per
    discord_id e non la rileggono (routers/discord_auth.py), e fino alla voce
    82g si correggeva solo sul database. L'applicazione non vede i rimbalzi:
    Gmail accetta l'invio, e il rifiuto arriva dopo nella casella del coach,
    che chiede al cliente l'indirizzo giusto. Nessuna email al cliente
    (decisione 3 = A): lo avvisa il coach su Discord. È anche lo strumento del
    diritto di rettifica promesso dalla privacy (privacy_rights_p in
    frontend/js/i18n.js).

    L'email viaggia nel corpo JSON e non nell'indirizzo: nell'URL finirebbe
    per intero nei log di accesso.
    """
    cliente = db.query(User).filter(User.id == user_id).first()
    if not cliente:
        raise HTTPException(status_code=404, detail="Cliente non trovato")
    nome_cliente = cliente.nome

    # I controlli qui sotto danno i messaggi; a decidere davvero, contro chi
    # scrive nello stesso istante, sono l'UPDATE condizionale e il vincolo
    # di unicità più in basso, come in routers/admin/packages.py.
    #
    # Prima l'anonimizzato, poi Discord: la retention toglie anche il
    # discord_id, e il messaggio deve dire il motivo vero. Correggerla
    # renderebbe riconoscibile chi la privacy promette anonimo.
    if cliente.anonimizzato_at:
        raise HTTPException(status_code=409, detail="Il cliente è anonimizzato: i suoi dati non si correggono più.")
    # Decisione 2 = A, lo stesso criterio di _verifica_assegnabile
    # (packages.py). Su una riga collegata a Discord l'email è solo un
    # recapito: il login la ritrova per discord_id. Su una riga senza è
    # l'identità: al primo login Discord la riga va a chi ha quell'email
    # verificata. Correggerla deciderebbe a chi andrà, e un errore di
    # battitura la darebbe a un estraneo, con il suo storico.
    if not cliente.discord_id:
        raise HTTPException(
            status_code=409,
            detail="Il cliente non ha mai fatto l'accesso con Discord: la sua email decide a chi andrà la riga "
                   "al primo accesso, e non si corregge dal pannello."
        )

    nuova = correzione.email
    # 400 come lo Sposta verso la stessa ora (admin/bookings.py): la
    # richiesta non avrebbe senso nemmeno con la lista aggiornata.
    if nuova == cliente.email:
        raise HTTPException(status_code=400, detail="L'email è già questa.")

    # Il confronto lo fa il database, con la collation dell'indice unico: un
    # confronto in Python potrebbe dire libero un indirizzo che MySQL
    # considera uguale. Serve a dire di chi è; un indirizzo salvato da altri
    # dopo questa lettura lo ferma il vincolo, qui sotto.
    altro = db.query(User).filter(User.email == nuova, User.id != user_id).first()
    if altro:
        raise HTTPException(status_code=409, detail=f"L'email è già del cliente {altro.nome} (#{altro.id}).")

    # Fra i controlli e la scrittura può arrivare qualcun altro: la retention
    # delle 03:01 che anonimizza il cliente, l'Elimina da un'altra scheda, un
    # primo login Discord o una consulenza con lo stesso indirizzo. Per questo
    # un solo UPDATE con la condizione dentro, come _chiudi_richiesta e
    # annulla_pacchetto (packages.py): senza anonimizzato_at nella condizione,
    # una correzione arrivata subito dopo la retention rimetterebbe un'email
    # vera su una riga anonima. È un UPDATE di massa, che parte subito e non
    # al commit: l'IntegrityError del vincolo di unicità arriva qui, dentro il
    # try. Senza except sarebbe un 500, con l'indirizzo nel traceback dei log
    # (voce 50: i log non contengono indirizzi). rowcount conta le righe
    # trovate (FOUND_ROWS su MySQL).
    try:
        aggiornate = db.query(User).filter(
            User.id == user_id,
            User.anonimizzato_at.is_(None)
        ).update({User.email: nuova}, synchronize_session=False)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="L'email è appena stata salvata per un altro cliente: ricarica la lista.")
    if aggiornate == 0:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Il cliente è cambiato mentre salvavi (anonimizzato o eliminato): ricarica la lista."
        )
    db.commit()
    return {"message": f"Email di {nome_cliente} aggiornata."}
