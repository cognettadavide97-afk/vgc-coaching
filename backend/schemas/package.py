"""Schemi Pydantic per i pacchetti di sessioni."""

from pydantic import ConfigDict, BaseModel, Field, field_serializer
from datetime import datetime
from typing import List, Literal, Optional
from backend.services.listino_service import CATALOGO_PACCHETTI
from backend.services.timezone_service import formatta_data_ora_rome

# I tipi accettati sono le chiavi del catalogo, lette una volta all'import:
# un tipo fuori catalogo riceve un 422 invece di un KeyError, cioè un 500.
# Lo usa anche la richiesta dal sito (schemas/pacchetto_richiesta.py).
TipoPacchetto = Literal[tuple(CATALOGO_PACCHETTI)]


class PackageCreate(BaseModel):
    """Dati accettati per assegnare un pacchetto a un cliente.

    Non include prezzo né numero di sessioni: sono presi dal catalogo lato
    server, così un client non può alterare le condizioni del pacchetto.
    """
    user_id: int
    tipo: TipoPacchetto


class PackageResponse(BaseModel):
    id: int
    user_id: int
    tipo: str
    sessioni_totali: int
    sessioni_usate: int
    durata_sessione_ore: int
    prezzo_cents: int
    created_at: datetime
    # Voce 82c-3: vuoti finché il pacchetto è valido. Il pannello li usa per
    # distinguere un pacchetto annullato e mostrare quanto è stato restituito.
    annullato_at: Optional[datetime] = None
    storno_cents: Optional[int] = None

    # Il pannello mostra ogni orario in ora di Roma, "gg/mm/aaaa hh:mm", come
    # prenotazioni e recensioni: il valore nel database è UTC naive, e
    # mandarlo grezzo lo faceva comparire sfalsato di un'ora d'inverno e di
    # due d'estate, a volte con il giorno prima (voce 20). La conversione sta
    # qui, al bordo, e non nel JS: CLAUDE.md, "Orari".
    @field_serializer("created_at", "annullato_at")
    def _data_in_ora_di_roma(self, valore: Optional[datetime]) -> Optional[str]:
        return " ".join(formatta_data_ora_rome(valore)) if valore else None

    model_config = ConfigDict(from_attributes=True)


class ClienteDelPacchetto(BaseModel):
    """Il cliente di un pacchetto, per la scheda Pacchetti del pannello."""
    id: int
    nome: str
    email: str

    model_config = ConfigDict(from_attributes=True)


class PackageListItem(PackageResponse):
    """Una riga di GET /admin/pacchetti: il pacchetto con il suo cliente.

    Voce 82c-5: l'Annulla è un'azione sui soldi, e con il solo "#12" il
    coach poteva annullare il pacchetto della persona sbagliata. Si chiama
    `user` come la relationship di models/package.py, da cui Pydantic la
    legge (from_attributes). Solo nella lista: le altre risposte con un
    pacchetto restano senza, e non rileggono il cliente.
    """
    user: ClienteDelPacchetto
    # Voce 82d: data e ora di Roma delle prenotazioni future del pacchetto,
    # in ordine, "gg/mm/aaaa hh:mm". Non è una colonna: la riempie
    # lista_pacchetti con una query a parte. Il pannello le mostra nella
    # scheda e il modale dell'Annulla avvisa subito, senza proporre un
    # rimborso che il server rifiuterebbe.
    prenotazioni_future: List[str] = []


class AnnullamentoPacchetto(BaseModel):
    """Corpo di POST /admin/pacchetti/{id}/annulla (voce 82c-3).

    Il rimborso lo scrive il coach, perché si concorda in privato come il
    pagamento (decisione 2): da 0 al prezzo del pacchetto, in centesimi. Il
    tetto dipende dal pacchetto, quindi lo controlla l'endpoint. Obbligatorio:
    un rimborso dimenticato non deve diventare 0 per caso. strict perché in
    modalità normale Pydantic convertirebbe da sé true in 1, false in 0, "500"
    in 500 e 5.0 in 5: un pannello guasto che manda false registrerebbe un
    rimborso di 0 senza che nessuno se ne accorga.
    """
    storno_cents: int = Field(ge=0, strict=True)
