"""Il listino vive in un posto solo: services/listino_service.py (pezzo 5.1, decisione P5).

Per cambiare un prezzo si modifica soltanto quel file. I test cambiano un
valore del listino e controllano che chi lo usa lo segua: un modulo con una
copia propria resterebbe al valore vecchio e il test fallirebbe.
"""

import re
from pathlib import Path
from typing import get_args

import backend.routers.admin.packages as admin_packages
import backend.routers.booking as booking_router
import backend.routers.pacchetti_richieste as pacchetti_richieste
import backend.routers.users as users_router
import backend.services.discord_service as discord_service
import backend.services.listino_service as listino
from backend.models.package_request import PackageRequest
from backend.models.users import User
from backend.schemas.booking import ServiceType
from backend.schemas.pacchetto_richiesta import PacchettoRichiestaCreate
from conftest import admin_headers, apri_ore
from test_booking import INIZIO, crea_utente, prenota


def test_listino_pubblico_con_i_valori_del_modulo(client):
    # Pubblico come GET /disponibilita/: lo legge il sito, che non chiede il
    # login. Le chiavi JSON sono sempre stringhe, quindi le durate arrivano
    # come "1" e "2".
    res = client.get("/listino/")

    assert res.status_code == 200, res.text
    assert res.json() == {
        "sessioni": {str(ore): prezzo for ore, prezzo in listino.TABELLA_PREZZI.items()},
        "pacchetti": listino.CATALOGO_PACCHETTI,
        "servizi": listino.SERVICE_LABELS,
    }


def test_prezzo_della_sessione_segue_il_listino(client, db, monkeypatch):
    monkeypatch.setitem(listino.TABELLA_PREZZI, 1, 2500)
    utente = crea_utente(client)
    apri_ore(db, INIZIO)

    res = prenota(client, utente, INIZIO)

    assert res.status_code == 200, res.text
    assert res.json()["price_cents"] == 2500


def test_pacchetto_assegnato_segue_il_listino(client, db, monkeypatch):
    monkeypatch.setitem(listino.CATALOGO_PACCHETTI["intro"], "prezzo_cents", 7500)
    monkeypatch.setitem(listino.CATALOGO_PACCHETTI["intro"], "sessioni_totali", 3)
    utente = crea_utente(client)
    # Dalla voce 82a-2 si assegna solo a righe collegate a Discord, e dalla
    # 82h solo attivando una richiesta.
    db.query(User).filter(User.id == utente["id"]).update({"discord_id": "discord-listino"})
    richiesta = PackageRequest(user_id=utente["id"], tipo="intro")
    db.add(richiesta)
    db.commit()

    res = client.post(f"/admin/pacchetti-richieste/{richiesta.id}/attiva", headers=admin_headers())

    assert res.status_code == 200, res.text
    assert res.json()["prezzo_cents"] == 7500
    assert res.json()["sessioni_totali"] == 3


def test_nessun_modulo_tiene_una_copia_del_listino():
    # Nomi dei pacchetti e dei servizi: finiscono in email e messaggi
    # Discord, che i test sostituiscono con funzioni finte (conftest.py).
    # Si controlla quindi che ogni lettore usi lo stesso oggetto del listino,
    # non un dizionario uguale scritto a parte.
    assert booking_router.TABELLA_PREZZI is listino.TABELLA_PREZZI
    for modulo in (admin_packages, pacchetti_richieste, users_router):
        assert modulo.CATALOGO_PACCHETTI is listino.CATALOGO_PACCHETTI, modulo.__name__
    assert discord_service.SERVICE_LABELS is listino.SERVICE_LABELS


def test_servizi_e_pacchetti_accettati_sono_quelli_del_listino():
    # Guardia: verde anche sul codice di prima del 5.1, dove gli elenchi
    # erano scritti a mano ma coincidevano. Dal 5.1 si ricavano dalle chiavi
    # del listino all'import, e un servizio o un pacchetto aggiunto lì
    # diventa prenotabile o richiedibile senza toccare gli schemi.
    assert get_args(ServiceType) == tuple(listino.SERVICE_LABELS)
    assert get_args(PacchettoRichiestaCreate.model_fields["tipo"].annotation) == tuple(listino.CATALOGO_PACCHETTI)


FRONTEND = Path(__file__).resolve().parent.parent / "frontend"


def test_il_sito_non_ha_prezzi_scritti_a_mano():
    # Pezzo 5.2: il sito pubblico legge prezzi e nomi dei pacchetti da
    # GET /listino/. Una cifra accanto a "€", un data-price o un nome di
    # pacchetto scritto nella pagina sarebbe una copia che resta indietro
    # al primo cambio di listino, senza che nessun test se ne accorga.
    for nome_file in ("index.html", "js/i18n.js", "js/app.js"):
        testo = (FRONTEND / nome_file).read_text(encoding="utf-8")
        assert not re.search(r"€\s*\d|\d\s*€", testo), nome_file
        assert "data-price" not in testo, nome_file
        assert "data-nome" not in testo, nome_file

    pagina = (FRONTEND / "index.html").read_text(encoding="utf-8")
    for pacchetto in listino.CATALOGO_PACCHETTI.values():
        # Solo il titolo della card: "Tournament Prep" è anche il nome di un
        # servizio, e quello resta nella pagina come testo tradotto.
        assert f"<h3>{pacchetto['nome']}</h3>" not in pagina, pacchetto["nome"]


def test_il_pannello_non_ha_copie_del_listino():
    # Pezzo 5.3: anche il pannello legge nomi e prezzi da GET /listino/.
    # Una copia in admin.js contiene per forza i nomi come stringhe (tra
    # apici, in un oggetto o in un confronto): cercarli prende anche una copia
    # ridotta, come quella che il pannello aveva fino al 5.2 (nomi, sessioni e
    # prezzi in euro, senza "€" accanto alle cifre).
    pannello = (FRONTEND / "js/admin.js").read_text(encoding="utf-8")
    nomi = [p["nome"] for p in listino.CATALOGO_PACCHETTI.values()] + list(listino.SERVICE_LABELS.values())
    for nome in nomi:
        for apice in ("'", '"', "`"):
            assert f"{apice}{nome}{apice}" not in pannello, nome
    assert not re.search(r"€\s*\d|\d\s*€", pannello)
