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
ROUTER_PUBBLICI = ("booking.py", "users.py", "disponibilita.py")
CODICE = re.compile(r"[a-z]+(?:_[a-z]+)+")

# Gli errori della pagina recensione restano frasi fino al 6.3, che li cambia
# insieme alla pagina che li mostra: prima, recensione.js mostrerebbe i codici
# così come arrivano.
FRASI_FINO_AL_6_3 = {
    "Booking not found",
    "Invalid token",
    "You've already left a review for this session",
}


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
    frasi = {d for d in detail if not CODICE.fullmatch(d)}
    assert frasi <= FRASI_FINO_AL_6_3, frasi


def test_ogni_codice_ha_la_traduzione_in_entrambe_le_lingue():
    codici = {d for d in _detail_dei_router_pubblici() if CODICE.fullmatch(d)}
    assert codici, "nessun codice trovato: il test non prova nulla"
    for lingua, dizionario in _dizionari_i18n().items():
        mancanti = {c for c in codici if f"errore_{c}:" not in dizionario}
        assert not mancanti, (lingua, mancanti)
