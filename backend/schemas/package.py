"""Schemi Pydantic per i pacchetti di sessioni."""

from pydantic import ConfigDict, BaseModel
from datetime import datetime
from typing import Literal
from backend.services.listino_service import CATALOGO_PACCHETTI

# I tipi accettati sono le chiavi del catalogo, lette una volta all'import:
# un tipo fuori catalogo riceve un 422 invece di un KeyError, cioè un 500.
# Lo usa anche la richiesta dal sito (schemas/pacchetto_richiesta.py).
TipoPacchetto = Literal[tuple(CATALOGO_PACCHETTI)]


class PackageCreate(BaseModel):
    """Dati accettati per assegnare un pacchetto a un cliente.

    Non include prezzo né numero di sessioni: sono presi dal catalogo lato
    server, così un client non può alterare le condizioni del pacchetto.
    """
    user_id: int
    tipo: TipoPacchetto


class PackageResponse(BaseModel):
    id: int
    user_id: int
    tipo: str
    sessioni_totali: int
    sessioni_usate: int
    durata_sessione_ore: int
    prezzo_cents: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
