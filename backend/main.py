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
from fastapi.responses import FileResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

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


app = FastAPI(title="VGC Coaching API", version="1.0", lifespan=lifespan)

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

# Fiducia nel proxy di Railway (voce 48, pezzo 7.2a). Ogni richiesta arriva
# da un proxy con un IP 100.64.0.x, diverso a ogni richiesta (misurato il
# 2026-11-30); il cliente vero sta in X-Forwarded-For e lo schema in
# X-Forwarded-Proto. Uvicorn li legge solo dagli indirizzi di cui si fida, e
# di default si fida solo di 127.0.0.1: il rate limit contava gli sportelli
# del proxy, non i clienti. Mai "*": chiunque dichiarerebbe un IP inventato a
# ogni richiesta e il limite non lo fermerebbe più.
#
# Sta qui e non nel comando di avvio (--forwarded-allow-ips): Railway
# costruisce con Railpack, che ignora nixpacks.toml, e il comando vive nella
# dashboard, dove nessun test lo vede; railway.toml smette di essere letto il
# 2027-01-01. Il primo tentativo, in nixpacks.toml (4430d8a), non ha avuto
# effetto e la suite era verde lo stesso. Il filtro di uvicorn resta attivo
# ma non fa nulla, perché il proxy non è 127.0.0.1.
#
# Registrato dopo SlowAPIMiddleware, quindi più esterno (l'ultimo aggiunto
# avvolge gli altri): il rate limit calcola la sua chiave in quel middleware
# e deve trovare l'IP già corretto (tests/test_proxy.py).
app.add_middleware(ProxyHeadersMiddleware, trusted_hosts="100.64.0.0/10")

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
