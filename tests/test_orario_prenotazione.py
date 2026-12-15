"""L'orario di una prenotazione si legge dalla prenotazione (pezzo 4.3a, P9).

Un test per ciascuno degli undici punti del codice che leggono l'orario.

Fino al pezzo 4.6b ogni test dava allo slot collegato un orario diverso da
quello della prenotazione: se un punto rispondeva con l'orario dello slot,
lo stava ancora leggendo da lì, e avrebbe smesso di funzionare con la
rimozione degli slot. Dal 4.6b gli slot non esistono più e quel rischio
nemmeno; i test restano come copertura degli undici punti.

Dal pezzo 7.3 (P11, voce 64) anche come l'orario arriva al cliente: nelle
email l'ora italiana con l'offset UTC del giorno della sessione, per il
coach l'ora italiana e basta.
"""

import csv
import io
from datetime import datetime, time, timedelta, timezone

import pytest

import backend.routers.booking as booking_router
import backend.scheduler as scheduler_module
from backend.models.availability_rule import AvailabilityRule
from backend.models.booking import Booking
from backend.models.users import User
from backend.services import disponibilita_service, timezone_service
from backend.services.disponibilita_service import calcola_disponibilita
from backend.services.timezone_service import ROME_TZ, ora_utc_naive
from conftest import TestingSessionLocal, admin_headers, apri_ore, iso, studente_cookies

# 16/07/2030, martedì d'estate: le 18:00 italiane sono le 16:00 UTC, le 15:00
# italiane le 13:00 UTC.
ORE_18_ROMA = datetime(2030, 7, 16, 16, 0)
ORE_15_ROMA = datetime(2030, 7, 16, 13, 0)


def utente_db(db):
    utente = User(nome="Cliente Test", email="cliente@example.com", categoria="senior")
    db.add(utente)
    db.commit()
    db.refresh(utente)
    return utente


def prenotazione_alle(db, utente, inizio, **campi):
    prenotazione = Booking(
        user_id=utente.id, start_time=inizio,
        duration_hours=1, price_cents=campi.get("price_cents", 2000),
        service_type="vod_review", status=campi.get("status", "confirmed"),
        review_token=campi.get("review_token"),
    )
    db.add(prenotazione)
    db.commit()
    db.refresh(prenotazione)
    return prenotazione


# ─── routers/booking.py ───────────────────────────────────────

def test_il_limite_di_prenotazioni_attive_guarda_l_orario_della_prenotazione(client, db):
    utente = utente_db(db)
    adesso = ora_utc_naive()
    # Due prenotazioni future: sono attive.
    for giorni in (3, 4):
        prenotazione_alle(db, utente, adesso + timedelta(days=giorni))

    # Il limite si controlla prima delle ore in vendita: non serve una regola.
    res = client.post("/bookings/", cookies=studente_cookies(utente.id, utente.email), json={
        "start_time": iso(adesso + timedelta(days=5)),
        "duration_hours": 1, "service_type": "vod_review"
    })

    assert res.status_code == 400, res.text
    assert res.json()["detail"] == "troppe_prenotazioni_attive"


def test_la_conferma_al_cliente_porta_l_offset_e_quella_al_coach_no(client, db, monkeypatch):
    """P11: il server non sa in che fuso sta il cliente, quindi gli scrive
    l'ora italiana dichiarandone l'offset; il coach legge l'ora italiana."""
    al_cliente, al_coach = [], []
    monkeypatch.setattr(booking_router, "invia_conferma_cliente", lambda **kw: al_cliente.append(kw))
    monkeypatch.setattr(booking_router, "invia_notifica_admin", lambda **kw: al_coach.append(kw))
    inizio = datetime(2031, 1, 14, 14, 0)   # martedì d'inverno: le 15:00 italiane
    apri_ore(db, inizio)
    utente = utente_db(db)

    res = client.post("/bookings/", cookies=studente_cookies(utente.id, utente.email), json={
        "start_time": iso(inizio),
        "duration_hours": 1, "service_type": "vod_review"
    })

    assert res.status_code == 200, res.text
    assert al_cliente[0]["ora_slot"] == "15:00 (UTC+1)"
    assert al_coach[0]["ora_slot"] == "15:00"


def test_la_cancellazione_del_cliente_guarda_l_orario_della_prenotazione(client, db):
    utente = utente_db(db)
    adesso = ora_utc_naive()
    # Sessione futura: si può ancora cancellare.
    prenotazione = prenotazione_alle(db, utente, adesso + timedelta(days=3))

    res = client.patch(
        f"/bookings/{prenotazione.id}/cancella",
        cookies=studente_cookies(utente.id, utente.email)
    )

    assert res.status_code == 200, res.text


# ─── pannello: lista, CSV, dashboard, analytics ───────────────

def test_la_lista_del_pannello_mostra_l_orario_della_prenotazione(client, db):
    prenotazione_alle(db, utente_db(db), ORE_18_ROMA)

    res = client.get("/admin/prenotazioni", headers=admin_headers())

    assert res.status_code == 200, res.text
    assert res.json()["items"][0]["slot"] == {"data": "16/07/2030", "ora": "18:00"}


def test_l_export_csv_riporta_l_orario_della_prenotazione(client, db):
    prenotazione_alle(db, utente_db(db), ORE_18_ROMA)

    res = client.get("/admin/export/csv", headers=admin_headers())

    assert res.status_code == 200, res.text
    righe = list(csv.reader(io.StringIO(res.content.decode("utf-8-sig"))))
    intestazione, riga = righe[0], righe[1]
    assert riga[intestazione.index("Data")] == "16/07/2030"
    assert riga[intestazione.index("Ora")] == "18:00"


def test_la_dashboard_conta_oggi_la_prenotazione_di_oggi(client, db):
    # Mezzogiorno di oggi a Roma: è "oggi" a qualunque ora giri il test.
    mezzogiorno_roma = datetime.now(timezone.utc).astimezone(ROME_TZ).replace(
        hour=12, minute=0, second=0, microsecond=0
    )
    oggi = mezzogiorno_roma.astimezone(timezone.utc).replace(tzinfo=None)
    prenotazione_alle(db, utente_db(db), oggi)

    dati = client.get("/admin/dashboard", headers=admin_headers()).json()

    assert dati["prenotazioni_oggi"] == 1


def test_le_analytics_contano_la_sessione_nel_mese_della_prenotazione(client, db):
    adesso = ora_utc_naive()
    # Prenotazione di 10 giorni fa: dentro la finestra di 12 mesi.
    prenotazione_alle(db, utente_db(db), adesso - timedelta(days=10))

    dati = client.get("/admin/analytics", headers=admin_headers()).json()

    assert sum(m["conteggio"] for m in dati["sessioni_per_mese"]) == 1


def test_l_incasso_conta_la_sessione_svolta_secondo_la_prenotazione(client, db):
    adesso = ora_utc_naive()
    # Sessione di due giorni fa: è svolta, quindi incassata.
    prenotazione_alle(db, utente_db(db), adesso - timedelta(days=2))

    dati = client.get("/admin/dashboard", headers=admin_headers()).json()

    assert dati["totale_incassato_euro"] == 20.0


# ─── studente ─────────────────────────────────────────────────

def test_lo_storico_dello_studente_mostra_l_orario_della_prenotazione(client, db):
    utente = utente_db(db)
    prenotazione_alle(db, utente, ORE_18_ROMA)

    res = client.get("/users/me/prenotazioni", cookies=studente_cookies(utente.id, utente.email))

    assert res.status_code == 200, res.text
    voce = res.json()[0]
    assert voce["start_time_iso"] == "2030-07-16T16:00:00+00:00"
    # Solo UTC esplicito, come le ore pubbliche (P11, voce 64): data e ora
    # già convertite in ora di Roma finivano nello storico al posto
    # dell'ora del cliente.
    assert "data" not in voce and "ora" not in voce


# ─── job: promemoria e recensioni ─────────────────────────────

def test_il_promemoria_parte_secondo_l_orario_della_prenotazione(db, monkeypatch):
    """L'offset nell'email è quello del giorno della sessione, non di oggi (P11).

    Il promemoria parte sabato 29/03/2031 alle 21:00 italiane, ancora ora
    solare (UTC+1), per la sessione di domenica 30/03 alle 15:00, già ora
    legale (UTC+2): l'ora legale 2031 inizia quella notte.
    """
    monkeypatch.setattr(scheduler_module, "SessionLocal", TestingSessionLocal)
    inviati, al_coach = [], []
    monkeypatch.setattr(scheduler_module, "invia_promemoria_cliente", lambda **kw: inviati.append(kw) or True)
    monkeypatch.setattr(scheduler_module, "invia_promemoria_discord", lambda **kw: al_coach.append(kw))
    monkeypatch.setattr(scheduler_module, "ora_utc_naive", lambda: datetime(2031, 3, 29, 20, 0))
    # Sessione fra 17 ore, dentro le 24 del promemoria.
    prenotazione_alle(db, utente_db(db), datetime(2031, 3, 30, 13, 0))

    assert scheduler_module.controlla_e_invia_promemoria() == 1
    assert inviati[0]["ora_slot"] == "15:00 (UTC+2)"
    assert al_coach[0]["ora_slot"] == "15:00"


def test_la_richiesta_di_recensione_parte_secondo_l_orario_della_prenotazione(db, monkeypatch):
    monkeypatch.setattr(scheduler_module, "SessionLocal", TestingSessionLocal)
    inviate = []
    monkeypatch.setattr(scheduler_module, "invia_richiesta_recensione", lambda **kw: inviate.append(kw) or True)
    adesso = ora_utc_naive()
    # Sessione di 3 ore fa: conclusa.
    prenotazione_alle(db, utente_db(db), adesso - timedelta(hours=3), review_token="token-di-prova")

    assert scheduler_module.controlla_e_invia_richieste_recensione() == 1
    assert len(inviate) == 1


# ─── l'ora al cliente (P11, pezzo 7.3) ────────────────────────

@pytest.mark.parametrize("inizio, attesa", [
    (datetime(2031, 1, 14, 14, 0), "15:00 (UTC+1)"),   # inverno, ora solare
    (datetime(2030, 7, 16, 13, 0), "15:00 (UTC+2)"),   # estate, ora legale
])
def test_l_ora_al_cliente_e_italiana_con_l_offset_del_giorno(inizio, attesa):
    assert timezone_service.ora_rome_con_offset(inizio) == attesa


# ─── calcolo della disponibilità (4.2) ────────────────────────

def test_il_calcolo_toglie_l_ora_della_prenotazione(db, monkeypatch):
    monkeypatch.setattr(disponibilita_service, "leggi_eventi_calendario", lambda da, a: [])
    # Regola del martedì 15-19; la prenotazione occupa le 15.
    db.add(AvailabilityRule(giorno_settimana=1, ora_inizio=time(15), ora_fine=time(19), durata_slot_ore=1))
    db.commit()
    prenotazione_alle(db, utente_db(db), ORE_15_ROMA)

    libere = calcola_disponibilita(db, datetime(2030, 7, 16), datetime(2030, 7, 17))

    assert ORE_15_ROMA not in libere[1]
