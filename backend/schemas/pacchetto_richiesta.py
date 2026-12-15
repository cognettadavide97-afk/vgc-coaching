"""Schema Pydantic per la richiesta di attivazione di un pacchetto.

Solo `Create`: la richiesta è un semplice contatto, il pacchetto vero viene
creato in seguito dall'amministratore.
"""

from pydantic import BaseModel, Field, field_validator
from typing import Optional
from backend.schemas.package import TipoPacchetto
from backend.schemas.users import EmailCliente, NomeCliente, TestoLibero


class PacchettoRichiestaCreate(BaseModel):
    nome: NomeCliente
    email: EmailCliente
    # 100 come la colonna users.discord_tag (pezzo 9.3b).
    discord_tag: Optional[str] = Field(default=None, max_length=100)
    tipo: TipoPacchetto
    messaggio: Optional[TestoLibero] = None

    @field_validator("discord_tag")
    @classmethod
    def tag_senza_spazi(cls, v: Optional[str]) -> Optional[str]:
        """Come in ConsulenzaCreate: un tag di soli spazi vale come assente."""
        return (v or "").strip() or None
