"""Schemi Pydantic per le prenotazioni."""

from pydantic import AfterValidator, ConfigDict, BaseModel, Field, field_validator
from datetime import datetime, timezone
from typing import Annotated, Optional, Literal
from backend.schemas.users import Categoria, NomeCliente, TestoLibero
from backend.services.listino_service import SERVICE_LABELS

# Literal al posto di str: un servizio non previsto viene respinto da
# Pydantic con un 422, senza controlli manuali nel router. I valori sono le
# chiavi del listino, lette una volta all'import: un elenco scritto qui a
# mano andrebbe tenuto allineato a quello.
ServiceType = Literal[tuple(SERVICE_LABELS)]


def _in_utc_naive(v: datetime) -> datetime:
    """Porta l'orario in UTC naive, come nel database; rifiuta un orario senza fuso.

    Un orario senza fuso ("2026-12-01T18:00") è ambiguo: ora italiana o
    UTC? Gli orari di GET /disponibilita/ il fuso lo portano sempre.

    Un orario ai bordi del calendario ("0001-01-01T00:00:00+01:00")
    cade, in UTC, fuori dagli anni che Python sa rappresentare: la
    conversione solleva OverflowError, che Pydantic non traduce in un
    422 come fa con ValueError. Era un 500 (pezzo 9.1, voce 49).
    """
    if v.tzinfo is None:
        raise ValueError("start_time must include a timezone offset")
    try:
        return v.astimezone(timezone.utc).replace(tzinfo=None)
    except OverflowError:
        raise ValueError("start_time is out of range")


# L'inizio di una sessione come arriva da fuori, convertito in UTC naive qui,
# al confine (CLAUDE.md, Orari). Un tipo solo per la prenotazione del cliente e
# per lo spostamento del coach (voce 79b): due copie del controllo potevano
# allontanarsi, e una senza il ramo dell'OverflowError tornava a dare un 500.
OrarioConFuso = Annotated[datetime, AfterValidator(_in_utc_naive)]


class BookingCreate(BaseModel):
    """Dati accettati per creare una prenotazione.

    Non contiene il prezzo: lo calcola il server dalla durata. Accettarlo
    dal client permetterebbe di prenotare a importo arbitrario modificando
    la richiesta.

    Non contiene nemmeno chi prenota: dal pezzo 8.3 il cliente è quello del
    cookie di login (decisione P3). Fino ad allora c'erano `user_id` ed
    `email`, l'unica prova di identità di un ospite; il sito dell'8.2 li
    manda ancora, e come ogni campo sconosciuto vengono ignorati.
    """
    # Dal passo 2 del sito, salvati sul profilo (booking.py): vuoti lasciano
    # quelli che ci sono. NomeCliente (schemas/users.py) tiene il nome su
    # una riga e entro i 100 caratteri della colonna users.nome: oltre,
    # MySQL rifiuterebbe la scrittura con un 500 invece di un 422 leggibile.
    nome: Optional[NomeCliente] = None
    categoria: Optional[Categoria] = None

    # Inizio della sessione, uno degli orari di GET /disponibilita/, con il
    # suo fuso. Convertito in UTC naive qui, al confine (CLAUDE.md, Orari).
    # Obbligatorio dal pezzo 4.6b: prima una pagina vecchia poteva mandare
    # uno slot_id al suo posto. Oggi quel campo si ignora, come ogni campo
    # sconosciuto, e senza orario la richiesta riceve un 422.
    start_time: OrarioConFuso

    # `Literal` e non `int`: le uniche durate a listino sono 1 e 2 ore
    # (TABELLA_PREZZI in backend/services/listino_service.py). Un valore
    # fuori da queste due arrivava fino al calcolo del prezzo e sollevava
    # KeyError, cioè un 500 al posto di un errore leggibile. Pydantic lo
    # respinge ora con un 422, prima che il router venga eseguito. Scritte
    # qui e non ricavate dal listino, a differenza dei servizi: sono anche le
    # sole che il calcolo delle ore libere conosce (disponibilita_service.py),
    # e aggiungere una durata non è un cambio di prezzo.
    duration_hours: Literal[1, 2] = 1
    service_type: ServiceType
    note_cliente: Optional[TestoLibero] = None
    # Sotto le colonne (500 e 400), secondo l'uso reale (pezzo 9.3b, decisione
    # del 15/12): un link VOD sta sotto i 200 caratteri, i tre link completi
    # di un best of 3 su Showdown sotto i 400.
    vod_link: Optional[str] = Field(default=None, max_length=200)
    replay_code: Optional[str] = Field(default=None, max_length=400)

    # Se valorizzato, la sessione scala un credito da un pacchetto attivo.
    # Proprietà e capienza del pacchetto sono comunque riverificate lato
    # server prima di applicarlo.
    package_id: Optional[int] = None

    @field_validator("nome", mode="before")
    @classmethod
    def nome_senza_spazi(cls, v: Optional[str]) -> Optional[str]:
        """Toglie gli spazi ai bordi; un nome fatto solo di spazi vale come assente.

        Altrimenti "   " sostituirebbe il nome del profilo con un nome vuoto,
        che il calendario e le email mostrerebbero così. Gira prima di
        NomeCliente (mode="before"), che un nome vuoto lo rifiuterebbe: qui
        è facoltativo (pezzo 9.2). Era obbligatorio nel modulo di consulenza,
        fino alla voce 86, e in quello di pacchetto fino alla voce 82a: oggi
        il nome della richiesta viene dall'account Discord.
        """
        if not isinstance(v, str):
            return v
        return v.strip() or None


class BookingResponse(BaseModel):
    id: int
    user_id: int
    duration_hours: int
    price_cents: int
    service_type: str
    status: str
    note_cliente: Optional[str]
    note_admin: Optional[str]
    vod_link: Optional[str]
    replay_code: Optional[str]
    package_id: Optional[int]
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class BookingStatoUpdate(BaseModel):
    # Nel corpo JSON e non come query param: gli stati finivano altrimenti
    # nei log di accesso del proxy e nella cronologia del browser.
    nuovo_stato: Literal["confirmed", "cancelled", "no_show"]


class BookingNoteUpdate(BaseModel):
    # Come sopra: una nota su un cliente è potenzialmente sensibile e non
    # deve comparire in un URL.
    note: str


class ConversionePacchetto(BaseModel):
    """Il pacchetto in cui il coach converte una prenotazione a prezzo pieno (voce 82e-2).

    strict=True: senza, Pydantic accetterebbe anche "5", 5.0 e true (che
    vale 1), e un errore del pannello sceglierebbe un pacchetto a caso
    invece di ricevere un 422.
    """
    package_id: int = Field(strict=True)


class SpostamentoPrenotazione(BaseModel):
    """Il nuovo inizio di una prenotazione spostata dal coach (voce 79b).

    È uno degli `inizio` di GET /admin/prenotazioni/{id}/orari-liberi, in UTC
    con l'offset, rimandato così com'è.
    """
    start_time: OrarioConFuso


class BookingResponseStudente(BaseModel):
    """Vista della prenotazione destinata allo studente.

    Identica a `BookingResponse` tranne `note_admin`, che è riservata al
    coach e non deve comparire in una risposta leggibile dal cliente.
    """
    id: int
    user_id: int
    duration_hours: int
    price_cents: int
    service_type: str
    status: str
    note_cliente: Optional[str]
    vod_link: Optional[str]
    replay_code: Optional[str]
    package_id: Optional[int]
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
