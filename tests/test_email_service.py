# Copre il fix di sicurezza sull'HTML injection nelle email (vedi
# backend/services/email_service.py, funzione _escape): campi testo libero
# scritti dal cliente (nome, note, messaggio) finiscono nel corpo HTML
# delle email — senza escaping, un cliente potrebbe far comparire un link
# o markup arbitrario nella casella del coach. _invia_via_gmail (che
# farebbe la vera chiamata a Gmail) viene sostituita con una finta che
# cattura solo l'HTML costruito, senza mandare nessuna email vera — stesso
# principio delle integrazioni finte in tests/conftest.py.

import pytest

import backend.services.email_service as email_service

HTML_MALEVOLO = '<a href="http://sito-malevolo.example">clicca qui</a>'


def cattura_corpo_html(monkeypatch):
    catturato = {}
    monkeypatch.setattr(
        email_service, "_invia_via_gmail",
        lambda destinatario, oggetto, corpo_html: catturato.update(
            destinatario=destinatario, oggetto=oggetto, corpo=corpo_html
        )
    )
    return catturato


def test_note_cliente_con_html_viene_escapato_in_notifica_admin(monkeypatch):
    catturato = cattura_corpo_html(monkeypatch)

    email_service.invia_notifica_admin(
        nome_cliente="Mario <b>Rossi</b>",
        email_cliente="mario@example.com",
        data_slot="01/01/2030",
        ora_slot="15:00",
        durata=1,
        note_cliente=HTML_MALEVOLO
    )

    assert HTML_MALEVOLO not in catturato["corpo"]
    assert "&lt;a href=" in catturato["corpo"]
    assert "&lt;b&gt;Rossi&lt;/b&gt;" in catturato["corpo"]
    # L'oggetto dell'email non è HTML: lì il nome resta quello vero, non
    # ha senso (e sarebbe fuorviante) mostrare "&lt;b&gt;" nell'oggetto.
    assert catturato["oggetto"] == "Nuova prenotazione — Mario <b>Rossi</b>"


def test_il_tag_discord_con_html_viene_escapato(monkeypatch):
    # Il tag arriva da Discord, che lo fa scegliere all'utente: l'escape non
    # dipende da quali caratteri Discord ammette. Fino alla voce 86 lo provava
    # l'avviso della consulenza, dove il tag era scritto a mano nel modulo.
    catturato = cattura_corpo_html(monkeypatch)

    email_service.invia_notifica_richiesta_pacchetto_admin(
        nome_cliente="Luigi",
        email_cliente="luigi@example.com",
        discord_tag="<script>alert(1)</script>",
        nome_pacchetto="Competitive Intro",
        messaggio=None
    )

    assert "<script>" not in catturato["corpo"]
    assert "&lt;script&gt;" in catturato["corpo"]


def test_messaggio_pacchetto_con_html_viene_escapato(monkeypatch):
    catturato = cattura_corpo_html(monkeypatch)

    email_service.invia_notifica_richiesta_pacchetto_admin(
        nome_cliente="Peach",
        email_cliente="peach@example.com",
        discord_tag=None,
        nome_pacchetto="Competitive Intro",
        messaggio=HTML_MALEVOLO
    )

    assert HTML_MALEVOLO not in catturato["corpo"]
    assert "&lt;a href=" in catturato["corpo"]
    assert "non specificato" in catturato["corpo"]  # discord_tag mancante, valore di default


def test_l_avviso_al_coach_dice_dove_evadere_la_richiesta(monkeypatch):
    # Voce 82b-4: la richiesta è salvata, e si attiva o rifiuta dalla
    # sezione Richieste del pannello.
    catturato = cattura_corpo_html(monkeypatch)

    email_service.invia_notifica_richiesta_pacchetto_admin(
        nome_cliente="Peach",
        email_cliente="peach@example.com",
        discord_tag="peach",
        nome_pacchetto="Competitive Intro",
        messaggio=None
    )

    assert email_service.PROSSIMO_PASSO_RICHIESTA in catturato["corpo"]


def test_la_conferma_della_richiesta_dice_che_il_pacchetto_non_e_attivo(monkeypatch):
    # Voce 80: vedi il test gemello in test_codici_errore.py, per il sito.
    catturato = cattura_corpo_html(monkeypatch)

    email_service.invia_conferma_richiesta_pacchetto(
        email_cliente="peach@example.com",
        nome_cliente="Peach",
        nome_pacchetto="Competitive Intro",
        riferimento="richiesta 7"
    )

    assert "not active yet" in catturato["corpo"]
    assert "regular price" in catturato["corpo"]


def test_l_email_di_attivazione_spiega_come_usare_il_pacchetto(monkeypatch):
    # Voce 80b. Fino all'82a-2 l'email chiedeva anche di usare su Discord
    # l'indirizzo del cliente: serviva solo prima del primo login, e dall'82a-2
    # il pannello assegna solo a righe già collegate a Discord.
    catturato = cattura_corpo_html(monkeypatch)

    email_service.invia_pacchetto_attivato(
        email_cliente="peach@example.com",
        nome_cliente="<b>Peach</b>",
        nome_pacchetto="Competitive Intro",
        sessioni_totali=2,
        durata_sessione_ore=2,
        riferimento="pacchetto 3"
    )

    assert catturato["destinatario"] == "peach@example.com"
    assert "Competitive Intro" in catturato["corpo"]
    assert "2 sessions, 2 hours each" in catturato["corpo"]
    assert "Discord" in catturato["corpo"]
    # Voce 82j: nel riepilogo la casella del pacchetto parte già spuntata, e la
    # frase di prima ("select the option") avrebbe portato il cliente a
    # cliccarla, cioè a togliere la spunta e pagare a prezzo pieno.
    assert 'choose a 2-hour session under "Session duration"' in catturato["corpo"]
    assert "already ticked: leave it ticked" in catturato["corpo"]
    assert '"Free (package)"' in catturato["corpo"]
    assert "select the option" not in catturato["corpo"]
    assert "this email address" not in catturato["corpo"]
    assert "<b>Peach</b>" not in catturato["corpo"]


TESTO_SU_PIU_RIGHE = "Flutter Mane @ Booster Energy\r\n<script>x</script>\nTera Type: Fairy"
ATTESO_SU_PIU_RIGHE = "Flutter Mane @ Booster Energy<br>\n&lt;script&gt;x&lt;/script&gt;<br>\nTera Type: Fairy"


@pytest.mark.parametrize("invio", [
    lambda testo: email_service.invia_notifica_admin(
        "Mario", "mario@example.com", "01/01/2030", "15:00", 1, testo),
    lambda testo: email_service.invia_notifica_richiesta_pacchetto_admin(
        "Mario", "mario@example.com", None, "Competitive Intro", testo),
], ids=["note_prenotazione", "messaggio_pacchetto"])
def test_gli_a_capo_del_cliente_arrivano_al_coach(monkeypatch, invio):
    """Voce 69: in HTML l'a-capo vale uno spazio, e un team incollato
    arrivava su una riga sola. Il solo HTML vero dev'essere il nostro <br>:
    quello scritto dal cliente resta neutralizzato."""
    catturato = cattura_corpo_html(monkeypatch)

    invio(TESTO_SU_PIU_RIGHE)

    assert ATTESO_SU_PIU_RIGHE in catturato["corpo"]


def test_nome_cliente_con_html_viene_escapato_in_email_al_cliente(monkeypatch):
    # Le email al cliente stesso sono un vettore meno critico (attaccherebbe
    # solo la propria casella), ma l'escaping è applicato ovunque per
    # coerenza — questo test lo verifica anche lì.
    catturato = cattura_corpo_html(monkeypatch)

    email_service.invia_conferma_cliente(
        email_cliente="mario@example.com",
        nome_cliente="Mario <i>Rossi</i>",
        data_slot="01/01/2030",
        ora_slot="15:00",
        durata=1,
        prezzo=2000,
        riferimento="prenotazione 1"
    )

    assert "<i>Rossi</i>" not in catturato["corpo"]
    assert "&lt;i&gt;Rossi&lt;/i&gt;" in catturato["corpo"]


@pytest.mark.parametrize("separatore", ["\n", "\r\n", "\t", "\x85", " ", "\x1c"])
def test_un_a_capo_nel_nome_non_blocca_l_email_al_coach(monkeypatch, separatore):
    """
    Voce 49, pezzo 9.2: l'oggetto è un header, e Python rifiuta un header
    con un a-capo o un altro separatore di riga: l'email al coach non
    partiva. Copre anche i nomi salvati prima dei controlli sull'ingresso.
    Gmail è finto: si costruisce il messaggio vero e se ne rilegge l'oggetto.
    """
    import base64
    from email import message_from_bytes, policy

    inviati = []

    class GmailFinto:
        def users(self): return self
        def messages(self): return self
        def execute(self): return None
        def send(self, userId, body):
            inviati.append(body["raw"])
            return self

    monkeypatch.setattr(email_service, "credenziali_oauth_google", lambda *a: None)
    monkeypatch.setattr(email_service, "build", lambda *a, **k: GmailFinto())

    email_service._invia_via_gmail("coach@example.com", f"Nuova prenotazione — Mario{separatore}Rossi", "<p>ciao</p>")

    messaggio = message_from_bytes(base64.urlsafe_b64decode(inviati[0]), policy=policy.default)
    assert messaggio["Subject"] == "Nuova prenotazione — Mario Rossi"


# --- Sonda condivisa delle credenziali Google --------------------------
# Fino al 2026-09-04 verifica_credenziali_gmail() interrogava
# users.getProfile(): una lettura, mentre lo scope concesso è gmail.send.
# Con credenziali sane rispondeva 403 e l'healthcheck dichiarava fermo un
# invio email che funzionava.
#
# Dal 2026-09-06 il meccanismo è uno solo, in google_oauth_service, e serve
# Gmail, Drive e Calendar. I test stanno qui perché è qui che il difetto è
# nato, e fissano le due proprietà che il fix garantisce: la sonda è il
# refresh della credenziale, e non tocca nessuna API applicativa.

import pytest

import backend.services.google_oauth_service as oauth_service
import backend.services.backup_service as backup_service
import backend.services.calendar_service as calendar_service


class CredenzialiFinte:
    def __init__(self, esito_refresh=None):
        self.token = None
        self._esito_refresh = esito_refresh

    def refresh(self, request):
        if self._esito_refresh is not None:
            raise self._esito_refresh
        self.token = "access-token-finto"


def test_sonda_riesce_quando_il_refresh_riesce():
    credenziali = CredenzialiFinte()

    assert oauth_service.verifica_credenziali_google("Prova", lambda: credenziali) is True
    assert credenziali.token is not None


def test_sonda_fallisce_se_il_refresh_fallisce():
    def costruisci():
        return CredenzialiFinte(
            esito_refresh=RuntimeError("invalid_grant: Token has been expired or revoked.")
        )

    assert oauth_service.verifica_credenziali_google("Prova", costruisci) is False


def test_sonda_fallisce_se_la_credenziale_non_si_costruisce():
    """Un token assente o malformato non deve propagare l'eccezione: lo
    scheduler che la richiama deve poter proseguire con le altre."""
    def costruisci():
        raise ValueError("refresh token mancante")

    assert oauth_service.verifica_credenziali_google("Prova", costruisci) is False


class CredenzialiCostruite:
    """Sta al posto di `Credentials` per provare la cache senza rete: si
    dichiara già valida, così `credenziali_oauth_google` non tenta il
    refresh e il test osserva solo quale oggetto viene restituito."""
    def __init__(self, **argomenti):
        self.argomenti = argomenti
        self.valid = True


def test_refresh_token_assente_non_finisce_in_cache(monkeypatch):
    """La collisione che il rifiuto esplicito chiude.

    I refresh token arrivano da variabili d'ambiente, e una variabile non
    configurata vale `None`. Con la cache indicizzata sul solo token e
    GMAIL_REFRESH_TOKEN e DRIVE_REFRESH_TOKEN entrambi assenti, Gmail
    archiviava la propria credenziale sotto la chiave `None` — prima
    ancora di provarla — e Drive se la ritrovava: la sonda Drive riportava
    il guasto di Gmail e allegava `reauth_drive.py`, la cura sbagliata.
    """
    monkeypatch.setattr(oauth_service, "_credenziali_cache", {})

    with pytest.raises(ValueError):
        oauth_service.credenziali_oauth_google(None, "client-id", "client-secret")

    # Il punto non è che sollevi: è che non lasci residui da riciclare.
    assert oauth_service._credenziali_cache == {}

    with pytest.raises(ValueError):
        oauth_service.credenziali_oauth_google(None, "client-id", "client-secret")


def test_la_cache_distingue_le_credenziali_per_client(monkeypatch):
    """Google emette l'access token per la coppia account + applicazione:
    lo stesso refresh token speso con due client id diversi dà due
    credenziali diverse, e la cache non deve confonderle. Oggi Gmail e
    Drive condividono il client, quindi questo test guarda avanti."""
    monkeypatch.setattr(oauth_service, "_credenziali_cache", {})
    monkeypatch.setattr(oauth_service, "Credentials", CredenzialiCostruite)

    prima = oauth_service.credenziali_oauth_google("token", "client-a", "secret-a")
    altro_client = oauth_service.credenziali_oauth_google("token", "client-b", "secret-b")
    di_nuovo_prima = oauth_service.credenziali_oauth_google("token", "client-a", "secret-a")

    assert prima is not altro_client
    # E la cache deve continuare a fare il suo mestiere: stessa coppia,
    # stesso oggetto, nessuna chiamata a Google in più.
    assert di_nuovo_prima is prima


def test_healthcheck_gmail_non_interroga_lapi_gmail(monkeypatch):
    credenziali = CredenzialiFinte()
    monkeypatch.setattr(
        email_service, "credenziali_oauth_google",
        lambda refresh_token, client_id, client_secret: credenziali
    )
    # Se la sonda tornasse a costruire un client Gmail, il test fallisce qui
    # invece che in produzione con un falso allarme su Discord.
    def build_vietata(*args, **kwargs):
        raise AssertionError("la sonda non deve chiamare l'API Gmail: lo scope è gmail.send")
    monkeypatch.setattr(email_service, "build", build_vietata)

    assert email_service.verifica_credenziali_gmail() is True
    assert credenziali.token is not None


def test_healthcheck_drive_usa_il_proprio_refresh_token(monkeypatch):
    """Gmail e Drive condividono client id e secret ma non il token: se la
    sonda Drive usasse quello di Gmail direbbe "OK" con Drive già morto."""
    token_usati = []
    monkeypatch.setattr(backup_service, "DRIVE_REFRESH_TOKEN", "token-drive")
    monkeypatch.setattr(
        backup_service, "credenziali_oauth_google",
        lambda refresh_token, client_id, client_secret: (
            token_usati.append(refresh_token) or CredenzialiFinte()
        )
    )

    assert backup_service.verifica_credenziali_drive() is True
    assert token_usati == ["token-drive"]


def test_healthcheck_calendario_usa_le_credenziali_del_service_account(monkeypatch):
    credenziali = CredenzialiFinte()
    monkeypatch.setattr(calendar_service, "_credenziali_service_account", lambda: credenziali)
    # Come per Gmail: la sonda non deve costruire un client Calendar.
    def build_vietata(*args, **kwargs):
        raise AssertionError("la sonda non deve chiamare l'API Calendar")
    monkeypatch.setattr(calendar_service, "build", build_vietata)

    assert calendar_service.verifica_credenziali_calendario() is True


def test_healthcheck_calendario_falso_se_la_chiave_e_revocata(monkeypatch):
    monkeypatch.setattr(
        calendar_service, "_credenziali_service_account",
        lambda: CredenzialiFinte(esito_refresh=RuntimeError("invalid_grant: account not found"))
    )

    assert calendar_service.verifica_credenziali_calendario() is False


# ─── Log senza email del cliente (voce 50) ────────────────────
# Il log deve dire a quale prenotazione o cliente si riferisce un invio,
# riuscito o fallito, senza contenere l'indirizzo: un cliente cancellato su
# richiesta non deve restare identificabile nei log di Railway.

import logging

import pytest

EMAIL = "mario.rossi@example.com"

INVII_AL_CLIENTE = [
    ("invia_conferma_cliente", dict(nome_cliente="Mario", data_slot="15/07/2030", ora_slot="15:00", durata=1, prezzo=2000)),
    ("invia_promemoria_cliente", dict(nome_cliente="Mario", data_slot="15/07/2030", ora_slot="15:00", durata=1)),
    ("invia_conferma_richiesta_pacchetto", dict(nome_cliente="Mario", nome_pacchetto="Pacchetto 5")),
    ("invia_pacchetto_attivato", dict(nome_cliente="Mario", nome_pacchetto="Pacchetto 5", sessioni_totali=2, durata_sessione_ore=2)),
    ("invia_richiesta_recensione", dict(nome_cliente="Mario", link_recensione="https://example.com/r")),
    ("invia_spostamento_cliente", dict(nome_cliente="Mario", data_vecchia="15/07/2030", ora_vecchia="15:00 (UTC+2)",
                                       data_nuova="16/07/2030", ora_nuova="19:00 (UTC+2)", durata=2)),
]


@pytest.mark.parametrize("nome_funzione,argomenti", INVII_AL_CLIENTE)
@pytest.mark.parametrize("riesce", [True, False], ids=["riuscito", "fallito"])
def test_il_log_di_un_invio_ha_il_riferimento_e_non_l_email(monkeypatch, caplog, nome_funzione, argomenti, riesce):
    def invio(destinatario, oggetto, corpo_html):
        if not riesce:
            raise RuntimeError("Gmail non raggiungibile")

    monkeypatch.setattr(email_service, "_invia_via_gmail", invio)
    caplog.set_level(logging.INFO, logger="backend.services.email_service")

    getattr(email_service, nome_funzione)(email_cliente=EMAIL, riferimento="prenotazione 42", **argomenti)

    assert "prenotazione 42" in caplog.text
    assert EMAIL not in caplog.text


def test_l_email_di_spostamento_dice_l_ora_vecchia_e_la_nuova_con_il_fuso(monkeypatch):
    """Voce 79c: il cliente ha già l'email di conferma con l'ora vecchia, e
    questa la sostituisce. Le due ore portano ciascuna l'offset del suo giorno
    (P11): possono stare ai due lati del cambio dell'ora legale."""
    catturato = cattura_corpo_html(monkeypatch)

    email_service.invia_spostamento_cliente(
        email_cliente="mario@example.com", nome_cliente="Mario <i>Rossi</i>",
        data_vecchia="27/03/2027", ora_vecchia="15:00 (UTC+1)",
        data_nuova="29/03/2027", ora_nuova="15:00 (UTC+2)", durata=2,
        riferimento="prenotazione 1",
    )

    corpo = catturato["corpo"]
    assert catturato["destinatario"] == "mario@example.com"
    assert catturato["oggetto"] == "Your VGC coaching session has been rescheduled"
    assert "29/03/2027" in corpo and "15:00 (UTC+2)" in corpo
    assert "27/03/2027" in corpo and "15:00 (UTC+1)" in corpo
    # La nuova prima della vecchia: è quella che conta.
    assert corpo.index("29/03/2027") < corpo.index("27/03/2027")
    assert "2 hours" in corpo
    assert "&lt;i&gt;Rossi&lt;/i&gt;" in corpo and "<i>Rossi</i>" not in corpo
