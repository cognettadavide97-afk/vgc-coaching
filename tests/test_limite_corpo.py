# Il tetto alla dimensione del corpo di una richiesta (voce 73).
#
# Senza tetto il server leggeva tutto il corpo prima di guardarlo: i
# max_length degli schemi agiscono dopo la lettura, un campo in più (che
# Pydantic ignora) può essere grande quanto si vuole, e il limite 5/minute
# scatta dentro l'endpoint, dopo la lettura, e non conta i 422. Otto invii da
# 5 MB venivano letti tutti. Il middleware CorpoLimitato (backend/main.py)
# risponde 413 prima che FastAPI legga, sia quando la dimensione è dichiarata
# (Content-Length) sia quando il corpo arriva a pezzi senza dichiararla.

import asyncio
from pathlib import Path

import backend.main as main

# 256 KiB, decisione del 17/12: il doppio della nota più lunga che MySQL
# accetta nel pannello (65.535 byte, ~128 KiB in JSON con gli a-capo) e circa
# otto volte il modulo pubblico più pesante. È un numero scelto, non derivato:
# il test lo fissa, così una modifica alla soglia si vede.
LIMITE = 256 * 1024

JSON = {"content-type": "application/json"}


def test_la_soglia_e_quella_decisa():
    assert main.LIMITE_CORPO == LIMITE


def test_un_corpo_oltre_la_soglia_riceve_413(client):
    risposta = client.post("/pacchetti-richieste/", content=b"x" * (LIMITE + 1), headers=JSON)

    assert risposta.status_code == 413
    assert risposta.json() == {"detail": "corpo_troppo_grande"}


def test_un_corpo_esattamente_alla_soglia_arriva_a_fastapi(client):
    # Il confine è "oltre", non "da": questo arriva alla validazione, che lo
    # rifiuta perché non è JSON. FastAPI legge il corpo prima delle
    # dipendenze, quindi il 422 arriva anche senza il cookie del login. Fino
    # alla voce 86 il bersaglio era POST /consulenze/, che non chiedeva login.
    risposta = client.post("/pacchetti-richieste/", content=b"x" * LIMITE, headers=JSON)

    assert risposta.status_code == 422


def test_un_corpo_a_pezzi_senza_dimensione_dichiarata_riceve_413(client):
    # Un generatore fa mandare a httpx "Transfer-Encoding: chunked" senza
    # Content-Length: il tetto deve reggere contando i byte, non fidandosi
    # della dichiarazione.
    pezzi = (b"x" * 1024 for _ in range(300))

    risposta = client.post("/pacchetti-richieste/", content=pezzi, headers=JSON)

    assert risposta.status_code == 413


def _chiama(middleware, pezzi, headers=(), interrotto=False):
    """Esegue il middleware con un receive che rende `pezzi` uno alla volta.

    Con `interrotto` anche l'ultimo pezzo annuncia un seguito, che non arriva:
    il cliente si disconnette a metà invio. Restituisce i messaggi inviati e
    quante volte il middleware ha chiamato il receive.
    """
    da_mandare = [
        {"type": "http.request", "body": p, "more_body": interrotto or i < len(pezzi) - 1}
        for i, p in enumerate(pezzi)
    ]
    inviati, letture = [], []

    async def receive():
        letture.append(True)
        return da_mandare.pop(0) if da_mandare else {"type": "http.disconnect"}

    async def send(messaggio):
        inviati.append(messaggio)

    scope = {"type": "http", "method": "POST", "path": "/", "headers": list(headers)}
    asyncio.run(middleware(scope, receive, send))
    return inviati, len(letture)


def test_oltre_la_soglia_l_app_non_viene_mai_chiamata():
    # TestClient unisce i pezzi di un generatore in un solo messaggio: il
    # caso di più messaggi http.request si prova chiamando il middleware.
    chiamata = []

    async def app_interna(scope, receive, send):
        chiamata.append(True)

    inviati, _ = _chiama(main.CorpoLimitato(app_interna), [b"x" * 100_000] * 3)

    assert chiamata == []
    assert inviati[0]["status"] == 413


def test_con_la_dimensione_dichiarata_oltre_la_soglia_il_corpo_non_si_legge():
    # Il conteggio darebbe 413 comunque: qui si prova che con la
    # dichiarazione il corpo non viene nemmeno letto.
    async def app_interna(scope, receive, send):
        raise AssertionError("l'app non doveva essere chiamata")

    dichiarata = [(b"content-length", str(LIMITE + 1).encode())]
    inviati, letture = _chiama(main.CorpoLimitato(app_interna), [b"x"], headers=dichiarata)

    assert inviati[0]["status"] == 413
    assert letture == 0


def test_una_disconnessione_a_meta_invio_arriva_all_app():
    # Prima del tetto FastAPI vedeva la disconnessione e rispondeva da sé;
    # se il middleware uscisse in silenzio, il middleware più esterno
    # (rivalida_sempre_i_file) resterebbe senza risposta e scriverebbe un
    # traceback nel log.
    ricevuto = []

    async def app_interna(scope, receive, send):
        ricevuto.append(await receive())

    _chiama(main.CorpoLimitato(app_interna), [b"inizio"], interrotto=True)

    assert ricevuto == [{"type": "http.disconnect"}]


def test_l_avvio_dell_app_passa_senza_controlli():
    # Lo scope "lifespan" (avvio e arresto: migrazioni e scheduler) non ha
    # headers. Se il middleware lo trattasse come una richiesta, uvicorn
    # salterebbe l'avvio senza errori, e nessun altro test lo vedrebbe: la
    # suite non apre mai il lifespan.
    passati = []

    async def receive():
        return {"type": "lifespan.startup"}

    async def app_interna(scope, ricevuto, send):
        passati.append((scope, ricevuto))

    scope = {"type": "lifespan"}
    asyncio.run(main.CorpoLimitato(app_interna)(scope, receive, None))

    assert passati == [(scope, receive)]


def test_sotto_la_soglia_l_app_riceve_il_corpo_intero():
    ricevuto = []

    async def app_interna(scope, receive, send):
        ricevuto.append(await receive())

    _chiama(main.CorpoLimitato(app_interna), [b"primo ", b"secondo"])

    assert ricevuto == [{"type": "http.request", "body": b"primo secondo", "more_body": False}]


def test_il_sito_mostra_il_413_come_testo_troppo_lungo():
    # Solo un testo troppo lungo può gonfiare un corpo legittimo: il 413 usa
    # il messaggio che esiste già, in inglese e in italiano.
    i18n = Path("frontend/js/i18n.js").read_text(encoding="utf-8")
    riga = "if (res.status === 413) return { codice: null, messaggio: t('text_too_long_error') };"

    # Prima della lettura del detail: dopo, il codice corpo_troppo_grande,
    # che non ha traduzione, darebbe il messaggio generico.
    assert riga in i18n
    assert i18n.index(riga) < i18n.index("await res.json()")


def test_il_pannello_mostra_il_413_come_frase():
    # Il pannello mostra il detail così com'è: senza questa riga il coach
    # leggerebbe il codice "corpo_troppo_grande".
    admin = Path("frontend/js/admin.js").read_text(encoding="utf-8")
    riga = "if (res.status === 413) {"

    assert riga in admin
    assert admin.index(riga) < admin.index("const { detail } = await res.json()")
