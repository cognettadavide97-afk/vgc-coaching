# Percorsi critici — INGRESSO DEI DATI.
#
# Questo file documenta come il sistema accetta i dati che arrivano da
# fuori: il cliente che nasce dai moduli pubblici (POST /consulenze/) e la
# creazione della prenotazione (POST /bookings/). Sono i punti in cui un
# valore scritto dal browser entra nel database, e quindi quelli in cui un
# comportamento inatteso si propaga a tutto il resto. Fino al pezzo 4.6a
# c'era anche la creazione dello slot dal pannello (POST /slots/), sparita
# con gli slot: l'ora italiana delle regole la provano i test del calcolo
# (tests/test_disponibilita.py, test_l_ora_legale_sposta_l_orario_utc).
# Fino al pezzo 8.3 c'era la registrazione pubblica POST /users/, tolta con
# il login Discord obbligatorio per prenotare (decisione P3, voce 14): chi
# prenota nasce dal callback di Discord (tests/test_discord_auth.py).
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


def chiedi_consulenza(client, email, nome="Cliente Test"):
    """Il modulo pubblico della consulenza gratuita: nessun login."""
    res = client.post("/consulenze/", json={"nome": nome, "email": email})
    assert res.status_code == 200, res.text
    return res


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


# ─── MODULI PUBBLICI: get_or_create_user, senza login ───

def test_due_richieste_con_la_stessa_email_non_creano_un_secondo_utente(client, db):
    """La seconda richiesta con la stessa email riusa la riga esistente.

    È il comportamento su cui si reggono i moduli pubblici: chi ha già
    scritto o prenotato non deve ricevere un errore "email già presente".
    Fino al pezzo 8.3 lo provava la registrazione POST /users/.
    """
    chiedi_consulenza(client, "mario@example.com", nome="Mario")
    chiedi_consulenza(client, "mario@example.com", nome="Nome Diverso")

    assert db.query(User).count() == 1

    # I dati della prima richiesta restano: la seconda non aggiorna il nome.
    # Un modulo pubblico non prova chi lo compila, e non deve poter
    # riscrivere il profilo di un cliente di cui conosce l'email.
    assert db.query(User).first().nome == "Mario"


def test_il_modulo_pubblico_non_restituisce_il_numero_del_cliente(client, db):
    """Né POST /users/ né la consulenza dicono a chi chiama il numero di un cliente.

    Fino al pezzo 8.3 POST /users/ restituiva l'id di un utente
    PREESISTENTE a chiunque ne conoscesse l'email, e con id ed email un
    ospite prenotava a nome di quel cliente (voce 14). L'endpoint non c'è
    più. Fino alla voce 31 restava GET /users/ (solo admin) e POST riceveva
    405, metodo non ammesso; tolto anche quello, l'indirizzo non esiste e
    la risposta è 404.
    """
    chiedi_consulenza(client, "vittima@example.com", nome="Vittima")

    assert client.post("/users/", json={"nome": "Attaccante", "email": "vittima@example.com"}).status_code == 404

    risposta = chiedi_consulenza(client, "vittima@example.com", nome="Attaccante")
    assert "id" not in risposta.json()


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


def test_email_con_maiuscole_diverse_ritrova_lo_stesso_utente(client, db):
    """L'email entra in minuscolo, quindi il confronto non dipende dal motore.

    Prima `get_or_create_user` (backend/routers/users.py) confrontava
    l'email così come scritta, e l'esito dipendeva dalla collation: su
    SQLite (case-sensitive) nascevano due clienti per la stessa persona, su
    MySQL (case-insensitive) tornava l'utente esistente, con un'email
    diversa da quella digitata, e il confronto del ramo ospite in
    booking.py (tolto nell'8.3) rispondeva 403. Ora EmailNormalizzata
    (backend/schemas/users.py) la mette in minuscolo all'ingresso (voce 9).
    """
    chiedi_consulenza(client, "mario@example.com")
    chiedi_consulenza(client, "Mario@Example.com")

    assert db.query(User).count() == 1
    assert db.query(User).first().email == "mario@example.com"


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
