"""Schema Pydantic per la richiesta di consulenza gratuita.

Solo `Create`: l'endpoint risponde con un messaggio fisso e non restituisce
una risorsa, quindi non serve uno schema di risposta.
"""

from pydantic import BaseModel, EmailStr, field_validator
from typing import Optional
from backend.schemas.users import NomeCliente


class ConsulenzaCreate(BaseModel):
    nome: NomeCliente
    email: EmailStr
    discord_tag: Optional[str] = None
    messaggio: Optional[str] = None

    @field_validator("discord_tag")
    @classmethod
    def tag_senza_spazi(cls, v: Optional[str]) -> Optional[str]:
        """Toglie gli spazi ai bordi; un tag di soli spazi vale come assente.

        Assente, l'embed Discord mostra "non specificato"; di soli spazi
        arrivava così, e Discord rifiuta un campo vuoto (pezzo 9.2, voce 49).
        """
        return (v or "").strip() or None
