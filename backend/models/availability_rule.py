"""Model della tabella `availability_rules`: la disponibilità ricorrente.

Descrive una regola ("ogni martedì 18-22, ore da 1 ora"): le ore che
produce si calcolano a ogni richiesta in `services/disponibilita_service.py`.
Fino al pezzo 4.6a la regola generava invece slot salvati in anticipo.
"""

from sqlalchemy import Column, Integer, Time, DateTime
from backend.database import Base
from backend.services.timezone_service import ora_utc_naive


class AvailabilityRule(Base):
    __tablename__ = "availability_rules"

    id = Column(Integer, primary_key=True, index=True)

    # 0=lunedì ... 6=domenica, la stessa numerazione di `date.weekday()`:
    # permette il confronto diretto senza conversioni.
    giorno_settimana = Column(Integer, nullable=False)

    # Orari senza data, intesi come ora italiana. La conversione in UTC
    # avviene nel calcolo, ora per ora con il fuso di Roma.
    ora_inizio = Column(Time, nullable=False)
    ora_fine = Column(Time, nullable=False)

    durata_slot_ore = Column(Integer, nullable=False, default=1)

    # Fino alla voce 36 qui c'era `attiva`, un interruttore per sospendere la
    # regola senza eliminarla. Nessun endpoint lo scriveva e il pannello non
    # aveva un bottone: per smettere di vendere un orario si elimina la
    # regola, per una pausa a date fisse si mette un blocco (P6b = A).
    # La colonna è uscita dal database solo nel 36b (c7d1f3a9e258), un deploy
    # dopo il codice. Nel frattempo la migrazione del 36a le aveva dato il
    # default 1: era NOT NULL, e senza un default del database MySQL avrebbe
    # rifiutato (1364) le regole create da questo codice, che non la nomina.

    created_at = Column(DateTime, default=ora_utc_naive)
