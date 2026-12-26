"""Endpoint delle prenotazioni.

La creazione è l'operazione più delicata dell'applicazione: coordina
database, calendario, email e notifiche, e concentra i controlli di
sicurezza sull'identità di chi prenota. Contiene inoltre gli endpoint di
cancellazione self-service e di gestione delle recensioni.

Gli errori che il sito pubblico può mostrare hanno per `detail` un codice
("orario_non_disponibile"), non una frase (decisione P10, pezzo 6.2): il sito
lo traduce con la chiave errore_<codice> di frontend/js/i18n.js, in inglese e
in italiano. Un codice nuovo va aggiunto lì in entrambe le lingue, e
tests/test_codici_errore.py lo controlla. Dal 6.3 vale anche per la
recensione: nessun errore pubblico è più una frase.
"""

import secrets
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload
from datetime import timedelta
from backend.database import get_db
from backend.models.booking import Booking
from backend.models.ora_prenotata import OraPrenotata
from backend.models.users import User
from backend.models.package import Package
from backend.models.review import Review
from backend.schemas.booking import BookingCreate, BookingResponse, BookingResponseStudente
from backend.schemas.review import ReviewCreate, ReviewResponse, ReviewPubblica
from backend.services.email_service import invia_conferma_cliente, invia_notifica_admin
from backend.services.timezone_service import utc_to_rome, ora_utc_naive, ora_rome_con_offset
from backend.services.calendar_service import CalendarioNonRaggiungibile, crea_evento_calendario, elimina_evento_calendario
from backend.services.disponibilita_service import ora_prenotabile
from backend.services.discord_service import invia_alert_sistema, invia_notifica_discord
from backend.services.booking_service import libera_slot_prenotazione, restituisci_credito_pacchetto
from backend.services.listino_service import TABELLA_PREZZI
from backend.routers.users import get_studente
from backend.rate_limit import limiter
from typing import List

MAX_PRENOTAZIONI_ATTIVE = 2

router = APIRouter(prefix="/bookings", tags=["Bookings"])


@router.post("/", response_model=BookingResponse)
@limiter.limit("5/minute")
def create_booking(
    request: Request,
    booking: BookingCreate,
    db: Session = Depends(get_db),
    studente: User = Depends(get_studente)
):
    # Il login Discord è obbligatorio (decisione P3, pezzo 8.3, voce 14):
    # senza cookie, 401 login_richiesto. L'identità del prenotante viene solo
    # dal token, mai dal corpo della richiesta. Fino all'8.3 un ospite si
    # identificava con numero cliente ed email, e chi conosceva l'email di un
    # cliente ne otteneva il numero da POST /users/ e prenotava a suo nome:
    # email di conferma non richieste, ore occupate, limite consumato.
    user = studente

    # L'orario richiesto, uno di quelli di GET /disponibilita/. Fino al
    # pezzo 4.6b le pagine vecchie nella cache dei browser potevano mandare
    # uno slot al suo posto; oggi senza orario la richiesta riceve un 422.
    inizio = booking.start_time

    # Senza questo controllo una richiesta diretta potrebbe confermare un
    # appuntamento nel passato, generando evento ed email per una sessione
    # impossibile. La verifica sulle ore in vendita più sotto la escluderebbe
    # comunque, ma con un messaggio che non direbbe il motivo.
    if inizio <= ora_utc_naive():
        raise HTTPException(status_code=400, detail="orario_passato")

    # Redenzione di un pacchetto. Esistenza, proprietà, capienza e durata
    # sono riverificate qui: il prezzo azzerato mostrato dall'interfaccia
    # non è una prova.
    #
    # La proprietà si confronta con l'id preso dal token: un id scritto nel
    # corpo lo sceglierebbe il chiamante, e basterebbe mandare insieme l'id
    # del pacchetto e quello del suo proprietario.
    #
    # Un pacchetto annullato dal coach (voce 82c) vale come inesistente: lo
    # usa solo chi aveva la pagina aperta da prima, e ricaricando non lo
    # vede più. Stesso messaggio per decisione del 22/12, senza un testo
    # nuovo: dell'annullamento il coach avvisa il cliente in privato.
    package = None
    if booking.package_id is not None:
        package = db.query(Package).filter(Package.id == booking.package_id).first()
        if not package or package.user_id != studente.id or package.annullato_at is not None:
            raise HTTPException(status_code=404, detail="pacchetto_non_trovato")
        if package.sessioni_usate >= package.sessioni_totali:
            raise HTTPException(status_code=400, detail="pacchetto_esaurito")
        if package.durata_sessione_ore != booking.duration_hours:
            raise HTTPException(
                status_code=400,
                detail="pacchetto_durata_diversa"
            )

    # Limite anti-abuso: senza pagamento anticipato nulla impedirebbe a una
    # sola persona di occupare più slot. Per questo contano solo le
    # prenotazioni a prezzo pieno, confermate e con sessione ancora futura
    # (voce 82i): una sessione del pacchetto è già pagata, quindi non conta e
    # non viene mai fermata, e il suo tetto è il credito, scalato più sotto
    # con un UPDATE condizionale. Fino all'82i il limite valeva anche per
    # lei: chi aveva comprato sei sessioni ne fissava due alla volta, e due
    # singole in agenda gli impedivano di usare il pacchetto. Costo
    # accettato: chi ha un pacchetto può tenere in agenda tutte le sessioni
    # che gli restano e cancellarle fino all'inizio, con il credito che torna
    # (P7). Il messaggio del sito è rimasto quello di prima, che parla di
    # "prenotazioni attive" anche se contano solo le singole: decisione del
    # 26/12, senza un testo nuovo.
    #
    # Vale per cliente, cioè per account Discord: con un secondo account (e
    # una seconda email verificata) si aggira ancora, un costo accettato con
    # la decisione P3. Fino all'8.3 bastava un secondo indirizzo email
    # qualsiasi.
    if package is None:
        prenotazioni_attive = db.query(Booking).filter(
            Booking.user_id == user.id,
            Booking.status == "confirmed",
            Booking.start_time >= ora_utc_naive(),
            Booking.package_id.is_(None)
        ).count()
        if prenotazioni_attive >= MAX_PRENOTAZIONI_ATTIVE:
            raise HTTPException(
                status_code=400,
                detail="troppe_prenotazioni_attive"
            )

    # L'ora dev'essere fra quelle in vendita: la stessa domanda dell'elenco
    # pubblico (GET /disponibilita/), ripetuta qui anche se il sito propone
    # solo orari validi, perché l'interfaccia è scavalcabile con una
    # richiesta diretta. Vale per tutti i controlli di questa funzione.
    # Viene prima di ogni scrittura: l'attesa di Google non tiene lock aperti
    # su righe che altre prenotazioni aspettano (voci 11-12).
    try:
        in_vendita = ora_prenotabile(db, inizio, booking.duration_hours)
    except CalendarioNonRaggiungibile:
        # Nel dubbio nessuna vendita, come nell'elenco pubblico (pezzo 4.1).
        raise HTTPException(status_code=503, detail="disponibilita_non_raggiungibile")
    if not in_vendita:
        raise HTTPException(status_code=400, detail="orario_non_disponibile")

    # Riserva atomica del credito del pacchetto. Il controllo "ha ancora
    # sessioni?" più sopra è separato dalla scrittura, e due richieste
    # simultanee dello stesso cliente lo passerebbero entrambe, spendendo un
    # credito due volte: è la race condition spiegata alla guardia sulle
    # ore, più sotto. L'UPDATE condizionale sposta la verifica dentro la
    # scrittura. Come quella guardia, sta prima del commit e quindi prima di
    # Google Calendar, che si chiama solo a prenotazione salvata: un rifiuto
    # a evento già creato lascerebbe un appuntamento fantasma, che il
    # rollback non cancella perché sta fuori dal database.
    #
    # Anche "non annullato" sta dentro la scrittura (voce 82c-2): fra il
    # controllo più sopra e qui c'è la domanda a Google, che dura secondi, e
    # un annullamento del coach in quell'intervallo il controllo non lo
    # vede. Su MySQL l'UPDATE legge l'ultimo dato salvato, non la fotografia
    # della prima lettura. Il rifiuto dice "esaurito" anche per l'annullato:
    # distinguerli chiederebbe un'altra lettura con lock, per un caso raro
    # che si chiarisce ricaricando la pagina.
    if package:
        esito_pacchetto = db.execute(
            update(Package)
            .where(
                Package.id == package.id,
                Package.sessioni_usate < Package.sessioni_totali,
                Package.annullato_at.is_(None)
            )
            .values(sessioni_usate=Package.sessioni_usate + 1)
        )
        if esito_pacchetto.rowcount == 0:
            db.rollback()
            raise HTTPException(status_code=400, detail="pacchetto_esaurito")
    # ─────────────────────────────────────────────────────────────

    # Nome e categoria scritti al passo 2 aggiornano il profilo (pezzo 8.3):
    # per chi nasce dal login il nome è lo username Discord, e finisce
    # nell'evento del calendario e nelle email. Vuoti, lasciano quelli
    # salvati. Qui e non prima: dopo la lettura di Google, che può durare
    # secondi, così la riga del cliente resta bloccata solo fino al commit
    # (voci 11-12). Se la prenotazione fallisce, il rollback li annulla.
    if booking.nome:
        user.nome = booking.nome
    if booking.categoria:
        user.categoria = booking.categoria

    # Prezzo zero se la sessione scala un pacchetto: l'importo è già stato
    # incassato all'acquisto e conteggiarlo di nuovo falserebbe gli incassi.
    price = 0 if package else TABELLA_PREZZI[booking.duration_hours]

    slot_rome = utc_to_rome(inizio)
    data_slot = slot_rome.strftime("%d/%m/%Y")
    ora_slot = slot_rome.strftime("%H:%M")

    db_booking = Booking(
        user_id=user.id,
        start_time=inizio,
        duration_hours=booking.duration_hours,
        price_cents=price,
        service_type=booking.service_type,
        note_cliente=booking.note_cliente,
        vod_link=booking.vod_link,
        replay_code=booking.replay_code,
        status="confirmed",
        # calendar_event_id resta vuoto: l'evento si crea dopo il commit, più sotto.
        package_id=package.id if package else None,
        # Stringa casuale che autentica il link di recensione inviato dopo
        # la sessione, senza richiedere un login.
        review_token=secrets.token_urlsafe(32)
    )
    db.add(db_booking)
    # flush e non commit: la prenotazione riceve il suo id, che serve alle
    # righe qui sotto, ma niente è ancora salvato.
    db.flush()

    # Guardia sulle ore vendute (models/ora_prenotata.py).
    #
    # Un controllo seguito da una scrittura ("se è libera, occupala")
    # lascerebbe una finestra fra lettura e scrittura in cui una seconda
    # richiesta troverebbe l'ora ancora libera, producendo due prenotazioni
    # sullo stesso orario: la verifica "in vendita?" più sopra è proprio un
    # controllo di quel tipo. È una race condition, e si manifesta solo
    # sotto concorrenza reale.
    #
    # Qui la verifica sta dentro la scrittura: una riga per ogni ora della
    # sessione, e il database rifiuta un'ora già presente, quindi una sola
    # richiesta può riuscire. Con due richieste davvero simultanee, MySQL fa
    # aspettare la seconda scrittura finché la prima non è salvata, poi la
    # rifiuta. Fino al 4.3 lo stesso compito lo faceva un UPDATE condizionale
    # sullo slot, che senza slot non ha più niente da occupare.
    for ora in range(booking.duration_hours):
        db.add(OraPrenotata(inizio=db_booking.start_time + timedelta(hours=ora), booking_id=db_booking.id))
    try:
        db.flush()
    except IntegrityError:
        # Il rollback annulla anche la riserva del credito e la prenotazione
        # stessa: o tutto, o niente.
        db.rollback()
        raise HTTPException(status_code=400, detail="orario_non_disponibile")

    db.commit()
    db.refresh(db_booking)

    # Notifiche dopo il commit: sono accessorie, e un loro fallimento non
    # deve invalidare una prenotazione già salvata.
    invia_conferma_cliente(
        email_cliente=user.email,
        nome_cliente=user.nome,
        data_slot=data_slot,
        ora_slot=ora_rome_con_offset(inizio),  # al cliente con l'offset (P11)
        durata=booking.duration_hours,
        prezzo=price,
        riferimento=f"prenotazione {db_booking.id}"
    )

    invia_notifica_admin(
        nome_cliente=user.nome,
        email_cliente=user.email,
        data_slot=data_slot,
        ora_slot=ora_slot,
        durata=booking.duration_hours,
        note_cliente=booking.note_cliente
    )

    invia_notifica_discord(
        nome_cliente=user.nome,
        discord_tag=user.discord_tag,
        service_type=booking.service_type,
        data_slot=data_slot,
        ora_slot=ora_slot,
        durata_ore=booking.duration_hours,
        note_cliente=booking.note_cliente
    )

    # L'evento Google Calendar si crea a prenotazione salvata, non dentro la
    # transazione (voci 11-12). Le riserve qui sopra tengono un lock sulle
    # righe di ore vendute e pacchetto fino al commit: con Google in mezzo,
    # una risposta lenta (fino a 60 s di timeout) faceva aspettare ogni altra
    # prenotazione della stessa ora o pacchetto, e oltre i 50 s di attesa
    # MySQL rispondeva con un errore 1205, cioè un 500. Dopo le notifiche e
    # non prima: se da qui in poi qualcosa va storto, cliente e coach sono
    # già stati avvisati.
    event_id = crea_evento_calendario(
        nome_cliente=user.nome,
        categoria=user.categoria,
        data_slot=data_slot,
        ora_slot=ora_slot,
        durata_ore=booking.duration_hours,
        riferimento=f"prenotazione {db_booking.id}"
    )
    if event_id:
        # Il prezzo dell'ordine nuovo: finché Google non risponde la
        # prenotazione esiste senza id evento, e una cancellazione arrivata
        # in quel momento non trova niente da eliminare. L'id si salva quindi
        # solo se la prenotazione è ancora confermata, con la stessa
        # scrittura condizionale delle riserve; altrimenti l'evento appena
        # creato si elimina, o resterebbe in agenda per una sessione che non
        # esiste più.
        esito_evento = db.execute(
            update(Booking)
            .where(Booking.id == db_booking.id, Booking.status == "confirmed")
            .values(calendar_event_id=event_id)
        )
        db.commit()
        if esito_evento.rowcount == 0:
            elimina_evento_calendario(event_id)
    else:
        # La prenotazione resta valida anche senza evento, ma il coach usa
        # l'agenda per ricordarsi le sessioni: senza avviso la scoprirebbe
        # mancante solo guardandola.
        invia_alert_sistema(
            "Evento Calendar non creato",
            f"La prenotazione {db_booking.id} è confermata ma non ha un evento su "
            "Google Calendar: aggiungilo a mano. Il dettaglio è nei log di Railway."
        )

    return db_booking


@router.patch("/{booking_id}/cancella", response_model=BookingResponseStudente)
def cancella_prenotazione_cliente(
    booking_id: int,
    studente: User = Depends(get_studente),
    db: Session = Depends(get_db)
):
    """Cancellazione self-service di una propria prenotazione futura.

    Solo cancellazione, senza riprogrammazione: per un altro orario il
    cliente ripete la prenotazione. Verifica che la prenotazione appartenga
    allo studente autenticato, sia ancora attiva e non sia già passata.
    """
    prenotazione = db.query(Booking).filter(Booking.id == booking_id).first()
    if not prenotazione:
        raise HTTPException(status_code=404, detail="prenotazione_non_trovata")
    if prenotazione.user_id != studente.id:
        raise HTTPException(status_code=403, detail="prenotazione_altrui")
    if prenotazione.status != "confirmed":
        raise HTTPException(status_code=400, detail="prenotazione_non_attiva")
    if prenotazione.start_time <= ora_utc_naive():
        raise HTTPException(status_code=400, detail="sessione_gia_passata")

    prenotazione.status = "cancelled"
    libera_slot_prenotazione(prenotazione, db)
    # Qui la prenotazione era per forza confirmed (controllo sopra): se era
    # pagata con un pacchetto, la sessione torna disponibile (decisione P7).
    restituisci_credito_pacchetto(prenotazione, db)
    db.commit()
    db.refresh(prenotazione)
    return prenotazione


@router.get("/recensioni/pubbliche", response_model=List[ReviewPubblica])
def recensioni_pubbliche(db: Session = Depends(get_db)):
    """Vetrina pubblica delle recensioni approvate, più recenti prima.

    Espone solo voto, commento, data e nome di battesimo: nessun contatto
    né riferimento interno, così una recensione resta attribuibile senza
    rivelare l'identità completa di chi l'ha scritta.
    """
    # Endpoint pubblico e potenzialmente molto chiamato: joinedload evita
    # due query aggiuntive per ogni recensione.
    recensioni = db.query(Review).options(
        joinedload(Review.booking).joinedload(Booking.user)
    ).filter(
        Review.approvata == True
    ).order_by(Review.created_at.desc()).all()

    return [
        {
            "id": r.id,
            "voto": r.voto,
            "commento": r.commento,
            # Solo il nome di battesimo. split() e non split(" "): divide su
            # ogni spazio bianco, e un nome salvato come "Mario\nRossi" usciva
            # intero (pezzo 9.2, voce 49). Il ripiego regge un nome vuoto,
            # come in calendar_service.py.
            "nome_cliente": (r.booking.user.nome.split() or [r.booking.user.nome])[0],
            "created_at": r.created_at
        }
        for r in recensioni
    ]


@router.post("/{booking_id}/recensione", response_model=ReviewResponse)
@limiter.limit("5/minute")
def lascia_recensione(request: Request, booking_id: int, recensione: ReviewCreate, db: Session = Depends(get_db)):
    """Registra la recensione di una sessione.

    Pubblico, raggiunto dal link inviato per email. L'autenticazione è il
    token casuale generato alla prenotazione: solo chi ha ricevuto quella
    email può conoscerlo. Una sola recensione per prenotazione.
    """
    booking = db.query(Booking).filter(Booking.id == booking_id).first()
    if not booking:
        # Stesso codice del token sbagliato: per il cliente il problema (e la
        # soluzione) è lo stesso, e a chi prova link a caso non si dice se la
        # prenotazione esiste. Lo stato HTTP resta diverso.
        raise HTTPException(status_code=404, detail="link_non_valido")

    # compare_digest e non ==: il confronto a tempo costante non rivela
    # quanti caratteri iniziali coincidono, chiudendo un attacco a tempo.
    # Su byte e non su str: con due str accetta solo caratteri ASCII, e un
    # link alterato con una lettera accentata dava un 500 invece del 403
    # (pezzo 9.1, voce 49).
    if not booking.review_token or not secrets.compare_digest(
        recensione.token.encode(), booking.review_token.encode()
    ):
        raise HTTPException(status_code=403, detail="link_non_valido")

    esistente = db.query(Review).filter(Review.booking_id == booking_id).first()
    if esistente:
        raise HTTPException(status_code=400, detail="recensione_gia_lasciata")

    db_review = Review(
        booking_id=booking_id,
        voto=recensione.voto,
        commento=recensione.commento
    )
    db.add(db_review)
    db.commit()
    db.refresh(db_review)
    return db_review
