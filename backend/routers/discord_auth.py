"""Login via Discord (OAuth2 Authorization Code), necessario per prenotare.

L'applicazione non vede mai le credenziali dell'utente: Discord gestisce
l'autenticazione e restituisce un codice temporaneo, che viene scambiato
lato server per un access token con cui leggere identità ed email.

Dal pezzo 8.3 (decisione P3, voce 14) il login è obbligatorio per
prenotare: fino ad allora si prenotava anche come ospite. Serve inoltre per
usare i pacchetti, consultare lo storico e cancellare le proprie
prenotazioni e, dalla voce 82a, per chiedere un pacchetto. Fino alla voce
86 restava senza login il modulo di consulenza, tolto: da allora nessuna
riga di cliente nasce senza Discord.
"""

import os
import secrets
import logging
import requests
from urllib.parse import urlencode
from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse, JSONResponse
from sqlalchemy.orm import Session
from backend.database import get_db
from backend.models.users import User
from backend.services.auth_service import crea_token_studente, EXPIRE_MINUTES
from backend.routers.users import STUDENT_TOKEN_COOKIE

# Cookie che trasporta il valore anti-CSRF fra /login e /callback.
STATE_COOKIE = "discord_oauth_state"

router = APIRouter(prefix="/auth/discord", tags=["Discord Auth"])
logger = logging.getLogger(__name__)

DISCORD_CLIENT_ID = os.getenv("DISCORD_CLIENT_ID")
DISCORD_CLIENT_SECRET = os.getenv("DISCORD_CLIENT_SECRET")
DISCORD_OAUTH_REDIRECT_URI = os.getenv("DISCORD_OAUTH_REDIRECT_URI")

# Determina se marcare i cookie come Secure. Non si deduce da
# request.url.scheme: l'HTTPS è terminato da un proxy a monte, e
# all'applicazione la richiesta arriva come HTTP. Dal pezzo 7.2a l'app si
# fida del proxy di Railway (main.py) e legge X-Forwarded-Proto, quindi
# lo schema dice "https"; ma basterebbe che il proxy cambiasse indirizzo
# per tornare a "http" e perdere il flag in silenzio. Il redirect URI è un
# segnale d'ambiente più affidabile, perché in produzione deve comunque
# essere https.
_IS_PRODUZIONE = (DISCORD_OAUTH_REDIRECT_URI or "").startswith("https://")

DISCORD_AUTHORIZE_URL = "https://discord.com/api/oauth2/authorize"
DISCORD_TOKEN_URL = "https://discord.com/api/oauth2/token"
DISCORD_USER_URL = "https://discord.com/api/users/@me"


@router.get("/login")
def discord_login():
    """Avvia il flusso OAuth2 reindirizzando l'utente su Discord.

    Lo scope richiesto è il minimo necessario a identificare l'utente.
    """
    # Valore anti-CSRF: viene inviato a Discord e salvato in un cookie. Il
    # callback accetta solo se i due coincidono. Senza, un attaccante
    # potrebbe iniettare un proprio codice valido nel browser della
    # vittima e farle usare il proprio account Discord.
    state = secrets.token_urlsafe(32)

    params = {
        "client_id": DISCORD_CLIENT_ID,
        "redirect_uri": DISCORD_OAUTH_REDIRECT_URI,
        "response_type": "code",
        "scope": "identify email",
        "prompt": "consent",
        "state": state
    }
    response = RedirectResponse(f"{DISCORD_AUTHORIZE_URL}?{urlencode(params)}")
    # samesite="lax" e non "strict": con "strict" il browser non
    # rimanderebbe il cookie al ritorno da Discord, che è una navigazione
    # cross-site, vanificando la protezione. La scadenza breve limita la
    # finestra utile del valore.
    response.set_cookie(
        STATE_COOKIE, state,
        httponly=True, secure=_IS_PRODUZIONE, samesite="lax", max_age=600
    )
    return response


@router.get("/callback")
def discord_callback(request: Request, code: str = None, error: str = None, state: str = None, db: Session = Depends(get_db)):
    """Completa il login: scambia il codice, identifica l'utente, apre la sessione.

    Chiamato da Discord dopo il consenso. In caso di rifiuto o errore
    reindirizza alla pagina pubblica con un parametro che il frontend
    traduce in un messaggio.
    """
    if error or not code:
        return RedirectResponse("/?discord_error=1")

    # Verifica anti-CSRF: lo state restituito deve coincidere con quello
    # salvato nel cookie. Assenza o mancata corrispondenza indicano una
    # richiesta che non è passata da /login su questo browser. Il confronto
    # è fra byte: con due str compare_digest accetta solo caratteri ASCII,
    # e uno state alterato dava un 500 (pezzo 9.1, voce 49).
    cookie_state = request.cookies.get(STATE_COOKIE)
    if not state or not cookie_state or not secrets.compare_digest(state.encode(), cookie_state.encode()):
        response = RedirectResponse("/?discord_error=1")
        response.delete_cookie(STATE_COOKIE)
        return response

    try:
        # Scambio del codice monouso con un access token. Richiede il
        # client_secret, che resta lato server e non transita mai dal
        # browser.
        token_res = requests.post(
            DISCORD_TOKEN_URL,
            data={
                "client_id": DISCORD_CLIENT_ID,
                "client_secret": DISCORD_CLIENT_SECRET,
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": DISCORD_OAUTH_REDIRECT_URI
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=10
        )
        token_res.raise_for_status()
        access_token = token_res.json()["access_token"]

        # Recupero del profilo con l'access token appena ottenuto.
        user_res = requests.get(
            DISCORD_USER_URL,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=10
        )
        user_res.raise_for_status()
        discord_user = user_res.json()
    except Exception:
        logger.exception("Errore OAuth Discord")
        return RedirectResponse("/?discord_error=1")

    # "id" è l'identificativo permanente; il tag testuale è modificabile
    # dall'utente e non va usato come identità.
    discord_id = discord_user.get("id")
    email = discord_user.get("email")
    username = discord_user.get("username")
    # Gli account storici hanno ancora il discriminator numerico, quelli
    # nuovi no (vale "0"): il tag va composto di conseguenza.
    discriminator = discord_user.get("discriminator", "0")
    discord_tag = username if discriminator == "0" else f"{username}#{discriminator}"

    # Nei due casi che il cliente può risolvere da solo, su Discord, il
    # redirect dice il motivo con un codice che il sito traduce (errore_<codice>
    # in i18n.js); "1" resta l'errore generico (pezzo 8.1). Un account
    # registrato col solo telefono non ha email.
    if not discord_id:
        return RedirectResponse("/?discord_error=1")
    if not email:
        return RedirectResponse("/?discord_error=discord_senza_email")

    # Stessa forma minuscola delle email dei form (EmailNormalizzata in
    # schemas/users.py): Discord la restituisce come scritta nell'account.
    email = email.lower()

    # Ricerca per discord_id, con fallback sull'email per chi è già cliente
    # senza Discord: ha prenotato come ospite prima del pezzo 8.3, o ha
    # scritto dal modulo di richiesta pacchetto prima della voce 82a, o da
    # quello di consulenza prima della voce 86.
    user = db.query(User).filter(User.discord_id == discord_id).first()
    if not user:
        # Da qui l'email di Discord diventa l'identità del cliente: collega
        # l'account a una riga esistente, o ne crea una nuova con quella
        # email. Serve che Discord la dichiari verificata, altrimenti basta
        # aggiungere al proprio account l'email di un altro: col collegamento
        # se ne otterrebbe la sessione, con la riga nuova le conferme di
        # prenotazione andrebbero alla sua casella. Fino al pezzo 8.1 il
        # controllo valeva solo per il collegamento. Chi si ritrova per
        # discord_id non passa di qui: la sua email è già quella salvata, e
        # quella che Discord restituisce non si usa.
        if not discord_user.get("verified"):
            return RedirectResponse("/?discord_error=discord_email_non_verificata")
        user = db.query(User).filter(User.email == email).first()

    if user:
        # Collega l'account Discord all'utente esistente. Il tag si riscrive
        # a ogni login: quello scritto a mano in un modulo può essere
        # sbagliato o inventato da chi ha usato l'email altrui, e chi cambia
        # username su Discord lascerebbe al coach un handle che non esiste
        # più (pezzo 8.1).
        user.discord_id = discord_id
        user.discord_tag = discord_tag
    else:
        user = User(nome=username, email=email, discord_id=discord_id, discord_tag=discord_tag)
        db.add(user)

    db.commit()
    db.refresh(user)

    # Da qui in avanti Discord non è più coinvolto: la sessione è retta da
    # un token JWT dell'applicazione, consegnato come cookie httpOnly e
    # quindi non leggibile da JavaScript.
    token = crea_token_studente(user.id, user.email)
    response = RedirectResponse("/")
    # Lo state è già stato verificato: il cookie non serve più.
    response.delete_cookie(STATE_COOKIE)
    response.set_cookie(
        STUDENT_TOKEN_COOKIE, token,
        httponly=True, secure=_IS_PRODUZIONE, samesite="lax",
        # Allineata alla validità del token contenuto.
        max_age=EXPIRE_MINUTES * 60
    )
    return response


@router.post("/logout")
def logout():
    """Chiude la sessione dello studente cancellandone il cookie.

    Serve un endpoint dedicato perché un cookie httpOnly non è
    cancellabile lato client.
    """
    response = JSONResponse({"message": "Logged out"})
    response.delete_cookie(STUDENT_TOKEN_COOKIE)
    return response
