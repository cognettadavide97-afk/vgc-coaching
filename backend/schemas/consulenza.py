"""Schema Pydantic per la richiesta di consulenza gratuita.

Solo `Create`: l'endpoint risponde con un messaggio fisso e non restituisce
una risorsa, quindi non serve uno schema di risposta.
"""

from pydantic import BaseModel, Field, field_validator
from typing import Optional
from backend.schemas.users import EmailCliente, NomeCliente, TestoLibero


class ConsulenzaCreate(BaseModel):
    nome: NomeCliente
    email: EmailCliente
    # 100 come la colonna users.discord_tag (pezzo 9.3b).
    discord_tag: Optional[str] = Field(default=None, max_length=100)
    messaggio: Optional[TestoLibero] = None

    @field_validator("discord_tag")
    @classmethod
    def tag_senza_spazi(cls, v: Optional[str]) -> Optional[str]:
        """Toglie gli spazi ai bordi; un tag di soli spazi vale come assente.

        Assente, l'embed Discord mostra "non specificato"; di soli spazi
        arrivava così, e Discord rifiuta un campo vuoto (pezzo 9.2, voce 49).
        """
        return (v or "").strip() or None
