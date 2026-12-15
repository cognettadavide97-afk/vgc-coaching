"""Model della tabella `bookings`: le prenotazioni.

Collega un `User` a un orario ed è il centro di quasi tutte le
funzionalità dell'applicazione. L'orario sta sulla prenotazione stessa
(`start_time`), non più su uno slot (decisione P9).
"""

from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, Text, Boolean
from sqlalchemy.orm import relationship
from backend.database import Base
from backend.services.timezone_service import ora_utc_naive


class Booking(Base):
    __tablename__ = "bookings"

    id = Column(Integer, primary_key=True, index=True)

    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)

    # Qui c'erano slot_id e slot_id_secondario, il collegamento agli slot,
    # tolti in due tempi (expand/contract: prima il codice, poi i dati). Il
    # codice li ha dimenticati nel pezzo 4.6b, le colonne sono sparite dal
    # database con la migrazione del 4.6c. Nel mezzo ogni prenotazione si
    # salvava senza nominarle, e funzionava solo perché erano nullable: MySQL
    # le riempiva con NULL, mentre con NOT NULL senza default ogni INSERT
    # sarebbe fallito. La suite non poteva accorgersene, perché il suo schema
    # nasce da questo model: andava provato su MySQL.

    # Inizio della sessione, UTC naive come ogni orario del database. Fino
    # al pezzo 4.3 si leggeva dallo slot collegato: con la disponibilità
    # calcolata (P9) gli slot spariscono, e la prenotazione deve sapere da
    # sé quando avviene. Indicizzata perché è il filtro di promemoria,
    # recensioni, dashboard e incassi, su una tabella che cresce sempre.
    start_time = Column(DateTime, nullable=False, index=True)

    duration_hours = Column(Integer, nullable=False, default=1)

    # Importi in centesimi: evita gli errori di arrotondamento dei float.
    # La divisione per 100 avviene solo in fase di visualizzazione.
    price_cents = Column(Integer, nullable=False)

    service_type = Column(String(30), nullable=False)  # vod_review, team_building, bo3_sparring, tournament_prep

    # Indicizzata perché filtrata da dashboard, analytics, job schedulati e
    # dal controllo sul numero di prenotazioni attive.
    status = Column(String(20), default="confirmed", index=True)  # confirmed, cancelled, no_show

    note_cliente = Column(Text, nullable=True)
    note_admin = Column(Text, nullable=True)  # riservate al coach, mai esposte allo studente

    vod_link = Column(String(500), nullable=True)
    # 400 e non 200 dal pezzo 9.3a: un link completo di un replay Showdown è
    # di circa 111 caratteri, e per un best of 3 se ne incollano tre. Con 200
    # MySQL rifiutava la scrittura (1406) e la prenotazione dava un 500.
    replay_code = Column(String(400), nullable=True)
    calendar_event_id = Column(String(200), nullable=True)
    reminder_sent = Column(Boolean, default=False, nullable=False)

    # Valorizzato se la sessione è stata pagata scalando un credito da un
    # pacchetto anziché al prezzo di listino.
    package_id = Column(Integer, ForeignKey("packages.id"), nullable=True)

    # Token casuale che autentica il link pubblico di recensione inviato via
    # email dopo la sessione, senza richiedere un login.
    review_token = Column(String(64), nullable=True, unique=True)
    review_email_sent = Column(Boolean, default=False, nullable=False)

    created_at = Column(DateTime, default=ora_utc_naive)

    user = relationship("User", backref="bookings")
    package = relationship("Package", backref="bookings")
