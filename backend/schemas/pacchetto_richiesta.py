"""Schema Pydantic per la richiesta di attivazione di un pacchetto.

Solo `Create`: la richiesta è un semplice contatto, il pacchetto vero viene
creato in seguito dall'amministratore. Fino alla voce 82a portava anche nome,
email e tag Discord scritti a mano; da allora la richiesta chiede il login, e
i dati del cliente vengono dalla sua riga (routers/pacchetti_richieste.py).
Una pagina vecchia che li manda ancora non sbaglia: Pydantic ignora i campi
in più.
"""

from pydantic import BaseModel
from typing import Optional
from backend.schemas.package import TipoPacchetto
from backend.schemas.users import TestoLibero


class PacchettoRichiestaCreate(BaseModel):
    tipo: TipoPacchetto
    messaggio: Optional[TestoLibero] = None
