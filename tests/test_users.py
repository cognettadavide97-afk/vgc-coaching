# Copre GET /users/me/prenotazioni (backend/routers/users.py), lo storico
# che lo studente autenticato vede nella propria area. È un endpoint che
# legge dati personali filtrando per identità: la categoria che la
# checklist di sicurezza del progetto dice di controllare sempre, perché
# un filtro sbagliato non fa fallire nulla — mostra semplicemente a uno
# studente le prenotazioni di un altro.
#
# L'autenticazione passa dal cookie httpOnly "student_token", non da un
# header Authorization: vedi l'helper studente_cookies in tests/conftest.py.

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backend.models.users import User
from backend.models.booking import Booking
from conftest import studente_cookies

# Istante fisso invece di "adesso": le asserzioni sull'orario devono valere
# sempre, non solo il giorno in cui girano i test.
GENNAIO = datetime(2026, 1, 15, 14, 30, tzinfo=timezone.utc).replace(tzinfo=None)


def crea_studente(db, email="studente@example.com", nome="Studente Test"):
    utente = User(nome=nome, email=email)
    db.add(utente)
    db.commit()
    db.refresh(utente)
    return utente


def crea_prenotazione(db, utente, inizio, **campi):
    prenotazione = Booking(
        user_id=utente.id, start_time=inizio,
        duration_hours=campi.get("duration_hours", 1),
        price_cents=campi.get("price_cents", 2000),
        service_type=campi.get("service_type", "vod_review"),
        status=campi.get("status", "confirmed"),
    )
    db.add(prenotazione)
    db.commit()
    db.refresh(prenotazione)
    return prenotazione


# ─── Accesso ──────────────────────────────────────────────────

def test_prenotazioni_senza_login_rifiutate(client):
    risposta = client.get("/users/me/prenotazioni")

    assert risposta.status_code == 401


def test_prenotazioni_con_cookie_non_valido_rifiutate(client, db):
    # Lo studente esiste davvero: così il rifiuto dipende dal cookie non
    # valido, non dal fatto che non ci sia nessun utente nel database.
    crea_studente(db)

    risposta = client.get(
        "/users/me/prenotazioni",
        cookies={"student_token": "non-e-un-token"}
    )

    assert risposta.status_code == 401


# ─── Filtro per identità ──────────────────────────────────────

def test_studente_vede_solo_le_proprie_prenotazioni(client, db):
    """Il controllo centrale di questo endpoint: due studenti con una
    prenotazione ciascuno, e nessuno dei due deve vedere quella dell'altro."""
    mio = crea_studente(db, email="mio@example.com", nome="Studente Mio")
    altro = crea_studente(db, email="altro@example.com", nome="Studente Altro")

    prenotazione_mia = crea_prenotazione(db, mio, GENNAIO, service_type="vod_review")
    prenotazione_altrui = crea_prenotazione(db, altro, GENNAIO + timedelta(hours=2), service_type="team_building")

    risposta = client.get(
        "/users/me/prenotazioni",
        cookies=studente_cookies(mio.id, mio.email)
    )

    assert risposta.status_code == 200
    dati = risposta.json()
    assert len(dati) == 1
    assert dati[0]["id"] == prenotazione_mia.id
    # Non basta contare: verifichiamo che l'id altrui non compaia proprio.
    assert prenotazione_altrui.id not in [p["id"] for p in dati]


def test_studente_senza_prenotazioni_riceve_lista_vuota(client, db):
    utente = crea_studente(db)

    risposta = client.get(
        "/users/me/prenotazioni",
        cookies=studente_cookies(utente.id, utente.email)
    )

    assert risposta.status_code == 200
    assert risposta.json() == []


def test_il_profilo_non_contiene_il_telefono(client, db):
    """Voce 36 (P6a = A): nessun modulo ha mai chiesto il telefono, e il
    profilo non promette un dato che il sito non raccoglie."""
    utente = crea_studente(db)

    profilo = client.get("/users/me", cookies=studente_cookies(utente.id, utente.email))

    assert profilo.status_code == 200
    assert "telefono" not in profilo.json()


# ─── Ordinamento e formato ────────────────────────────────────

def test_prenotazioni_ordinate_dalla_piu_recente(client, db):
    utente = crea_studente(db)
    # Inserite in ordine cronologico crescente, così un eventuale
    # ordinamento sbagliato (per id, o senza .desc()) le restituirebbe
    # nell'ordine opposto a quello atteso.
    crea_prenotazione(db, utente, GENNAIO - timedelta(days=7))
    crea_prenotazione(db, utente, GENNAIO)
    crea_prenotazione(db, utente, GENNAIO + timedelta(days=7))

    risposta = client.get(
        "/users/me/prenotazioni",
        cookies=studente_cookies(utente.id, utente.email)
    )

    dati = risposta.json()
    assert len(dati) == 3
    assert [p["start_time_iso"][:10] for p in dati] == ["2026-01-22", "2026-01-15", "2026-01-08"]


def test_prenotazione_esposta_con_i_campi_attesi(client, db):
    """La risposta è costruita a mano, senza response_model: nessuno
    schema Pydantic la valida, quindi i campi vanno controllati qui."""
    utente = crea_studente(db)
    prenotazione = crea_prenotazione(
        db, utente, GENNAIO,
        duration_hours=2, service_type="bo3_sparring", status="confirmed"
    )

    risposta = client.get(
        "/users/me/prenotazioni",
        cookies=studente_cookies(utente.id, utente.email)
    )

    voce = risposta.json()[0]
    assert voce == {
        "id": prenotazione.id,
        "servizio": "bo3_sparring",
        "stato": "confirmed",
        "durata_ore": 2,
        # L'unico orario, in UTC con l'offset esplicito: il sito lo mostra
        # nell'ora del dispositivo del cliente (P11, voce 64) e ci stabilisce
        # se la sessione è passata. Senza "+00:00" il browser lo leggerebbe
        # come ora locale.
        "start_time_iso": "2026-01-15T14:30:00+00:00",
    }
    # Le note riservate al coach non devono comparire nella risposta.
    assert "note_admin" not in voce


def test_d_estate_lo_storico_resta_in_utc(client, db):
    """L'ora legale la applica il browser, non il server (P11, voce 64).

    Fino al pezzo 7.3b lo storico convertiva in ora di Roma, e questo test
    controllava che a luglio lo scarto fosse di due ore. Oggi l'ora legale
    che conta è quella del paese del cliente, che conosce solo il suo
    dispositivo: il server manda l'UTC anche d'estate.
    """
    utente = crea_studente(db)
    luglio = datetime(2026, 7, 15, 14, 30, tzinfo=timezone.utc).replace(tzinfo=None)
    crea_prenotazione(db, utente, luglio)

    risposta = client.get(
        "/users/me/prenotazioni",
        cookies=studente_cookies(utente.id, utente.email)
    )

    assert risposta.json()[0]["start_time_iso"] == "2026-07-15T14:30:00+00:00"


def test_il_sito_non_chiede_il_numero_cliente_a_post_users():
    # Pezzo 8.2 (voce 14): il wizard prenotava chiedendo a POST /users/ il
    # numero del cliente con l'email scritta nel form, e quell'endpoint lo
    # restituiva a chiunque conoscesse l'email. Ora il numero viene dal
    # profilo del login (GET /users/me), e l'endpoint sparisce nel pezzo 8.3:
    # una chiamata rimasta qui fallirebbe in produzione, non nei test.
    script = (Path(__file__).resolve().parent.parent / "frontend" / "js" / "app.js").read_text(encoding="utf-8")
    assert not re.search(r"""fetch\(\s*['"`]/users/['"`]""", script)
