"""Schemi Pydantic per gli utenti.

Gli schemi descrivono i messaggi JSON scambiati dall'API e sono distinti
dai model SQLAlchemy: quello che il client invia non coincide con quello
che il server restituisce, né con quello che è salvato nel database.
"""

from pydantic import AfterValidator, ConfigDict, BaseModel, EmailStr, Field
from datetime import datetime
from typing import Annotated, Optional, Literal

Categoria = Literal["junior", "senior", "master"]

# Email valida (altrimenti 422) e tutta in minuscolo: è la forma con cui
# ogni email entra nel sistema, dai form pubblici e dal login Discord
# (discord_auth.py). EmailStr da solo abbassa solo il dominio, e i
# confronti sull'email non seguono tutti la stessa regola: MySQL (collation
# utf8mb4_0900_ai_ci) ignora le maiuscole, Python no. Un cliente che
# scriveva "Mario@example.com" ritrovava su MySQL l'account
# "mario@example.com" e poi riceveva 403 dal confronto in Python del ramo
# ospite di booking.py, tolto nel pezzo 8.3 (voce 9).
# Con un'unica forma i due giudici vedono lo stesso testo. Abbassare anche
# la parte prima della @ è un compromesso: lo standard la permetterebbe
# sensibile alle maiuscole, nessun provider in uso la tratta così.
EmailNormalizzata = Annotated[EmailStr, AfterValidator(str.lower)]


def _nome_su_una_riga(v: str) -> str:
    nome = " ".join(v.split())
    if not nome:
        raise ValueError("nome vuoto")
    return nome


# Nome scritto dal cliente, su una riga sola (pezzo 9.2, voce 49): finisce
# nell'oggetto dell'email al coach, un header in cui Python rifiuta gli
# a-capo, e nella vetrina, che ne mostra la prima parola. split() senza
# argomenti divide su ogni spazio bianco: a-capo, tab e spazi ripetuti
# diventano uno spazio solo. Vuoto o di soli spazi non è un nome: 422.
# 100 caratteri come la colonna users.nome: oltre, MySQL rifiuterebbe la
# scrittura con un 500. Si usa negli schemi delle richieste, non in
# UserCreate: quello si costruisce dentro i router, e un errore lì sarebbe
# un 500, non un 422.
NomeCliente = Annotated[str, Field(max_length=100), AfterValidator(_nome_su_una_riga)]


class UserCreate(BaseModel):
    """Dati accettati per creare (o ritrovare) un utente."""
    nome: str
    email: EmailNormalizzata
    telefono: Optional[str] = None
    categoria: Optional[Categoria] = None
    discord_tag: Optional[str] = None


class UserResponse(BaseModel):
    """Profilo completo, restituito solo su endpoint autenticati."""
    id: int
    nome: str
    email: str
    telefono: Optional[str]
    categoria: Optional[str]
    discord_tag: Optional[str]
    created_at: datetime

    # from_attributes consente di costruire lo schema direttamente da un
    # oggetto SQLAlchemy, così un endpoint può restituire il model così
    # com'è.
    model_config = ConfigDict(from_attributes=True)
