"""Gestione delle prenotazioni: elenco, stato, note interne ed export CSV."""

import csv
import io
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session, contains_eager, joinedload
from backend.database import get_db
from backend.models.booking import Booking
from backend.models.users import User
from backend.schemas.booking import BookingStatoUpdate, BookingNoteUpdate
from backend.routers.admin import get_admin
from backend.services.booking_service import libera_slot_prenotazione, restituisci_credito_pacchetto
from backend.services.timezone_service import formatta_data_ora_rome
from backend.services.listino_service import CATALOGO_PACCHETTI
from backend.services.pagination_service import pagina_e_offset, busta_paginazione
from typing import Optional

router = APIRouter()


# ─── LISTA PRENOTAZIONI ──────────────────────────────────────
@router.get("/prenotazioni")
def get_prenotazioni(
    admin: str = Depends(get_admin),
    db: Session = Depends(get_db),
    stato: Optional[str] = None,
    pagina: int = 1,
    per_pagina: int = 20
):
    """Elenca le prenotazioni paginate, con i dati di cliente e orario.

    `stato` filtra per confirmed / cancelled / no_show.
    """
    pagina, per_pagina, offset = pagina_e_offset(pagina, per_pagina)

    # Il join da solo non impedisce a SQLAlchemy di rileggere l'utente
    # riga per riga nel ciclo: contains_eager glielo fa riusare. La
    # recensione usa joinedload perché è opzionale e non è nel join.
    # L'orario sta sulla prenotazione: lo slot non serve.
    # Il pacchetto (voce 82d), opzionale come la recensione: joinedload.
    query = db.query(Booking).join(User).options(
        contains_eager(Booking.user),
        joinedload(Booking.review),
        joinedload(Booking.package)
    )

    if stato:
        query = query.filter(Booking.status == stato)

    # Conteggio prima della paginazione: serve per il numero di pagine.
    totale = query.count()

    prenotazioni = query.order_by(Booking.created_at.desc()) \
        .offset(offset) \
        .limit(per_pagina) \
        .all()

    risultato = []
    for p in prenotazioni:
        data_slot, ora_slot = formatta_data_ora_rome(p.start_time)
        risultato.append({
            "id": p.id,
            "stato": p.status,
            "cliente": {
                "id": p.user.id,
                "nome": p.user.nome,
                "email": p.user.email,
                "categoria": p.user.categoria,
                "discord": p.user.discord_tag
            },
            "slot": {
                "data": data_slot,
                "ora": ora_slot
            },
            "servizio": p.service_type,
            "durata_ore": p.duration_hours,
            "prezzo_euro": p.price_cents / 100,
            # Voce 82d: una sessione pagata col pacchetto costa zero, e senza
            # questo il pannello mostrava solo "€0.00". None per le sessioni
            # a prezzo pieno. Il nome lo trova il pannello dal listino.
            "pacchetto": {
                "id": p.package.id,
                "tipo": p.package.tipo,
                "annullato": p.package.annullato_at is not None
            } if p.package else None,
            "vod_link": p.vod_link,
            "replay_code": p.replay_code,
            "note_cliente": p.note_cliente,
            "note_admin": p.note_admin,
            # None se la sessione non è ancora stata recensita.
            "voto": p.review.voto if p.review else None,
            # Ora italiana come tutto il resto del pannello. Il valore nel
            # database è UTC naive: mostrarlo grezzo lo sfalsava di un'ora
            # d'inverno e di due d'estate rispetto agli orari di sessione
            # qui accanto, già convertiti.
            "creata_il": " ".join(formatta_data_ora_rome(p.created_at))
        })

    return busta_paginazione(risultato, totale, pagina, per_pagina)

# ─── AGGIORNA STATO PRENOTAZIONE ─────────────────────────────
@router.patch("/prenotazioni/{booking_id}/stato")
def aggiorna_stato(
    booking_id: int,
    dati: BookingStatoUpdate,
    admin: str = Depends(get_admin),
    db: Session = Depends(get_db)
):
    """Cambia lo stato di una prenotazione, se la transizione è ammessa.

    La cancellazione libera le ore vendute ed elimina l'evento sul calendario;
    se la prenotazione era confermata, restituisce anche il credito del
    pacchetto. Lo stato no_show non tocca né ore né calendario: la sessione è
    già passata. Uno stato non ammesso viene respinto dallo schema con un 422.

    Transizioni ammesse: da confirmed a cancelled o no_show, da no_show a
    confirmed (il coach corregge un errore, l'ora resta occupata da questa
    stessa prenotazione) o a cancelled. Da cancelled non si torna indietro.
    """
    prenotazione = db.query(Booking).filter(
        Booking.id == booking_id
    ).first()
    if not prenotazione:
        raise HTTPException(status_code=404, detail="Prenotazione non trovata")

    # La prenotazione è di un cliente solo, ma l'ORA passa di mano: una volta
    # liberata può essere già stata prenotata da qualcun altro. Una
    # prenotazione cancellata non conserva quindi alcun diritto sulla propria
    # ora, e ogni ulteriore cambio di stato va rifiutato. Riportarla a
    # confirmed o no_show la renderebbe di nuovo attiva senza la sua riga in
    # ore_prenotate, scavalcando la riserva atomica di create_booking: con
    # l'ora già presa da un altro cliente, due prenotazioni alla stessa ora.
    # Ri-cancellarla oggi non farebbe danni (la DELETE delle ore filtra per
    # booking_id; con gli slot, fino al 4.6b, rimetteva in vendita l'orario
    # del cliente subentrato), ma resta rifiutata con le altre. Per rimettere
    # in piedi una prenotazione cancellata si rifà la prenotazione dal flusso
    # normale, che l'ora la riserva davvero.
    if prenotazione.status == "cancelled":
        raise HTTPException(
            status_code=409,
            detail="Una prenotazione cancellata non può cambiare stato: creane una nuova"
        )

    # 409 e non 200 silenzioso: due clic sullo stesso bottone di solito
    # significano che la lista a schermo è vecchia, e il coach deve saperlo.
    if prenotazione.status == dati.nuovo_stato:
        raise HTTPException(
            status_code=409,
            detail=f"La prenotazione è già nello stato {dati.nuovo_stato}"
        )

    # Lo stato di partenza decide se il credito del pacchetto torna: va letto
    # prima di sovrascriverlo, dopo si troverebbe sempre cancelled.
    stato_precedente = prenotazione.status

    # Assegnazione diretta: è un'azione manuale del coach, senza richieste
    # concorrenti sullo stesso oggetto da cui difendersi.
    prenotazione.status = dati.nuovo_stato

    if dati.nuovo_stato == "cancelled":
        # Sicuro solo grazie alle due guardie sopra: qui lo stato di partenza
        # è confirmed o no_show, cioè le ore che stiamo liberando sono ancora
        # di questa prenotazione, entrambe nelle sessioni da 2 ore.
        libera_slot_prenotazione(prenotazione, db)
        # Il credito torna solo da confirmed (decisione P7): il no-show
        # consuma la sessione anche se il coach poi lo cambia in cancelled.
        if stato_precedente == "confirmed":
            restituisci_credito_pacchetto(prenotazione, db)

    db.commit()
    return {"message": f"Stato aggiornato a {dati.nuovo_stato}"}

# ─── AGGIORNA NOTE ADMIN ─────────────────────────────────────
@router.patch("/prenotazioni/{booking_id}/note")
def aggiorna_note(
    booking_id: int,
    dati: BookingNoteUpdate,
    admin: str = Depends(get_admin),
    db: Session = Depends(get_db)
):
    """Imposta le note interne su una prenotazione, non visibili al cliente."""
    prenotazione = db.query(Booking).filter(Booking.id == booking_id).first()
    if not prenotazione:
        raise HTTPException(status_code=404, detail="Prenotazione non trovata")

    prenotazione.note_admin = dati.note
    db.commit()
    return {"message": "Note aggiornate"}

# ─── EXPORT CSV ──────────────────────────────────────────────
# Excel (e Sheets, LibreOffice) esegue come formula ogni cella che comincia
# con uno di questi caratteri. Nome e note arrivano dal pubblico: un nome
# come =HYPERLINK(...) diventerebbe un link scritto da un estraneo, aperto
# sul computer del coach (CSV injection, voce 71). L'apostrofo davanti è la
# difesa indicata da OWASP: per il foglio di calcolo significa "testo".
# Si applica a ogni cella di testo, non a una lista di colonne: anche
# un'email valida può cominciare con "=". Numeri e date restano intatti.
INIZI_DI_FORMULA = ("=", "+", "-", "@", "\t", "\r")


def _cella_csv(valore):
    if isinstance(valore, str) and valore.startswith(INIZI_DI_FORMULA):
        return "'" + valore
    return valore


@router.get("/export/csv")
def export_csv(
    admin: str = Depends(get_admin),
    db: Session = Depends(get_db)
):
    """Esporta tutte le prenotazioni in CSV.

    Deliberatamente non paginato: un export parziale non servirebbe.
    """
    prenotazioni = db.query(Booking).join(User).options(
        contains_eager(Booking.user),
        joinedload(Booking.package)
    ).all()

    # Il CSV viene costruito in memoria e spedito subito: non serve
    # scriverlo su disco.
    output = io.StringIO()
    writer = csv.writer(output)

    # intestazione colonne
    writer.writerow([
        "ID", "Stato", "Nome Cliente", "Email",
        "Categoria", "Servizio", "Data", "Ora",
        "Durata (ore)", "Prezzo (€)", "Pacchetto",
        "Note Cliente", "Note Admin", "Creata il"
    ])

    # una riga per ogni prenotazione
    for p in prenotazioni:
        data_slot, ora_slot = formatta_data_ora_rome(p.start_time)
        writer.writerow(_cella_csv(valore) for valore in [
            p.id,
            p.status,
            p.user.nome,
            p.user.email,
            p.user.categoria or "",
            p.service_type,
            data_slot,
            ora_slot,
            p.duration_hours,
            p.price_cents / 100,
            # Voce 82d: di quale pacchetto è la sessione, vuoto se a prezzo
            # pieno. Nome dal listino; un tipo uscito dal listino resta la
            # chiave grezza invece di un errore.
            f"{CATALOGO_PACCHETTI.get(p.package.tipo, {}).get('nome', p.package.tipo)} #{p.package.id}"
            if p.package else "",
            p.note_cliente or "",
            p.note_admin or "",
            " ".join(formatta_data_ora_rome(p.created_at))
        ])

    # Riporta il cursore all'inizio prima della lettura.
    output.seek(0)

    # restituisce il file come download
    return StreamingResponse(
        # utf-8-sig e non utf-8: il BOM iniziale è ciò che fa interpretare
        # correttamente gli accenti a Excel.
        io.BytesIO(output.getvalue().encode("utf-8-sig")),
        media_type="text/csv",
        # Forza il download invece della visualizzazione nel browser.
        headers={
            "Content-Disposition": "attachment; filename=prenotazioni.csv"
        }
    )
