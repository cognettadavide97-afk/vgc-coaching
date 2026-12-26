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
from sqlalchemy.exc import IntegrityError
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
    # registrato col solo telefono non ha email. Un terzo codice, più sotto,
    # dice che l'email è già di un altro cliente (voce 86c).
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
    #
    # Punto delicato (CLAUDE.md), dalla ricerca al commit. Regola
    # dell'utente (voce 86c, 26/12): l'email di un cliente resta legata al
    # suo account Discord, salvo modifiche manuali del coach. Quindi:
    # - il fallback guarda solo le righe senza discord_id. Fino all'86c
    #   guardava tutte le righe, e un altro account con la stessa email (per
    #   esempio lasciata libera dal cliente cambiandola su Discord) prendeva
    #   la sua riga, con prenotazioni e pacchetti;
    # - una riga già collegata con quell'email non si tocca: l'INSERT della
    #   riga nuova la urta contro il vincolo di unicità, e il cliente torna al
    #   sito con il motivo. Non c'è una ricerca apposta prima: il vincolo
    #   serve comunque, perché fra la ricerca e la scrittura un'altra
    #   richiesta può salvare la stessa email;
    # - la riga vecchia trovata per email si rilegge con un lock prima di
    #   collegarla (qui sotto), per la stessa gara.
    # La suite le gare le riproduce con un "intruso" (tests/test_discord_auth.py);
    # i lock veri di MySQL si provano sul MySQL locale.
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
        user = db.query(User).filter(User.email == email, User.discord_id.is_(None)).first()
        if user:
            # La ricerca qui sopra non blocca niente: fra lei e il commit un
            # altro accesso può collegare la stessa riga, o la retention
            # anonimizzarla. L'UPDATE dell'ORM filtra per il solo id, e su
            # MySQL una UPDATE scrive sull'ultima versione salvata, non sulla
            # fotografia di REPEATABLE READ: la riga passerebbe a questo
            # account senza errore, o una riga anonimizzata tornerebbe
            # collegata. Per questo si rilegge con FOR UPDATE, che vede
            # l'ultima versione e blocca la riga fino al commit (un lock sulla
            # sola riga, cercata per chiave primaria), con le condizioni
            # dentro: torna solo se c'è ancora, è senza Discord e non è
            # anonimizzata. Altrimenti si prosegue come per un cliente nuovo:
            # se la riga è stata collegata, l'INSERT urta la sua email e decide
            # il ramo except; se è stata anonimizzata, o eliminata dal
            # pannello, l'email non c'è più e nasce una riga nuova, come dopo
            # ogni anonimizzazione (voce 84). populate_existing riscrive
            # l'oggetto che la sessione ha già dalla ricerca, invece di
            # restituirlo con i valori di allora. SQLite toglie il FOR UPDATE:
            # che ci sia lo controlla un test, con il dialetto di MySQL. Un FOR
            # UPDATE sulla ricerca per email, invece, quando non trova la riga
            # blocca un intervallo dell'indice, contro cui le INSERT degli
            # altri accessi andrebbero in deadlock (1213).
            user = (
                db.query(User)
                .filter(User.id == user.id, User.discord_id.is_(None), User.anonimizzato_at.is_(None))
                .with_for_update()
                .populate_existing()
                .first()
            )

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

    try:
        db.commit()
    except IntegrityError:
        # Il database rifiuta la riga: l'email, o il discord_id, è già su
        # un'altra. Il rollback chiude la transazione fallita; la ricerca che
        # segue ne apre una nuova, e su MySQL (REPEATABLE READ) solo così vede
        # le righe salvate nel frattempo. Se c'è una riga con questo
        # discord_id è dello stesso account, al primo accesso da due
        # dispositivi nello stesso istante: l'altro accesso l'ha appena
        # creata, o collegata, e il cliente entra. Altrimenti l'email è di un
        # altro cliente. Nel log il motivo senza l'eccezione: il suo testo
        # contiene l'email, nei parametri della scrittura che SQLAlchemy vi
        # aggiunge e, su MySQL, nel messaggio del database ("Duplicate entry
        # '...' for key"), e nei log non ci va (voce 50).
        db.rollback()
        user = db.query(User).filter(User.discord_id == discord_id).first()
        if not user:
            logger.warning("Login Discord rifiutato: email già usata da un altro cliente")
            return RedirectResponse("/?discord_error=discord_email_gia_usata")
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
