# Copre lo spostamento di una prenotazione dal pannello (voce 79). Per ora il
# primo pezzo, 79a: le ore verso cui il coach può spostare una sessione, cioè
# calcola_disponibilita con `spostando` in backend/services/disponibilita_service.py
# e GET /admin/prenotazioni/{id}/orari-liberi in backend/routers/admin/bookings.py,
# con i "perché" nei commenti lì.
#
# Le regole sono quelle del sito (decisione del 23/12), con due differenze: la
# sessione che si sposta non occupa le sue ore, né nel database né con il suo
# evento Google, e una sessione da 2 ore può partire a ogni ora (scelta A del
# 23/12: il caso 18-20 spostato alle 19-21 è frequente).
#
# Il 16/07/2030 è un martedì d'estate: le 18:00 italiane sono le 16:00 UTC.
# La regola dei test è il martedì 18-22.

from datetime import date, datetime, time

import pytest

from backend.models.booking import Booking
from backend.models.ora_prenotata import OraPrenotata
from backend.models.availability_rule import AvailabilityRule
from backend.models.users import User
from backend.services import disponibilita_service
from backend.services.calendar_service import CalendarioNonRaggiungibile
from backend.services.disponibilita_service import calcola_disponibilita, ora_prenotabile
from conftest import admin_headers

MARTEDI = date(2030, 7, 16)
INIZIO_GIORNO = datetime(2030, 7, 16, 0, 0)
FINE_GIORNO = datetime(2030, 7, 17, 0, 0)


def utc(ora):
    """Ora italiana estiva del martedì dei test, in UTC naive (-2 ore)."""
    return datetime.combine(MARTEDI, time(ora - 2))


@pytest.fixture(autouse=True)
def google(monkeypatch):
    """Agenda Google decisa dal test, filtrata sulla finestra come il Google vero
    (vedi la fixture omonima di test_disponibilita.py)."""
    impegni = []
    monkeypatch.setattr(disponibilita_service, "leggi_eventi_calendario",
                        lambda da, a: [(i, f) for i, f in impegni if i < a and f > da])
    return impegni


@pytest.fixture
def adesso_lunedi(monkeypatch):
    """"Adesso" è il giorno prima dei test e l'orizzonte finisce col martedì.

    Senza, l'elenco degli orari andrebbe da oggi alla fine dell'orizzonte
    aperto dei test (conftest.py, anno 2100): ogni martedì fino ad allora."""
    monkeypatch.setattr(disponibilita_service, "ora_utc_naive", lambda: datetime(2030, 7, 15, 12, 0))
    monkeypatch.setattr(disponibilita_service, "fine_orizzonte", lambda: FINE_GIORNO)


def _regola_martedi_18_22(db):
    db.add(AvailabilityRule(giorno_settimana=1, ora_inizio=time(18), ora_fine=time(22), durata_slot_ore=1))
    db.commit()


def _cliente(db, n=1):
    utente = User(nome=f"Cliente {n}", email=f"sposta{n}@example.com", discord_id=f"sposta-{n}",
                  discord_tag=f"cliente#{n:04d}")
    db.add(utente)
    db.commit()
    return utente


def _prenotazione(db, inizio_roma=18, durata=2, stato="confirmed", n=1):
    """Prenotazione del martedì all'ora italiana indicata, con le sue ore vendute."""
    utente = db.query(User).filter(User.email == f"sposta{n}@example.com").first() or _cliente(db, n)
    prenotazione = Booking(user_id=utente.id, start_time=utc(inizio_roma), duration_hours=durata,
                           price_cents=2000 * durata, service_type="vod_review", status=stato)
    db.add(prenotazione)
    db.commit()
    if stato != "cancelled":
        db.add_all([OraPrenotata(inizio=utc(inizio_roma + h), booking_id=prenotazione.id) for h in range(durata)])
        db.commit()
    return prenotazione


def _orari(client, prenotazione_id, headers=None):
    return client.get(f"/admin/prenotazioni/{prenotazione_id}/orari-liberi",
                      headers=admin_headers() if headers is None else headers)


# ─── IL CALCOLO ──────────────────────────────────────────────

def test_spostando_una_sessione_da_due_ore_la_si_puo_far_partire_un_ora_dopo(db):
    """Il caso dell'utente: 18-20 deve poter diventare 19-21."""
    _regola_martedi_18_22(db)
    sessione = _prenotazione(db, 18)

    # Il sito non cambia: partenze ogni 2 ore (18 e 20), e le 18 sono della sessione.
    assert calcola_disponibilita(db, INIZIO_GIORNO, FINE_GIORNO)[2] == [utc(20)]
    # Spostandola, la sessione non occupa le sue ore e si parte a ogni ora.
    assert calcola_disponibilita(db, INIZIO_GIORNO, FINE_GIORNO, spostando=sessione)[2] == [
        utc(18), utc(19), utc(20)
    ]
    assert ora_prenotabile(db, utc(19), 2, spostando=sessione) is True
    assert ora_prenotabile(db, utc(19), 2) is False


def test_spostando_il_suo_evento_google_non_occupa_le_sue_ore(db, google):
    """Il sito crea l'evento con lo stesso orario della prenotazione: senza
    toglierlo, le 19-20 resterebbero occupate dalla sessione stessa."""
    _regola_martedi_18_22(db)
    sessione = _prenotazione(db, 18)
    google.append((utc(18), utc(20)))

    assert calcola_disponibilita(db, INIZIO_GIORNO, FINE_GIORNO, spostando=sessione)[2] == [
        utc(18), utc(19), utc(20)
    ]


def test_un_impegno_personale_con_lo_stesso_orario_della_sessione_continua_a_bloccare(db, google):
    """Si toglie un solo impegno con l'orario della sessione, il suo evento:
    un secondo impegno identico è del coach, e resta."""
    _regola_martedi_18_22(db)
    sessione = _prenotazione(db, 18)
    google.extend([(utc(18), utc(20)), (utc(18), utc(20))])

    assert calcola_disponibilita(db, INIZIO_GIORNO, FINE_GIORNO, spostando=sessione)[2] == [utc(20)]


def test_spostando_le_altre_prenotazioni_e_gli_impegni_continuano_a_bloccare(db, google):
    """Si libera solo la prenotazione che si sposta, riconosciuta dal suo id:
    l'altra sessione è dello stesso cliente, che può averne due attive."""
    _regola_martedi_18_22(db)
    sessione = _prenotazione(db, 18)
    _prenotazione(db, 21, durata=1)            # un'altra sessione dello stesso cliente alle 21
    google.append((utc(18), utc(19)))          # un impegno del coach alle 18

    # 18-20 tocca l'impegno, 20-22 l'altra prenotazione: resta 19-21.
    assert calcola_disponibilita(db, INIZIO_GIORNO, FINE_GIORNO, spostando=sessione)[2] == [utc(19)]


def test_una_sessione_da_un_ora_si_sposta_alle_ore_da_un_ora(db, adesso_lunedi, client):
    _regola_martedi_18_22(db)
    sessione = _prenotazione(db, 19, durata=1)

    res = _orari(client, sessione.id)

    assert res.status_code == 200, res.text
    assert [o["ora"] for o in res.json()["orari"]] == ["18:00", "20:00", "21:00"]


# ─── L'ELENCO PER IL PANNELLO ────────────────────────────────

def test_il_pannello_riceve_gli_orari_in_ora_italiana_e_in_utc_esplicito(db, adesso_lunedi, client):
    """L'ora attuale della sessione non compare: spostarla lì non cambierebbe nulla.
    `inizio` è l'orario da rimandare al server, con l'offset; data e ora sono
    quelle da mostrare, in ora di Roma come il resto del pannello."""
    _regola_martedi_18_22(db)
    sessione = _prenotazione(db, 18)

    res = _orari(client, sessione.id)

    assert res.status_code == 200, res.text
    assert res.json() == {"orari": [
        {"inizio": "2030-07-16T17:00:00+00:00", "data": "16/07/2030", "ora": "19:00"},
        {"inizio": "2030-07-16T18:00:00+00:00", "data": "16/07/2030", "ora": "20:00"},
    ]}


def test_l_elenco_si_ferma_all_orizzonte_del_sito(db, adesso_lunedi, client, monkeypatch):
    _regola_martedi_18_22(db)
    sessione = _prenotazione(db, 18)
    monkeypatch.setattr(disponibilita_service, "fine_orizzonte", lambda: utc(20))

    assert [o["ora"] for o in _orari(client, sessione.id).json()["orari"]] == ["19:00"]


@pytest.mark.parametrize("stato, parola", [("cancelled", "cancellata"), ("no_show", "segnata come no-show")])
def test_si_spostano_solo_le_prenotazioni_confermate(db, adesso_lunedi, client, stato, parola):
    _regola_martedi_18_22(db)
    sessione = _prenotazione(db, 18, stato=stato)

    res = _orari(client, sessione.id)

    assert res.status_code == 409
    assert res.json()["detail"] == f"La prenotazione è {parola}: si spostano solo quelle confermate."


def test_una_sessione_gia_iniziata_non_si_sposta(db, client):
    sessione = _prenotazione(db, 18)
    db.query(Booking).filter(Booking.id == sessione.id).update({Booking.start_time: datetime(2020, 1, 7, 12, 0)})
    db.commit()

    res = _orari(client, sessione.id)

    assert res.status_code == 409
    assert res.json()["detail"] == "La sessione è già iniziata: si spostano solo le sessioni future."


def test_prenotazione_inesistente(client):
    assert _orari(client, 999999).status_code == 404


def test_senza_login_niente_orari(db, client):
    sessione = _prenotazione(db, 18)
    assert _orari(client, sessione.id, headers={}).status_code == 401


def test_con_google_irraggiungibile_nessun_orario(db, adesso_lunedi, client, monkeypatch):
    """Come per il sito: un'agenda letta come vuota offrirebbe ore occupate."""
    _regola_martedi_18_22(db)
    sessione = _prenotazione(db, 18)

    def esplode(da, a):
        raise CalendarioNonRaggiungibile()
    monkeypatch.setattr(disponibilita_service, "leggi_eventi_calendario", esplode)

    res = _orari(client, sessione.id)

    assert res.status_code == 503
    assert res.json()["detail"] == "Google Calendar non raggiungibile"
