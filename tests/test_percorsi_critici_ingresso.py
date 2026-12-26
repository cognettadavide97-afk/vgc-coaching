# Percorsi critici — INGRESSO DEI DATI.
#
# Questo file documenta come il sistema accetta i dati che arrivano da
# fuori: la creazione della prenotazione (POST /bookings/), il punto in cui
# entrano più valori scritti dal browser, e quindi quello in cui un
# comportamento inatteso si propaga a tutto il resto (richiesta di pacchetto
# e recensione hanno i loro test: tests/test_richieste.py,
# tests/test_reviews.py). Fino alla voce 86
# c'era anche il cliente che nasceva dal modulo pubblico di consulenza
# (POST /consulenze/, get_or_create_user), senza login. Fino al pezzo 4.6a
# c'era anche la creazione dello slot dal pannello (POST /slots/), sparita
# con gli slot: l'ora italiana delle regole la provano i test del calcolo
# (tests/test_disponibilita.py, test_l_ora_legale_sposta_l_orario_utc).
# Fino al pezzo 8.3 c'era la registrazione pubblica POST /users/, tolta con
# il login Discord obbligatorio per prenotare (decisione P3, voce 14): chi
# prenota nasce dal callback di Discord (tests/test_discord_auth.py). Le due
# porte chiuse, POST /users/ e POST /consulenze/, le sorveglia
# tests/test_superficie.py.
#
# I test NON dicono come il sistema dovrebbe comportarsi: dicono come si
# comporta oggi. Dove il comportamento attuale è discutibile il test passa
# comunque, e sopra l'asserzione c'è un commento COMPORTAMENTO SOSPETTO che
# spiega il perché — così una modifica futura che lo cambia si vede subito,
# invece di passare inosservata.
#
# Vedi tests/conftest.py per database di test e integrazioni esterne finte.

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from backend.models.booking import Booking
from backend.models.users import User
from conftest import apri_ore, iso, studente_cookies

ROME_TZ = ZoneInfo("Europe/Rome")


def rome_naive_utc(anno, mese, giorno, ora):
    """Orario italiano -> datetime naive in UTC, come viene salvato nel DB."""
    return datetime(anno, mese, giorno, ora, tzinfo=ROME_TZ).astimezone(ZoneInfo("UTC")).replace(tzinfo=None)


# Un lunedì alle 15:00 italiane, ben nel futuro: orario di inizio valido
# anche per le sessioni da 2 ore (vedi ORE_INIZIO_VALIDE_2H in booking.py).
INIZIO = rome_naive_utc(2030, 1, 7, 15)


def cliente(db, email, discord_id):
    """Cliente con il suo account Discord, come dopo il primo login."""
    utente = User(nome="Cliente Test", email=email, categoria="senior", discord_id=discord_id)
    db.add(utente)
    db.commit()
    db.refresh(utente)
    return utente


def prenota(client, utente, inizio, **campi):
    return client.post("/bookings/", cookies=studente_cookies(utente.id, utente.email), json={
        "start_time": iso(inizio), "duration_hours": 1, "service_type": "vod_review", **campi
    })


# ─── SENZA LOGIN: nessuna porta d'ingresso ───
# Fino alla voce 86 qui c'erano anche i test di get_or_create_user, la
# funzione del modulo di consulenza: due richieste con la stessa email non
# creavano un secondo cliente né ne riscrivevano il nome, e la risposta non
# conteneva il numero del cliente.

def test_senza_login_non_si_prenota_nemmeno_conoscendo_numero_ed_email(client, db):
    """Il vecchio percorso dell'impersonazione, oggi chiuso (pezzo 8.3).

    Numero ed email della vittima nel corpo, nessun cookie: fino all'8.3 la
    prenotazione andava a buon fine a nome della vittima, con email di
    conferma, ora occupata e limite consumato.
    """
    vittima = cliente(db, "vittima@example.com", discord_id="111")
    apri_ore(db, INIZIO)

    res = client.post("/bookings/", json={
        "user_id": vittima.id,
        "email": "vittima@example.com",
        "start_time": iso(INIZIO),
        "duration_hours": 1,
        "service_type": "vod_review"
    })

    assert res.status_code == 401
    assert res.json()["detail"] == "login_richiesto"
    assert db.query(Booking).count() == 0


# ─── PRENOTAZIONE: cosa il server accetta e cosa decide da sé ───

def test_il_prezzo_inviato_dal_client_viene_ignorato(client, db):
    """Il listino è del server: un prezzo nel corpo non viene nemmeno letto."""
    utente = cliente(db, "cliente@example.com", discord_id="222")
    apri_ore(db, INIZIO)

    res = prenota(
        client, utente, INIZIO,
        # Campi non previsti da BookingCreate: Pydantic li scarta in
        # silenzio (comportamento di default, `extra` non è configurato).
        price_cents=1,
        status="cancelled",
    )

    assert res.status_code == 200, res.text
    prenotazione = res.json()
    assert prenotazione["price_cents"] == 2000   # TABELLA_PREZZI[1]
    assert prenotazione["status"] == "confirmed"


def test_il_limite_di_due_prenotazioni_attive_riparte_da_zero_con_un_altro_account(client, db):
    """Il conteggio è per cliente, e dal pezzo 8.3 un cliente è un account Discord."""
    primo = cliente(db, "uno@example.com", discord_id="333")
    ore = [INIZIO + timedelta(days=giorni) for giorni in range(3)]
    for ora in ore:
        apri_ore(db, ora)

    for ora in ore[:2]:
        res = prenota(client, primo, ora)
        assert res.status_code == 200, res.text

    # La terza con lo stesso account viene respinta: il limite funziona.
    res_terza = prenota(client, primo, ore[2])
    assert res_terza.status_code == 400

    # La stessa persona con un secondo account Discord riparte da zero.
    secondo = cliente(db, "uno+bis@example.com", discord_id="444")
    res_aggirata = prenota(client, secondo, ore[2])

    # COMPORTAMENTO SOSPETTO: MAX_PRENOTAZIONI_ATTIVE (booking.py) è una
    # misura anti-abuso, ma un secondo account Discord, con una seconda
    # email verificata, la azzera. Fino all'8.3 bastava un secondo
    # indirizzo email qualsiasi: il costo per aggirarla è salito, non è
    # sparito. Accettato con la decisione P3.
    assert res_aggirata.status_code == 200, res_aggirata.text


def test_durata_non_a_listino_respinta_prima_di_toccare_il_database(client, db):
    """Una durata fuori da {1, 2} è fermata da Pydantic con un 422."""
    utente = cliente(db, "cliente@example.com", discord_id="555")
    apri_ore(db, INIZIO)

    res = prenota(client, utente, INIZIO, duration_hours=3)

    assert res.status_code == 422
    # Nessuna prenotazione: la validazione avviene prima del router.
    assert db.query(Booking).count() == 0
