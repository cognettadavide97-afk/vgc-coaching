"""I testi dei moduli pubblici hanno un limite di lunghezza (pezzo 9.3b, voce 49).

Le colonne del database hanno una lunghezza fissa (users.email 100,
bookings.vod_link 500...) e un TEXT tiene 65535 byte. Su MySQL in modalità
strict, come la produzione, un testo più lungo fa fallire la scrittura con
l'errore 1406, cioè un 500. SQLite accetta qualunque lunghezza: la suite non
lo vedrebbe mai. Per questo i limiti stanno negli schemi delle richieste, che
rispondono 422 prima di arrivare al database, e una guardia confronta ogni
limite con la sua colonna. La prova del 1406 vero sta nel commit.

Sotto la colonna i limiti seguono l'uso reale (decisione del 15/12): un link
VOD sta sotto i 200 caratteri, tre link di replay di un best of 3 sotto i
400, un team Showdown completo è di circa 1100 caratteri.
"""

from datetime import datetime

import pytest

from backend.models.booking import Booking
from backend.models.review import Review
from backend.models.users import User
from backend.models.package_request import PackageRequest
from backend.schemas.booking import BookingCreate
from backend.schemas.consulenza import ConsulenzaCreate
from backend.schemas.review import ReviewCreate
from backend.schemas.pacchetto_richiesta import PacchettoRichiestaCreate, RifiutoRichiesta
from backend.schemas.users import CorrezioneEmail
from conftest import apri_ore, iso, studente_cookies

INIZIO = datetime(2030, 1, 7, 14, 0)
TEXT_MYSQL_CARATTERI = 65535 // 4   # utf8mb4: fino a 4 byte a carattere


# ─── La guardia: ogni limite entra nella sua colonna ──────────

def _limite(schema, campo):
    # maxLength al primo livello, o dentro anyOf per un campo Optional.
    proprieta = schema.model_json_schema()["properties"][campo]
    for variante in [proprieta, *proprieta.get("anyOf", [])]:
        if "maxLength" in variante:
            return variante["maxLength"]
    return None


@pytest.mark.parametrize("schema, campo, colonna", [
    (ConsulenzaCreate, "nome", User.__table__.c.nome),
    (ConsulenzaCreate, "email", User.__table__.c.email),
    (ConsulenzaCreate, "discord_tag", User.__table__.c.discord_tag),
    (BookingCreate, "nome", User.__table__.c.nome),
    (BookingCreate, "vod_link", Booking.__table__.c.vod_link),
    (BookingCreate, "replay_code", Booking.__table__.c.replay_code),
    (BookingCreate, "note_cliente", Booking.__table__.c.note_cliente),
    (ReviewCreate, "commento", Review.__table__.c.commento),
    # Il motivo del rifiuto lo scrive il coach, non il pubblico: la regola è
    # la stessa, un testo oltre la colonna darebbe un 500 (voce 82b-2).
    (RifiutoRichiesta, "motivo", PackageRequest.__table__.c.motivo),
    # Dalla voce 82b-4 il messaggio della richiesta ha una colonna.
    (PacchettoRichiestaCreate, "messaggio", PackageRequest.__table__.c.messaggio),
    # L'email che il coach scrive al posto di quella che rimbalza (voce 82g).
    (CorrezioneEmail, "email", User.__table__.c.email),
])
def test_ogni_testo_dei_moduli_pubblici_entra_nella_sua_colonna(schema, campo, colonna):
    limite = _limite(schema, campo)
    capienza = colonna.type.length or TEXT_MYSQL_CARATTERI   # Text non ha length

    assert limite is not None, f"{schema.__name__}.{campo} senza limite"
    assert limite <= capienza, f"{schema.__name__}.{campo}: {limite} > {capienza}"


# ─── Oltre il limite: 422, non 500 ────────────────────────────

def _cliente(db):
    utente = User(nome="Cliente Test", email="cliente@example.com", categoria="senior")
    db.add(utente)
    db.commit()
    db.refresh(utente)
    return utente


def _prenota(client, db, **campi):
    utente = _cliente(db)
    apri_ore(db, INIZIO)
    return client.post("/bookings/", cookies=studente_cookies(utente.id, utente.email), json={
        "start_time": iso(INIZIO), "duration_hours": 1, "service_type": "vod_review", **campi
    })


@pytest.mark.parametrize("campo, limite", [
    ("vod_link", 200),
    ("replay_code", 400),
    ("note_cliente", 2000),
])
def test_un_testo_troppo_lungo_nella_prenotazione_riceve_422(client, db, campo, limite):
    res = _prenota(client, db, **{campo: "x" * (limite + 1)})

    assert res.status_code == 422
    assert res.json()["detail"][0]["type"] == "string_too_long"
    assert db.query(Booking).count() == 0


@pytest.mark.parametrize("campo, valore", [
    ("discord_tag", "x" * 101),
    ("messaggio", "x" * 2001),
], ids=["discord_tag", "messaggio"])
def test_un_testo_troppo_lungo_nella_consulenza_riceve_422(client, db, campo, valore):
    res = client.post("/consulenze/", json={"nome": "Luigi", "email": "luigi@example.com", campo: valore})

    assert res.status_code == 422
    assert res.json()["detail"][0]["type"] == "string_too_long"
    assert db.query(User).count() == 0


def test_un_messaggio_troppo_lungo_nella_richiesta_di_pacchetto_riceve_422(client, db):
    # Dalla voce 82a la richiesta chiede il login: resta da limitare solo il
    # messaggio, e il cliente del cookie è l'unica riga.
    utente = _cliente(db)

    res = client.post("/pacchetti-richieste/", cookies=studente_cookies(utente.id, utente.email),
                      json={"tipo": "intro", "messaggio": "x" * 2001})

    assert res.status_code == 422
    assert res.json()["detail"][0]["type"] == "string_too_long"
    assert db.query(User).count() == 1
    assert db.query(PackageRequest).count() == 0


def test_un_commento_troppo_lungo_nella_recensione_riceve_422(client, db):
    utente = _cliente(db)
    prenotazione = Booking(user_id=utente.id, start_time=INIZIO, duration_hours=1, price_cents=2000,
                           service_type="vod_review", review_token="token-di-prova")
    db.add(prenotazione)
    db.commit()

    res = client.post(f"/bookings/{prenotazione.id}/recensione",
                      json={"token": "token-di-prova", "voto": 5, "commento": "x" * 2001})

    assert res.status_code == 422
    assert res.json()["detail"][0]["type"] == "string_too_long"
    assert db.query(Review).count() == 0


# ─── L'email: il limite dopo il minuscolo ─────────────────────

def _email_di(lunghezza):
    dominio = "@example.com"
    return "a" * (lunghezza - len(dominio)) + dominio


def test_un_email_di_100_caratteri_entra(client, db):
    res = client.post("/consulenze/", json={"nome": "Luigi", "email": _email_di(100)})

    assert res.status_code == 200, res.text
    assert db.query(User).one().email == _email_di(100)


@pytest.mark.parametrize("email", [
    _email_di(101),
    # 58 caratteri che in minuscolo diventano 104: "İ" si scrive con due
    # caratteri. Un limite controllato prima del minuscolo li lascerebbe
    # passare, e la colonna da 100 darebbe il 1406.
    "İ" * 46 + "@example.com",
], ids=["101_caratteri", "allungata_dal_minuscolo"])
def test_un_email_troppo_lunga_riceve_422(client, db, email):
    res = client.post("/consulenze/", json={"nome": "Luigi", "email": email})

    assert res.status_code == 422
    assert db.query(User).count() == 0
