"""Gestione delle prenotazioni: elenco, stato, conversione in pacchetto, spostamento, note interne ed export CSV."""

import csv
import io
from datetime import timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, contains_eager, joinedload
from backend.database import get_db
from backend.models.booking import Booking
from backend.models.ora_prenotata import OraPrenotata
from backend.models.package import Package
from backend.models.users import User
from backend.schemas.booking import (
    BookingStatoUpdate, BookingNoteUpdate, ConversionePacchetto, SpostamentoPrenotazione
)
from backend.routers.admin import get_admin
from backend.services.booking_service import libera_slot_prenotazione, restituisci_credito_pacchetto
from backend.services.calendar_service import CalendarioNonRaggiungibile, sposta_evento_calendario
from backend.services.discord_service import invia_alert_sistema
from backend.services.disponibilita_service import ora_prenotabile, orari_per_spostamento
from backend.services.email_service import invia_spostamento_cliente
from backend.services.timezone_service import formatta_data_ora_rome, ora_rome_con_offset, ora_utc_naive, utc_to_rome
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

    # Una volta sola per tutta la pagina: ogni riga si confronta con lo
    # stesso istante.
    adesso = ora_utc_naive()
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
            # Voce 82e-2: la sessione non è ancora iniziata. Serve al pannello
            # per mostrare Converti solo dove ha senso (82e-3); il confronto
            # si fa qui, dove l'orario è in UTC, e non nel browser, che ha solo
            # data e ora di Roma formattate.
            "futura": p.start_time > adesso,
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

# ─── CONVERSIONE IN SESSIONE DEL PACCHETTO (voce 82e-2) ──────
def _ore(n: int) -> str:
    return "1 ora" if n == 1 else f"{n} ore"


@router.post("/prenotazioni/{booking_id}/converti")
def converti_in_sessione_del_pacchetto(
    booking_id: int,
    dati: ConversionePacchetto,
    admin: str = Depends(get_admin),
    db: Session = Depends(get_db)
):
    """Fa diventare una prenotazione a prezzo pieno una sessione di un pacchetto del cliente.

    Il caso: il cliente prenota pagando a parte e poi compra un pacchetto che
    doveva coprire anche quella sessione. Senza conversione la sessione
    contava due volte negli incassi (prezzo pieno più pacchetto) e il
    contatore del pacchetto non scendeva. Il prezzo va a zero e il pacchetto
    scala una sessione, come se fosse nata col pacchetto; ore vendute ed
    evento sul calendario restano quelli, perché l'orario non cambia.

    Solo sessioni confermate e future (decisione del 23/12): una sessione
    futura non conta ancora negli incassi, e convertita conterà zero quando
    si svolge, senza toccare i mesi già visti. Nessuna email al cliente: la
    conversione nasce da un accordo privato col coach, come l'Annulla.
    """
    # I controlli che seguono leggono con SELECT normali. Per ciò che può
    # cambiare (stato, pacchetto e inizio della prenotazione; annullamento e
    # sessioni rimaste del pacchetto) servono solo a dare un messaggio
    # chiaro, e a decidere davvero sono le condizioni dentro le due scritture
    # più sotto: su MySQL (REPEATABLE READ) queste letture vedono la
    # fotografia della transazione, e un Annulla o una cancellazione salvati
    # nel frattempo non li vedrebbero. Cliente e durata invece si
    # controllano solo qui, perché non cambiano mai: toglierli lascerebbe
    # spendere il credito di un altro cliente, o di un'altra durata.
    prenotazione = db.query(Booking).filter(Booking.id == booking_id).first()
    if not prenotazione:
        raise HTTPException(status_code=404, detail="Prenotazione non trovata")
    if prenotazione.status != "confirmed":
        stato = "cancellata" if prenotazione.status == "cancelled" else "segnata come no-show"
        raise HTTPException(
            status_code=409,
            detail=f"La prenotazione è {stato}: si convertono solo quelle confermate."
        )
    if prenotazione.package_id is not None:
        raise HTTPException(
            status_code=409,
            detail=f"La sessione è già del pacchetto #{prenotazione.package_id}: ricarica la lista."
        )
    # "Futura" vuol dire non ancora iniziata, come per la cancellazione del
    # cliente: una sessione iniziata conta già negli incassi del suo mese.
    if prenotazione.start_time <= ora_utc_naive():
        raise HTTPException(
            status_code=409,
            detail="La sessione è già iniziata: si convertono solo le sessioni future."
        )

    pacchetto = db.query(Package).filter(Package.id == dati.package_id).first()
    if not pacchetto:
        raise HTTPException(status_code=404, detail="Pacchetto non trovato")
    # 400 e non 409: cliente e durata di un pacchetto non cambiano mai, quindi
    # una scelta così non sarebbe stata valida nemmeno con la lista fresca.
    if pacchetto.user_id != prenotazione.user_id:
        raise HTTPException(status_code=400, detail="Il pacchetto è di un altro cliente.")
    # La regola di create_booking: un credito vale una sessione della durata
    # del pacchetto. Una sessione da 1 ora su un credito da 2 farebbe perdere
    # al cliente un'ora pagata senza che se ne accorga.
    if pacchetto.durata_sessione_ore != prenotazione.duration_hours:
        raise HTTPException(
            status_code=400,
            detail=f"La sessione dura {_ore(prenotazione.duration_hours)} e il pacchetto ha sessioni "
                   f"da {_ore(pacchetto.durata_sessione_ore)}."
        )
    if pacchetto.annullato_at is not None:
        raise HTTPException(status_code=409, detail="Il pacchetto è annullato: ricarica la lista.")
    if pacchetto.sessioni_usate >= pacchetto.sessioni_totali:
        raise HTTPException(status_code=409, detail="Il pacchetto non ha più sessioni da usare: ricarica la lista.")

    # Prima scrittura: il credito, con lo stesso UPDATE condizionale con cui
    # create_booking lo riserva (pacchetto non annullato e con sessioni
    # rimaste). Viene prima della prenotazione per lo stesso motivo per cui
    # create_booking e l'Annulla cominciano dalla riga del pacchetto: così le
    # tre operazioni si mettono in fila sullo stesso lock e nessuna prende i
    # lock in ordine inverso a un'altra. Un Annulla salvato nel frattempo, o
    # una prenotazione che ha preso l'ultimo credito, fanno trovare 0 righe.
    # Cliente e durata non stanno nella condizione: non cambiano mai, e li
    # ha già controllati la lettura qui sopra.
    scalati = db.query(Package).filter(
        Package.id == pacchetto.id,
        Package.sessioni_usate < Package.sessioni_totali,
        Package.annullato_at.is_(None)
    ).update({Package.sessioni_usate: Package.sessioni_usate + 1}, synchronize_session=False)
    if scalati == 0:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Il pacchetto è cambiato nel frattempo (annullato o esaurito): ricarica la lista."
        )

    # Seconda scrittura: la prenotazione, solo se è ancora confermata, senza
    # pacchetto e futura. Copre il doppio clic e le due schede (la seconda
    # trova il pacchetto già agganciato), la cancellazione del cliente e
    # l'inizio della sessione arrivati nel frattempo. Con 0 righe torna
    # indietro tutto, compreso il +1 appena scritto, che salvato lascerebbe
    # speso un credito per una sessione che non lo usa. Il rollback
    # esplicito, come in create_booking, libera subito il lock sul pacchetto.
    #
    # "confirmed" e "package_id vuoto" sono anche il patto con
    # restituisci_credito_pacchetto (services/booking_service.py, 82e-1):
    # una cancellazione che ha già riletto la prenotazione con il suo lock
    # e l'ha trovata senza pacchetto fa aspettare questo UPDATE, e dopo il
    # suo commit la prenotazione è cancellata. Senza "confirmed" qui il
    # pacchetto finirebbe su una prenotazione cancellata, con il credito
    # speso e mai restituito.
    convertite = db.query(Booking).filter(
        Booking.id == prenotazione.id,
        Booking.status == "confirmed",
        Booking.package_id.is_(None),
        Booking.start_time > ora_utc_naive()
    ).update({Booking.package_id: pacchetto.id, Booking.price_cents: 0}, synchronize_session=False)
    if convertite == 0:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="La prenotazione è cambiata nel frattempo (cancellata, già convertita o iniziata): "
                   "ricarica la lista."
        )

    db.commit()
    return {"message": f"Sessione convertita: ora usa il pacchetto #{pacchetto.id}"}

# ─── SPOSTAMENTO (voce 79) ───────────────────────────────────
def _prenotazione_da_spostare(db: Session, booking_id: int) -> Booking:
    """La prenotazione, se si può spostare: confermata e non ancora iniziata.

    Una sessione iniziata conta già negli incassi del suo mese, e spostarla
    riscriverebbe un mese già visto; una cancellata non ha più ore, una
    no-show le ha perse. Lettura normale: serve a dare il messaggio, e nello
    spostamento decidono le condizioni dentro le scritture
    (sposta_prenotazione).
    """
    prenotazione = db.query(Booking).filter(Booking.id == booking_id).first()
    if not prenotazione:
        raise HTTPException(status_code=404, detail="Prenotazione non trovata")
    if prenotazione.status != "confirmed":
        stato = "cancellata" if prenotazione.status == "cancelled" else "segnata come no-show"
        raise HTTPException(
            status_code=409,
            detail=f"La prenotazione è {stato}: si spostano solo quelle confermate."
        )
    if prenotazione.start_time <= ora_utc_naive():
        raise HTTPException(
            status_code=409,
            detail="La sessione è già iniziata: si spostano solo le sessioni future."
        )
    return prenotazione


@router.get("/prenotazioni/{booking_id}/orari-liberi")
def orari_liberi_per_spostamento(
    booking_id: int,
    admin: str = Depends(get_admin),
    db: Session = Depends(get_db)
):
    """Le ore verso cui si può spostare la prenotazione, per la finestra Sposta del pannello.

    Le decide lo stesso calcolo del sito (orari_per_spostamento in
    services/disponibilita_service.py), quindi il pannello non offre nulla
    che lo spostamento poi rifiuterebbe, salvo un'ora presa nel frattempo.
    Ogni orario arriva in due forme: `data`, `ora` e `giorno_settimana`
    (0 = lunedì, come nell'anteprima) in ora di Roma, da mostrare come il
    resto del pannello, e `inizio` in UTC con l'offset esplicito, da
    rimandare al server così com'è. Ricostruirlo nel browser
    da data e ora italiane vorrebbe dire convertire fusi fuori da
    timezone_service, e il giorno del cambio dell'ora legale un'ora
    italiana può esistere due volte.

    Google irraggiungibile è un 503, come per il sito e l'anteprima: senza
    i suoi impegni l'elenco offrirebbe ore occupate.
    """
    prenotazione = _prenotazione_da_spostare(db, booking_id)
    try:
        inizi = orari_per_spostamento(db, prenotazione)
    except CalendarioNonRaggiungibile:
        raise HTTPException(status_code=503, detail="Google Calendar non raggiungibile")
    orari = []
    for inizio in inizi:
        data_slot, ora_slot = formatta_data_ora_rome(inizio)
        orari.append({
            "inizio": inizio.replace(tzinfo=timezone.utc).isoformat(),
            "data": data_slot,
            "ora": ora_slot,
            "giorno_settimana": utc_to_rome(inizio).weekday()
        })
    return {"orari": orari}


@router.post("/prenotazioni/{booking_id}/sposta")
def sposta_prenotazione(
    booking_id: int,
    dati: SpostamentoPrenotazione,
    admin: str = Depends(get_admin),
    db: Session = Depends(get_db)
):
    """Sposta una prenotazione confermata e futura a un altro orario, riservando l'ora nuova.

    Prima dello spostamento l'unica via era cancellare e far riprenotare il
    cliente, e nel mezzo l'ora nuova poteva prenderla un altro. Qui ore
    vecchie e nuove cambiano nella stessa transazione: o tutto o niente.
    Restano uguali durata, prezzo e pacchetto (decisioni del 23/12); il
    promemoria riparte per l'ora nuova: reminder_sent torna False, e il job
    dei promemoria lo manda 24 ore prima, o al giro successivo se mancano
    meno di 24 ore. Caso raro accettato (piano del 23/12): se lo spostamento
    cade nel secondo in cui il job sta mandando il promemoria di questa
    sessione, il job poi scrive reminder_sent=True senza condizioni, e il
    promemoria per l'ora nuova non parte (al cliente resta l'email dello
    spostamento).

    Dopo il salvataggio partono l'email al cliente e lo spostamento
    dell'evento Google (79c); se l'evento non si sposta, o la sessione non
    ne ha uno, il coach riceve un avviso su Discord e una frase in più nel
    messaggio di risposta.
    """
    prenotazione = _prenotazione_da_spostare(db, booking_id)
    nuovo_inizio = dati.start_time
    # Copiati ora: dopo l'UPDATE e il commit l'oggetto si ricarica con
    # l'orario nuovo, e "vecchio" e "nuovo" diventerebbero uguali.
    vecchio_inizio = prenotazione.start_time
    durata = prenotazione.duration_hours
    if nuovo_inizio == vecchio_inizio:
        raise HTTPException(status_code=400, detail="La sessione è già a quell'ora.")

    # Le stesse regole del sito, con le differenze di uno spostamento (la
    # sessione non occupa le sue ore, le sessioni da 2 ore partono a ogni
    # ora: disponibilita_service.py). Prima di ogni scrittura, come in
    # create_booking: la lettura di Google dura fino a secondi, e qui non
    # c'è ancora nessun lock da tenere aperto durante l'attesa.
    try:
        in_vendita = ora_prenotabile(db, nuovo_inizio, durata, spostando=prenotazione)
    except CalendarioNonRaggiungibile:
        raise HTTPException(status_code=503, detail="Google Calendar non raggiungibile")
    if not in_vendita:
        raise HTTPException(status_code=409, detail="L'orario non è più disponibile: ricarica gli orari.")

    # Tre scritture, in quest'ordine (CLAUDE.md, Punti delicati). Prima le ore
    # vecchie, poi la prenotazione, poi le ore nuove: lo stesso ordine delle
    # cancellazioni (libera_slot_prenotazione toglie le ore, poi si scrive la
    # prenotazione). Due operazioni che prendono gli stessi lock in ordine
    # opposto possono aspettarsi a vicenda per sempre (deadlock): MySQL ne
    # annulla una con l'errore 1213, cioè un 500. Nello stesso ordine, la
    # seconda aspetta la prima e poi trova il dato cambiato.
    #
    # Resta un incrocio, accettato (piano del 23/12, provato sul MySQL locale):
    # una cancellazione che arriva nei millisecondi fra la DELETE del passo 1
    # e l'INSERT del passo 3 di uno spostamento verso un'ora PRECEDENTE.
    # La sua DELETE per booking_id aspetta sulle righe vecchie già tolte, e la
    # sua richiesta copre anche lo spazio dell'indice prima di esse, dove
    # finisce la riga nuova: MySQL annulla la cancellazione con il 1213. La
    # prenotazione resta spostata e confermata, il cliente o il coach riceve
    # un errore e ricancella, ma l'evento Google era già stato tolto dalla
    # cancellazione (libera_slot_prenotazione lo toglie prima delle ore).
    # Nessun ordine delle tre scritture lo evita: con l'INSERT per primo il
    # deadlock passa agli spostamenti in avanti (vedi il passo 3).
    #
    # 1. Le ore vecchie, indicate una per una con la chiave primaria e non
    #    con booking_id. Per chiave primaria MySQL blocca solo quelle righe;
    #    con booking_id, un indice non unico, bloccherebbe anche lo spazio
    #    fino alla riga seguente dell'indice (gap lock), e una prenotazione
    #    del sito in un'altra ora resterebbe ferma ad aspettare, o finirebbe
    #    in un deadlock. Sono tutte o nessuna: se manca una riga la
    #    prenotazione è stata cancellata (o spostata da un'altra scheda, o da
    #    un doppio clic) dopo i controlli qui sopra, e ci si ferma prima di
    #    toccarla.
    ore_vecchie = [vecchio_inizio + timedelta(hours=h) for h in range(durata)]
    tolte = db.query(OraPrenotata).filter(
        OraPrenotata.inizio.in_(ore_vecchie),
        OraPrenotata.booking_id == prenotazione.id
    ).delete(synchronize_session=False)
    if tolte != durata:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="La prenotazione è cambiata nel frattempo (cancellata, spostata o iniziata): ricarica la lista."
        )

    # 2. La prenotazione, solo se è ancora confermata, ancora all'orario
    #    letto e non ancora iniziata: un UPDATE condizionale legge l'ultimo
    #    dato salvato, non la fotografia della transazione (REPEATABLE READ).
    #    Un no-show segnato nel frattempo lascia le ore, che il passo 1 trova:
    #    lo ferma questa condizione, e il rollback le rimette. "All'orario
    #    letto" è una seconda guardia accanto al conteggio del passo 1: con ore
    #    e orario coerenti il conteggio basta, e questa resta per il giorno in
    #    cui non lo fossero.
    spostate = db.query(Booking).filter(
        Booking.id == prenotazione.id,
        Booking.status == "confirmed",
        Booking.start_time == vecchio_inizio,
        Booking.start_time > ora_utc_naive()
    ).update({Booking.start_time: nuovo_inizio, Booking.reminder_sent: False}, synchronize_session=False)
    if spostate == 0:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="La prenotazione è cambiata nel frattempo (cancellata, spostata o iniziata): ricarica la lista."
        )

    # 3. Le ore nuove, con la stessa riserva di create_booking: la chiave
    #    primaria di ore_prenotate rifiuta un'ora già venduta, anche a un
    #    cliente che l'ha presa negli ultimi millisecondi. Dopo il passo 2 e
    #    mai prima: l'INSERT controlla la chiave esterna verso la prenotazione
    #    con un lock condiviso, e l'UPDATE dovrebbe poi passarlo a esclusivo,
    #    il caso di deadlock già visto in restituisci_credito_pacchetto
    #    (82e-1). Un'ora che sta fra le vecchie e le nuove (18-20 spostata alle
    #    19-21) è stata tolta al passo 1 e qui si rimette, nella stessa
    #    transazione.
    db.add_all([OraPrenotata(inizio=nuovo_inizio + timedelta(hours=h), booking_id=prenotazione.id)
                for h in range(durata)])
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="L'orario è stato appena preso: scegline un altro.")

    db.commit()

    # Email e Google dopo il commit, come in create_booking (voci 11-12):
    # durano fino a secondi, e dentro la transazione terrebbero bloccate per
    # tutta l'attesa le ore e la prenotazione. Ciò che serve si legge adesso,
    # in una transazione nuova che si chiude subito, così nessuna resta
    # aperta mentre Google risponde. L'id dell'evento si rilegge qui e non
    # si prende dalla prima lettura: create_booking lo salva dopo il suo
    # commit, e una prenotazione di pochi istanti fa può riceverlo mentre la
    # si sposta.
    event_id, stato, email_cliente, nome_cliente = db.query(
        Booking.calendar_event_id, Booking.status, User.email, User.nome
    ).join(User, User.id == Booking.user_id).filter(Booking.id == booking_id).one()
    db.rollback()

    riferimento = f"prenotazione {booking_id}"
    data_vecchia, ora_vecchia = formatta_data_ora_rome(vecchio_inizio)
    data_nuova, ora_nuova = formatta_data_ora_rome(nuovo_inizio)
    messaggio = f"Sessione spostata al {data_nuova} alle {ora_nuova}."
    # Una cancellazione che aspettava i lock dello spostamento salva subito
    # dopo il suo commit, e può arrivare prima di questa lettura: ha già tolto
    # l'evento, e azzerato il suo id se Google ha confermato. Senza questo
    # controllo il cliente che ha appena cancellato riceverebbe l'email dello
    # spostamento, e il coach l'invito ad aggiungere l'evento di una sessione
    # che non esiste più.
    if stato != "confirmed":
        return {"message": f"Sessione spostata al {data_nuova} alle {ora_nuova}, ma nel frattempo è stata "
                           "cancellata: al cliente non parte nessuna email."}
    # Prima l'email, come le notifiche di create_booking: se poi Google va
    # storto, il cliente sa già l'ora nuova. Con l'offset del giorno di
    # ciascuna ora (P11); il coach, nell'avviso, legge l'ora italiana.
    invia_spostamento_cliente(
        email_cliente=email_cliente, nome_cliente=nome_cliente,
        data_vecchia=data_vecchia, ora_vecchia=ora_rome_con_offset(vecchio_inizio),
        data_nuova=data_nuova, ora_nuova=ora_rome_con_offset(nuovo_inizio),
        durata=durata, riferimento=riferimento
    )
    da_un_orario_all_altro = f"dal {data_vecchia} {ora_vecchia} al {data_nuova} {ora_nuova}"

    # Senza id non c'è niente da spostare: la creazione dell'evento è fallita
    # a suo tempo (e il coach è stato avvisato allora), o create_booking non
    # l'ha ancora salvato. Ma il coach può averlo aggiunto a mano, e quello
    # resterebbe all'ora vecchia.
    if event_id is None:
        invia_alert_sistema(
            "Evento Calendar da controllare",
            f"La prenotazione {booking_id} è stata spostata {da_un_orario_all_altro}, ma non ha un "
            "evento su Google Calendar collegato: se l'avevi aggiunto a mano spostalo, altrimenti aggiungilo."
        )
        return {"message": f"{messaggio} La sessione non ha un evento su Google Calendar collegato: "
                           "controlla l'agenda (avviso su Discord)."}

    # Caso raro accettato: due spostamenti della stessa sessione da due
    # schede, il secondo partito mentre il primo aspetta ancora email e
    # Google. Se la patch del secondo arriva a Google per prima, l'evento
    # resta all'ora del primo senza avviso, mentre database ed email al
    # cliente hanno l'ora giusta. Il pannello non fa partire un secondo
    # spostamento finché il primo non ha risposto (79d), quindi serve una
    # seconda scheda.
    if not sposta_evento_calendario(
        event_id=event_id, data_slot=data_nuova, ora_slot=ora_nuova,
        durata_ore=durata, riferimento=riferimento
    ):
        # La prenotazione resta spostata: il database decide, Google è
        # l'agenda del coach. Ma un evento rimasto all'ora vecchia è, per il
        # sito, un impegno del coach, e quell'ora resta fuori vendita finché
        # non lo si sposta a mano. Lo stato si rilegge in una transazione
        # nuova: una cancellazione arrivata mentre Google rispondeva ha già
        # eliminato l'evento, ed è per questo che non si è spostato. Lì non
        # c'è niente da sistemare.
        stato = db.query(Booking.status).filter(Booking.id == booking_id).scalar()
        if stato == "confirmed":
            invia_alert_sistema(
                "Evento Calendar non spostato",
                f"La prenotazione {booking_id} è stata spostata {da_un_orario_all_altro}, ma il suo evento su "
                "Google Calendar non si è spostato: sistemalo a mano. Se è rimasto all'ora vecchia, quell'ora "
                "resta fuori vendita sul sito finché non lo sposti. Il dettaglio è nei log di Railway."
            )
            return {"message": f"{messaggio} L'evento su Google Calendar non si è spostato: "
                               "sistemalo a mano (avviso su Discord)."}
    return {"message": messaggio}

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
