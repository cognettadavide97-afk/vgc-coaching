# Copre il cuore del progetto: create_booking in backend/routers/booking.py
# (vedi i commenti lì per il "perché" della logica) e la cancellazione
# self-service. Vedi tests/conftest.py per come sono preparati client/db e
# perché le integrazioni esterne sono finte in tutti questi test.

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import event

import backend.routers.booking as booking_router
import backend.services.calendar_service as calendar_service
from backend.models.booking import Booking
from backend.models.package import Package
from backend.models.users import User
from backend.schemas.users import NomeCliente
from conftest import TEST_ENGINE, TestingSessionLocal, admin_headers, apri_ore, iso, studente_cookies

ROME_TZ = ZoneInfo("Europe/Rome")


def rome_naive_utc(anno, mese, giorno, ora):
    """Costruisce un datetime naive-UTC (come salvato nel DB, vedi CLAUDE.md, Orari)
    a partire da un orario espresso in ora ITALIANA — serve per testare
    ORE_INIZIO_VALIDE_2H in backend/routers/booking.py, che ragiona in ora
    italiana, senza dover calcolare a mano l'offset UTC+1/+2 di ogni data."""
    return datetime(anno, mese, giorno, ora, tzinfo=ROME_TZ).astimezone(ZoneInfo("UTC")).replace(tzinfo=None)


def crea_utente(client, email="cliente@example.com"):
    """Cliente già registrato, come dopo il primo login Discord.

    Fino al pezzo 8.3 nasceva da POST /users/, l'endpoint pubblico che il
    sito chiamava prima di prenotare come ospite; dal login obbligatorio
    (decisione P3) non esiste più, e i clienti che prenotano nascono dal
    callback di Discord (tests/test_discord_auth.py). Qui si scrive la riga
    direttamente, con la sessione dei test: è lo stesso database che vede
    l'applicazione. `client` resta nella firma per non cambiare le
    chiamate. Restituisce id ed email, che servono a studente_cookies.
    """
    with TestingSessionLocal() as sessione:
        utente = User(nome="Cliente Test", email=email, categoria="senior",
                      discord_tag="clientetest")
        sessione.add(utente)
        sessione.commit()
        return {"id": utente.id, "email": utente.email}


# Punto di partenza fisso per tutti gli orari di test: un lunedì alle 15:00
# ora italiana, ben nel futuro — non importa la data esatta, solo che sia
# sempre dopo "adesso" (i controlli di create_booking/cancella si basano su
# datetime.now()) e che le ore successive siano libere per i test sulle
# sessioni da 2 ore. Le ore diventano prenotabili con apri_ore (conftest.py),
# che crea la regola settimanale che le prevede: dal pezzo 4.4 le ore in
# vendita si calcolano dalle regole (services/disponibilita_service.py).
INIZIO = rome_naive_utc(2030, 1, 7, 15)


def prenota(client, utente, inizio, durata=1):
    return client.post("/bookings/", cookies=studente_cookies(utente["id"], utente["email"]), json={
        "start_time": iso(inizio),
        "duration_hours": durata,
        "service_type": "vod_review"
    })


def test_prenotazione_1_ora(client, db):
    utente = crea_utente(client)
    apri_ore(db, INIZIO)

    res = prenota(client, utente, INIZIO)

    assert res.status_code == 200, res.text
    prenotazione = res.json()
    assert prenotazione["price_cents"] == 2000  # 20€/ora, vedi TABELLA_PREZZI in listino_service.py
    assert prenotazione["status"] == "confirmed"
    assert db.query(Booking).one().start_time == INIZIO


def test_prenotazione_nel_passato_viene_rifiutata(client, db):
    # Una regola prevede quell'ora ogni settimana, anche nelle settimane già
    # passate: senza il controllo in create_booking una richiesta diretta
    # confermerebbe una sessione impossibile.
    utente = crea_utente(client)
    passato = rome_naive_utc(2020, 1, 6, 15)
    apri_ore(db, passato)

    res = prenota(client, utente, passato)

    assert res.status_code == 400
    assert res.json()["detail"] == "orario_passato"


def test_prenotazione_2_ore_occupa_due_ore_consecutive(client, db):
    utente = crea_utente(client)
    apri_ore(db, INIZIO, ore=2)

    res = prenota(client, utente, INIZIO, durata=2)

    assert res.status_code == 200, res.text
    assert res.json()["price_cents"] == 4000


def test_prenotazione_2_ore_alle_17_con_la_regola_15_19(client, db):
    utente = crea_utente(client)
    apri_ore(db, rome_naive_utc(2030, 1, 7, 15), ore=4)

    res = prenota(client, utente, rome_naive_utc(2030, 1, 7, 17), durata=2)

    assert res.status_code == 200, res.text


def test_prenotazione_2_ore_alle_16_con_la_regola_15_19_e_rifiutata(client, db):
    # Le sessioni da 2 ore partono ogni 2 ore dall'inizio della regola: con
    # 15-19 alle 15 e alle 17, mai alle 16, che lascerebbe isolate le ore ai
    # lati (vedi calcola_disponibilita). Anche se le 16 e le 17 sono libere,
    # il backend deve rifiutare la richiesta.
    utente = crea_utente(client)
    apri_ore(db, rome_naive_utc(2030, 1, 7, 15), ore=4)

    res = prenota(client, utente, rome_naive_utc(2030, 1, 7, 16), durata=2)

    assert res.status_code == 400
    assert db.query(Booking).count() == 0


def test_prenotazione_2_ore_fallisce_se_l_ora_successiva_non_e_in_vendita(client, db):
    utente = crea_utente(client)
    # La regola ha un'ora sola: non esiste l'ora successiva.
    apri_ore(db, INIZIO)

    res = prenota(client, utente, INIZIO, durata=2)

    assert res.status_code == 400
    assert db.query(Booking).count() == 0


def test_prenotazione_2_ore_fallisce_se_l_ora_successiva_e_gia_presa(client, db):
    utente = crea_utente(client)
    altro = crea_utente(client, email="altro@example.com")
    apri_ore(db, INIZIO, ore=2)
    assert prenota(client, altro, INIZIO + timedelta(hours=1)).status_code == 200

    res = prenota(client, utente, INIZIO, durata=2)

    assert res.status_code == 400
    assert db.query(Booking).count() == 1


def test_ora_gia_presa_viene_rifiutata(client, db):
    utente = crea_utente(client)
    altro = crea_utente(client, email="altro@example.com")
    apri_ore(db, INIZIO)
    assert prenota(client, altro, INIZIO).status_code == 200

    res = prenota(client, utente, INIZIO)

    assert res.status_code == 400
    assert res.json()["detail"] == "orario_non_disponibile"


def test_l_id_e_l_email_di_un_altro_nel_corpo_non_contano(client, db):
    """
    L'IDOR su booking.user_id (ANALISI_2026-08-31.md, Area
    Sicurezza/Backend): mandare il numero di un altro cliente (una chiave
    sequenziale, facile da indovinare) per prenotare a suo nome. Fino al
    pezzo 8.3 lo fermava, per gli ospiti, il confronto con l'email; dal
    login obbligatorio il corpo non dice più chi prenota. Un attaccante
    loggato con il proprio Discord che scrive numero ed email della vittima
    prenota per sé: la vittima non riceve email, non perde ore né limite.
    """
    vittima = crea_utente(client, email="vittima-idor@example.com")
    attaccante = crea_utente(client, email="attaccante-idor@example.com")
    apri_ore(db, INIZIO)

    res = client.post("/bookings/", cookies=studente_cookies(attaccante["id"], attaccante["email"]), json={
        "user_id": vittima["id"],
        "email": vittima["email"],
        "start_time": iso(INIZIO),
        "duration_hours": 1,
        "service_type": "vod_review"
    })

    assert res.status_code == 200, res.text
    assert res.json()["user_id"] == attaccante["id"]
    assert db.query(Booking).filter(Booking.user_id == vittima["id"]).count() == 0


def test_senza_login_non_si_prenota(client, db):
    """Decisione P3 (pezzo 8.3): nessun cookie, nessuna prenotazione.

    Il 401 arriva prima della validazione del corpo e di ogni scrittura: il
    sito lo riconosce dal codice e porta al login, poi al passo 2 con la
    scelta salvata (frontend/js/app.js, vaiAlLogin).
    """
    apri_ore(db, INIZIO)

    res = client.post("/bookings/", json={
        "start_time": iso(INIZIO),
        "duration_hours": 1,
        "service_type": "vod_review"
    })

    assert res.status_code == 401
    assert res.json()["detail"] == "login_richiesto"
    assert db.query(Booking).count() == 0


# ─── NOME E CATEGORIA DEL PASSO 2 (pezzo 8.3) ─────────────────
# Chi nasce dal login ha per nome lo username Discord, che finirebbe
# nell'evento del calendario e nelle email: al passo 2 si corregge, e la
# prenotazione lo salva sul profilo, insieme alla categoria.

def prenota_con_profilo(client, utente, **campi):
    return client.post("/bookings/", cookies=studente_cookies(utente["id"], utente["email"]), json={
        "start_time": iso(INIZIO),
        "duration_hours": 1,
        "service_type": "vod_review",
        **campi
    })


def test_nome_e_categoria_del_passo_2_si_salvano_sul_profilo(client, db):
    utente = crea_utente(client)
    apri_ore(db, INIZIO)

    res = prenota_con_profilo(client, utente, nome="  Mario Rossi  ", categoria="master")

    assert res.status_code == 200, res.text
    profilo = db.query(User).filter(User.id == utente["id"]).one()
    assert profilo.nome == "Mario Rossi"   # spazi ai bordi tolti
    assert profilo.categoria == "master"


def test_nome_vuoto_e_categoria_assente_lasciano_quelli_salvati(client, db):
    # Il sito manda "" se il campo è stato svuotato e null per la voce "—":
    # nessuno dei due deve cancellare quello che il profilo ha già.
    utente = crea_utente(client)
    apri_ore(db, INIZIO)

    res = prenota_con_profilo(client, utente, nome="   ", categoria=None)

    assert res.status_code == 200, res.text
    profilo = db.query(User).filter(User.id == utente["id"]).one()
    assert profilo.nome == "Cliente Test"
    assert profilo.categoria == "senior"


def test_un_a_capo_nel_nome_diventa_uno_spazio(client, db):
    """
    Voce 49, pezzo 9.2: il nome finisce nell'oggetto dell'email al coach, un
    header in cui Python rifiuta gli a-capo, e l'email non partiva. Dal
    sito non arriva (il campo è su una riga), da una richiesta diretta sì.
    """
    utente = crea_utente(client)
    apri_ore(db, INIZIO)

    res = prenota_con_profilo(client, utente, nome="Mario\nRossi")

    assert res.status_code == 200, res.text
    assert db.query(User).filter(User.id == utente["id"]).one().nome == "Mario Rossi"


def test_un_nome_di_soli_spazi_non_e_un_nome():
    """Il rifiuto di NomeCliente (backend/schemas/users.py) oggi nessuna
    richiesta lo raggiunge: nella prenotazione un nome di soli spazi diventa
    assente prima (test qui sopra). Resta per uno schema che il nome lo
    chieda, come la consulenza fino alla voce 86, e si prova senza endpoint."""
    with pytest.raises(ValidationError):
        TypeAdapter(NomeCliente).validate_python(" \n\t ")


def test_categoria_inventata_respinta(client, db):
    utente = crea_utente(client)
    apri_ore(db, INIZIO)

    res = prenota_con_profilo(client, utente, categoria="campione")

    assert res.status_code == 422
    assert db.query(Booking).count() == 0
    assert db.query(User).filter(User.id == utente["id"]).one().categoria == "senior"


def test_nome_piu_lungo_della_colonna_respinto(client, db):
    # users.nome è VARCHAR(100): su MySQL un nome più lungo farebbe fallire
    # la scrittura con un 500. Lo schema lo ferma prima, con un 422.
    utente = crea_utente(client)
    apri_ore(db, INIZIO)

    res = prenota_con_profilo(client, utente, nome="x" * 101)

    assert res.status_code == 422
    assert db.query(Booking).count() == 0


def test_se_la_prenotazione_fallisce_il_profilo_non_cambia(client, db):
    # Nome e categoria si scrivono nella stessa transazione della
    # prenotazione: se la guardia sulle ore la rifiuta, il rollback annulla
    # anche il profilo. Un'ora già presa prima della richiesta non basta a
    # provarlo, perché la ferma la verifica "in vendita?", prima che il
    # profilo venga toccato: serve l'"intruso" di
    # tests/test_ore_prenotate.py, che occupa l'ora dopo quella verifica,
    # quando l'UPDATE del profilo è già partito.
    utente = crea_utente(client)
    altro = crea_utente(client, email="altro@example.com")
    apri_ore(db, INIZIO)
    inizio_sqlite = INIZIO.strftime("%Y-%m-%d %H:%M:%S.%f")
    visti = []

    def intruso(conn, cursor, statement, parameters, context, executemany):
        comando = statement.lstrip().upper()
        visti.append(comando.split(" ")[0] + " " + comando.split(" ")[1])
        if comando.startswith("INSERT INTO BOOKINGS") and visti.count("INSERT INTO") == 1:
            c = conn.connection.cursor()
            c.execute(
                "INSERT INTO bookings (user_id, start_time, duration_hours, price_cents, "
                "service_type, status, reminder_sent, review_email_sent) "
                "VALUES (?, ?, 1, 2000, 'vod_review', 'confirmed', 0, 0)",
                (altro["id"], inizio_sqlite)
            )
            c.execute("INSERT INTO ore_prenotate (inizio, booking_id) VALUES (?, ?)",
                      (inizio_sqlite, c.lastrowid))
            c.close()

    event.listen(TEST_ENGINE, "before_cursor_execute", intruso)
    try:
        res = prenota_con_profilo(client, utente, nome="Nome Nuovo", categoria="junior")
    finally:
        event.remove(TEST_ENGINE, "before_cursor_execute", intruso)

    assert res.status_code == 400
    assert res.json()["detail"] == "orario_non_disponibile"
    # Il profilo era stato davvero scritto, prima della prenotazione...
    assert "UPDATE USERS" in visti
    assert visti.index("UPDATE USERS") < visti.index("INSERT INTO")
    # ...e il rollback lo ha annullato.
    db.expire_all()
    profilo = db.query(User).filter(User.id == utente["id"]).one()
    assert profilo.nome == "Cliente Test"
    assert profilo.categoria == "senior"


def test_redenzione_pacchetto_azzera_prezzo_e_scala_credito(client, db):
    utente = crea_utente(client)
    # Due ore consecutive in vendita: la sessione da 2 ore le occupa entrambe.
    apri_ore(db, INIZIO, ore=2)

    pacchetto = Package(
        user_id=utente["id"], tipo="intro",
        sessioni_totali=2, sessioni_usate=0,
        durata_sessione_ore=2, prezzo_cents=7000
    )
    db.add(pacchetto)
    db.commit()
    db.refresh(pacchetto)

    # La proprietà del pacchetto si confronta con il cliente del cookie
    # (backend/routers/booking.py): un id scritto nel corpo non conta.
    res = client.post(
        "/bookings/",
        cookies=studente_cookies(utente["id"], utente["email"]),
        json={
            "start_time": iso(INIZIO),
            "duration_hours": 2,
            "service_type": "team_building",
            "package_id": pacchetto.id
        }
    )

    assert res.status_code == 200, res.text
    prenotazione = res.json()
    assert prenotazione["price_cents"] == 0
    assert prenotazione["package_id"] == pacchetto.id

    db.refresh(pacchetto)
    assert pacchetto.sessioni_usate == 1


def test_redenzione_pacchetto_senza_login_viene_rifiutata(client, db):
    # Senza un token studente valido, un package_id (anche vero, anche di
    # un altro cliente) non scala nulla. Fino al pezzo 8.3 il rifiuto era
    # un controllo apposito per i pacchetti (login_per_pacchetto); oggi è
    # il 401 di ogni prenotazione senza login.
    utente = crea_utente(client)
    apri_ore(db, INIZIO, ore=2)

    pacchetto = Package(
        user_id=utente["id"], tipo="intro",
        sessioni_totali=2, sessioni_usate=0,
        durata_sessione_ore=2, prezzo_cents=7000
    )
    db.add(pacchetto)
    db.commit()
    db.refresh(pacchetto)

    res = client.post("/bookings/", json={
        "start_time": iso(INIZIO),
        "duration_hours": 2,
        "service_type": "team_building",
        "package_id": pacchetto.id
    })

    assert res.status_code == 401
    assert res.json()["detail"] == "login_richiesto"
    db.refresh(pacchetto)
    assert pacchetto.sessioni_usate == 0


def test_redenzione_pacchetto_esaurito_viene_rifiutata(client, db):
    utente = crea_utente(client)
    apri_ore(db, INIZIO, ore=2)

    pacchetto = Package(
        user_id=utente["id"], tipo="intro",
        sessioni_totali=1, sessioni_usate=1,  # già tutto usato
        durata_sessione_ore=2, prezzo_cents=7000
    )
    db.add(pacchetto)
    db.commit()
    db.refresh(pacchetto)

    res = client.post(
        "/bookings/",
        cookies=studente_cookies(utente["id"], utente["email"]),
        json={
            "start_time": iso(INIZIO),
            "duration_hours": 2,
            "service_type": "team_building",
            "package_id": pacchetto.id
        }
    )

    assert res.status_code == 400


def test_credito_pacchetto_non_si_spende_due_volte(client, db):
    # Race condition sul credito: due richieste simultanee dello stesso
    # cliente (doppio clic, due schede) passano entrambe il controllo "ha
    # ancora sessioni?" prima che una delle due scriva di averne usata una.
    # Nella suite le richieste arrivano una alla volta, quindi l'incrocio
    # va provocato: l'"intruso" qui sotto è un listener che scatta subito
    # prima che create_booking scali il credito, cioè DOPO il controllo, e
    # consuma l'ultima sessione come farebbe la richiesta concorrente.
    # La prenotazione deve essere rifiutata: col vecchio `+= 1` sull'oggetto
    # letto prima passava, e il pacchetto da 1 sessione ne pagava 2.
    utente = crea_utente(client)
    apri_ore(db, INIZIO, ore=2)

    pacchetto = Package(
        user_id=utente["id"], tipo="intro",
        sessioni_totali=1, sessioni_usate=0,
        durata_sessione_ore=2, prezzo_cents=7000
    )
    db.add(pacchetto)
    db.commit()
    id_pacchetto = pacchetto.id

    scattato = []

    def intruso(conn, cursor, statement, parameters, context, executemany):
        if not scattato and statement.lstrip().upper().startswith("UPDATE PACKAGES"):
            scattato.append(True)
            # Cursore separato sulla stessa connessione (StaticPool): la
            # scrittura entra nella stessa transazione della richiesta,
            # come una richiesta concorrente già confermata.
            altro = conn.connection.cursor()
            altro.execute(
                "UPDATE packages SET sessioni_usate = sessioni_totali WHERE id = ?",
                (id_pacchetto,)
            )
            altro.close()

    event.listen(TEST_ENGINE, "before_cursor_execute", intruso)
    try:
        res = client.post(
            "/bookings/",
            cookies=studente_cookies(utente["id"], utente["email"]),
            json={
                "start_time": iso(INIZIO),
                "duration_hours": 2,
                "service_type": "team_building",
                "package_id": id_pacchetto
            }
        )
    finally:
        event.remove(TEST_ENGINE, "before_cursor_execute", intruso)

    assert scattato, "l'intruso non è scattato: il test non prova nulla"
    assert res.status_code == 400, res.text
    assert res.json()["detail"] == "pacchetto_esaurito"
    assert db.query(Booking).count() == 0


# ─── PACCHETTO ANNULLATO (voce 82c-2) ─────────────────────────
# Un pacchetto annullato dal coach non si vede e non si spende più, anche
# da chi aveva la pagina già aperta. Lo stesso messaggio del pacchetto che
# non esiste (decisione del 22/12): ricaricando, il pacchetto non c'è più.

def _pacchetto(db, utente, **campi):
    pacchetto = Package(user_id=utente["id"], tipo="intro", sessioni_totali=2, sessioni_usate=0,
                        durata_sessione_ore=2, prezzo_cents=7000, **campi)
    db.add(pacchetto)
    db.commit()
    db.refresh(pacchetto)
    return pacchetto


def _prenota_col_pacchetto(client, utente, id_pacchetto):
    return client.post("/bookings/", cookies=studente_cookies(utente["id"], utente["email"]), json={
        "start_time": iso(INIZIO), "duration_hours": 2,
        "service_type": "team_building", "package_id": id_pacchetto
    })


def test_un_pacchetto_annullato_non_compare_fra_gli_attivi(client, db):
    utente = crea_utente(client)
    valido = _pacchetto(db, utente)
    _pacchetto(db, utente, annullato_at=datetime(2026, 12, 1, 10, 0), storno_cents=7000)

    attivi = client.get("/users/pacchetti-attivi", cookies=studente_cookies(utente["id"], utente["email"])).json()

    assert [p["id"] for p in attivi] == [valido.id]


def test_un_pacchetto_annullato_non_si_spende(client, db):
    utente = crea_utente(client)
    apri_ore(db, INIZIO, ore=2)
    pacchetto = _pacchetto(db, utente, annullato_at=datetime(2026, 12, 1, 10, 0), storno_cents=0)

    res = _prenota_col_pacchetto(client, utente, pacchetto.id)

    assert res.status_code == 404
    assert res.json()["detail"] == "pacchetto_non_trovato"
    assert db.query(Booking).count() == 0
    db.refresh(pacchetto)
    assert pacchetto.sessioni_usate == 0


def test_un_annullamento_durante_la_prenotazione_la_ferma(client, db):
    # Fra il controllo iniziale e lo scalo del credito c'è la domanda a
    # Google sull'ora: se il coach annulla proprio allora, il controllo non
    # se ne accorge. Come in test_credito_pacchetto_non_si_spende_due_volte,
    # l'"intruso" scatta subito prima dell'UPDATE e annulla il pacchetto:
    # l'UPDATE condizionale non deve trovarlo. Il messaggio è quello del
    # pacchetto esaurito: lo scalo non distingue i due casi.
    utente = crea_utente(client)
    apri_ore(db, INIZIO, ore=2)
    id_pacchetto = _pacchetto(db, utente).id
    scattato = []

    def intruso(conn, cursor, statement, parameters, context, executemany):
        if not scattato and statement.lstrip().upper().startswith("UPDATE PACKAGES"):
            scattato.append(True)
            altro = conn.connection.cursor()
            altro.execute("UPDATE packages SET annullato_at = '2026-12-01 10:00:00', storno_cents = 0 WHERE id = ?",
                          (id_pacchetto,))
            altro.close()

    event.listen(TEST_ENGINE, "before_cursor_execute", intruso)
    try:
        res = _prenota_col_pacchetto(client, utente, id_pacchetto)
    finally:
        event.remove(TEST_ENGINE, "before_cursor_execute", intruso)

    assert scattato, "l'intruso non è scattato: il test non prova nulla"
    assert res.status_code == 400, res.text
    assert res.json()["detail"] == "pacchetto_esaurito"
    assert db.query(Booking).count() == 0
    assert db.get(Package, id_pacchetto).sessioni_usate == 0


def test_redenzione_pacchetto_di_un_altro_utente_viene_rifiutata(client, db):
    # Il vero scenario di furto: un attaccante loggato con IL PROPRIO
    # account Discord (token valido, ma per un altro utente) prova a usare
    # il package_id di una vittima, magari scoperto da
    # GET /users/pacchetti-attivi?email=vittima@... — deve fallire, perché
    # il controllo confronta package.user_id con l'id nel TOKEN. Fino al
    # pezzo 8.3 l'attaccante poteva anche dichiarare la vittima come
    # user_id nel corpo; oggi quel campo non esiste più, e se lo manda
    # viene ignorato.
    vittima = crea_utente(client, email="vittima@example.com")
    attaccante = crea_utente(client, email="attaccante@example.com")
    apri_ore(db, INIZIO, ore=2)

    pacchetto_vittima = Package(
        user_id=vittima["id"], tipo="intro",
        sessioni_totali=2, sessioni_usate=0,
        durata_sessione_ore=2, prezzo_cents=7000
    )
    db.add(pacchetto_vittima)
    db.commit()
    db.refresh(pacchetto_vittima)

    res = client.post(
        "/bookings/",
        cookies=studente_cookies(attaccante["id"], attaccante["email"]),
        json={
            "user_id": vittima["id"],  # ignorato: chi prenota è nel cookie
            "start_time": iso(INIZIO),
            "duration_hours": 2,
            "service_type": "team_building",
            "package_id": pacchetto_vittima.id  # il pacchetto della vittima
        }
    )

    assert res.status_code == 404  # "pacchetto_non_trovato": non è suo, anche se esiste davvero

    db.refresh(pacchetto_vittima)
    assert pacchetto_vittima.sessioni_usate == 0  # il credito della vittima resta intatto


def test_pacchetti_attivi_richiede_login_e_mostra_solo_i_propri(client, db):
    # Copre il fix gemello di quello sopra: GET /users/pacchetti-attivi non
    # accetta più un'email nella query string (chiunque poteva scoprire i
    # pacchetti di un altro), ma identifica l'utente dal token — vedi
    # backend/routers/users.py.
    vittima = crea_utente(client, email="vittima2@example.com")
    attaccante = crea_utente(client, email="attaccante2@example.com")

    pacchetto_vittima = Package(
        user_id=vittima["id"], tipo="intro",
        sessioni_totali=2, sessioni_usate=0,
        durata_sessione_ore=2, prezzo_cents=7000
    )
    db.add(pacchetto_vittima)
    db.commit()

    res_senza_login = client.get("/users/pacchetti-attivi")
    assert res_senza_login.status_code == 401

    res_attaccante = client.get(
        "/users/pacchetti-attivi",
        cookies=studente_cookies(attaccante["id"], attaccante["email"])
    )
    assert res_attaccante.status_code == 200
    assert res_attaccante.json() == []  # l'attaccante non vede i pacchetti della vittima

    res_vittima = client.get(
        "/users/pacchetti-attivi",
        cookies=studente_cookies(vittima["id"], vittima["email"])
    )
    assert res_vittima.status_code == 200
    assert len(res_vittima.json()) == 1


def test_cancellazione_self_service_non_espone_note_admin(client, db):
    """
    ANALISI_2026-08-31.md, Area Back-end: note_admin è documentato come
    "visibile solo al coach" (STATO_PROGETTO.md) — la risposta della
    cancellazione self-service non deve includerlo, altrimenti uno
    studente che cancella una propria prenotazione su cui il coach aveva
    scritto una nota privata se la ritroverebbe nel JSON di risposta.
    """
    utente = crea_utente(client)
    apri_ore(db, INIZIO)

    prenotazione = client.post("/bookings/", cookies=studente_cookies(utente["id"], utente["email"]), json={
        "start_time": iso(INIZIO),
        "duration_hours": 1,
        "service_type": "vod_review"
    }).json()

    # Simula il coach che scrive una nota privata prima che lo studente
    # cancelli.
    db_booking = db.query(Booking).filter(Booking.id == prenotazione["id"]).first()
    db_booking.note_admin = "Cliente difficile, tenere d'occhio i pagamenti"
    db.commit()

    res = client.patch(
        f"/bookings/{prenotazione['id']}/cancella",
        cookies=studente_cookies(utente["id"], utente["email"])
    )

    assert res.status_code == 200, res.text
    assert "note_admin" not in res.json()


def test_cancellazione_rifiutata_per_prenotazione_di_un_altro(client, db):
    proprietario = crea_utente(client, email="proprietario@example.com")
    altro = crea_utente(client, email="altro@example.com")
    apri_ore(db, INIZIO)

    prenotazione = client.post("/bookings/", cookies=studente_cookies(proprietario["id"], proprietario["email"]), json={
        "start_time": iso(INIZIO),
        "duration_hours": 1,
        "service_type": "vod_review"
    }).json()

    res = client.patch(
        f"/bookings/{prenotazione['id']}/cancella",
        cookies=studente_cookies(altro["id"], altro["email"])
    )

    assert res.status_code == 403


def test_cancellazione_richiede_login(client, db):
    utente = crea_utente(client)
    apri_ore(db, INIZIO)
    prenotazione = client.post("/bookings/", cookies=studente_cookies(utente["id"], utente["email"]), json={
        "start_time": iso(INIZIO),
        "duration_hours": 1,
        "service_type": "vod_review"
    }).json()

    res = client.patch(f"/bookings/{prenotazione['id']}/cancella")

    assert res.status_code == 401


def test_doppia_cancellazione_rifiutata(client, db):
    utente = crea_utente(client)
    apri_ore(db, INIZIO)
    prenotazione = client.post("/bookings/", cookies=studente_cookies(utente["id"], utente["email"]), json={
        "start_time": iso(INIZIO),
        "duration_hours": 1,
        "service_type": "vod_review"
    }).json()

    cookies = studente_cookies(utente["id"], utente["email"])

    primo_tentativo = client.patch(f"/bookings/{prenotazione['id']}/cancella", cookies=cookies)
    secondo_tentativo = client.patch(f"/bookings/{prenotazione['id']}/cancella", cookies=cookies)

    assert primo_tentativo.status_code == 200
    assert secondo_tentativo.status_code == 400


# ─── RESTITUZIONE DEL CREDITO (decisione P7) ─────────────────
# Il credito torna a ogni cancellazione di una prenotazione confermata,
# dal cliente o dal pannello; il no-show lo consuma per sempre, anche se il
# coach in seguito lo cambia in cancelled. Regola che lo tiene in piedi:
# sessioni_usate = prenotazioni del pacchetto confermate o no-show.

def prenota_con_pacchetto(client, db):
    """Utente con pacchetto da 2 sessioni da 1 ora, già usato una volta per una prenotazione futura."""
    utente = crea_utente(client)
    apri_ore(db, INIZIO)
    pacchetto = Package(
        user_id=utente["id"], tipo="intro",
        sessioni_totali=2, sessioni_usate=0,
        durata_sessione_ore=1, prezzo_cents=7000
    )
    db.add(pacchetto)
    db.commit()
    cookies = studente_cookies(utente["id"], utente["email"])
    res = client.post("/bookings/", cookies=cookies, json={
        "start_time": iso(INIZIO),
        "duration_hours": 1,
        "service_type": "vod_review",
        "package_id": pacchetto.id
    })
    assert res.status_code == 200, res.text
    db.refresh(pacchetto)
    assert pacchetto.sessioni_usate == 1
    return res.json(), pacchetto, cookies


def test_cancellazione_del_cliente_restituisce_il_credito(client, db):
    prenotazione, pacchetto, cookies = prenota_con_pacchetto(client, db)

    res = client.patch(f"/bookings/{prenotazione['id']}/cancella", cookies=cookies)

    assert res.status_code == 200, res.text
    db.refresh(pacchetto)
    assert pacchetto.sessioni_usate == 0
    attivi = client.get("/users/pacchetti-attivi", cookies=cookies).json()
    assert attivi[0]["sessioni_residue"] == 2


def test_cancellazione_dal_pannello_restituisce_il_credito(client, db):
    prenotazione, pacchetto, _ = prenota_con_pacchetto(client, db)

    res = client.patch(
        f"/admin/prenotazioni/{prenotazione['id']}/stato",
        headers=admin_headers(), json={"nuovo_stato": "cancelled"}
    )

    assert res.status_code == 200, res.text
    db.refresh(pacchetto)
    assert pacchetto.sessioni_usate == 0


def test_no_show_consuma_il_credito_anche_se_poi_cancellato(client, db):
    prenotazione, pacchetto, _ = prenota_con_pacchetto(client, db)
    url = f"/admin/prenotazioni/{prenotazione['id']}/stato"

    assert client.patch(url, headers=admin_headers(), json={"nuovo_stato": "no_show"}).status_code == 200
    db.refresh(pacchetto)
    assert pacchetto.sessioni_usate == 1

    assert client.patch(url, headers=admin_headers(), json={"nuovo_stato": "cancelled"}).status_code == 200
    db.refresh(pacchetto)
    assert pacchetto.sessioni_usate == 1


def _cancella_dal_cliente(client, prenotazione_id, utente):
    return client.patch(f"/bookings/{prenotazione_id}/cancella",
                        cookies=studente_cookies(utente["id"], utente["email"]))


def _cancella_dal_pannello(client, prenotazione_id, utente):
    return client.patch(f"/admin/prenotazioni/{prenotazione_id}/stato",
                        headers=admin_headers(), json={"nuovo_stato": "cancelled"})


@pytest.mark.parametrize("cancella", [_cancella_dal_cliente, _cancella_dal_pannello])
def test_la_cancellazione_restituisce_il_credito_di_una_sessione_convertita_nel_frattempo(client, db, cancella):
    """Voce 82e-1. La cancellazione legge la prenotazione all'inizio, poi
    parla con Google (secondi), poi decide se il credito torna. Se in quei
    secondi il coach converte la sessione in una del pacchetto, la prima
    lettura dice ancora "prezzo pieno". L'"intruso" fa la conversione (+1 al
    pacchetto, pacchetto agganciato, prezzo zero) subito prima della DELETE
    delle ore, cioè dopo la prima lettura: il credito deve tornare lo
    stesso, altrimenti il cliente perde una sessione. Su SQLite c'è una sola
    connessione, quindi il test prova che si rilegge, non il lock della
    rilettura: quello si prova sul MySQL locale, e il test successivo
    controlla che la rilettura lo chieda."""
    utente = crea_utente(client)
    apri_ore(db, INIZIO)
    prenotazione = prenota(client, utente, INIZIO)
    assert prenotazione.status_code == 200, prenotazione.text
    prenotazione_id = prenotazione.json()["id"]
    pacchetto = Package(user_id=utente["id"], tipo="intro", sessioni_totali=2, sessioni_usate=0,
                        durata_sessione_ore=1, prezzo_cents=7000)
    db.add(pacchetto)
    db.commit()
    # L'id si salva prima: dentro l'intruso, leggere pacchetto.id (scaduto
    # dopo il commit) farebbe partire un'altra query a metà della richiesta.
    pacchetto_id = pacchetto.id
    scattato = []

    def intruso(conn, cursor, statement, parameters, context, executemany):
        if not scattato and statement.lstrip().upper().startswith("DELETE FROM ORE_PRENOTATE"):
            scattato.append(True)
            altro = conn.connection.cursor()
            altro.execute("UPDATE packages SET sessioni_usate = sessioni_usate + 1 WHERE id = ?", (pacchetto_id,))
            altro.execute("UPDATE bookings SET package_id = ?, price_cents = 0 WHERE id = ?",
                          (pacchetto_id, prenotazione_id))
            altro.close()

    event.listen(TEST_ENGINE, "before_cursor_execute", intruso)
    try:
        res = cancella(client, prenotazione_id, utente)
    finally:
        event.remove(TEST_ENGINE, "before_cursor_execute", intruso)

    assert scattato, "l'intruso non è scattato: il test non prova nulla"
    assert res.status_code == 200, res.text
    db.expire_all()
    cancellata = db.get(Booking, prenotazione_id)
    assert (cancellata.status, cancellata.package_id) == ("cancelled", pacchetto_id)
    assert db.get(Package, pacchetto_id).sessioni_usate == 0


def test_la_rilettura_del_pacchetto_chiede_un_lock_esclusivo(client, db):
    """Voce 82e-1. SQLite toglie il FOR UPDATE, quindi il test sopra passa
    anche con una SELECT normale, che su MySQL rivede la fotografia della
    prima lettura e perde il credito; e con read=True (FOR SHARE) la
    scrittura dello stato al commit va in deadlock con una conversione in
    coda. Qui la rilettura vera si compila con il dialetto di MySQL."""
    from sqlalchemy.dialects import mysql
    from sqlalchemy.orm import Session
    utente = crea_utente(client)
    apri_ore(db, INIZIO)
    prenotazione = prenota(client, utente, INIZIO)
    assert prenotazione.status_code == 200, prenotazione.text
    riletture = []

    def registra(stato):
        if stato.is_select:
            sql = str(stato.statement.compile(dialect=mysql.dialect()))
            if sql.startswith("SELECT bookings.package_id"):
                riletture.append(sql)

    event.listen(Session, "do_orm_execute", registra)
    try:
        res = _cancella_dal_cliente(client, prenotazione.json()["id"], utente)
    finally:
        event.remove(Session, "do_orm_execute", registra)

    assert res.status_code == 200, res.text
    assert len(riletture) == 1, riletture
    assert riletture[0].rstrip().endswith("FOR UPDATE"), riletture[0]


def test_cancellare_una_sessione_a_prezzo_pieno_non_tocca_i_pacchetti(client, db):
    """Voce 82e-1, l'altra metà: la rilettura trova ancora "nessun
    pacchetto" e il credito di un pacchetto dello stesso cliente resta com'è."""
    utente = crea_utente(client)
    apri_ore(db, INIZIO)
    prenotazione = prenota(client, utente, INIZIO)
    assert prenotazione.status_code == 200, prenotazione.text
    pacchetto = Package(user_id=utente["id"], tipo="intro", sessioni_totali=2, sessioni_usate=1,
                        durata_sessione_ore=1, prezzo_cents=7000)
    db.add(pacchetto)
    db.commit()

    res = _cancella_dal_cliente(client, prenotazione.json()["id"], utente)

    assert res.status_code == 200, res.text
    db.refresh(pacchetto)
    assert pacchetto.sessioni_usate == 1


# ─── EMAIL CON MAIUSCOLE (voce 9) ────────────────────────────
# Fino al pezzo 8.3 qui c'erano due test sul confronto fra l'email scritta
# da un ospite e quella salvata. Quel confronto non esiste più: chi prenota
# è nel cookie. La regola "ogni email entra in minuscolo" resta per il login
# Discord e per la correzione del coach (voce 82g), e la provano
# tests/test_discord_auth.py e tests/test_admin.py. Fino alla voce 86 valeva
# anche per il modulo di consulenza, provata in
# tests/test_percorsi_critici_ingresso.py.


# ─── Evento Calendar dopo il commit (voci 11-12) ──────────────
#
# Le riserve di create_booking tengono un lock sulle righe che scrivono
# (allora slot e pacchetto, oggi ore vendute e pacchetto) fino al commit.
# Con Google Calendar chiamato prima del commit, una risposta lenta (fino a
# 60 s) faceva aspettare ogni altra prenotazione della stessa ora o dello
# stesso pacchetto, e oltre i 50 s MySQL rispondeva con un
# errore 1205, cioè un 500. SQLite non ha lock di riga: la contesa vera si
# prova sul MySQL locale. Qui si fissano l'ordine e cosa succede dopo.

def prenota_un_ora(client, db):
    utente = crea_utente(client)
    apri_ore(db, INIZIO)
    return client.post("/bookings/", cookies=studente_cookies(utente["id"], utente["email"]), json={
        "start_time": iso(INIZIO),
        "duration_hours": 1,
        "service_type": "vod_review"
    })


def test_l_evento_calendar_si_crea_solo_a_prenotazione_salvata(client, db, monkeypatch):
    utente = crea_utente(client)
    apri_ore(db, INIZIO)
    sequenza = []

    def registra_commit(conn):
        sequenza.append("commit")

    def evento_finto(**kwargs):
        # Cosa trova Google quando viene chiamato: la prenotazione deve
        # esistere già, e il commit deve essere già avvenuto.
        sequenza.append("calendar")
        sequenza.append("prenotazione presente" if db.query(Booking).count() == 1 else "prenotazione assente")
        return "evento_google_123"

    monkeypatch.setattr(booking_router, "crea_evento_calendario", evento_finto)

    event.listen(TEST_ENGINE, "commit", registra_commit)
    try:
        res = client.post("/bookings/", cookies=studente_cookies(utente["id"], utente["email"]), json={
            "start_time": iso(INIZIO),
            "duration_hours": 1,
            "service_type": "vod_review"
        })
    finally:
        event.remove(TEST_ENGINE, "commit", registra_commit)

    assert res.status_code == 200, res.text
    assert sequenza[:3] == ["commit", "calendar", "prenotazione presente"], sequenza


def test_l_id_dell_evento_si_salva_sulla_prenotazione(client, db, monkeypatch):
    monkeypatch.setattr(booking_router, "crea_evento_calendario", lambda **kwargs: "evento_google_123")

    res = prenota_un_ora(client, db)

    assert res.status_code == 200, res.text
    assert db.query(Booking).one().calendar_event_id == "evento_google_123"


def test_se_l_evento_non_si_crea_il_coach_viene_avvisato(client, db, monkeypatch):
    """La prenotazione resta valida, ma senza avviso il coach la scoprirebbe mancante solo guardando l'agenda."""
    avvisi = []
    monkeypatch.setattr(booking_router, "crea_evento_calendario", lambda **kwargs: None)
    monkeypatch.setattr(booking_router, "invia_alert_sistema", lambda titolo, descrizione: avvisi.append((titolo, descrizione)))

    res = prenota_un_ora(client, db)

    assert res.status_code == 200, res.text
    prenotazione = db.query(Booking).one()
    assert prenotazione.status == "confirmed"
    assert prenotazione.calendar_event_id is None
    assert len(avvisi) == 1
    titolo, descrizione = avvisi[0]
    assert f"prenotazione {prenotazione.id}" in descrizione
    assert "cliente@example.com" not in titolo + descrizione


def test_una_prenotazione_cancellata_mentre_si_crea_l_evento_non_lo_lascia_in_agenda(client, db, monkeypatch):
    """
    Finché Google non risponde la prenotazione esiste senza id evento: una
    cancellazione arrivata in quel momento (il cliente che ricarica la
    pagina, il coach dal pannello) non trova niente da eliminare. L'evento
    creato subito dopo va eliminato, o resterebbe in agenda per una
    sessione che non esiste più.
    """
    eliminati = []

    def evento_e_cancellazione(**kwargs):
        prenotazione = db.query(Booking).first()
        if prenotazione:
            prenotazione.status = "cancelled"
            db.commit()
        return "evento_google_123"

    monkeypatch.setattr(booking_router, "crea_evento_calendario", evento_e_cancellazione)
    monkeypatch.setattr(booking_router, "elimina_evento_calendario", lambda event_id: eliminati.append(event_id) or True)

    res = prenota_un_ora(client, db)

    assert res.status_code == 200, res.text
    assert eliminati == ["evento_google_123"]
    prenotazione = db.query(Booking).one()
    db.refresh(prenotazione)
    assert prenotazione.status == "cancelled"
    assert prenotazione.calendar_event_id is None


def test_la_prenotazione_crea_un_evento_senza_email_note_e_cognome(client, db, monkeypatch):
    """
    Con la funzione vera di calendar_service e non la finta di conftest:
    è anche la prova che create_booking la chiama con la firma giusta. Una
    finta con **kwargs accetta qualunque argomento, e un errore di firma
    diventerebbe un 500 solo in produzione, a prenotazione già salvata.
    """
    corpi = []

    class ServizioFinto:
        def events(self):
            return self

        def insert(self, calendarId=None, body=None):
            corpi.append(body)
            return self

        def execute(self):
            return {"id": "evento_google_123", "htmlLink": "https://calendar.google.com/evento"}

    monkeypatch.setattr(booking_router, "crea_evento_calendario", calendar_service.crea_evento_calendario)
    monkeypatch.setattr(calendar_service, "get_calendar_service", lambda: ServizioFinto())

    utente = crea_utente(client)
    apri_ore(db, INIZIO)
    res = client.post("/bookings/", cookies=studente_cookies(utente["id"], utente["email"]), json={
        "start_time": iso(INIZIO),
        "duration_hours": 1,
        "service_type": "vod_review",
        "note_cliente": "Uso Trick Room con Indeedee-F"
    })

    assert res.status_code == 200, res.text
    assert len(corpi) == 1
    assert corpi[0]["summary"] == "Coaching VGC — Cliente"
    testo = corpi[0]["summary"] + corpi[0]["description"]
    for dato in ("cliente@example.com", "Trick Room", "Test"):
        assert dato not in testo, dato
    assert f"prenotazione {res.json()['id']}" in testo
    assert db.query(Booking).one().calendar_event_id == "evento_google_123"
