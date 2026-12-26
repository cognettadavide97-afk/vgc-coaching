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
# ogni email entra nel sistema, dal login Discord (discord_auth.py) e dalla
# correzione del coach (CorrezioneEmail, voce 82g); fino alla voce 86 anche
# dal modulo pubblico di consulenza. EmailStr da solo abbassa solo il dominio, e i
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
# Dalla voce 86 lo usa solo BookingCreate, dove il nome è facoltativo e uno di
# soli spazi diventa assente prima di arrivare qui (nome_senza_spazi): il
# rifiuto resta per uno schema che il nome lo chieda, come la consulenza, dove
# il nome andava anche nell'embed Discord: Discord rifiuta l'intero messaggio
# se un campo è vuoto (pezzo 9.2), e per lo stesso motivo lì un tag di soli
# spazi diventava assente.
# 100 caratteri come la colonna users.nome: oltre, MySQL rifiuterebbe la
# scrittura con un 500. Si usa negli schemi delle richieste, che
# rispondono 422: in uno schema costruito dentro un router (come UserCreate,
# fino alla voce 86) un errore sarebbe un 500.
NomeCliente = Annotated[str, Field(max_length=100), AfterValidator(_nome_su_una_riga)]

# Email scritta a mano (pezzo 9.3b, voce 49): fino alla voce 86 nel modulo
# pubblico di consulenza, dalla voce 82g nella correzione del coach
# (CorrezioneEmail). 100 caratteri come la colonna users.email. EmailStr ne accetta fino a 254, e oltre i 100 MySQL
# rifiutava la scrittura (1406) con un 500. Il limite sta fuori da
# EmailNormalizzata, quindi si controlla dopo il minuscolo: "İ" in
# minuscolo diventa due caratteri, e un'email di 58 arrivava a 104.
EmailCliente = Annotated[EmailNormalizzata, Field(max_length=100)]

# Testo libero del cliente: note della prenotazione, messaggio del
# pacchetto, commento della recensione (pezzo 9.3b, voce 49). Stanno in
# colonne TEXT, che tengono 65535 byte: oltre, MySQL rifiutava la scrittura
# (1406) con un 500. Il messaggio del pacchetto sta in
# package_requests.messaggio dalla voce 82b-4; fino alla voce 86 c'era anche
# quello della consulenza, senza colonna, e lì il limite era contro l'abuso.
# 2000 è un limite d'uso, non tecnico (decisione del 15/12): un team Showdown
# completo è di circa 1100 caratteri, e di solito arriva come link pokepaste.
TestoLibero = Annotated[str, Field(max_length=2000)]


def _senza_accenti(v: str) -> str:
    if not v.isascii():
        raise ValueError("l'email ha lettere accentate o caratteri speciali: scrivila senza")
    return v


class CorrezioneEmail(BaseModel):
    """Corpo di PATCH /admin/clienti/{id}/email (voce 82g): l'email che il
    coach scrive al posto di quella che rimbalza.

    Le regole di EmailCliente, più una: solo caratteri
    ASCII. EmailStr accetta "mariò@example.com", e su una tastiera italiana
    la ò ha un tasto suo: basta sbagliare tasto. MySQL (utf8mb4_0900_ai_ci) ignora gli
    accenti, quindi per l'indice unico sarebbe uguale a "mario@example.com"
    di un altro cliente; e Python la scrive nell'header To come
    "=?utf-8?q?mari=C3=B2?=@example.com", una forma che le regole delle email
    non ammettono dentro un indirizzo: la correzione sembrerebbe riuscita, e
    le email non arriverebbero.
    """
    email: Annotated[EmailCliente, AfterValidator(_senza_accenti)]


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
