"""Il rate limit conta i clienti, non gli sportelli del proxy di Railway (pezzo 7.2a, voce 48).

Su Railway le richieste arrivano al sito da un proxy: uvicorn vede l'IP del
proxy (100.64.0.x, diverso a ogni richiesta, misurato il 2026-11-30) e il
cliente vero sta nell'intestazione X-Forwarded-For. Uvicorn la usa solo se
la richiesta arriva da un indirizzo di cui si fida, e di default si fida
solo di 127.0.0.1: il limite "5 al minuto" valeva per sportello.

La fiducia sta nel comando di avvio di nixpacks.toml, che la suite non
esegue: questi test leggono la gamma da lì e la danno al middleware vero
di uvicorn, così togliere o allargare quella riga li fa fallire.
"""

import shlex
import tomllib
from pathlib import Path

import pytest
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from backend.rate_limit import limiter

NIXPACKS = Path(__file__).resolve().parent.parent / "nixpacks.toml"
PROXY_RAILWAY = "100.64.0.8"


def gamma_fidata() -> str:
    """Il valore di --forwarded-allow-ips nel comando di avvio di produzione."""
    argomenti = shlex.split(tomllib.loads(NIXPACKS.read_text(encoding="utf-8"))["start"]["cmd"])
    assert "--forwarded-allow-ips" in argomenti, "nixpacks.toml non dice a uvicorn di fidarsi del proxy"
    return argomenti[argomenti.index("--forwarded-allow-ips") + 1]


def chiave_del_limite(da: str, x_forwarded_for: str) -> str:
    """La chiave con cui il rate limit conterebbe questa richiesta.

    Una piccola app che restituisce la chiave calcolata dalla key_func del
    limiter vero, dietro lo stesso middleware che uvicorn mette davanti
    all'app in produzione.
    """
    def chiave(request):
        return PlainTextResponse(limiter._key_func(request))

    app = ProxyHeadersMiddleware(Starlette(routes=[Route("/", chiave)]), trusted_hosts=gamma_fidata())
    client = TestClient(app, client=(da, 50000))
    return client.get("/", headers={"X-Forwarded-For": x_forwarded_for}).text


def test_non_si_fida_di_tutti():
    """Con "*" chiunque scriverebbe nell'intestazione un IP nuovo a ogni richiesta."""
    assert gamma_fidata() != "*"


def test_due_clienti_dallo_stesso_sportello_contano_separati():
    assert chiave_del_limite(PROXY_RAILWAY, "93.45.1.1") == "93.45.1.1"
    assert chiave_del_limite(PROXY_RAILWAY, "151.20.2.2") == "151.20.2.2"


def test_un_ip_inventato_dal_cliente_non_cambia_la_chiave():
    """Il proxy aggiunge in fondo l'IP vero: uvicorn legge da destra e si
    ferma al primo indirizzo non fidato, quindi ciò che il cliente ha
    scritto prima non conta."""
    assert chiave_del_limite(PROXY_RAILWAY, "1.2.3.4, 93.45.1.1") == "93.45.1.1"


@pytest.mark.parametrize("da", ["93.45.1.1", "127.0.0.1"])
def test_fuori_dalla_gamma_l_intestazione_si_ignora(da):
    """Chi non è il proxy di Railway non può dichiarare un altro IP."""
    assert chiave_del_limite(da, "1.2.3.4") == da
