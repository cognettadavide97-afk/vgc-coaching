"""Model della tabella `package_requests`: le richieste di pacchetto dal sito.

Voce 82b. Fino a qui la richiesta esisteva solo come email al coach, email
al cliente e messaggio Discord: il coach ritrovava il cliente a mano nella
lista Clienti, e niente diceva quali richieste erano ancora da evadere. Ora
ogni richiesta è una riga con uno stato: "in_attesa" finché il coach non la
attiva (nasce il pacchetto, collegato da `package_id`) o la rifiuta (con un
motivo facoltativo, per esempio il cliente non ha pagato). Le richieste
chiuse restano come storico, come le prenotazioni cancellate.

Lo stato è una stringa e non un Enum, come `bookings.status`: SQLite e MySQL
tradurrebbero un Enum in modi diversi, e i valori ammessi li decide il codice.
"""

from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey
from sqlalchemy.orm import relationship
from backend.database import Base
from backend.services.timezone_service import ora_utc_naive


class PackageRequest(Base):
    __tablename__ = "package_requests"

    id = Column(Integer, primary_key=True, index=True)

    # Chiavi esterne senza ondelete, come in tutte le altre tabelle tranne
    # ore_prenotate. Il diritto all'oblio (routers/admin/clients.py) cancella
    # queste righe a mano, prima dei pacchetti: una richiesta in attesa
    # referenzia il cliente, e senza quella cancellazione db.delete(cliente)
    # farebbe scrivere all'ORM NULL in user_id (errore 1048 su MySQL); una
    # richiesta attivata referenzia anche il pacchetto, e su MySQL ne
    # bloccherebbe la cancellazione (errore 1451). Un CASCADE su package_id
    # cancellerebbe invece lo storico della richiesta insieme al pacchetto.
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)

    # Chiave del catalogo (services/listino_service.py), come packages.tipo.
    tipo = Column(String(20), nullable=False)

    # Testo libero del cliente, al massimo 2000 caratteri dallo schema
    # (TestoLibero): un TEXT in utf8mb4 ne tiene 16383. All'anonimizzazione
    # si svuota, come le note della prenotazione (services/retention_service.py).
    messaggio = Column(Text, nullable=True)

    # "in_attesa", "attivata" o "rifiutata". Indicizzato: la sezione
    # Richieste del pannello filtra per stato.
    stato = Column(String(20), nullable=False, default="in_attesa", index=True)

    # Motivo del rifiuto, scritto dal coach: testo libero come le note del
    # coach, quindi anche questo si svuota all'anonimizzazione.
    motivo = Column(String(500), nullable=True)

    # Il pacchetto nato dall'attivazione. Vuoto finché la richiesta è in
    # attesa o se è stata rifiutata. Nessuna relationship verso Package: un
    # backref riaprirebbe il problema dell'ORM che scrive NULL nei figli
    # quando si cancella il genitore.
    package_id = Column(Integer, ForeignKey("packages.id"), nullable=True)

    created_at = Column(DateTime, default=ora_utc_naive)
    # Quando il coach l'ha attivata o rifiutata, UTC naive come ogni data.
    chiusa_at = Column(DateTime, nullable=True)

    user = relationship("User", backref="richieste_pacchetti")
