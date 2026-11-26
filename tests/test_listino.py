"""Il listino vive in un posto solo: services/listino_service.py (pezzo 5.1, decisione P5).

Per cambiare un prezzo si modifica soltanto quel file. I test cambiano un
valore del listino e controllano che chi lo usa lo segua: un modulo con una
copia propria resterebbe al valore vecchio e il test fallirebbe.
"""

from typing import get_args

import backend.routers.admin.packages as admin_packages
import backend.routers.booking as booking_router
import backend.routers.pacchetti_richieste as pacchetti_richieste
import backend.routers.users as users_router
import backend.services.discord_service as discord_service
import backend.services.listino_service as listino
from backend.schemas.booking import ServiceType
from backend.schemas.pacchetto_richiesta import PacchettoRichiestaCreate
from backend.schemas.package import PackageCreate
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


def test_pacchetto_assegnato_segue_il_listino(client, monkeypatch):
    monkeypatch.setitem(listino.CATALOGO_PACCHETTI["intro"], "prezzo_cents", 7500)
    monkeypatch.setitem(listino.CATALOGO_PACCHETTI["intro"], "sessioni_totali", 3)
    utente = crea_utente(client)

    res = client.post("/admin/pacchetti", headers=admin_headers(),
                      json={"user_id": utente["id"], "tipo": "intro"})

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
    # diventa prenotabile o assegnabile senza toccare gli schemi.
    assert get_args(ServiceType) == tuple(listino.SERVICE_LABELS)
    for schema in (PackageCreate, PacchettoRichiestaCreate):
        assert get_args(schema.model_fields["tipo"].annotation) == tuple(listino.CATALOGO_PACCHETTI), schema.__name__
