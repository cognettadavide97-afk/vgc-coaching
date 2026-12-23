# Copre lo spostamento di una prenotazione dal pannello (voce 79): le ore verso
# cui il coach può spostare una sessione (79a: calcola_disponibilita con
# `spostando` in backend/services/disponibilita_service.py e GET
# /admin/prenotazioni/{id}/orari-liberi) e lo spostamento vero (79b: POST
# /admin/prenotazioni/{id}/sposta), in backend/routers/admin/bookings.py, con i
# "perché" nei commenti lì.
#
# Le regole sono quelle del sito (decisione del 23/12), con due differenze: la
# sessione che si sposta non occupa le sue ore, né nel database né con il suo
# evento Google, e una sessione da 2 ore può partire a ogni ora (scelta A del
# 23/12: il caso 18-20 spostato alle 19-21 è frequente).
#
# Il 16/07/2030 è un martedì d'estate: le 18:00 italiane sono le 16:00 UTC.
# La regola dei test è il martedì 18-22.

from datetime import date, datetime, time, timezone

import pytest
from sqlalchemy import event

import backend.routers.admin.bookings as bookings_router
from backend.models.booking import Booking
from backend.models.ora_prenotata import OraPrenotata
from backend.models.availability_rule import AvailabilityRule
from backend.models.package import Package
from backend.models.users import User
from backend.services import disponibilita_service
from backend.services.calendar_service import CalendarioNonRaggiungibile
from backend.services.disponibilita_service import calcola_disponibilita, ora_prenotabile
from conftest import TEST_ENGINE, admin_headers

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


# ─── LO SPOSTAMENTO (79b) ────────────────────────────────────

def _sposta(client, prenotazione_id, corpo, headers=None):
    return client.post(f"/admin/prenotazioni/{prenotazione_id}/sposta",
                       headers=admin_headers() if headers is None else headers, json=corpo)


def _alle(ora):
    """Il corpo della richiesta: l'ora italiana del martedì, in UTC con l'offset, come la dà l'elenco."""
    return {"start_time": utc(ora).replace(tzinfo=timezone.utc).isoformat()}


def _riga(db, prenotazione_id):
    """(inizio, stato, promemoria inviato, prezzo, pacchetto) della prenotazione e le sue ore vendute.

    La sessione dei test ha già letto le righe: senza expire_all
    restituirebbe i valori di prima dell'endpoint."""
    db.expire_all()
    b = db.get(Booking, prenotazione_id)
    ore = sorted(o.inizio for o in db.query(OraPrenotata).filter(OraPrenotata.booking_id == prenotazione_id))
    return (b.start_time, b.status, b.reminder_sent, b.price_cents, b.package_id), ore


def _sql(dt):
    """Un orario nel formato in cui SQLAlchemy lo scrive su SQLite: con un
    formato diverso l'uguaglianza delle query non troverebbe la riga."""
    return dt.strftime("%Y-%m-%d %H:%M:%S.%f")


def _con_intruso(prima_di, istruzioni, azione):
    """Esegue le `istruzioni` subito prima della prima istruzione che comincia
    con `prima_di`, poi restituisce il risultato di `azione` (vedi l'omonima
    di test_conversione.py). Su SQLite la connessione è una sola: l'intruso
    scrive nella stessa transazione dell'endpoint, e il suo rollback toglie
    anche quelle scritture. Il test prova che l'endpoint si ferma; gli incroci
    veri, con due transazioni, si provano sul MySQL locale."""
    scattato = []

    def intruso(conn, cursor, statement, parameters, context, executemany):
        if not scattato and statement.lstrip().upper().startswith(prima_di):
            scattato.append(True)
            altro = conn.connection.cursor()
            for sql in istruzioni:
                altro.execute(sql)
            altro.close()

    event.listen(TEST_ENGINE, "before_cursor_execute", intruso)
    try:
        res = azione()
    finally:
        event.remove(TEST_ENGINE, "before_cursor_execute", intruso)
    assert scattato, "l'intruso non è scattato: il test non prova nulla"
    return res


def _scritture_durante(azione):
    """Esegue `azione` e restituisce (risultato, istruzioni di scrittura mandate
    dall'app, in maiuscolo). Le istruzioni dell'intruso non ci sono: usa il
    cursore grezzo, che non passa dagli eventi di SQLAlchemy."""
    scritture = []

    def annota(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith(("DELETE", "UPDATE", "INSERT")):
            scritture.append(" ".join(statement.split()).upper())

    event.listen(TEST_ENGINE, "before_cursor_execute", annota)
    try:
        return azione(), scritture
    finally:
        event.remove(TEST_ENGINE, "before_cursor_execute", annota)


CAMBIATA = "La prenotazione è cambiata nel frattempo (cancellata, spostata o iniziata): ricarica la lista."


def test_una_sessione_18_20_si_sposta_alle_19_21(db, client):
    """Il caso dell'utente. L'ora 19-20 sta sia fra le ore vecchie sia fra le
    nuove: si toglie e si rimette nella stessa transazione. Il promemoria
    riparte per l'ora nuova; prezzo e pacchetto non cambiano."""
    _regola_martedi_18_22(db)
    sessione = _prenotazione(db, 18)
    db.query(Booking).filter(Booking.id == sessione.id).update({Booking.reminder_sent: True})
    db.commit()

    res = _sposta(client, sessione.id, _alle(19))

    assert res.status_code == 200, res.text
    assert res.json() == {"message": "Sessione spostata al 16/07/2030 alle 19:00."}
    assert _riga(db, sessione.id) == ((utc(19), "confirmed", False, 4000, None), [utc(19), utc(20)])


def test_le_ore_lasciate_tornano_in_vendita(db, client):
    _regola_martedi_18_22(db)
    sessione = _prenotazione(db, 18)

    assert _sposta(client, sessione.id, _alle(20)).status_code == 200

    assert _riga(db, sessione.id)[1] == [utc(20), utc(21)]
    assert calcola_disponibilita(db, INIZIO_GIORNO, FINE_GIORNO)[2] == [utc(18)]


def test_una_sessione_del_pacchetto_resta_del_pacchetto(db, client):
    _regola_martedi_18_22(db)
    cliente = _cliente(db)
    pacchetto = Package(user_id=cliente.id, tipo="team", sessioni_totali=4, sessioni_usate=1,
                        durata_sessione_ore=2, prezzo_cents=13000)
    db.add(pacchetto)
    db.commit()
    sessione = _prenotazione(db, 18)
    db.query(Booking).filter(Booking.id == sessione.id).update({Booking.package_id: pacchetto.id,
                                                                Booking.price_cents: 0})
    db.commit()
    pacchetto_id = pacchetto.id

    assert _sposta(client, sessione.id, _alle(20)).status_code == 200

    assert _riga(db, sessione.id)[0] == (utc(20), "confirmed", False, 0, pacchetto_id)
    assert db.get(Package, pacchetto_id).sessioni_usate == 1


def test_spostare_alla_stessa_ora_non_ha_senso(db, client):
    _regola_martedi_18_22(db)
    sessione = _prenotazione(db, 18)

    res = _sposta(client, sessione.id, _alle(18))

    assert res.status_code == 400
    assert res.json()["detail"] == "La sessione è già a quell'ora."


@pytest.mark.parametrize("ora", [17, 20])
def test_un_ora_non_in_vendita_non_sposta_nulla(db, client, ora):
    """Le 17 sono fuori dagli orari; 20-22 tocca un'altra sessione alle 21."""
    _regola_martedi_18_22(db)
    sessione = _prenotazione(db, 18)
    _prenotazione(db, 21, durata=1, n=2)

    res = _sposta(client, sessione.id, _alle(ora))

    assert res.status_code == 409
    assert res.json()["detail"] == "L'orario non è più disponibile: ricarica gli orari."
    assert _riga(db, sessione.id) == ((utc(18), "confirmed", False, 4000, None), [utc(18), utc(19)])


def test_con_google_irraggiungibile_non_si_sposta(db, client, monkeypatch):
    _regola_martedi_18_22(db)
    sessione = _prenotazione(db, 18)

    def esplode(da, a):
        raise CalendarioNonRaggiungibile()
    monkeypatch.setattr(disponibilita_service, "leggi_eventi_calendario", esplode)

    res = _sposta(client, sessione.id, _alle(19))

    assert res.status_code == 503
    assert res.json()["detail"] == "Google Calendar non raggiungibile"
    assert _riga(db, sessione.id)[0][0] == utc(18)


@pytest.mark.parametrize("stato, parola", [("cancelled", "cancellata"), ("no_show", "segnata come no-show")])
def test_si_sposta_solo_una_prenotazione_confermata(db, client, stato, parola):
    _regola_martedi_18_22(db)
    sessione = _prenotazione(db, 18, stato=stato)

    res = _sposta(client, sessione.id, _alle(20))

    assert res.status_code == 409
    assert res.json()["detail"] == f"La prenotazione è {parola}: si spostano solo quelle confermate."


def test_una_prenotazione_inesistente_non_si_sposta(client):
    assert _sposta(client, 999999, _alle(20)).status_code == 404


def test_senza_login_non_si_sposta(db, client):
    sessione = _prenotazione(db, 18)
    assert _sposta(client, sessione.id, _alle(20), headers={}).status_code == 401


@pytest.mark.parametrize("corpo", [
    {},
    {"start_time": "2030-07-16T18:00:00"},              # senza fuso: ora italiana o UTC?
    {"start_time": "0001-01-01T00:00:00+01:00"},       # fuori dagli anni rappresentabili (voce 49)
    {"start_time": "domani"},
])
def test_un_orario_malformato_e_un_422(db, client, corpo):
    sessione = _prenotazione(db, 18)
    assert _sposta(client, sessione.id, corpo).status_code == 422


def test_una_cancellazione_arrivata_nel_frattempo_ferma_lo_spostamento(db, client):
    """La cancellazione salvata dopo i controlli ha già tolto le ore: la
    DELETE delle ore vecchie non le trova, e lo spostamento si ferma prima
    di toccare la prenotazione."""
    _regola_martedi_18_22(db)
    sessione = _prenotazione(db, 18)
    sid = sessione.id

    res, scritture = _scritture_durante(lambda: _con_intruso("DELETE FROM ORE_PRENOTATE", [
        f"UPDATE bookings SET status = 'cancelled' WHERE id = {sid}",
        f"DELETE FROM ore_prenotate WHERE booking_id = {sid}",
    ], lambda: _sposta(client, sid, _alle(20))))

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == CAMBIATA
    # Fermato dal conteggio delle ore tolte, prima dell'UPDATE della prenotazione.
    assert not any(s.startswith("UPDATE BOOKINGS") for s in scritture)
    assert _riga(db, sid) == ((utc(18), "confirmed", False, 4000, None), [utc(18), utc(19)])


def test_un_altro_spostamento_arrivato_nel_frattempo_ferma_il_secondo(db, client):
    """Il doppio clic, o due schede: il primo spostamento ha già portato le ore
    alle 20, e la DELETE delle ore vecchie del secondo non trova nulla."""
    _regola_martedi_18_22(db)
    sessione = _prenotazione(db, 18)
    sid = sessione.id

    res, scritture = _scritture_durante(lambda: _con_intruso("DELETE FROM ORE_PRENOTATE", [
        f"UPDATE bookings SET start_time = '{_sql(utc(20))}' WHERE id = {sid}",
        f"DELETE FROM ore_prenotate WHERE booking_id = {sid}",
        f"INSERT INTO ore_prenotate (inizio, booking_id) VALUES ('{_sql(utc(20))}', {sid}), ('{_sql(utc(21))}', {sid})",
    ], lambda: _sposta(client, sid, _alle(19))))

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == CAMBIATA
    assert not any(s.startswith("UPDATE BOOKINGS") for s in scritture)


def test_uno_spostamento_sovrapposto_arrivato_nel_frattempo_ferma_il_secondo(db, client):
    """Da un'altra scheda la sessione è già passata dalle 18-20 alle 19-21: delle
    ore vecchie resta solo la 19, e la DELETE ne toglie una su due. Basta questo
    a fermare lo spostamento prima della prenotazione: le ore vecchie devono
    esserci tutte, non almeno una. L'orario ancora quello letto, nell'UPDATE,
    resta come seconda guardia."""
    _regola_martedi_18_22(db)
    sessione = _prenotazione(db, 18)
    sid = sessione.id

    res, scritture = _scritture_durante(lambda: _con_intruso("DELETE FROM ORE_PRENOTATE", [
        f"UPDATE bookings SET start_time = '{_sql(utc(19))}' WHERE id = {sid}",
        f"DELETE FROM ore_prenotate WHERE inizio = '{_sql(utc(18))}'",
        f"INSERT INTO ore_prenotate (inizio, booking_id) VALUES ('{_sql(utc(20))}', {sid})",
    ], lambda: _sposta(client, sid, _alle(20))))

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == CAMBIATA
    assert not any(s.startswith("UPDATE BOOKINGS") for s in scritture)


def test_una_prenotazione_cambiata_dopo_aver_tolto_le_ore_le_rimette(db, client):
    """Il no-show segnato nel frattempo non toglie le ore, quindi la DELETE le
    trova; è l'UPDATE della prenotazione a fermarsi, e il rollback rimette le
    ore vecchie."""
    _regola_martedi_18_22(db)
    sessione = _prenotazione(db, 18)
    sid = sessione.id

    res = _con_intruso("UPDATE BOOKINGS", [f"UPDATE bookings SET status = 'no_show' WHERE id = {sid}"],
                       lambda: _sposta(client, sid, _alle(20)))

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == CAMBIATA
    assert _riga(db, sid) == ((utc(18), "confirmed", False, 4000, None), [utc(18), utc(19)])


def test_una_sessione_iniziata_nel_frattempo_non_si_sposta(db, client, monkeypatch):
    """Il controllo iniziale la vede futura, la condizione dell'UPDATE no: è la
    seconda a decidere (la condizione su start_time > adesso). L'orologio del
    router dice il 15/07 fino alla prima scrittura e il 17/07 da lì in poi,
    qualunque sia il numero delle sue letture."""
    _regola_martedi_18_22(db)
    sessione = _prenotazione(db, 18)
    scritture_iniziate = []

    def segna(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("DELETE FROM ORE_PRENOTATE"):
            scritture_iniziate.append(True)

    monkeypatch.setattr(bookings_router, "ora_utc_naive",
                        lambda: datetime(2030, 7, 17) if scritture_iniziate else datetime(2030, 7, 15))
    event.listen(TEST_ENGINE, "before_cursor_execute", segna)
    try:
        res = _sposta(client, sessione.id, _alle(20))
    finally:
        event.remove(TEST_ENGINE, "before_cursor_execute", segna)

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == CAMBIATA
    assert _riga(db, sessione.id)[0][0] == utc(18)


def test_un_ora_presa_nel_frattempo_ferma_lo_spostamento(db, client):
    """Un cliente prenota le 20 fra il controllo e la scrittura: la chiave
    primaria di ore_prenotate rifiuta la seconda riga con la stessa ora, e il
    rollback rimette tutto com'era."""
    _regola_martedi_18_22(db)
    sessione = _prenotazione(db, 18)
    altra = _prenotazione(db, 18, stato="cancelled", n=2)  # serve solo il suo id, per la chiave esterna
    sid, aid = sessione.id, altra.id

    res = _con_intruso("INSERT INTO ORE_PRENOTATE",
                       [f"INSERT INTO ore_prenotate (inizio, booking_id) VALUES ('{_sql(utc(20))}', {aid})"],
                       lambda: _sposta(client, sid, _alle(19)))

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == "L'orario è stato appena preso: scegline un altro."
    assert _riga(db, sid) == ((utc(18), "confirmed", False, 4000, None), [utc(18), utc(19)])


def test_l_ordine_delle_scritture_e_quello_delle_cancellazioni(db, client):
    """Su SQLite ogni ordine che toglie le ore vecchie prima di scrivere le nuove
    funziona: il rischio (deadlock 1213, gap lock) esiste solo su MySQL, ed è
    provato lì. Questo test ferma chi cambia l'ordine senza saperlo (CLAUDE.md,
    NON TOCCARE): prima le ore vecchie per chiave primaria, poi la prenotazione,
    poi le ore nuove."""
    _regola_martedi_18_22(db)
    sessione = _prenotazione(db, 18)
    scritture = []

    def annota(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith(("DELETE", "UPDATE", "INSERT")):
            scritture.append(" ".join(statement.split()))

    event.listen(TEST_ENGINE, "before_cursor_execute", annota)
    try:
        assert _sposta(client, sessione.id, _alle(19)).status_code == 200
    finally:
        event.remove(TEST_ENGINE, "before_cursor_execute", annota)

    assert [s.split(" WHERE")[0].split(" (")[0] for s in scritture] == [
        "DELETE FROM ore_prenotate", "UPDATE bookings SET start_time=?, reminder_sent=?", "INSERT INTO ore_prenotate"
    ]
    assert "ore_prenotate.inizio IN" in scritture[0]
