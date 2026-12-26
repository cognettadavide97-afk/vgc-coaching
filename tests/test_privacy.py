"""La privacy dice quello che il sito fa davvero, nelle due lingue.

Il testo sta in due posti: frontend/js/i18n.js (inglese e italiano) e
frontend/privacy.html, che ha scritto nell'HTML il testo inglese. È la copia di
riserva, quella che il browser mostra prima che i18n.js la sostituisca con la
lingua scelta, o se lo script non parte. Il commento in cima alla pagina chiede
di aggiornarla insieme al codice quando cambia il trattamento dei dati:
cambiata in un posto solo, la pagina direbbe due cose diverse secondo il
momento in cui la si legge.
"""

import html
import re
from pathlib import Path

RADICE = Path(__file__).resolve().parent.parent


def _dizionari_i18n():
    testo = (RADICE / "frontend" / "js" / "i18n.js").read_text(encoding="utf-8")
    inglese, italiano = testo.split("\n    it: {", 1)
    return {"en": inglese, "it": italiano}


def _testi_privacy(dizionario):
    """Le chiavi privacy_* di una lingua, con il valore senza virgolette né
    barre di escape (l'italiano scrive l\\'email)."""
    testi = {}
    for chiave, _, valore in re.findall(r"\b(privacy_\w+): (['\"])((?:\\.|(?!\2).)*)\2", dizionario):
        testi[chiave] = re.sub(r"\\(.)", r"\1", valore)
    return testi


def _copia_di_riserva():
    pagina = (RADICE / "frontend" / "privacy.html").read_text(encoding="utf-8")
    return {
        chiave: " ".join(html.unescape(contenuto).split())
        for chiave, contenuto in re.findall(r'data-i18n="(privacy_\w+)"[^>]*>(.*?)</', pagina, re.S)
    }


def test_la_copia_di_riserva_della_pagina_e_uguale_al_testo_inglese():
    inglese = _testi_privacy(_dizionari_i18n()["en"])
    copia = _copia_di_riserva()

    assert copia, "nessun testo privacy_ nella pagina: il test non prova nulla"
    for chiave, testo in copia.items():
        assert testo == inglese.get(chiave), chiave


def test_le_due_lingue_hanno_gli_stessi_testi_della_privacy():
    dizionari = _dizionari_i18n()

    assert _testi_privacy(dizionari["en"]).keys() == _testi_privacy(dizionari["it"]).keys()


def test_la_privacy_nomina_la_richiesta_di_pacchetto_e_non_la_consulenza():
    """Voce 86: la consulenza gratuita è stata tolta il 26/12, e al suo posto
    la privacy nomina la richiesta di pacchetto (decisione B), che raccoglie chi
    sei e un messaggio facoltativo e prima non era citata. Se la consulenza
    torna, la privacy deve nominarla di nuovo, e questo test va aggiornato con
    lei."""
    attesi = {"en": "request a package", "it": "richiedi un pacchetto"}
    for lingua, dizionario in _dizionari_i18n().items():
        testi = _testi_privacy(dizionario)

        assert attesi[lingua] in testi["privacy_data_p"], lingua
        for chiave, testo in testi.items():
            assert "consult" not in testo.lower() and "consulenz" not in testo.lower(), (lingua, chiave)
