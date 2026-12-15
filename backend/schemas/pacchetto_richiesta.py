"""Schema Pydantic per la richiesta di attivazione di un pacchetto.

Solo `Create`: la richiesta è un semplice contatto, il pacchetto vero viene
creato in seguito dall'amministratore.
"""

from pydantic import BaseModel, EmailStr, field_validator
from typing import Optional
from backend.schemas.package import TipoPacchetto
from backend.schemas.users import NomeCliente


class PacchettoRichiestaCreate(BaseModel):
    nome: NomeCliente
    email: EmailStr
    discord_tag: Optional[str] = None
    tipo: TipoPacchetto
    messaggio: Optional[str] = None

    @field_validator("discord_tag")
    @classmethod
    def tag_senza_spazi(cls, v: Optional[str]) -> Optional[str]:
        """Come in ConsulenzaCreate: un tag di soli spazi vale come assente."""
        return (v or "").strip() or None
