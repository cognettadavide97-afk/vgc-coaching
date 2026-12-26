# Copre il fix di sicurezza sul parametro "state" del login Discord (vedi
# backend/routers/discord_auth.py): senza, un attaccante poteva iniettare
# il proprio "code" OAuth nel browser della vittima e farla autenticare
# con l'account Discord dell'attaccante (login CSRF). Le chiamate vere a
# Discord (scambio del code, lettura del profilo) sono finte via
# monkeypatch — nessuna richiesta di rete reale in questi test, stesso
# principio delle integrazioni finte in tests/conftest.py.

from urllib.parse import urlparse, parse_qs

import backend.routers.discord_auth as discord_auth_router
from backend.models.users import User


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
