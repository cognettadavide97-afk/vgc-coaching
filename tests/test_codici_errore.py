"""Gli errori del server pubblico sono codici che il sito traduce (pezzo 6.2, decisione P10).

Il server non scrive frasi per il pubblico: manda un codice nel `detail`
("orario_non_disponibile") e frontend/js/i18n.js ne ha la traduzione, chiave
errore_<codice>, in inglese e in italiano. Una frase in una lingua sola
arriverebbe così com'è anche a chi usa il sito nell'altra; un codice senza
traduzione arriverebbe come messaggio generico, perdendo il motivo.
"""

import re
from pathlib import Path

RADICE = Path(__file__).resolve().parent.parent
ROUTER_PUBBLICI = ("booking.py", "users.py", "disponibilita.py", "pacchetti_richieste.py")
CODICE = re.compile(r"[a-z]+(?:_[a-z]+)+")


def _detail_dei_router_pubblici():
    detail = []
    for nome in ROUTER_PUBBLICI:
        testo = (RADICE / "backend" / "routers" / nome).read_text(encoding="utf-8")
        detail += re.findall(r'detail=f?"([^"]*)"', testo)
    return detail


def _dizionari_i18n():
    testo = (RADICE / "frontend" / "js" / "i18n.js").read_text(encoding="utf-8")
    inglese, italiano = testo.split("\n    it: {", 1)
    return {"en": inglese, "it": italiano}


def test_ogni_errore_pubblico_e_un_codice():
    detail = _detail_dei_router_pubblici()
    assert detail, "nessun detail trovato: il test non prova nulla"
    # Dal 6.3 senza eccezioni: anche la pagina recensione traduce i codici.
    frasi = {d for d in detail if not CODICE.fullmatch(d)}
    assert not frasi, frasi


def test_ogni_codice_ha_la_traduzione_in_entrambe_le_lingue():
    codici = {d for d in _detail_dei_router_pubblici() if CODICE.fullmatch(d)}
    assert codici, "nessun codice trovato: il test non prova nulla"
    for lingua, dizionario in _dizionari_i18n().items():
        mancanti = {c for c in codici if f"errore_{c}:" not in dizionario}
        assert not mancanti, (lingua, mancanti)


def test_ogni_motivo_di_login_rifiutato_ha_la_traduzione():
    # Pezzo 8.1: il login Discord torna al sito con ?discord_error=<codice>
    # quando il cliente può rimediare da solo (email assente o non
    # verificata; dalla voce 86c anche l'email già di un altro cliente). "1" resta l'errore generico, con il suo testo
    # discord_login_failed; ogni altro codice ha la sua chiave errore_<codice>.
    testo = (RADICE / "backend" / "routers" / "discord_auth.py").read_text(encoding="utf-8")
    codici = set(re.findall(r"discord_error=([a-z]+(?:_[a-z]+)+)", testo))
    assert codici, "nessun codice trovato: il test non prova nulla"
    for lingua, dizionario in _dizionari_i18n().items():
        mancanti = {c for c in codici if f"errore_{c}:" not in dizionario}
        assert not mancanti, (lingua, mancanti)


def test_la_pagina_recensione_traduce_i_suoi_testi():
    # Pezzo 6.3: era l'unica pagina pubblica senza i18n.js, e la raggiungono i
    # clienti dal link nell'email. i18n.js va caricato prima: definisce t() e
    # leggiErrore(), che recensione.js usa. Avvisi ed esiti non hanno testi
    # scritti a mano: passano da t() o da leggiErrore().
    pagina = (RADICE / "frontend" / "recensione.html").read_text(encoding="utf-8")
    assert "/static/js/i18n.js" in pagina
    assert pagina.index("/static/js/i18n.js") < pagina.index("/static/js/recensione.js")

    script = (RADICE / "frontend" / "js" / "recensione.js").read_text(encoding="utf-8")
    assert not re.search(r"""(alert|mostraEsito)\(\s*['"`]""", script)
    assert not re.search(r"""textContent\s*=\s*['"`]""", script)


def test_il_testo_troppo_lungo_ha_il_suo_messaggio_in_entrambe_le_lingue():
    # Pezzo 9.3b, voce 49: un 422 senza codice diventa "controlla i dati (per
    # esempio l'email)", fuorviante per delle note troppo lunghe. leggiErrore
    # riconosce il tipo d'errore di Pydantic e usa una chiave sua.
    testo = (RADICE / "frontend" / "js" / "i18n.js").read_text(encoding="utf-8")
    assert "string_too_long" in testo
    for lingua, dizionario in _dizionari_i18n().items():
        assert "text_too_long_error:" in dizionario, lingua


def test_la_richiesta_di_pacchetto_dice_che_il_pacchetto_non_e_attivo():
    # Voce 80: il 18/12 un cliente, letto "Ti contatteremo a breve", ha
    # prenotato come sessione singola quella che credeva la prima del suo
    # pacchetto. Il pacchetto lo attiva il coach dopo il pagamento: il
    # messaggio deve dirlo, e dire che prima si paga il prezzo pieno. Il
    # messaggio generico request_sent era della call gratuita, tolta nella
    # voce 86: sul pacchetto non deve tornare. Se un giorno torna la
    # consulenza con il suo messaggio, queste due asserzioni si aggiornano,
    # insieme alla privacy (tests/test_privacy.py).
    script = (RADICE / "frontend" / "js" / "app.js").read_text(encoding="utf-8")
    assert script.count("t('pkg_request_sent')") == 1
    assert script.count("t('request_sent')") == 0

    attesi = {"en": ("not active yet", "regular price"), "it": ("non è ancora attivo", "prezzo pieno")}
    for lingua, dizionario in _dizionari_i18n().items():
        assert not re.search(r"^\s*request_sent:", dizionario, re.MULTILINE), lingua
        riga = re.search(r"pkg_request_sent: (.*)", dizionario)
        assert riga, lingua
        for frammento in attesi[lingua]:
            assert frammento in riga.group(1), (lingua, frammento)


def test_il_riepilogo_avvisa_chi_ha_pacchetti_di_un_altra_durata():
    # Voce 82j-2: chi ha un pacchetto da 2 ore e sceglie 1 ora non vede la
    # casella del pacchetto, e fino all'82j nel riepilogo non leggeva nulla:
    # pagava a prezzo pieno senza sapere che con 2 ore la sessione era già
    # pagata. Il riquadro nomina il pacchetto e la sua durata. tf sostituisce
    # solo la prima occorrenza di ogni segnaposto, quindi ognuno compare una
    # volta sola.
    script = (RADICE / "frontend" / "js" / "app.js").read_text(encoding="utf-8")
    assert "tf('package_other_duration'" in script
    attesi = {"en": "regular price", "it": "prezzo pieno"}
    for lingua, dizionario in _dizionari_i18n().items():
        riga = re.search(r"^\s*package_other_duration: (.*)", dizionario, re.MULTILINE)
        assert riga, lingua
        for segnaposto in ("{name}", "{duration}"):
            assert riga.group(1).count(segnaposto) == 1, (lingua, segnaposto)
        assert attesi[lingua] in riga.group(1), lingua


def test_senza_login_il_bottone_della_richiesta_invita_ad_accedere():
    # Voce 82a: senza login la richiesta di pacchetto riceve 401, e il sito
    # lo dice prima del clic, sul bottone stesso.
    script = (RADICE / "frontend" / "js" / "app.js").read_text(encoding="utf-8")
    assert "'pkg_request_login_btn'" in script
    for lingua, dizionario in _dizionari_i18n().items():
        assert "pkg_request_login_btn:" in dizionario, lingua
