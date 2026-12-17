"""Schemi Pydantic per le note tecniche sui clienti."""

from pydantic import ConfigDict, BaseModel, field_serializer
from datetime import datetime
from backend.services.timezone_service import formatta_data_ora_rome


class ClientNoteCreate(BaseModel):
    # `user_id` non compare: arriva dal path dell'endpoint
    # (POST /admin/clienti/{user_id}/note), non dal corpo della richiesta.
    nota: str


class ClientNoteResponse(BaseModel):
    id: int
    user_id: int
    nota: str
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
