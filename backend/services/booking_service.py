"""Effetti collaterali della cancellazione di una prenotazione.

Condivisi fra la cancellazione da pannello admin e quella self-service
dello studente, che devono comportarsi in modo identico.
"""

from sqlalchemy import update
from sqlalchemy.orm import Session
from backend.models.booking import Booking
from backend.models.ora_prenotata import OraPrenotata
from backend.models.package import Package
from backend.services.calendar_service import elimina_evento_calendario


def libera_slot_prenotazione(prenotazione: Booking, db: Session):
    """Elimina l'evento su Google Calendar e rende di nuovo libere le ore.

    Il nome viene da quando liberava gli slot (fino al pezzo 4.6b): resta per
    non toccare i chiamanti, fra cui due file della lista NON TOCCARE di
    CLAUDE.md. Non esegue il commit: lo fa il chiamante, insieme al cambio di
    stato della prenotazione, così le due modifiche restano nella stessa
    transazione.
    """
    if prenotazione.calendar_event_id:
        # L'id si dimentica solo se Google conferma. Se la cancellazione non
        # riesce, l'evento resta sull'agenda del coach e questo id è l'unico
        # riferimento per ritrovarlo: azzerarlo comunque significherebbe
        # lasciare un appuntamento fantasma rimovibile solo cercandolo a mano
        # sul calendario. Non è una coda di ritentativi — subito dopo questa
        # chiamata la prenotazione passa a cancelled e nessun percorso
        # ripassa di qui — ma una traccia per la rimozione manuale.
        if elimina_evento_calendario(prenotazione.calendar_event_id):
            prenotazione.calendar_event_id = None

    # Le ore vendute (models/ora_prenotata.py) tornano libere in ogni caso,
    # anche con Google irraggiungibile: sono due fatti separati, e un guasto
    # esterno non deve togliere dalla vendita un'ora che il cliente ha appena
    # liberato. Fino al pezzo 4.6b la stessa regola valeva per gli slot.
    # Solo le ore di questa prenotazione: se l'ora fosse già passata a un
    # altro cliente, la sua riga ha un altro booking_id e resta. Una sessione
    # da 2 ore ha due righe, e la DELETE le prende entrambe. Parte subito, ma
    # nella transazione del chiamante.
    db.query(OraPrenotata).filter(OraPrenotata.booking_id == prenotazione.id).delete()


def restituisci_credito_pacchetto(prenotazione: Booking, db: Session):
    """Rimette nel pacchetto la sessione di una prenotazione confermata che si cancella.

    Da chiamare solo se la prenotazione era confirmed (decisione P7): il
    no-show consuma il credito anche se il coach in seguito lo cambia in
    cancelled. Così resta vera la regola sessioni_usate = prenotazioni del
    pacchetto confermate o no-show. Come libera_slot_prenotazione, non
    esegue il commit.

    Se la prenotazione risulta a prezzo pieno la rilegge con un lock
    esclusivo, che resta fino al commit del chiamante: va chiamata dopo
    libera_slot_prenotazione (cioè dopo Google) e subito prima del commit,
    come fanno le due cancellazioni. Chiamata prima, il lock resterebbe
    aperto per tutta l'attesa di Google (voci 11-12).
    """
    package_id = prenotazione.package_id
    if package_id is None:
        # Voce 82e-1. Il chiamante ha letto la prenotazione all'inizio della
        # richiesta, prima di parlare con Google (secondi), e in quei secondi
        # il coach può averla convertita in una sessione di un pacchetto
        # (82e). Fidarsi della prima lettura lascerebbe speso il credito di
        # una prenotazione cancellata: il cliente perderebbe una sessione e
        # nessuno se ne accorgerebbe. Si rilegge con un lock: su MySQL
        # (REPEATABLE READ) una SELECT normale rivedrebbe la fotografia della
        # prima lettura, cioè ancora nessun pacchetto, mentre la lettura con
        # lock vede l'ultimo dato salvato (la stessa lezione dell'Annulla,
        # 82c-3). Con una conversione in corso i casi sono due:
        # - ha già agganciato il pacchetto alla prenotazione: la rilettura
        #   aspetta il suo commit e lo vede;
        # - non l'ha ancora agganciato: la rilettura trova ancora nessun
        #   pacchetto e prende il lock, ed è la conversione ad aspettare.
        #   Dopo questo commit non deve più trovare la prenotazione
        #   confermata: per questo il suo UPDATE contiene status='confirmed' e
        #   package_id vuoto, e con 0 righe annulla anche il suo +1 al
        #   pacchetto (patto con la conversione, scritto anche lì).
        #
        # Lock esclusivo (FOR UPDATE), non condiviso (read=True, FOR SHARE):
        # al commit il chiamante scrive questa stessa riga (stato cancelled).
        # Con un lock condiviso e una conversione in coda sulla riga, quella
        # scrittura dovrebbe passare da condiviso a esclusivo dietro la
        # conversione che aspetta proprio lei: MySQL lo riconosce come
        # deadlock e ne annulla una con l'errore 1213.
        #
        # Solo qui e non sempre: un pacchetto non si stacca mai da una
        # prenotazione (non c'è la conversione inversa), quindi un package_id
        # già letto resta vero; e per le prenotazioni già del pacchetto un
        # lock sulla prenotazione prima di quello sul pacchetto si
        # incrocerebbe con l'Annulla, che li prende in ordine inverso. Quando
        # la rilettura trova un pacchetto, qui l'ordine è proprio quello:
        # l'incrocio resta possibile solo se, negli stessi millisecondi in cui
        # il cliente cancella una sessione appena convertita, il coach annulla
        # quel pacchetto o converte di nuovo la stessa sessione (doppio clic,
        # due schede). MySQL annulla allora una delle due per intero
        # (1213, un 500, nessun credito toccato; se a perdere è la
        # cancellazione, l'evento su Google è già stato tolto). Troppo raro
        # per complicare l'ordine dei lock: il pacchetto si conosce solo
        # dopo la rilettura.
        package_id = db.query(Booking.package_id).filter(
            Booking.id == prenotazione.id
        ).with_for_update().scalar()
        if package_id is None:
            return

    # "-1 sul valore vero" in un solo UPDATE, non lettura e poi scrittura:
    # una prenotazione concorrente sullo stesso pacchetto potrebbe aver appena
    # cambiato il contatore (vedi la riserva del credito in create_booking).
    # "> 0" è una guardia: un contatore che scendesse sotto zero regalerebbe
    # una sessione.
    db.execute(
        update(Package)
        .where(Package.id == package_id, Package.sessioni_usate > 0)
        .values(sessioni_usate=Package.sessioni_usate - 1)
    )
