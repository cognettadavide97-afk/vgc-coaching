"""Assegnazione e consultazione dei pacchetti di sessioni."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from backend.database import get_db
from backend.models.users import User
from backend.models.package import Package
from backend.schemas.package import PackageCreate, PackageResponse
from backend.routers.admin import get_admin
from backend.services.listino_service import CATALOGO_PACCHETTI
from backend.services.email_service import invia_pacchetto_attivato
from typing import List

router = APIRouter()


# Il pagamento avviene fuori dall'applicazione: il pacchetto va assegnato
# solo dopo averlo incassato. Da quel momento il cliente lo vede fra i
# propri pacchetti attivi e può spenderne le sessioni.
@router.get("/pacchetti", response_model=List[PackageResponse])
def lista_pacchetti(
    admin: str = Depends(get_admin),
    db: Session = Depends(get_db)
):
    """Tutti i pacchetti assegnati, più recenti prima."""
    return db.query(Package).order_by(Package.created_at.desc()).all()

@router.post("/pacchetti", response_model=PackageResponse)
def crea_pacchetto(
    pacchetto: PackageCreate,
    admin: str = Depends(get_admin),
    db: Session = Depends(get_db)
):
    """Assegna a un cliente un pacchetto del catalogo.

    Sessioni, durata e prezzo sono letti dal catalogo in base al tipo, mai
    accettati dal client: le condizioni del pacchetto non sono alterabili
    da una richiesta.
    """
    utente = db.query(User).filter(User.id == pacchetto.user_id).first()
    if not utente:
        raise HTTPException(status_code=404, detail="Cliente non trovato")

    # Voce 82a-2: si assegna solo a righe collegate a Discord. Il pacchetto si
    # spende solo col login, e una riga senza discord_id (cliente della sola
    # consulenza, o del vecchio modulo di richiesta) lo riceverebbe solo se un
    # giorno il cliente accedesse con un'email Discord identica: il coach non
    # può saperlo. Fino all'82a-2 lo tamponava un consiglio nell'email di
    # attivazione, inutile per chi aveva già fatto login. Il rifiuto chiude
    # anche le righe anonimizzate, a cui la retention toglie il discord_id.
    # 409 come le guardie di admin/bookings.py: conflitto con lo stato del
    # cliente. Nel pannello il detail arriva come avviso.
    if not utente.discord_id:
        raise HTTPException(
            status_code=409,
            detail="Il cliente non ha mai fatto l'accesso con Discord: chiedigli di accedere al sito, poi assegna il pacchetto."
        )

    dati_catalogo = CATALOGO_PACCHETTI[pacchetto.tipo]

    db_pacchetto = Package(
        user_id=pacchetto.user_id,
        tipo=pacchetto.tipo,
        sessioni_totali=dati_catalogo["sessioni_totali"],
        durata_sessione_ore=dati_catalogo["durata_sessione_ore"],
        prezzo_cents=dati_catalogo["prezzo_cents"]
    )
    db.add(db_pacchetto)
    db.commit()
    db.refresh(db_pacchetto)

    # Dopo il commit: il pacchetto è pagato, e un guasto di Gmail non deve
    # annullarlo (l'invio comunque non solleva eccezioni). Senza questa
    # email il cliente non sapeva quando poteva spenderlo (voce 80).
    invia_pacchetto_attivato(
        email_cliente=utente.email,
        nome_cliente=utente.nome,
        nome_pacchetto=dati_catalogo["nome"],
        sessioni_totali=db_pacchetto.sessioni_totali,
        durata_sessione_ore=db_pacchetto.durata_sessione_ore,
        riferimento=f"pacchetto {db_pacchetto.id}"
    )
    return db_pacchetto
