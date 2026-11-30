"""Il rate limit conta i clienti, non i proxy di Railway (pezzo 7.2a, voce 48).

Su Railway ogni richiesta attraversa due proxy: un server di ingresso
(152.233.x.x) e uno sportello interno (100.64.0.x), che è l'indirizzo da cui
la connessione arriva all'app. Misurato il 2026-11-30:

- senza filtro l'app vedeva lo sportello, diverso a ogni richiesta;
- con ProxyHeadersMiddleware di uvicorn, che legge X-Forwarded-For da destra
  fino al primo indirizzo non fidato, vedeva il server di ingresso (b64709d).

Railway documenta l'IP del cliente in una sola etichetta, X-Real-IP. Il filtro
di main.py la usa solo se arriva dallo sportello, è una sola e contiene un IP
valido; in ogni altro caso non tocca nulla e il limite conta la connessione.

Questi test provano il nostro codice con le etichette che immaginiamo. Cosa
manda davvero Railway lo dice solo la prova in produzione, descritta nel
commit: due volte (4430d8a, b64709d) la suite era verde e il sito no.
"""

import pytest
from slowapi.middleware import SlowAPIMiddleware
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

import backend.main as main
from backend.main import app
from backend.rate_limit import limiter

SPORTELLO = "100.64.0.8"


def filtro():
    classe = getattr(main, "ClienteDietroRailway", None)
    assert classe is not None, "main.py non ha il filtro che legge X-Real-IP dallo sportello di Railway"
    return classe


def chiave_del_limite(da: str, intestazioni=None) -> str:
    """La chiave con cui il rate limit conterebbe questa richiesta.

    Una piccola app che restituisce la chiave calcolata dalla key_func del
    limiter vero, dietro il filtro vero di main.py. `intestazioni` può essere
    una lista di coppie, per mandare la stessa etichetta due volte.
    """
    def chiave(request):
        return PlainTextResponse(limiter._key_func(request))

    piccola = filtro()(Starlette(routes=[Route("/", chiave)]))
    client = TestClient(piccola, client=(da, 50000))
    return client.get("/", headers=intestazioni or {}).text


def test_il_filtro_avvolge_il_rate_limit():
    """Il rate limit calcola la sua chiave in SlowAPIMiddleware: deve trovare
    l'IP già corretto, quindi il filtro sta fuori. In user_middleware il
    primo è il più esterno."""
    classi = [m.cls for m in app.user_middleware]
    assert classi.index(filtro()) < classi.index(SlowAPIMiddleware)


@pytest.mark.parametrize("ip", ["93.45.1.1", "151.20.2.2", "2a01:4f8::1"])
def test_dallo_sportello_conta_l_ip_di_x_real_ip(ip):
    """Due clienti dallo stesso sportello contano separati, anche in IPv6."""
    assert chiave_del_limite(SPORTELLO, {"X-Real-IP": ip}) == ip


@pytest.mark.parametrize("da", ["93.45.1.1", "127.0.0.1", "152.233.39.33"])
def test_fuori_dallo_sportello_l_etichetta_si_ignora(da):
    """Solo lo sportello di Railway può aver scritto l'etichetta: da chiunque
    altro, compreso il server di ingresso, potrebbe essere inventata."""
    assert chiave_del_limite(da, {"X-Real-IP": "1.2.3.4"}) == da


@pytest.mark.parametrize("intestazioni", [
    [("X-Real-IP", "1.2.3.4"), ("X-Real-IP", "93.45.1.1")],  # due etichette: quale è di Railway?
    {"X-Real-IP": "1.2.3.4, 93.45.1.1"},                     # un elenco
    {"X-Real-IP": "93.45.1.1:443"},                          # una porta
    {"X-Real-IP": "non-un-ip"},
    {},                                                      # nessuna etichetta
], ids=["doppia", "elenco", "porta", "testo", "assente"])
def test_un_etichetta_dubbia_non_cambia_nulla(intestazioni):
    """Nel dubbio si conta la connessione, come prima del 7.2a: sbagliato per
    eccesso di prudenza, mai aggirabile."""
    assert chiave_del_limite(SPORTELLO, intestazioni) == SPORTELLO


def test_x_forwarded_for_non_conta():
    """Contiene la catena dei proxy, e il suo ultimo indirizzo è il server di
    ingresso di Railway, non il cliente (misura del 30/11)."""
    assert chiave_del_limite(SPORTELLO, {"X-Forwarded-For": "93.45.1.1"}) == SPORTELLO


@pytest.mark.parametrize("da, etichette, schema", [
    (SPORTELLO, ["https"], "https://"),
    # Con più etichette conta l'ultima, come ProxyHeadersMiddleware in
    # b64709d, verificato in produzione: sappiamo che l'ultima dice https,
    # non quante sono.
    (SPORTELLO, ["http", "https"], "https://"),
    (SPORTELLO, ["https", "http"], "http://"),
    ("93.45.1.1", ["https"], "http://"),
], ids=["sportello", "sportello-ultima-https", "sportello-ultima-http", "fuori"])
def test_l_app_vera_crede_allo_sportello_e_solo_a_lui(da, etichette, schema):
    """Sull'app vera, la stessa prova fatta in produzione: senza la barra
    finale l'app reindirizza scrivendo l'indirizzo completo, con lo schema
    che crede di ricevere. Dallo sportello vale X-Forwarded-Proto, da
    chiunque altro no.

    Per lo schema basta l'ultima etichetta, per l'IP serve l'unica: lo
    schema non decide nulla di sicuro (il cookie Secure dipende dal
    redirect URI, discord_auth.py), l'IP sì.
    """
    client = TestClient(app, client=(da, 50000))
    risposta = client.get("/disponibilita", headers=[("X-Forwarded-Proto", e) for e in etichette],
                          follow_redirects=False)

    assert risposta.status_code == 307
    assert risposta.headers["location"].startswith(schema)
