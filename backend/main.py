"""Entrypoint dell'applicazione: costruisce l'app FastAPI e la avvia.

Il modulo lavora in due fasi distinte:

1. **All'import** — configura il logging, crea `app`, registra rate limiter
   e CORS, monta i router e i file statici.
2. **All'avvio del server** — l'handler `lifespan` applica le migrazioni e
   fa partire lo scheduler.

La separazione è deliberata: importare questo modulo (come fanno i test)
non deve produrre alcun effetto collaterale su database o servizi esterni.
"""

import os
import ipaddress
import logging
from contextlib import asynccontextmanager

# Il logging va configurato prima di importare i moduli del progetto: ogni
# modulo richiede il proprio logger all'import, e basicConfig ha effetto
# solo se chiamata prima del primo messaggio emesso.
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
LOG_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"
logging.basicConfig(level=LOG_LEVEL, format=LOG_FORMAT)

from fastapi import FastAPI, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from backend.rate_limit import limiter
from backend.scheduler import avvia_scheduler

import backend.routers.booking as bookings
import backend.routers.users as users
import backend.routers.admin as admin
import backend.routers.discord_auth as discord_auth
import backend.routers.consulenza as consulenza
import backend.routers.pacchetti_richieste as pacchetti_richieste
import backend.routers.disponibilita as disponibilita
import backend.routers.listino as listino

from alembic.config import Config
from alembic import command
from alembic.script import ScriptDirectory
from alembic.runtime.migration import MigrationContext
from backend.database import engine, get_db
from backend.services.discord_service import invia_alert_sistema
from backend.services.backup_service import esegui_backup_database

logger = logging.getLogger(__name__)


def _migrazioni_in_sospeso(alembic_cfg) -> bool:
    """Indica se il database è indietro rispetto all'ultima migrazione scritta.

    Serve a decidere se vale la pena fare un backup preventivo: la maggior
    parte dei riavvii non comporta alcuna migrazione, e un backup a ogni
    avvio accumulerebbe copie identiche senza alcun beneficio.
    """
    script = ScriptDirectory.from_config(alembic_cfg)
    with engine.connect() as connessione:
        contesto = MigrationContext.configure(connessione)
        revisione_attuale = contesto.get_current_revision()
    return revisione_attuale != script.get_current_head()


def run_migrations():
    """Allinea lo schema del database all'ultima revisione Alembic.

    Se ci sono migrazioni in sospeso tenta prima un backup, ma un backup
    fallito o non configurato non blocca la migrazione: impedire ogni futuro
    aggiornamento dello schema finché Drive non è configurato sarebbe un
    problema peggiore di quello che si vuole prevenire.

    Un errore qui non interrompe l'avvio dell'app: viene registrato e
    notificato su Discord. È una scelta deliberata — un'app che parte con
    una funzionalità rotta è preferibile a un servizio che non parte
    affatto — ma significa che il problema può manifestarsi più tardi, con
    un errore meno leggibile, al primo utilizzo della funzione interessata.
    """
    try:
        database_url = os.getenv("DATABASE_URL")
        if database_url:
            alembic_cfg = Config("alembic.ini")
            alembic_cfg.set_main_option("sqlalchemy.url", database_url)

            if _migrazioni_in_sospeso(alembic_cfg):
                logger.info("Migrazioni in sospeso: eseguo un backup di sicurezza prima di applicarle")
                if not esegui_backup_database(engine):
                    logger.warning("Backup pre-migrazione non riuscito (o non configurato) — procedo comunque")

            command.upgrade(alembic_cfg, "head")
            logger.info("Migrazioni eseguite con successo")
        else:
            logger.warning("DATABASE_URL non trovata — salto migrazioni")
    except Exception as e:
        logger.exception("Errore migrazioni")
        invia_alert_sistema(
            "Migrazione database fallita all'avvio",
            f"L'app è comunque partita, ma il database potrebbe non essere "
            f"aggiornato all'ultima versione attesa dal codice — alcune "
            f"funzionalità nuove potrebbero non funzionare. Dettaglio: {e}"
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Ciclo di vita dell'app: migrazioni e scheduler all'avvio, stop alla chiusura.

    Il codice prima dello `yield` gira quando il server parte davvero, quello
    dopo quando si ferma. Tenere qui questi due passaggi — invece che a
    livello di modulo — è ciò che rende l'import privo di effetti
    collaterali: `TestClient`, se non usato come context manager, non innesca
    il lifespan, quindi la suite di test non tocca database né servizi reali.
    """
    run_migrations()
    scheduler = avvia_scheduler()

    yield

    scheduler.shutdown()


# Senza i tre `None`, FastAPI pubblica da solo /docs, /redoc e /openapi.json:
# il catalogo di tutti gli indirizzi del server, compresi i 18 dell'API del
# pannello (/admin/...), leggibile da chiunque. Non apre nessuna porta (tutti,
# tranne il login, chiedono comunque il token), ma è una mappa regalata a chi
# prova a entrare, e non la usa nessuno: né i clienti né il pannello (voce
# 21, decisione P4 = A).
# Metterli dietro get_admin non sarebbe servito: il token viaggia
# nell'header Authorization che allega admin.js, e un browser che apre /docs
# a mano non lo manda. Per consultarli in locale basta togliere i tre `None`
# per il tempo che serve.
app = FastAPI(
    title="VGC Coaching API",
    version="1.0",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

# Rate limiting: lo stato sull'app, l'handler per le risposte 429, il
# middleware che applica il controllo a ogni richiesta.
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)

# Frontend e API sono serviti dalla stessa origine, quindi le pagine dell'app
# non hanno bisogno di CORS permissivo: restringere impedisce a un altro sito
# di chiamare l'API dal browser di un visitatore. Le origini restano
# configurabili per gestire ambienti diversi.
FRONTEND_ORIGINS = os.getenv(
    "FRONTEND_ORIGINS",
    "http://127.0.0.1:8000,http://localhost:8000"
).split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=FRONTEND_ORIGINS,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)

# L'IP del cliente dietro i proxy di Railway (voce 48, pezzo 7.2a).
#
# Ogni richiesta attraversa due proxy: un server di ingresso (152.233.x.x) e
# uno sportello interno (100.64.0.x, diverso a ogni richiesta), che è
# l'indirizzo da cui la connessione arriva qui. Senza questo filtro il rate
# limit contava gli sportelli, non i clienti: largo con un bot, che si
# spargeva su più contatori, stretto con un cliente, che poteva trovarne uno
# già consumato da altri (misure del 2026-11-30).
#
# L'IP del cliente si legge da X-Real-IP, l'unica etichetta che Railway
# documenta per questo (docs.railway.com, Public Networking, "Specs and
# limits"). Non da X-Forwarded-For: contiene la catena dei proxy, e il suo
# ultimo indirizzo è il server di ingresso. È l'errore del secondo tentativo,
# ProxyHeadersMiddleware di uvicorn (b64709d), che vedeva 152.233.x.x.
#
# Un'etichetta può scriverla chiunque, quindi le tre condizioni insieme: la
# connessione arriva dallo sportello (solo Railway può averla scritta), c'è
# una sola etichetta e contiene un IP valido. Una sola, non l'ultima: se
# Railway mettesse la sua prima di quella del cliente, l'ultima sarebbe quella
# inventata. Se una condizione manca non si tocca nulla e il limite conta la
# connessione: sbagliato per eccesso di prudenza, mai aggirabile con un IP
# inventato. Che Railway sovrascriva un X-Real-IP mandato dal cliente non è
# documentato: verificato in produzione il 2026-11-30, una richiesta con
# X-Real-IP: 203.0.113.7 è arrivata qui con l'IP vero del mittente. Se un
# giorno non fosse più così, questo filtro va tolto: un'etichetta inventata
# conterebbe più della connessione.
#
# Sta nel codice e non nel comando di avvio: Railway costruisce con Railpack,
# che ignora nixpacks.toml, e il comando vive nella dashboard, dove nessun
# test lo vede (primo tentativo, 4430d8a, senza effetto con la suite verde).
SPORTELLO_RAILWAY = ipaddress.ip_network("100.64.0.0/10")


def _ip_valido(testo: str) -> str | None:
    """L'IP in forma canonica, o None se il testo non è un IP (elenchi e porte compresi)."""
    try:
        return str(ipaddress.ip_address(testo.strip()))
    except ValueError:
        return None


class ClienteDietroRailway:
    """Middleware ASGI: dallo sportello di Railway, cliente da X-Real-IP e schema da X-Forwarded-Proto."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        connessione = scope.get("client")
        # "testclient", il nome della suite, non è un IP: niente sportello.
        da = _ip_valido(connessione[0]) if connessione else None
        if scope["type"] == "http" and da and ipaddress.ip_address(da) in SPORTELLO_RAILWAY:
            etichette = [v.decode("latin-1") for k, v in scope["headers"] if k == b"x-real-ip"]
            cliente = _ip_valido(etichette[0]) if len(etichette) == 1 else None
            if cliente:
                scope["client"] = (cliente, 0)
            # Lo schema da X-Forwarded-Proto, che Railway documenta come sempre
            # "https": serve ai reindirizzamenti, che altrimenti puntano a
            # http. Qui basta l'ultima etichetta, come in b64709d, verificato
            # in produzione: lo schema non decide nulla di sicuro (il cookie
            # Secure dipende dal redirect URI, discord_auth.py), l'IP sì.
            schemi = [v for k, v in scope["headers"] if k == b"x-forwarded-proto"]
            if schemi and schemi[-1] == b"https":
                scope["scheme"] = "https"
        await self.app(scope, receive, send)


# Tetto alla dimensione del corpo di una richiesta (voce 73).
#
# FastAPI legge e decodifica tutto il corpo prima di chiamare l'endpoint, e
# nessuno strato prima di lui lo limita: né Railway (nessun limite
# documentato, confermato dallo staff), né uvicorn, né questa versione di
# Starlette. I max_length degli schemi agiscono dopo la lettura, un campo in
# più che Pydantic ignora può essere grande quanto si vuole, e il 5/minute
# scatta dentro l'endpoint, quindi dopo la lettura, e non conta i 422: otto
# invii da 5 MB venivano letti tutti, e abbastanza memoria occupata fa
# riavviare il contenitore.
#
# 256 KiB (decisione del 17/12): il corpo legittimo più grande è una nota del
# pannello, che MySQL tiene fino a 65.535 byte e che in JSON, con gli a-capo
# scritti in due caratteri, arriva a ~128 KiB; il modulo pubblico più pesante
# sta sotto i 34 KiB anche nel caso peggiore. Il doppio della nota basta.
LIMITE_CORPO = 256 * 1024


class CorpoLimitato:
    """Middleware ASGI: 413 se il corpo supera LIMITE_CORPO, prima che FastAPI lo legga."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        # Se la dimensione è dichiarata e troppo grande, il corpo non si legge
        # nemmeno. La dichiarazione però non basta: un corpo a pezzi
        # (Transfer-Encoding: chunked) non ne ha, quindi si contano i byte.
        dichiarata = [v for k, v in scope["headers"] if k == b"content-length"]
        troppo = bool(dichiarata) and dichiarata[0].isdigit() and int(dichiarata[0]) > LIMITE_CORPO
        pezzi, letti = [], 0
        while not troppo:
            messaggio = await receive()
            # Il cliente se n'è andato a metà invio (rete caduta, pagina
            # chiusa): la disconnessione passa a FastAPI, che reagisce come
            # faceva prima del tetto. Uscire senza chiamarlo lasciava
            # rivalida_sempre_i_file senza risposta, con un traceback "No
            # response returned" nel log a ogni invio interrotto.
            if messaggio["type"] == "http.disconnect":
                async def disconnesso():
                    return messaggio
                return await self.app(scope, disconnesso, send)
            pezzi.append(messaggio.get("body", b""))
            letti += len(pezzi[-1])
            troppo = letti > LIMITE_CORPO
            if not messaggio.get("more_body", False):
                break

        # La risposta la dà il middleware stesso. Sollevare un'HTTPException
        # dal receive sembrerebbe più corto, ma dietro SlowAPIMiddleware, che
        # è un BaseHTTPMiddleware, l'eccezione arriva avvolta in un gruppo e
        # FastAPI risponde 400 "There was an error parsing the body" (provato).
        if troppo:
            risposta = JSONResponse({"detail": "corpo_troppo_grande"}, status_code=413)
            return await risposta(scope, receive, send)

        # Sotto la soglia il corpo, già letto, si consegna intero a FastAPI in
        # un solo messaggio; le chiamate successive vanno al receive vero, da
        # cui arriva la disconnessione. GET e statici hanno un corpo vuoto:
        # passano subito, senza attese.
        corpo = b"".join(pezzi)
        consegnato = False

        async def ripeti():
            nonlocal consegnato
            if consegnato:
                return await receive()
            consegnato = True
            return {"type": "http.request", "body": corpo, "more_body": False}

        await self.app(scope, ripeti, send)


# Registrato prima di ClienteDietroRailway, quindi dentro di lui ma fuori da
# CORS e dal rate limit: scatta prima di ogni lettura, e il log di accesso di
# un 413 mostra già l'IP vero del cliente, non quello dello sportello.
app.add_middleware(CorpoLimitato)

# Registrato dopo SlowAPIMiddleware, quindi più esterno (l'ultimo aggiunto
# avvolge gli altri): il rate limit calcola la sua chiave in quel middleware
# e deve trovare l'IP già corretto (tests/test_proxy.py). Modifica lo scope
# stesso che usa uvicorn, quindi anche il log di accesso mostra il cliente:
# è da lì che si verifica in produzione.
app.add_middleware(ClienteDietroRailway)

app.include_router(bookings.router)
app.include_router(users.router)
app.include_router(admin.router)
app.include_router(discord_auth.router)
app.include_router(consulenza.router)
app.include_router(pacchetti_richieste.router)
app.include_router(disponibilita.router)
app.include_router(listino.router)

# Espone frontend/ sotto /static: le pagine HTML caricano da qui CSS e JS.
app.mount("/static", StaticFiles(directory="frontend"), name="static")


# Senza `Cache-Control` il browser stima da solo per quanto riusare la copia
# di un file senza chiedere al server (freschezza euristica: circa il 10% del
# tempo trascorso dall'ultima modifica). Dopo un rilascio poteva quindi tenere
# lo script vecchio accanto alla pagina nuova (voce 46). `no-cache` non vieta
# di salvare: obbliga a chiedere "è cambiato?" prima di ogni uso, e per un
# file invariato la risposta è un 304 senza contenuto.
# La condizione è l'ETag, l'impronta che Starlette mette su ogni file (pagine
# e /static, anche nei 304) e non sulle risposte JSON: vale così anche per le
# pagine aggiunte in futuro, senza un elenco di percorsi da tenere aggiornato.
# Le pagine servite con FileResponse non rispondono 304 e si riscaricano a
# ogni visita: pochi KB, accettati.
@app.middleware("http")
async def rivalida_sempre_i_file(request, call_next):
    risposta = await call_next(request)
    if "etag" in risposta.headers:
        risposta.headers.setdefault("Cache-Control", "no-cache")
    return risposta


# `api_route` con GET e HEAD, non `@app.get`: FastAPI registra solo il
# metodo dichiarato, quindi una rotta GET risponde **405** a una richiesta
# HEAD. Non è un dettaglio accademico — i servizi di uptime usano HEAD di
# default, perché scaricare il corpo per sapere se un sito risponde è
# sprecato. Osservato nei log di produzione il 2026-09-07:
# `"HEAD /health HTTP/1.1" 405 Method Not Allowed`, cioè il monitor esterno
# appena configurato riceveva un errore da un servizio perfettamente sano.
@app.api_route("/health", methods=["GET", "HEAD"])
def health(db: Session = Depends(get_db)):
    """Health check per il monitoraggio esterno.

    Esegue una query minima sul database invece di rispondere sempre 200: un
    processo vivo ma con il database irraggiungibile è comunque un servizio
    fuori uso, e senza questo controllo il monitor non se ne accorgerebbe.

    La query gira anche per le richieste HEAD, di cui il server scarta poi
    il corpo: un controllo che rispondesse senza interrogare il database
    direbbe solo che il processo è acceso.
    """
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.get("/")
def root():
    return FileResponse("frontend/index.html")

@app.get("/about")
def about():
    return FileResponse("frontend/about.html")

@app.get("/privacy")
def privacy():
    return FileResponse("frontend/privacy.html")

@app.get("/admin-panel")
def admin_panel():
    return FileResponse("frontend/admin.html")
