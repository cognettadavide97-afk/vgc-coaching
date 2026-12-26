"""Model della tabella `users`: i clienti del servizio di coaching."""

from sqlalchemy import Column, Integer, String, DateTime
from backend.database import Base
from backend.services.timezone_service import ora_utc_naive


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    nome = Column(String(100), nullable=False)

    # Il vincolo di unicità è a livello di database, non solo di codice:
    # regge anche in caso di richieste concorrenti, che il codice da solo non
    # vede. Fino alla voce 86 il modulo di consulenza cercava l'email e, se
    # mancava, la inseriva (get_or_create_user): due richieste insieme con la
    # stessa email nuova passavano entrambe la ricerca, e la seconda INSERT la
    # fermava il vincolo, con un 500 (voce 72). Oggi le righe nascono solo dal
    # login Discord, che il rifiuto lo intercetta (voce 86c).
    email = Column(String(100), unique=True, nullable=False)

    # Fino alla voce 36 qui c'era `telefono` (P6a = A): nessun modulo lo ha
    # mai chiesto, ma fino al pezzo 8.3 il POST /users/ pubblico poteva
    # salvarlo, e la migrazione del 36a lo ha svuotato. La colonna è uscita
    # dal database solo nel 36b (c7d1f3a9e258), un deploy dopo il codice:
    # durante un deploy la versione vecchia serve ancora le richieste e la
    # leggeva (expand/contract, come gli slot nel 4.6b-4.6c).

    # Fascia di esperienza dichiarata dal cliente: junior / senior / master.
    categoria = Column(String(20), nullable=True)

    # Username Discord, riscritto dal login a ogni accesso (pezzo 8.1). Sulle
    # righe nate senza login (vedi discord_id, qui sotto) è quello digitato in
    # un modulo, se c'era, finché il cliente non accede; la retention lo toglie
    # alle righe anonimizzate. Modificabile dall'utente su Discord, quindi non
    # utilizzabile come identificativo stabile.
    discord_tag = Column(String(100), nullable=True)

    # Identificativo Discord permanente, popolato solo dal login OAuth2.
    # Vuoto per i clienti nati senza login: chi ha prenotato come ospite
    # prima del pezzo 8.3, quando il login è diventato obbligatorio, chi ha
    # scritto dal modulo di richiesta pacchetto prima della voce 82a o da
    # quello di consulenza prima della voce 86. Da allora nessuna riga nasce
    # senza Discord. Lo perdono anche le righe anonimizzate dalla retention.
    discord_id = Column(String(30), nullable=True, unique=True)

    created_at = Column(DateTime, default=ora_utc_naive)

    # Valorizzata dal job di data retention quando anonimizza un cliente
    # inattivo. È il marcatore su cui il job riconosce i record già
    # processati: dedurlo dal formato dell'email sarebbe fragile.
    anonimizzato_at = Column(DateTime, nullable=True)
