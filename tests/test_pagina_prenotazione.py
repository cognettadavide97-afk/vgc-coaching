"""La pagina di prenotazione: l'ordine dei blocchi del passo 1 (voce 82j-3)."""

from pathlib import Path

RADICE = Path(__file__).resolve().parent.parent


def test_nel_passo_1_tipo_e_durata_vengono_prima_degli_orari():
    # Voce 82j-3: la durata decide quali orari compaiono (le sessioni da 2 ore
    # partono solo ogni 2 ore dall'inizio di ogni regola del coach), quindi si
    # sceglie prima della lista. Fino all'82j la lista stava sopra: il cliente
    # sceglieva un orario da 1 ora, scendeva fino alla durata e, cambiandola,
    # perdeva l'orario scelto. In più chi ha un pacchetto da 2 ore, tornato al
    # passo 1 dall'avviso del riepilogo (82j-2), trova la durata in cima.
    pagina = (RADICE / "frontend" / "index.html").read_text(encoding="utf-8")
    passo_1 = pagina[pagina.index('<section id="step-1"'):pagina.index('<section id="step-2"')]
    orari = passo_1.index('<div id="slots-container">')
    assert passo_1.index('data-service="vod_review"') < orari
    assert passo_1.index('data-hours="1"') < orari
    assert passo_1.index('data-hours="2"') < orari
    assert orari < passo_1.index('id="btn-to-step2"')
