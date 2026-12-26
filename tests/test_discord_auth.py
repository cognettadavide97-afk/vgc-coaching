# Copre il fix di sicurezza sul parametro "state" del login Discord (vedi
# backend/routers/discord_auth.py): senza, un attaccante poteva iniettare
# il proprio "code" OAuth nel browser della vittima e farla autenticare
# con l'account Discord dell'attaccante (login CSRF). Le chiamate vere a
# Discord (scambio del code, lettura del profilo) sono finte via
# monkeypatch — nessuna richiesta di rete reale in questi test, stesso
# principio delle integrazioni finte in tests/conftest.py.

import logging
from urllib.parse import urlparse, parse_qs

from sqlalchemy import event

import backend.routers.discord_auth as discord_auth_router
from backend.models.users import User
from backend.services.auth_service import verifica_token_studente
from conftest import TEST_ENGINE


class RispostaFinta:
    """Sostituisce requests.Response quanto basta per questi test: un
    .json() che restituisce dati preparati, e un .raise_for_status() che
    non fa nulla (simula "richiesta andata a buon fine")."""
    def __init__(self, dati):
        self._dati = dati

    def raise_for_status(self):
        pass

    def json(self):
        return self._dati


def finge_scambio_discord(monkeypatch, discord_id="999888777", email="studente@example.com", username="studentetest", verified=True):
    monkeypatch.setattr(
        discord_auth_router.requests, "post",
        lambda *a, **k: RispostaFinta({"access_token": "token-finto"})
    )
    monkeypatch.setattr(
        discord_auth_router.requests, "get",
        lambda *a, **k: RispostaFinta({
            "id": discord_id, "email": email,
            "username": username, "discriminator": "0",
            "verified": verified
        })
    )


def stato_da_redirect(location):
    """Estrae il valore di ?state=... da un URL di redirect."""
    return parse_qs(urlparse(location).query)["state"][0]


def test_login_imposta_cookie_state_e_lo_include_nel_redirect(client):
    res = client.get("/auth/discord/login", follow_redirects=False)

    assert res.status_code in (302, 307)
    assert "discord_oauth_state" in res.cookies
    assert res.cookies["discord_oauth_state"] == stato_da_redirect(res.headers["location"])


def test_callback_senza_cookie_state_viene_rifiutato(client, db, monkeypatch):
    # Nessuna chiamata precedente a /login su questo client: non esiste
    # nessun cookie discord_oauth_state — simula esattamente un attaccante
    # che manda alla vittima un link diretto a /callback con un suo code.
    finge_scambio_discord(monkeypatch)

    res = client.get("/auth/discord/callback?code=abc&state=qualsiasi", follow_redirects=False)

    assert res.headers["location"] == "/?discord_error=1"
    assert db.query(User).count() == 0  # nessun login/utente creato


def test_callback_con_state_diverso_dal_cookie_viene_rifiutato(client, db, monkeypatch):
    finge_scambio_discord(monkeypatch)

    login_res = client.get("/auth/discord/login", follow_redirects=False)
    assert "discord_oauth_state" in login_res.cookies  # il cookie ora è nel client.cookies

    res = client.get("/auth/discord/callback?code=abc&state=valore-diverso", follow_redirects=False)

    assert res.headers["location"] == "/?discord_error=1"
    assert db.query(User).count() == 0


def test_callback_con_state_non_ascii_viene_rifiutato(client, db, monkeypatch):
    """Voce 49, pezzo 9.1: uno state con caratteri non ASCII dava un 500
    (compare_digest su due str accetta solo ASCII) invece del ritorno al sito."""
    finge_scambio_discord(monkeypatch)
    client.get("/auth/discord/login", follow_redirects=False)

    res = client.get("/auth/discord/callback?code=abc&state=stàte", follow_redirects=False)

    assert res.headers["location"] == "/?discord_error=1"
    assert db.query(User).count() == 0


def test_callback_con_state_corretto_completa_il_login(client, db, monkeypatch):
    finge_scambio_discord(monkeypatch, discord_id="42", email="nuovo@example.com", username="nuovostudente")

    login_res = client.get("/auth/discord/login", follow_redirects=False)
    state = stato_da_redirect(login_res.headers["location"])

    res = client.get(f"/auth/discord/callback?code=abc&state={state}", follow_redirects=False)

    assert res.status_code in (302, 307)
    # Il token non passa più nell'URL di redirect: è impostato come cookie
    # httpOnly (vedi backend/routers/discord_auth.py) — invisibile a
    # JavaScript, ma il test può comunque leggerlo da res.cookies per
    # verificare che sia stato impostato davvero.
    assert res.headers["location"] == "/"
    assert "student_token" in res.cookies

    utente = db.query(User).filter(User.email == "nuovo@example.com").first()
    assert utente is not None
    assert utente.discord_id == "42"


def test_callback_con_email_non_verificata_non_si_collega_a_utente_esistente(client, db, monkeypatch):
    """
    Se l'email restituita da Discord non è verificata, il login non deve
    collegarsi a un User esistente trovato per quella email — altrimenti un
    attaccante che aggiunge l'email (non verificata, mai dimostrata sua) di
    una vittima al proprio account Discord otterrebbe un cookie di sessione
    legato all'account della vittima: storico prenotazioni, pacchetti
    residui, possibilità di cancellare le sue sessioni.
    """
    vittima = User(nome="Vittima", email="vittima@example.com")
    db.add(vittima)
    db.commit()
    db.refresh(vittima)

    finge_scambio_discord(
        monkeypatch, discord_id="666-attaccante",
        email="vittima@example.com", username="attaccante", verified=False
    )

    login_res = client.get("/auth/discord/login", follow_redirects=False)
    state = stato_da_redirect(login_res.headers["location"])

    res = client.get(f"/auth/discord/callback?code=abc&state={state}", follow_redirects=False)

    # Login rifiutato: non si collega alla vittima (furto di identità) e non
    # si può nemmeno creare un secondo utente con la stessa email (colonna
    # UNIQUE). Dal pezzo 8.1 il redirect dice il motivo, perché il vero
    # titolare di un'email non verificata può rimediare da solo.
    assert res.headers["location"] == "/?discord_error=discord_email_non_verificata"

    db.refresh(vittima)
    assert vittima.discord_id is None
    assert db.query(User).count() == 1


def test_callback_con_email_non_verificata_non_crea_un_utente_nuovo(client, db, monkeypatch):
    """Pezzo 8.1: la verifica vale anche quando l'email non è nel database.

    Prima il controllo stava solo nel ramo "email già presente": un account
    Discord con l'email di un altro, mai dimostrata sua, diventava un cliente
    con quell'email. Le conferme di prenotazione sarebbero arrivate alla
    casella altrui, e al primo login del vero titolare la riga (e lo storico
    dell'attaccante) sarebbe passata a lui.
    """
    finge_scambio_discord(
        monkeypatch, discord_id="666-attaccante",
        email="altrui@example.com", username="attaccante", verified=False
    )
    login_res = client.get("/auth/discord/login", follow_redirects=False)
    state = stato_da_redirect(login_res.headers["location"])

    res = client.get(f"/auth/discord/callback?code=abc&state={state}", follow_redirects=False)

    assert res.headers["location"] == "/?discord_error=discord_email_non_verificata"
    assert "student_token" not in res.cookies
    assert db.query(User).count() == 0


def test_callback_senza_email_dice_il_motivo(client, db, monkeypatch):
    # Un account Discord registrato col solo telefono non ha email: il
    # login è rifiutato come prima, ma con un codice che il sito traduce in
    # "aggiungi un'email su Discord" invece del generico "login non riuscito".
    finge_scambio_discord(monkeypatch, discord_id="55", email=None, username="soloTelefono")
    login_res = client.get("/auth/discord/login", follow_redirects=False)
    state = stato_da_redirect(login_res.headers["location"])

    res = client.get(f"/auth/discord/callback?code=abc&state={state}", follow_redirects=False)

    assert res.headers["location"] == "/?discord_error=discord_senza_email"
    assert db.query(User).count() == 0


def test_cliente_gia_collegato_entra_anche_con_email_discord_non_verificata(client, db, monkeypatch):
    # Chi è già collegato si ritrova per discord_id, e l'email che Discord
    # restituisce non si usa: nel database resta quella salvata. Rifiutarlo
    # perché nel frattempo ha cambiato email su Discord, senza ancora
    # verificarla, lo chiuderebbe fuori senza proteggere nessuno.
    cliente = User(nome="Luca", email="luca@example.com", discord_id="31")
    db.add(cliente)
    db.commit()

    finge_scambio_discord(monkeypatch, discord_id="31", email="nuova@example.com", username="luca", verified=False)
    login_res = client.get("/auth/discord/login", follow_redirects=False)
    state = stato_da_redirect(login_res.headers["location"])

    res = client.get(f"/auth/discord/callback?code=abc&state={state}", follow_redirects=False)

    assert res.headers["location"] == "/"
    db.refresh(cliente)
    assert cliente.email == "luca@example.com"


def test_il_tag_discord_si_aggiorna_a_ogni_login(client, db, monkeypatch):
    # Pezzo 8.1: il tag scritto a mano in un modulo (o inventato da chi ha
    # usato l'email altrui nel modulo di consulenza, fino alla voce 86) restava per sempre,
    # e cambiare username su Discord non lo aggiornava: il coach avrebbe
    # contattato un handle sbagliato. Ora vale quello che Discord dice al login.
    da_modulo = User(nome="Mario", email="mario@example.com", discord_tag="tag_inventato")
    gia_collegato = User(nome="Anna", email="anna@example.com", discord_id="88", discord_tag="vecchio_nome")
    db.add_all([da_modulo, gia_collegato])
    db.commit()

    for discord_id, email, username in (("77", "mario@example.com", "mario_vero"), ("88", "anna@example.com", "anna_nuova")):
        finge_scambio_discord(monkeypatch, discord_id=discord_id, email=email, username=username)
        login_res = client.get("/auth/discord/login", follow_redirects=False)
        state = stato_da_redirect(login_res.headers["location"])
        res = client.get(f"/auth/discord/callback?code=abc&state={state}", follow_redirects=False)
        assert res.headers["location"] == "/"

    db.refresh(da_modulo)
    db.refresh(gia_collegato)
    assert da_modulo.discord_tag == "mario_vero"
    assert gia_collegato.discord_tag == "anna_nuova"


def test_callback_con_email_maiuscola_si_collega_allospite_esistente(client, db, monkeypatch):
    # Voce 9: l'email arriva da Discord così com'è scritta nell'account,
    # maiuscole comprese. Va messa in minuscolo prima di cercarla, come ogni
    # email in ingresso, altrimenti sul database dei test (che distingue le
    # maiuscole) nascerebbe un secondo utente per la stessa persona.
    ospite = User(nome="Mario", email="mario@example.com")
    db.add(ospite)
    db.commit()

    finge_scambio_discord(monkeypatch, discord_id="77", email="Mario@Example.com", username="mario")
    login_res = client.get("/auth/discord/login", follow_redirects=False)
    state = stato_da_redirect(login_res.headers["location"])

    res = client.get(f"/auth/discord/callback?code=abc&state={state}", follow_redirects=False)

    assert res.headers["location"] == "/"
    assert db.query(User).count() == 1
    db.refresh(ospite)
    assert ospite.discord_id == "77"


# ─── EMAIL GIÀ DI UN ALTRO CLIENTE (voce 86c) ─────────────────
# Decisione dell'utente del 26/12: il login Discord è obbligatorio, e l'email
# di un cliente resta legata al suo account Discord, salvo modifiche manuali
# del coach. Chi non si ritrova per discord_id si collega per email solo a una
# riga senza Discord: quelle vecchie, nate da un modulo senza login (ospiti
# prima del pezzo 8.3, richiesta di pacchetto prima della voce 82a,
# consulenza prima della voce 86). Una riga già collegata non passa mai a un
# altro account, e chi arriva con la sua email torna al sito con un messaggio.

def accedi(client, monkeypatch, **profilo):
    """Il giro completo: /login per il cookie dello state, poi il ritorno da Discord."""
    finge_scambio_discord(monkeypatch, **profilo)
    login_res = client.get("/auth/discord/login", follow_redirects=False)
    state = stato_da_redirect(login_res.headers["location"])
    return client.get(f"/auth/discord/callback?code=abc&state={state}", follow_redirects=False)


def test_un_cliente_collegato_non_passa_a_un_altro_account_con_la_stessa_email(client, db, monkeypatch, caplog):
    """Fino all'86c la ricerca per email guardava tutte le righe: chi entrava
    con un altro account Discord che dichiarava la stessa email (per esempio
    lasciata libera da Mario, cambiandola su Discord) prendeva la riga di
    Mario, con le sue prenotazioni e i suoi pacchetti."""
    mario = User(nome="Mario", email="mario@example.com", discord_id="111", discord_tag="mario_x")
    db.add(mario)
    db.commit()
    caplog.set_level(logging.INFO, logger="backend.routers.discord_auth")

    res = accedi(client, monkeypatch, discord_id="222", email="Mario@Example.com", username="altro")

    assert res.headers["location"] == "/?discord_error=discord_email_gia_usata"
    assert "student_token" not in res.cookies
    db.refresh(mario)
    assert (mario.discord_id, mario.discord_tag) == ("111", "mario_x")
    assert db.query(User).count() == 1
    # Il motivo nel log, senza l'eccezione e senza l'indirizzo (voce 50): il
    # testo dell'eccezione contiene l'email, nei parametri della INSERT che
    # SQLAlchemy vi aggiunge e, su MySQL, nel "Duplicate entry '...'".
    avvisi = [r for r in caplog.records if r.name == "backend.routers.discord_auth"]
    assert [(r.levelname, r.getMessage(), r.exc_info) for r in avvisi] == [
        ("WARNING", "Login Discord rifiutato: email già usata da un altro cliente", None)]
    assert "mario@example.com" not in caplog.text.lower()


def PRIMA_DELLA_INSERT(statement, precedenti):
    return statement.lstrip().upper().startswith("INSERT INTO USERS")


def DOPO_LA_RICERCA_PER_EMAIL(statement, precedenti):
    return any("users.discord_id IS NULL" in p for p in precedenti)


def _con_intruso(sql, azione, quando):
    """Un'altra richiesta scrive fra la nostra ricerca e la nostra scrittura:
    subito prima della INSERT, o subito dopo la ricerca per email. Su SQLite
    c'è una sola connessione, e l'intruso scrive nella nostra transazione: per
    questo fa anche il commit, così il rollback della nostra scrittura non
    toglie la sua, come su MySQL, dove l'altra richiesta ha una transazione
    sua. I lock veri si provano sul MySQL locale."""
    scattato = []
    precedenti = []

    def intruso(conn, cursor, statement, parameters, context, executemany):
        if not scattato and quando(statement, precedenti):
            scattato.append(True)
            altro = conn.connection.cursor()
            altro.execute(sql)
            altro.close()
            conn.connection.commit()
        precedenti.append(statement)

    event.listen(TEST_ENGINE, "before_cursor_execute", intruso)
    try:
        res = azione()
    finally:
        event.remove(TEST_ENGINE, "before_cursor_execute", intruso)
    assert scattato, "l'intruso non è scattato: il test non prova nulla"
    return res


def test_un_email_presa_nell_istante_del_primo_accesso_non_da_500(client, db, monkeypatch):
    """Un altro account salva la stessa email fra la nostra ricerca e la
    nostra INSERT, e il vincolo di unicità ferma la seconda riga. Fino
    all'86c quel rifiuto arrivava al cliente come un 500."""
    sql = "INSERT INTO users (nome, email, discord_id) VALUES ('Altro', 'nuovo@example.com', '444')"

    res = _con_intruso(
        sql, lambda: accedi(client, monkeypatch, discord_id="333", email="nuovo@example.com", username="nuovo"),
        PRIMA_DELLA_INSERT)

    assert res.headers["location"] == "/?discord_error=discord_email_gia_usata"
    assert "student_token" not in res.cookies
    assert [(u.discord_id, u.nome) for u in db.query(User).all()] == [("444", "Altro")]


def test_lo_stesso_account_da_due_dispositivi_entra_sulla_stessa_riga(client, db, monkeypatch):
    """Due primi accessi dello stesso account nello stesso istante, da due
    dispositivi (telefono e computer, ognuno con il suo cookie dello state):
    nessuno dei due trova la riga, il primo la crea, il secondo riceve il
    rifiuto del vincolo. Rilegge per discord_id, trova la riga dell'altro
    accesso ed entra: è lo stesso cliente. Due schede dello stesso browser di
    solito non arrivano qui: il secondo /login sovrascrive il cookie dello
    state, e il primo ritorno da Discord viene respinto prima. Ci arrivano solo
    se il primo ritorno è già partito, con il cookie vecchio, quando la seconda
    scheda finisce il giro."""
    sql = "INSERT INTO users (nome, email, discord_id) VALUES ('nuovo', 'nuovo@example.com', '333')"

    res = _con_intruso(
        sql, lambda: accedi(client, monkeypatch, discord_id="333", email="nuovo@example.com", username="nuovo"),
        PRIMA_DELLA_INSERT)

    assert res.headers["location"] == "/"
    utenti = db.query(User).all()
    assert [(u.discord_id, u.email) for u in utenti] == [("333", "nuovo@example.com")]
    assert verifica_token_studente(res.cookies["student_token"])["user_id"] == utenti[0].id


def test_una_riga_vecchia_collegata_nel_frattempo_da_un_altro_account_resta_sua(client, db, monkeypatch):
    """La ricerca per email trova la riga vecchia ancora senza Discord, ma prima
    della scrittura un altro account la collega e fa commit. L'UPDATE
    dell'ORM filtra per il solo id: senza la rilettura della riga prima di
    collegarla, la riscriverebbe, e la riga passerebbe al secondo account. Chi
    arriva secondo riceve il codice."""
    vecchia = User(nome="Anna", email="anna@example.com")
    db.add(vecchia)
    db.commit()
    sql = "UPDATE users SET discord_id = 'AAA', discord_tag = 'anna_a' WHERE email = 'anna@example.com'"

    res = _con_intruso(
        sql, lambda: accedi(client, monkeypatch, discord_id="BBB", email="anna@example.com", username="anna_b"),
        DOPO_LA_RICERCA_PER_EMAIL)

    assert res.headers["location"] == "/?discord_error=discord_email_gia_usata"
    assert "student_token" not in res.cookies
    db.refresh(vecchia)
    assert (vecchia.discord_id, vecchia.discord_tag) == ("AAA", "anna_a")
    assert db.query(User).count() == 1


def test_una_riga_vecchia_anonimizzata_nel_frattempo_non_si_collega(client, db, monkeypatch):
    """La retention delle 03:01 anonimizza la riga vecchia fra la ricerca per
    email e la scrittura. Senza la rilettura il login le rimetterebbe
    discord_id e tag, e il cliente entrerebbe in "Cliente anonimizzato". La
    riga anonimizzata resta com'è, e nasce una riga nuova, come dopo ogni
    anonimizzazione (voce 84)."""
    vecchia = User(nome="Anna", email="anna@example.com")
    db.add(vecchia)
    db.commit()
    sql = ("UPDATE users SET nome = 'Cliente anonimizzato', email = 'anonimizzato-{id}@anonimizzato.local', "
           "discord_id = NULL, discord_tag = NULL, anonimizzato_at = '2026-12-26 03:01:00.000000' "
           "WHERE id = {id}").format(id=vecchia.id)

    res = _con_intruso(
        sql, lambda: accedi(client, monkeypatch, discord_id="CCC", email="anna@example.com", username="anna_c"),
        DOPO_LA_RICERCA_PER_EMAIL)

    assert res.headers["location"] == "/"
    db.refresh(vecchia)
    assert (vecchia.discord_id, vecchia.email) == (None, f"anonimizzato-{vecchia.id}@anonimizzato.local")
    nuova = db.query(User).filter(User.discord_id == "CCC").one()
    assert nuova.email == "anna@example.com"
    assert verifica_token_studente(res.cookies["student_token"])["user_id"] == nuova.id


def test_il_login_non_riscrive_l_email_salvata_anche_se_verificata(client, db, monkeypatch):
    """La regola dell'utente: l'email resta quella collegata all'account,
    salvo modifiche manuali. Il coach la corregge dal pannello quando la
    casella rimbalza (voce 82g), e il login successivo non la riporta a quella
    che Discord dichiara, anche se verificata: chi si ritrova per discord_id
    non usa l'email di Discord."""
    cliente = User(nome="Luca", email="luca.corretta@example.com", discord_id="31")
    db.add(cliente)
    db.commit()

    res = accedi(client, monkeypatch, discord_id="31", email="luca.vecchia@example.com", username="luca")

    assert res.headers["location"] == "/"
    db.refresh(cliente)
    assert cliente.email == "luca.corretta@example.com"


def test_una_riga_vecchia_eliminata_nel_frattempo_lascia_nascere_una_riga_nuova(client, db, monkeypatch):
    """Il coach elimina la riga vecchia dal pannello fra la ricerca per email e
    la scrittura. La rilettura non la trova più, e il primo accesso prosegue
    come per un cliente nuovo. Prima dell'86c lo stesso caso dava un 500:
    l'UPDATE non trovava la riga."""
    vecchia = User(nome="Anna", email="anna@example.com")
    db.add(vecchia)
    db.commit()
    sql = f"DELETE FROM users WHERE id = {vecchia.id}"

    res = _con_intruso(
        sql, lambda: accedi(client, monkeypatch, discord_id="DDD", email="anna@example.com", username="anna_d"),
        DOPO_LA_RICERCA_PER_EMAIL)

    assert res.headers["location"] == "/"
    # SQLite riusa l'id della riga eliminata, e la sessione del test ha ancora
    # l'oggetto vecchio con quell'id: senza expire_all lo restituirebbe com'era.
    db.expire_all()
    nuova = db.query(User).one()
    assert (nuova.discord_id, nuova.email) == ("DDD", "anna@example.com")
    assert verifica_token_studente(res.cookies["student_token"])["user_id"] == nuova.id


def test_la_rilettura_della_riga_vecchia_chiede_un_lock_esclusivo(client, db, monkeypatch):
    """SQLite toglie il FOR UPDATE, quindi i test di gara qui sopra passano
    anche con una rilettura normale. Su MySQL quella rivede la fotografia della
    prima lettura (REPEATABLE READ), non vede il collegamento o
    l'anonimizzazione salvati da un'altra richiesta, e la gara torna. Qui la
    rilettura vera si compila con il dialetto di MySQL, come in
    tests/test_booking.py (voce 82e-1)."""
    from sqlalchemy.dialects import mysql
    from sqlalchemy.orm import Session
    vecchia = User(nome="Anna", email="anna@example.com")
    db.add(vecchia)
    db.commit()
    riletture = []

    def registra(stato):
        if stato.is_select:
            sql = str(stato.statement.compile(dialect=mysql.dialect()))
            if "users.id = " in sql and "users.discord_id IS NULL" in sql:
                riletture.append(sql)

    event.listen(Session, "do_orm_execute", registra)
    try:
        res = accedi(client, monkeypatch, discord_id="BBB", email="anna@example.com", username="anna_b")
    finally:
        event.remove(Session, "do_orm_execute", registra)

    assert res.headers["location"] == "/"
    assert len(riletture) == 1, riletture
    assert riletture[0].rstrip().endswith("FOR UPDATE"), riletture[0]
