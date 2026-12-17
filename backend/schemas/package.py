"""Schemi Pydantic per i pacchetti di sessioni."""

from pydantic import ConfigDict, BaseModel, field_serializer
from datetime import datetime
from typing import Literal
from backend.services.listino_service import CATALOGO_PACCHETTI
from backend.services.timezone_service import formatta_data_ora_rome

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

    # Il pannello mostra ogni orario in ora di Roma, "gg/mm/aaaa hh:mm", come
    # prenotazioni e recensioni: il valore nel database è UTC naive, e
    # mandarlo grezzo lo faceva comparire sfalsato di un'ora d'inverno e di
    # due d'estate, a volte con il giorno prima (voce 20). La conversione sta
    # qui, al bordo, e non nel JS: CLAUDE.md, "Orari".
    @field_serializer("created_at")
    def _created_at_in_ora_di_roma(self, valore: datetime) -> str:
        return " ".join(formatta_data_ora_rome(valore))

    model_config = ConfigDict(from_attributes=True)
