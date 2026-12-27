"""Model della tabella `packages`: i pacchetti di sessioni pre-pagati.

Il pagamento avviene fuori dall'applicazione: l'amministratore crea il
pacchetto solo dopo averlo incassato. Negli incassi conta alla data di
creazione (created_at; dalla voce 82h sempre l'Attiva), non a quella del
pagamento, che l'app non conosce: decisione del 27/12 (voce 82k), con il
perché in services/incasso_service.py. Dalla creazione il cliente può
spendere le sessioni residue prenotando a prezzo zero, finché il coach non
lo annulla (voce 82c): un pacchetto annullato non si spende più, e il
rimborso concordato in privato esce dagli incassi.

Nessuna colonna "stato": "esaurito" si ricava dai contatori (sessioni_usate
contro sessioni_totali) e "annullato" dalla data di annullamento. Un dato
che si può ricalcolare, se lo si salva a parte, prima o poi smette di
coincidere con ciò da cui deriva. Si salva solo ciò che nessun calcolo può
ricostruire: quando il coach ha annullato e quanto ha restituito.
"""

from sqlalchemy import Column, Integer, String, DateTime, ForeignKey
from sqlalchemy.orm import relationship
from backend.database import Base
from backend.services.timezone_service import ora_utc_naive


class Package(Base):
    __tablename__ = "packages"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)

    # Chiave del catalogo fisso definito in services/listino_service.py
    # ("intro", "team", "tour"), non testo libero: contenuti e prezzi sono
    # decisi a monte e non personalizzabili al momento dell'assegnazione.
    tipo = Column(String(20), nullable=False)

    sessioni_totali = Column(Integer, nullable=False)
    sessioni_usate = Column(Integer, nullable=False, default=0)

    # Duplicata dal catalogo al momento della creazione: un pacchetto già
    # venduto conserva le condizioni con cui è stato acquistato anche se il
    # catalogo cambia in seguito.
    durata_sessione_ore = Column(Integer, nullable=False, default=2)
    prezzo_cents = Column(Integer, nullable=False)

    created_at = Column(DateTime, default=ora_utc_naive)

    # Voce 82c (decisioni del 22/12). Vuote finché il pacchetto è valido, e
    # facoltative proprio per questo: i pacchetti venduti prima dell'82c non
    # vanno toccati per restare validi. Le scrive insieme l'Annulla del
    # pannello, in un solo UPDATE condizionale su annullato_at vuoto, così un
    # doppio clic non registra due storni.
    # Quando il coach l'ha annullato, UTC naive come ogni data. Negli
    # incassi il rimborso compare come movimento negativo in questa data, e
    # non nel mese della vendita: i mesi già visti non cambiano (decisione 3).
    annullato_at = Column(DateTime, nullable=True)
    # Quanto il coach ha restituito, in centesimi come prezzo_cents, da 0 al
    # prezzo: lo scrive lui, perché il rimborso si concorda in privato come
    # il pagamento (decisione 2). Il pannello propone la quota delle
    # sessioni non usate. 0 è un annullamento senza rimborso; il prezzo
    # intero azzera un pacchetto assegnato per errore.
    storno_cents = Column(Integer, nullable=True)

    user = relationship("User", backref="packages")
