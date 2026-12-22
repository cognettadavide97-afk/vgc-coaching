"""Endpoint sugli utenti e identità dello studente.

Per chi è autenticato via Discord espone il proprio profilo, storico e
pacchetti attivi. Fino al pezzo 8.3 esponeva anche POST /users/, la
creazione pubblica dell'utente: restituiva il numero di un cliente a
chiunque ne conoscesse l'email, e con quello si prenotava a suo nome
(voce 14). Dal login obbligatorio (decisione P3) non serve più. Fino alla
voce 31 c'era anche GET /users/, l'elenco di tutti i clienti per l'admin:
nessuna pagina lo chiamava, perché il pannello usa GET /admin/clienti.

Qui vivono anche le dependency `get_studente_opzionale` e `get_studente`,
usate dagli altri router per riconoscere lo studente dal cookie di
sessione.
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from datetime import timezone
from backend.database import get_db
from backend.models.users import User
from backend.models.booking import Booking
from backend.models.package import Package
from backend.schemas.users import UserCreate, UserResponse
from backend.services.auth_service import verifica_token_studente
from backend.services.listino_service import CATALOGO_PACCHETTI
from typing import Optional

router = APIRouter(prefix="/users", tags=["Users"])

# Cookie httpOnly impostato dal server al login: non è leggibile da
# JavaScript, quindi non è esfiltrabile da uno script iniettato nella
# pagina. Il browser lo allega da solo alle richieste verso questa origine.
STUDENT_TOKEN_COOKIE = "student_token"


def get_studente_opzionale(
    request: Request,
    db: Session = Depends(get_db)
) -> Optional[User]:
    """Restituisce lo studente autenticato dal cookie, o None.

    Da usare negli endpoint in cui il login è facoltativo.
    """
    token = request.cookies.get(STUDENT_TOKEN_COOKIE)
    if not token:
        return None
    payload = verifica_token_studente(token)
    if not payload:
        return None
    return db.query(User).filter(User.id == payload["user_id"]).first()


def get_studente(studente: Optional[User] = Depends(get_studente_opzionale)) -> User:
    """Come `get_studente_opzionale`, ma risponde 401 se manca il login."""
    if not studente:
        raise HTTPException(status_code=401, detail="login_richiesto")
    return studente


@router.get("/me", response_model=UserResponse)
def get_utente_corrente(studente: User = Depends(get_studente)):
    """Profilo dello studente autenticato, usato per precompilare il form."""
    return studente


@router.get("/me/prenotazioni")
def get_prenotazioni_studente(
    studente: User = Depends(get_studente),
    db: Session = Depends(get_db)
):
    """Storico delle prenotazioni dello studente, dalla più recente."""
    # Ordinate per l'orario della sessione, che sta sulla prenotazione: fino
    # al pezzo 4.3 serviva un join con slots per leggerlo.
    prenotazioni = db.query(Booking).filter(
        Booking.user_id == studente.id
    ).order_by(Booking.start_time.desc()).all()

    # Risposta costruita a mano invece che con un response_model: espone
    # solo i campi utili al frontend.
    risultato = []
    for p in prenotazioni:
        risultato.append({
            "id": p.id,
            "servizio": p.service_type,
            "stato": p.status,
            "durata_ore": p.duration_hours,
            # L'orario solo in UTC con l'offset esplicito, come in GET
            # /disponibilita/: il sito lo mostra nell'ora del dispositivo del
            # cliente (P11). Niente data e ora già convertite in ora di Roma:
            # fino al pezzo 7.3b lo storico mostrava quelle (voce 64).
            "start_time_iso": p.start_time.replace(tzinfo=timezone.utc).isoformat()
        })
    return risultato


def get_or_create_user(db: Session, user: UserCreate) -> User:
    """Restituisce l'utente con questa email, creandolo se non esiste.

    L'unicità dell'email impedirebbe comunque un secondo inserimento: il
    vincolo viene trasformato in un comportamento utile invece che in un
    errore. La usa il modulo pubblico di consulenza (consulenza.py), che non
    chiede il login: l'utente trovato o creato non viene mai restituito al
    chiamante. Fino alla voce 82a la usava anche la richiesta di pacchetto,
    che da allora chiede il login e prende il cliente dal cookie.
    """
    existing = db.query(User).filter(User.email == user.email).first()
    if existing:
        return existing

    db_user = User(
        nome=user.nome,
        email=user.email,
        categoria=user.categoria,
        discord_tag=user.discord_tag
    )
    # refresh rilegge i campi valorizzati all'inserimento (id, created_at).
    db.add(db_user)
    db.commit()
    db.refresh(db_user)
    return db_user


@router.get("/pacchetti-attivi")
def get_pacchetti_attivi(studente: User = Depends(get_studente), db: Session = Depends(get_db)):
    """Pacchetti con crediti residui dello studente autenticato.

    L'identità viene dal token verificato, mai da un parametro della
    richiesta: accettare un'email dalla query string permetterebbe a
    chiunque la conosca di leggere i crediti altrui. Un pacchetto annullato
    dal coach (voce 82c) non c'è: il sito propone solo quelli di questa
    lista, e create_booking rifiuta comunque gli annullati.
    """
    pacchetti = db.query(Package).filter(
        Package.user_id == studente.id,
        Package.sessioni_usate < Package.sessioni_totali,
        Package.annullato_at.is_(None)
    ).all()

    return [
        {
            "id": p.id,
            "user_id": p.user_id,
            "nome": CATALOGO_PACCHETTI.get(p.tipo, {}).get("nome", p.tipo),
            "sessioni_totali": p.sessioni_totali,
            "sessioni_usate": p.sessioni_usate,
            "sessioni_residue": p.sessioni_totali - p.sessioni_usate,
            "durata_sessione_ore": p.durata_sessione_ore
        }
        for p in pacchetti
    ]
