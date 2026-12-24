"""Data retention: anonimizzazione dei clienti inattivi (GDPR art. 5.1.e).

Anonimizzazione e non cancellazione: prenotazioni, pacchetti e richieste di
pacchetto restano nel database per lo storico e le statistiche — data,
importo, tipo di servizio, esito — ma smettono di essere riconducibili a una
persona. Spariscono gli identificativi sulla riga `users` e il testo libero
scritto a mano, che è l'altro posto in cui un nome finisce: le note del
coach, le note di prenotazione, il messaggio della richiesta di pacchetto e
il motivo del suo rifiuto (voce 82b-1). La cancellazione vera esiste a parte, per il caso in cui sia
il cliente a chiederla esplicitamente.

Chi ha ancora sessioni da usare in un pacchetto non annullato non è inattivo,
per quanto vecchie siano le sue date (voce 82f): il contratto è aperto.
"""

import os
from datetime import timedelta
from sqlalchemy.orm import Session, joinedload, selectinload
from backend.models.users import User
from backend.models.booking import Booking
from backend.models.client_note import ClientNote
from backend.models.package_request import PackageRequest
from backend.services.timezone_service import ora_utc_naive

RETENTION_MONTHS = int(os.getenv("RETENTION_MONTHS", "24"))

# Suffisso dell'email generata al posto di quella reale: serve solo a
# rendere evidente a colpo d'occhio un record anonimizzato. Il marcatore
# autorevole è `User.anonimizzato_at`, non il formato dell'email.
SUFFISSO_EMAIL_ANONIMIZZATA = "@anonimizzato.local"


def anonimizza_clienti_inattivi(db: Session) -> int:
    """Anonimizza i clienti inattivi da oltre `RETENTION_MONTHS` mesi.

    L'attività è la più recente fra registrazione, prenotazioni, pacchetti e
    richieste di pacchetto. Non si tocca mai chi ha sessioni da usare in un
    pacchetto non annullato.
    Restituisce il numero di clienti anonimizzati in questa esecuzione.
    """
    # Approssimazione voluta a 30 giorni per mese: su una soglia di mesi lo
    # scarto è irrilevante e evita una dipendenza in più.
    ora = ora_utc_naive()
    soglia = ora - timedelta(days=30 * RETENTION_MONTHS)

    # joinedload evita una query per cliente nel ciclo sottostante. Le
    # richieste con selectinload, cioè con una seconda query a parte: un terzo
    # joinedload su una collezione moltiplicherebbe le righe lette
    # (prenotazioni × pacchetti × richieste per ogni cliente).
    clienti_attivi = db.query(User).filter(
        User.anonimizzato_at.is_(None)
    ).options(
        joinedload(User.bookings),
        joinedload(User.packages),
        selectinload(User.richieste_pacchetti)
    ).all()

    id_anonimizzati = []
    for utente in clienti_attivi:
        date_attivita = [utente.created_at]
        date_attivita += [b.created_at for b in utente.bookings]
        date_attivita += [p.created_at for p in utente.packages]
        # Voce 82b-1: la richiesta conta come una prenotazione. Senza, chi è
        # registrato da anni e chiede un pacchetto oggi verrebbe anonimizzato
        # stanotte, perdendo il discord_id che serve ad attivarglielo.
        date_attivita += [r.created_at for r in utente.richieste_pacchetti]
        ultima_attivita = max(d for d in date_attivita if d is not None)

        # Voce 82f: le sessioni pagate e non usate sono un contratto ancora
        # aperto, e conservare i dati per eseguirlo è la base del trattamento
        # (GDPR art. 6.1.b). Anonimizzato, il cliente perderebbe i crediti
        # senza saperlo: al login Discord non ritrova né il discord_id né
        # l'email (routers/discord_auth.py) e gli crea una riga nuova, vuota,
        # mentre il pacchetto resta a un "Cliente anonimizzato" che il coach
        # non sa più a chi restituire. Nessun limite di tempo (decisione 2 =
        # A dell'82f): a chiudere un cliente sparito è il coach, con l'Annulla
        # del pacchetto, e dalla notte dopo vale la regola dei 24 mesi.
        # L'informativa lo dice (privacy_retention_p in frontend/js/i18n.js).
        # Le sessioni già prenotate sono contate fra le usate, ma le loro
        # prenotazioni sono attività recente.
        ha_sessioni_da_usare = any(
            p.annullato_at is None and p.sessioni_usate < p.sessioni_totali
            for p in utente.packages
        )

        if ultima_attivita < soglia and not ha_sessioni_da_usare:
            utente.nome = "Cliente anonimizzato"
            utente.email = f"anonimizzato-{utente.id}{SUFFISSO_EMAIL_ANONIMIZZATA}"
            utente.discord_tag = None
            utente.discord_id = None
            utente.anonimizzato_at = ora
            id_anonimizzati.append(utente.id)

    if id_anonimizzati:
        # Azzerare la sola riga `users` non anonimizza nessuno: le note sono
        # testo libero scritto a mano, e lì dentro finiscono nome, cognome,
        # tag Discord, a volte un recapito. Restano leggibili e restano
        # collegate al cliente per `user_id`/`booking_id`, quindi senza questi
        # statement la promessa del docstring qui sopra — e quella fatta al
        # pubblico nell'informativa privacy — sarebbe falsa. È anche il punto
        # in cui questa via si allineava male con l'altra: `elimina_cliente`
        # (routers/admin/clients.py) le note le rimuove davvero.
        #
        # Le note del coach si cancellano invece di svuotarsi perché
        # `client_notes.nota` è NOT NULL: l'alternativa sarebbe un segnaposto,
        # cioè righe che non dicono più niente su un cliente non più
        # identificabile. Le prenotazioni invece RESTANO — data, importo e
        # servizio servono alle statistiche di incasso — e si azzerano solo i
        # due campi di testo, entrambi nullable. Lo stesso per le richieste di
        # pacchetto (voce 82b-1): la riga resta come storico, si svuotano il
        # messaggio del cliente e il motivo scritto dal coach.
        #
        # Tre statement soli, fuori dal ciclo: dentro sarebbero tre query per
        # cliente, e una singola esecuzione ne tratta molti. Fino alla voce
        # 82b-1 erano due.
        #
        # A differenza di `admin/clients.py` qui NON serve un db.flush() prima:
        # con autoflush=False (backend/database.py) queste istruzioni di
        # massa raggiungono il database prima delle modifiche accodate sugli
        # utenti, ma non dipendono da quelle — filtrano su id già noti — e
        # nessuna chiave esterna lega queste righe ai campi cambiati su `users`.
        #
        # synchronize_session=False: le prenotazioni e le richieste già caricate
        # in memoria qui sopra conservano il testo vecchio, ma il commit che
        # segue le scade tutte, quindi ogni lettura successiva ripassa dal
        # database.
        db.query(ClientNote).filter(
            ClientNote.user_id.in_(id_anonimizzati)
        ).delete(synchronize_session=False)

        db.query(Booking).filter(
            Booking.user_id.in_(id_anonimizzati)
        ).update(
            {Booking.note_cliente: None, Booking.note_admin: None},
            synchronize_session=False
        )

        db.query(PackageRequest).filter(
            PackageRequest.user_id.in_(id_anonimizzati)
        ).update(
            {PackageRequest.messaggio: None, PackageRequest.motivo: None},
            synchronize_session=False
        )

        db.commit()

    return len(id_anonimizzati)
