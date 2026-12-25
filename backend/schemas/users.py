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

# Email dei moduli pubblici (pezzo 9.3b, voce 49): 100 caratteri come la
# colonna users.email. EmailStr ne accetta fino a 254, e oltre i 100 MySQL
# rifiutava la scrittura (1406) con un 500. Il limite sta fuori da
# EmailNormalizzata, quindi si controlla dopo il minuscolo: "İ" in
# minuscolo diventa due caratteri, e un'email di 58 arrivava a 104.
EmailCliente = Annotated[EmailNormalizzata, Field(max_length=100)]

# Testo libero del cliente: note della prenotazione, messaggio di consulenza
# e pacchetto, commento della recensione (pezzo 9.3b, voce 49). Note e
# commento stanno in colonne TEXT, che tengono 65535 byte: oltre, MySQL
# rifiutava la scrittura (1406) con un 500. Il messaggio della consulenza non
# ha colonna, e il limite lì è contro l'abuso; quello del pacchetto, dalla
# voce 82b-4, sta in package_requests.messaggio (TEXT). 2000 è un limite d'uso, non tecnico (decisione
# del 15/12): un team Showdown completo è di circa 1100 caratteri, e di
# solito arriva come link pokepaste.
TestoLibero = Annotated[str, Field(max_length=2000)]


def _senza_accenti(v: str) -> str:
    if not v.isascii():
        raise ValueError("l'email ha lettere accentate o caratteri speciali: scrivila senza")
    return v


class CorrezioneEmail(BaseModel):
    """Corpo di PATCH /admin/clienti/{id}/email (voce 82g): l'email che il
    coach scrive al posto di quella che rimbalza.

    Le regole dei moduli pubblici (EmailCliente), più una: solo caratteri
    ASCII. EmailStr accetta "mariò@example.com", e su una tastiera italiana
    la ò ha un tasto suo: basta sbagliare tasto. MySQL (utf8mb4_0900_ai_ci) ignora gli
    accenti, quindi per l'indice unico sarebbe uguale a "mario@example.com"
    di un altro cliente; e Python la scrive nell'header To come
    "=?utf-8?q?mari=C3=B2?=@example.com", una forma che le regole delle email
    non ammettono dentro un indirizzo: la correzione sembrerebbe riuscita, e
    le email non arriverebbero.
    """
    email: Annotated[EmailCliente, AfterValidator(_senza_accenti)]


class UserCreate(BaseModel):
    """Dati accettati per creare (o ritrovare) un utente."""
    nome: str
    email: EmailNormalizzata
    categoria: Optional[Categoria] = None
    discord_tag: Optional[str] = None


class UserResponse(BaseModel):
    """Profilo completo, restituito solo su endpoint autenticati."""
    id: int
    nome: str
    email: str
    categoria: Optional[str]
    discord_tag: Optional[str]
    created_at: datetime

    # from_attributes consente di costruire lo schema direttamente da un
    # oggetto SQLAlchemy, così un endpoint può restituire il model così
    # com'è.
    model_config = ConfigDict(from_attributes=True)
