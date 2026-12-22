"""Schemi Pydantic per la richiesta di attivazione di un pacchetto.

`PacchettoRichiestaCreate` è la richiesta dal sito; il pacchetto vero viene
creato in seguito dall'amministratore, che la evade dal pannello (voce 82b):
`RifiutoRichiesta` è il corpo del rifiuto. Fino alla voce 82a portava anche nome,
email e tag Discord scritti a mano; da allora la richiesta chiede il login, e
i dati del cliente vengono dalla sua riga (routers/pacchetti_richieste.py).
Una pagina vecchia che li manda ancora non sbaglia: Pydantic ignora i campi
in più.
"""

from pydantic import BaseModel, Field, field_validator
from typing import Annotated, Optional
from backend.schemas.package import TipoPacchetto
from backend.schemas.users import TestoLibero


class PacchettoRichiestaCreate(BaseModel):
    tipo: TipoPacchetto
    messaggio: Optional[TestoLibero] = None

    @field_validator("messaggio")
    @classmethod
    def messaggio_senza_spazi(cls, v: Optional[str]) -> Optional[str]:
        """Spazi ai bordi tolti; un messaggio vuoto vale come assente.

        Dall'82b-4 il messaggio si salva (package_requests.messaggio): così la
        colonna ha NULL e non "" quando il cliente non scrive nulla. Il sito
        toglie già gli spazi; questo copre le chiamate dirette.
        """
        return (v or "").strip() or None


class RifiutoRichiesta(BaseModel):
    """Corpo di POST /admin/pacchetti-richieste/{id}/rifiuta.

    Il motivo è facoltativo e resta nel pannello: il cliente non riceve
    email (decisione del 22/12). 500 caratteri come la colonna
    package_requests.motivo: oltre, MySQL rifiuterebbe la scrittura con un
    500 invece di un 422 (tests/test_lunghezze.py lo controlla).
    """
    motivo: Optional[Annotated[str, Field(max_length=500)]] = None

    @field_validator("motivo")
    @classmethod
    def motivo_senza_spazi(cls, v: Optional[str]) -> Optional[str]:
        """Spazi ai bordi tolti; un motivo di soli spazi vale come assente."""
        return (v or "").strip() or None
