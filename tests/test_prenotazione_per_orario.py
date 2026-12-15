"""Il sito pubblico usa le ore calcolate (pezzo 4.4a, P9).

GET /disponibilita/ elenca le ore in vendita, calcolate da regole, blocchi,
prenotazioni e impegni Google; POST /bookings/ riceve un orario e lo
riverifica con lo stesso calcolo. Le pagine vecchie rimaste nella cache dei
browser prenotavano per slot: fino al pezzo 4.6b il server ne ricavava
l'orario, oggi ricevono un 422.

Le ore diventano prenotabili con apri_ore (conftest.py). L'agenda Google è
vuota e l'orizzonte aperto per tutti i test (conftest.py), salvo dove un
test decide altrimenti.
"""

from datetime import datetime, timedelta

from backend.models.booking import Booking
from backend.models.users import User
from backend.services import disponibilita_service
from backend.services.calendar_service import CalendarioNonRaggiungibile
# Importata qui, prima che la fixture orizzonte_aperto la sostituisca.
from backend.services.disponibilita_service import fine_orizzonte as fine_orizzonte_vera
from conftest import admin_headers, apri_ore, iso, studente_cookies
from test_booking import rome_naive_utc

LUNEDI_15 = rome_naive_utc(2030, 1, 7, 15)


def utente_db(db):
    utente = User(nome="Cliente Test", email="cliente@example.com", categoria="senior")
    db.add(utente)
    db.commit()
    db.refresh(utente)
    return utente


def prenota(client, utente, durata=1, **orario):
    return client.post("/bookings/", cookies=studente_cookies(utente.id, utente.email), json={
        "duration_hours": durata, "service_type": "vod_review", **orario
    })


def google_irraggiungibile(monkeypatch):
    def guasto(da, a):
        raise CalendarioNonRaggiungibile()
    monkeypatch.setattr(disponibilita_service, "leggi_eventi_calendario", guasto)


# ─── GET /disponibilita/ ──────────────────────────────────────

def test_l_elenco_pubblico_mostra_le_ore_delle_regole_tranne_quelle_vendute(client, db):
    apri_ore(db, LUNEDI_15, ore=4)  # lunedì 15-19
    assert prenota(client, utente_db(db), start_time=iso(LUNEDI_15 + timedelta(hours=1))).status_code == 200

    res = client.get("/disponibilita/")

    assert res.status_code == 200, res.text
    ore = {durata: set(inizi) for durata, inizi in res.json().items()}
    alle = lambda h: iso(LUNEDI_15 + timedelta(hours=h - 15))
    # Le 16 sono vendute: restano 15, 17 e 18.
    assert {alle(15), alle(17), alle(18)} <= ore["1"]
    assert alle(16) not in ore["1"]
    # Sessioni da 2 ore ogni 2 ore dall'inizio della regola: 15 (ma le 16
    # sono prese) e 17.
    assert alle(17) in ore["2"]
    assert alle(15) not in ore["2"]
    # L'orario porta il fuso: senza, il browser lo leggerebbe come ora locale.
    assert alle(15).endswith("+00:00")


def test_l_elenco_pubblico_con_google_irraggiungibile_e_un_503(client, db, monkeypatch):
    # Nel dubbio nessun orario: un'agenda letta come vuota metterebbe in
    # vendita ore che il coach ha già impegnato.
    apri_ore(db, LUNEDI_15)
    google_irraggiungibile(monkeypatch)

    res = client.get("/disponibilita/")

    assert res.status_code == 503


# ─── POST /bookings/ per orario ───────────────────────────────

def test_una_sessione_da_2_ore_alle_18_con_la_regola_18_22(client, db):
    """Voce 60: con gli orari fissi 15 e 17 questa regola non ne avrebbe avuta nessuna."""
    alle_18 = rome_naive_utc(2030, 1, 7, 18)
    apri_ore(db, alle_18, ore=4)

    res = prenota(client, utente_db(db), durata=2, start_time=iso(alle_18))

    assert res.status_code == 200, res.text
    assert db.query(Booking).one().start_time == alle_18


def test_un_ora_che_nessuna_regola_prevede_viene_rifiutata(client, db):
    apri_ore(db, LUNEDI_15)

    res = prenota(client, utente_db(db), start_time=iso(LUNEDI_15 + timedelta(hours=1)))

    assert res.status_code == 400
    assert res.json()["detail"] == "orario_non_disponibile"
    assert db.query(Booking).count() == 0


def test_un_ora_oltre_l_orizzonte_viene_rifiutata(client, db, monkeypatch):
    # Con l'orizzonte vero (14 giorni da oggi) il 2030 è fuori: il sito
    # non lo offrirebbe, e una richiesta diretta non deve ottenerlo.
    monkeypatch.setattr(disponibilita_service, "fine_orizzonte", fine_orizzonte_vera)
    apri_ore(db, LUNEDI_15)

    res = prenota(client, utente_db(db), start_time=iso(LUNEDI_15))

    assert res.status_code == 400
    assert db.query(Booking).count() == 0


def test_la_prenotazione_con_google_irraggiungibile_e_un_503(client, db, monkeypatch):
    apri_ore(db, LUNEDI_15)
    google_irraggiungibile(monkeypatch)

    res = prenota(client, utente_db(db), start_time=iso(LUNEDI_15))

    assert res.status_code == 503
    assert db.query(Booking).count() == 0


def test_un_orario_senza_fuso_viene_respinto(client, db):
    apri_ore(db, LUNEDI_15)

    res = prenota(client, utente_db(db), start_time=LUNEDI_15.isoformat())

    assert res.status_code == 422


def test_un_orario_fuori_dal_calendario_viene_respinto(client, db):
    """Voce 49, pezzo 9.1: l'anno 1 con un'ora di fuso cade, in UTC, prima
    del primo giorno che Python sa rappresentare. La conversione sollevava
    OverflowError, che Pydantic non traduce in 422: era un 500."""
    res = prenota(client, utente_db(db), start_time="0001-01-01T00:00:00+01:00")

    assert res.status_code == 422


def test_senza_orario_la_prenotazione_viene_respinta(client, db):
    apri_ore(db, LUNEDI_15)

    assert prenota(client, utente_db(db)).status_code == 422


def test_la_prenotazione_non_espone_piu_gli_slot(client, db):
    apri_ore(db, LUNEDI_15)

    res = prenota(client, utente_db(db), start_time=iso(LUNEDI_15))

    assert res.status_code == 200, res.text
    assert "slot_id" not in res.json()
    assert "slot_id_secondario" not in res.json()


# ─── pagine vecchie: dal 4.6b nessun ponte ────────────────────

def test_una_pagina_vecchia_che_prenota_per_slot_riceve_un_errore_e_non_prenota(client, db):
    # Le pagine rimaste nella cache dei browser (voce 46, chiusa nel pezzo
    # 5.0) mandano uno slot e nessun orario. Dal 4.6b il server non conosce
    # più gli slot: il campo si ignora, manca l'orario e la richiesta riceve
    # un 422. Un errore visibile e innocuo: nessuna ora venduta, nessuna
    # email, e una nuova visita al sito carica la pagina di oggi.
    apri_ore(db, LUNEDI_15)

    res = prenota(client, utente_db(db), slot_id=1)

    assert res.status_code == 422
    assert db.query(Booking).count() == 0


# ─── orizzonte e regole ───────────────────────────────────────

def test_l_orizzonte_e_la_fine_del_quattordicesimo_giorno_italiano(monkeypatch):
    # Voce 63: una finestra scorrevole di 14 giorni, non più la fine del mese.
    # Il confine è la mezzanotte italiana dopo il giorno oggi+14, in UTC:
    # 23:00 d'inverno, 22:00 d'estate.
    casi = [
        # Sabato 21 novembre: si vende fino a tutto sabato 5 dicembre, anche
        # a cavallo del mese.
        (datetime(2026, 11, 21, 10, 0), datetime(2026, 12, 5, 23, 0)),
        (datetime(2026, 7, 10, 10, 0), datetime(2026, 7, 24, 22, 0)),
        # Cambio d'anno.
        (datetime(2026, 12, 25, 10, 0), datetime(2027, 1, 8, 23, 0)),
        # 23:30 UTC del 31 dicembre è già il primo gennaio a Roma: i 14 giorni
        # si contano dal primo gennaio.
        (datetime(2026, 12, 31, 23, 30), datetime(2027, 1, 15, 23, 0)),
        # Il 28 marzo 2027 inizia l'ora legale: oggi è inverno, il confine è
        # d'estate, quindi la mezzanotte italiana cade alle 22:00 UTC.
        (datetime(2027, 3, 20, 10, 0), datetime(2027, 4, 3, 22, 0)),
    ]
    for adesso, atteso in casi:
        monkeypatch.setattr(disponibilita_service, "ora_utc_naive", lambda adesso=adesso: adesso)
        assert fine_orizzonte_vera() == atteso, adesso


def test_l_ultimo_giorno_della_finestra_si_vende_il_successivo_no(db, monkeypatch):
    # Adesso: sabato 21 novembre 2026, 11:00 italiane. Il quattordicesimo
    # giorno è sabato 5 dicembre, il quindicesimo domenica 6.
    monkeypatch.setattr(disponibilita_service, "ora_utc_naive", lambda: datetime(2026, 11, 21, 10, 0))
    monkeypatch.setattr(disponibilita_service, "fine_orizzonte", fine_orizzonte_vera)
    ultimo = rome_naive_utc(2026, 12, 5, 15)
    fuori = rome_naive_utc(2026, 12, 6, 15)
    apri_ore(db, ultimo)
    apri_ore(db, fuori)

    assert disponibilita_service.ora_prenotabile(db, ultimo, 1) is True
    assert disponibilita_service.ora_prenotabile(db, fuori, 1) is False


def test_una_regola_alle_15_30_viene_rifiutata(client):
    # La guardia sulle ore vendute confronta inizi esatti: una regola a ore
    # piene garantisce che due sessioni sovrapposte abbiano lo stesso inizio.
    res = client.post("/admin/disponibilita/regole", headers=admin_headers(), json={
        "giorno_settimana": 0, "ora_inizio": "15:30", "ora_fine": "19:30", "durata_slot_ore": 1
    })

    assert res.status_code == 422
