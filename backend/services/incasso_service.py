"""Definizione unica di incasso, letta da dashboard, analytics e lista clienti.

Incassato = sessioni singole svolte + pacchetti venduti - rimborsi dei
pacchetti annullati (decisione P8, voce 82c-4):

- una sessione conta quando è avvenuta: confermata e con l'orario d'inizio
  passato. Una futura può ancora essere cancellata, una cancellata non è mai
  stata pagata, un no-show non si incassa;
- un pacchetto conta per intero alla data in cui l'amministratore lo assegna
  dopo averlo incassato (dalla voce 82h sempre l'Attiva; models/package.py).
  Se il pagamento arriva in un mese e l'Attiva nel successivo, l'incasso va
  nel mese dell'Attiva: scarto accettato con la decisione del 27/12 (voce
  82k). Così ogni movimento ha la data di un evento che l'app registra da sé
  (la sessione svolta, l'Attiva, l'Annulla), mentre la data del pagamento
  andrebbe scritta a mano; e questi numeri non sono un registro di cassa
  nemmeno per le singole, che contano alla data della sessione e non a
  quella del pagamento. Il pannello ricorda che l'incasso conta con la data
  dell'Attiva, nella sezione Richieste e alla conferma. Le sessioni pagate
  col pacchetto hanno prezzo zero: non lo contano due volte;
- un pacchetto annullato restituisce il rimborso concordato (storno_cents)
  alla data dell'annullamento, come movimento negativo. La vendita resta
  intera nel suo mese: i mesi già visti non cambiano (decisione 3 del
  22/12), e il mese dell'annullamento può chiudersi sotto zero.

Con tre definizioni separate i tre numeri raccontavano storie diverse (voce
57): la dashboard contava le sessioni future, la lista clienti anche le
cancellate e i no-show, nessuno i pacchetti.
"""

from datetime import datetime
from typing import List, NamedTuple, Optional
from sqlalchemy.orm import Session
from backend.models.booking import Booking
from backend.models.package import Package
from backend.services.timezone_service import ora_utc_naive


class Movimento(NamedTuple):
    """Un incasso, o un rimborso con cents negativi: quando (UTC naive, come
    nel database), da chi, quanto."""
    data_utc: datetime
    user_id: int
    cents: int


def movimenti_incasso(
    db: Session,
    dal_utc: Optional[datetime] = None,
    user_ids: Optional[List[int]] = None,
) -> List[Movimento]:
    """Tutti gli incassi e i rimborsi, eventualmente dal `dal_utc` in poi o dei soli `user_ids`.

    Restituisce i movimenti e non una somma: ogni chiamante li raggruppa a
    modo suo (totale, per mese, per cliente) senza riscrivere la regola. Le
    somme si fanno quindi in Python: con due tabelle di origine la regola in
    SQL andrebbe ripetuta per ogni raggruppamento, e sui volumi di un coach
    leggere qualche riga in più non si misura.
    """
    sessioni = db.query(Booking.start_time, Booking.user_id, Booking.price_cents).filter(
        Booking.status == "confirmed",
        Booking.start_time < ora_utc_naive()
    )
    pacchetti = db.query(Package.created_at, Package.user_id, Package.prezzo_cents)
    # Il segno meno lo mette SQL: ogni riga è già un Movimento come le altre.
    # L'Annulla scrive le due colonne insieme; la seconda condizione copre
    # solo una correzione a mano nel database, che con uno storno vuoto
    # farebbe fallire la somma di tutta la dashboard.
    rimborsi = db.query(Package.annullato_at, Package.user_id, -Package.storno_cents).filter(
        Package.annullato_at.isnot(None),
        Package.storno_cents.isnot(None)
    )

    # Ogni movimento si filtra sulla propria data: un rimborso conta dal
    # giorno dell'annullamento, anche se la vendita cade prima del "dal".
    if dal_utc is not None:
        sessioni = sessioni.filter(Booking.start_time >= dal_utc)
        pacchetti = pacchetti.filter(Package.created_at >= dal_utc)
        rimborsi = rimborsi.filter(Package.annullato_at >= dal_utc)
    if user_ids is not None:
        sessioni = sessioni.filter(Booking.user_id.in_(user_ids))
        pacchetti = pacchetti.filter(Package.user_id.in_(user_ids))
        rimborsi = rimborsi.filter(Package.user_id.in_(user_ids))

    return [Movimento(*riga) for riga in sessioni.all() + pacchetti.all() + rimborsi.all()]
