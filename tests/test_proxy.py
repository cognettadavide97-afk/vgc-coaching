"""Il rate limit conta i clienti, non gli sportelli del proxy di Railway (pezzo 7.2a, voce 48).

Su Railway le richieste arrivano al sito da un proxy: l'app vede l'IP del
proxy (100.64.0.x, diverso a ogni richiesta, misurato il 2026-11-30) e il
cliente vero sta nell'intestazione X-Forwarded-For. Uvicorn la usa solo se
la richiesta arriva da un indirizzo di cui si fida, e di default si fida
solo di 127.0.0.1: il limite "5 al minuto" valeva per sportello.

La fiducia sta in main.py, non nel comando di avvio: il primo tentativo
(4430d8a) l'aveva messa in nixpacks.toml, che Railway ignora perché
costruisce con Railpack, e la suite era verde lo stesso. Questi test
guardano il filtro registrato davvero sull'app.
"""

import pytest
from slowapi.middleware import SlowAPIMiddleware
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from backend.main import app
from backend.rate_limit import limiter

PROXY_RAILWAY = "100.64.0.8"


def filtro_del_proxy():
    """Il ProxyHeadersMiddleware registrato sull'app, o None."""
    return next((m for m in app.user_middleware if m.cls is ProxyHeadersMiddleware), None)


def gamma_fidata():
    filtro = filtro_del_proxy()
    assert filtro is not None, "main.py non dice all'app di fidarsi del proxy di Railway"
    return filtro.kwargs["trusted_hosts"]


def chiave_del_limite(da: str, x_forwarded_for: str) -> str:
    """La chiave con cui il rate limit conterebbe questa richiesta.

    Una piccola app che restituisce la chiave calcolata dalla key_func del
    limiter vero, dietro lo stesso filtro, con la stessa gamma, che main.py
    mette davanti all'app.
    """
    def chiave(request):
        return PlainTextResponse(limiter._key_func(request))

    piccola = ProxyHeadersMiddleware(Starlette(routes=[Route("/", chiave)]), trusted_hosts=gamma_fidata())
    client = TestClient(piccola, client=(da, 50000))
    return client.get("/", headers={"X-Forwarded-For": x_forwarded_for}).text


def test_il_filtro_avvolge_il_rate_limit():
    """Il rate limit (SlowAPIMiddleware) calcola la chiave in un middleware:
    deve trovare l'IP già corretto, quindi il filtro va registrato dopo,
    cioè fuori. In user_middleware il primo è il più esterno."""
    classi = [m.cls for m in app.user_middleware]
    assert gamma_fidata()
    assert classi.index(ProxyHeadersMiddleware) < classi.index(SlowAPIMiddleware)


def test_non_si_fida_di_tutti():
    """Con "*" chiunque scriverebbe nell'intestazione un IP nuovo a ogni richiesta."""
    assert gamma_fidata() != "*"


def test_due_clienti_dallo_stesso_sportello_contano_separati():
    assert chiave_del_limite(PROXY_RAILWAY, "93.45.1.1") == "93.45.1.1"
    assert chiave_del_limite(PROXY_RAILWAY, "151.20.2.2") == "151.20.2.2"


def test_un_ip_inventato_dal_cliente_non_cambia_la_chiave():
    """Il proxy aggiunge in fondo l'IP vero: il filtro legge da destra e si
    ferma al primo indirizzo non fidato, quindi ciò che il cliente ha
    scritto prima non conta."""
    assert chiave_del_limite(PROXY_RAILWAY, "1.2.3.4, 93.45.1.1") == "93.45.1.1"


@pytest.mark.parametrize("da", ["93.45.1.1", "127.0.0.1"])
def test_fuori_dalla_gamma_l_intestazione_si_ignora(da):
    """Chi non è il proxy di Railway non può dichiarare un altro IP."""
    assert chiave_del_limite(da, "1.2.3.4") == da


@pytest.mark.parametrize("da, schema", [(PROXY_RAILWAY, "https://"), ("93.45.1.1", "http://")])
def test_l_app_vera_crede_al_proxy_e_solo_a_lui(da, schema):
    """Sull'app vera, la stessa prova fatta in produzione: senza la barra
    finale l'app reindirizza scrivendo l'indirizzo completo, con lo schema
    che crede di ricevere. Dal proxy fidato vale X-Forwarded-Proto (https),
    da chiunque altro no."""
    client = TestClient(app, client=(da, 50000))
    risposta = client.get("/disponibilita", headers={"X-Forwarded-Proto": "https"}, follow_redirects=False)

    assert risposta.status_code == 307
    assert risposta.headers["location"].startswith(schema)
