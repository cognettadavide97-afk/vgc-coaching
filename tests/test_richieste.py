# Copre backend/routers/consulenza.py e backend/routers/pacchetti_richieste.py
# — nessun pagamento in-app e nessuna prenotazione vera creata, finora senza
# nessun test dedicato. La consulenza resta un contatto; la richiesta di
# pacchetto dalla voce 82b-4 si salva in package_requests, e il coach la
# attiva o la rifiuta dal pannello. Fino alla voce 82a erano entrambe
# pubbliche; da allora la richiesta di pacchetto chiede il login Discord, e i
# test sul nome scritto a mano (sezione NOME E TAG) valgono solo per la
# consulenza.
# Le email/Discord che questi router chiamano sono finte tramite
# tests/conftest.py (integrazioni_esterne_finte) — indispensabile qui,
# perché a differenza di booking.py questi due router non erano ancora
# coperti da quel mocking prima di questo fix.

import pytest

from backend.models.users import User
from backend.models.package_request import PackageRequest
from conftest import studente_cookies


def _cliente_discord(db, email="mario.discord@example.com"):
    # Riga come la lascia il primo login Discord (discord_auth.py): è
    # l'unica forma di cliente che può avere il cookie di sessione.
    utente = User(nome="mario_discord", email=email, discord_id="111222333", discord_tag="mario_discord")
    db.add(utente)
    db.commit()
    db.refresh(utente)
    return utente


def test_richiedi_consulenza_crea_utente_e_risponde_ok(client, db):
    res = client.post("/consulenze/", json={
        "nome": "Luigi",
        "email": "luigi.consulenza@example.com",
        "discord_tag": "luigi#0001",
        "messaggio": "Vorrei capire da dove iniziare"
    })

    assert res.status_code == 200, res.text

    # get_or_create_user (backend/routers/users.py) traccia il cliente
    # anche per questo canale, così se in futuro prenota una sessione vera
    # con la stessa email lo ritrova invece di duplicarlo.
    utente = db.query(User).filter(User.email == "luigi.consulenza@example.com").first()
    assert utente is not None
    assert utente.nome == "Luigi"


def test_richiedi_consulenza_senza_messaggio_facoltativo(client, db):
    # messaggio e discord_tag sono Optional (vedi backend/schemas/consulenza.py)
    res = client.post("/consulenze/", json={
        "nome": "Peach",
        "email": "peach.consulenza@example.com"
    })
    assert res.status_code == 200, res.text


def test_richiedi_consulenza_email_non_valida_viene_rifiutata(client, db):
    res = client.post("/consulenze/", json={
        "nome": "Bowser",
        "email": "non-e-una-email"
    })
    assert res.status_code == 422  # validazione Pydantic (EmailStr), prima ancora del nostro codice


NOTIFICHE_PACCHETTO = ("invia_conferma_richiesta_pacchetto",
                       "invia_notifica_richiesta_pacchetto_admin",
                       "invia_richiesta_pacchetto_discord")


def _cattura_notifiche_pacchetto(monkeypatch):
    # Una lista di chiamate per funzione, non solo la prima: il test sul
    # doppione (82b-4) deve accorgersi di una seconda notifica.
    import backend.routers.pacchetti_richieste as pacchetti_router
    inviate = {}
    for nome in NOTIFICHE_PACCHETTO:
        monkeypatch.setattr(pacchetti_router, nome,
                            lambda _nome=nome, **kw: inviate.setdefault(_nome, []).append(kw))
    return inviate


def test_senza_login_non_si_chiede_un_pacchetto(client, db, monkeypatch):
    # Voce 82a: il pacchetto si spende solo col login, e la richiesta senza
    # login creava una riga con l'email scritta a mano, diversa da quella
    # che il login Discord avrebbe poi trovato.
    inviate = _cattura_notifiche_pacchetto(monkeypatch)

    res = client.post("/pacchetti-richieste/", json={
        "nome": "Mario", "email": "mario.pacchetto@example.com", "tipo": "intro"
    })

    assert res.status_code == 401
    assert res.json()["detail"] == "login_richiesto"
    assert db.query(User).count() == 0
    assert db.query(PackageRequest).count() == 0
    assert inviate == {}


def test_la_richiesta_usa_il_cliente_del_cookie_non_il_corpo(client, db, monkeypatch):
    # Una pagina vecchia nella cache del browser manda ancora nome, email e
    # tag scritti a mano: si ignorano, e nessuna riga nuova nasce.
    inviate = _cattura_notifiche_pacchetto(monkeypatch)
    utente = _cliente_discord(db)

    res = client.post("/pacchetti-richieste/", cookies=studente_cookies(utente.id, utente.email), json={
        "nome": "Altro Nome", "email": "altra@example.com", "discord_tag": "altro#0001",
        "tipo": "intro", "messaggio": "Interessato al pacchetto introduttivo"
    })

    assert res.status_code == 200, res.text
    assert db.query(User).count() == 1
    richiesta = db.query(PackageRequest).one()
    assert richiesta.user_id == utente.id
    [conferma] = inviate["invia_conferma_richiesta_pacchetto"]
    assert conferma["email_cliente"] == "mario.discord@example.com"
    assert conferma["nome_cliente"] == "mario_discord"
    assert conferma["riferimento"] == f"richiesta {richiesta.id}"
    for nome in ("invia_notifica_richiesta_pacchetto_admin", "invia_richiesta_pacchetto_discord"):
        [chiamata] = inviate[nome]
        assert chiamata["email_cliente"] == "mario.discord@example.com", nome
        assert chiamata["discord_tag"] == "mario_discord", nome
        assert chiamata["messaggio"] == "Interessato al pacchetto introduttivo", nome


def test_richiedi_pacchetto_tipo_non_valido_viene_rifiutato(client, db):
    # "tipo" è un Literal["intro", "team", "tour"] (vedi
    # backend/schemas/pacchetto_richiesta.py) — un valore fuori catalogo
    # deve essere rifiutato dalla validazione, non arrivare al nostro codice
    # (che userebbe CATALOGO_PACCHETTI[tipo] e solleverebbe un KeyError
    # invece di un errore chiaro al client).
    utente = _cliente_discord(db)
    res = client.post("/pacchetti-richieste/", cookies=studente_cookies(utente.id, utente.email),
                      json={"tipo": "non-esiste"})
    assert res.status_code == 422
    assert db.query(PackageRequest).count() == 0


# ─── RICHIESTA SALVATA (voce 82b-4) ───────────────────────────
# Dall'82b-4 la richiesta è una riga in package_requests, che il coach
# attiva o rifiuta dalla sezione Richieste del pannello.

def _chiedi(client, utente, tipo="intro", **campi):
    return client.post("/pacchetti-richieste/", cookies=studente_cookies(utente.id, utente.email),
                       json={"tipo": tipo, **campi})


def test_la_richiesta_si_salva_in_attesa(client, db, monkeypatch):
    _cattura_notifiche_pacchetto(monkeypatch)
    utente = _cliente_discord(db)

    res = _chiedi(client, utente, tipo="team", messaggio="  Vorrei migliorare  ")

    assert res.status_code == 200, res.text
    richiesta = db.query(PackageRequest).one()
    assert (richiesta.user_id, richiesta.tipo, richiesta.stato) == (utente.id, "team", "in_attesa")
    assert richiesta.messaggio == "Vorrei migliorare"
    assert richiesta.package_id is None
    assert richiesta.chiusa_at is None
    assert richiesta.created_at is not None


@pytest.mark.parametrize("corpo", [{"messaggio": ""}, {"messaggio": "   "}, {"messaggio": None}, {}],
                         ids=["vuoto", "spazi", "null", "assente"])
def test_un_messaggio_vuoto_si_salva_come_assente(client, db, monkeypatch, corpo):
    inviate = _cattura_notifiche_pacchetto(monkeypatch)
    utente = _cliente_discord(db)

    assert _chiedi(client, utente, **corpo).status_code == 200

    assert db.query(PackageRequest).one().messaggio is None
    assert inviate["invia_richiesta_pacchetto_discord"][0]["messaggio"] is None


def test_le_notifiche_partono_dopo_il_salvataggio(client, db, monkeypatch):
    # Una notifica che si guasta: la riga resta solo se il commit è già
    # avvenuto, perché senza commit get_db chiude la sessione e la riga
    # sparisce. Contare le righe dentro una finta non basterebbe: nei test
    # tutte le sessioni condividono un solo collegamento (StaticPool), e
    # vedrebbero anche una riga scritta con flush ma non ancora salvata.
    import backend.routers.pacchetti_richieste as pacchetti_router
    def conferma_guasta(**kwargs):
        raise RuntimeError("notifica guasta")
    monkeypatch.setattr(pacchetti_router, "invia_conferma_richiesta_pacchetto", conferma_guasta)
    utente = _cliente_discord(db)

    with pytest.raises(RuntimeError):
        _chiedi(client, utente)

    assert db.query(PackageRequest).count() == 1


def test_un_doppione_in_attesa_riceve_409_senza_notifiche(client, db, monkeypatch):
    inviate = _cattura_notifiche_pacchetto(monkeypatch)
    utente = _cliente_discord(db)

    primo = _chiedi(client, utente)
    secondo = _chiedi(client, utente, messaggio="Ci riprovo")

    assert primo.status_code == 200, primo.text
    assert secondo.status_code == 409
    assert secondo.json()["detail"] == "richiesta_pacchetto_in_attesa"
    assert db.query(PackageRequest).count() == 1
    for nome in NOTIFICHE_PACCHETTO:
        assert len(inviate[nome]) == 1, nome


def test_un_pacchetto_diverso_si_puo_chiedere(client, db, monkeypatch):
    _cattura_notifiche_pacchetto(monkeypatch)
    utente = _cliente_discord(db)

    assert _chiedi(client, utente, tipo="intro").status_code == 200
    assert _chiedi(client, utente, tipo="team").status_code == 200

    assert db.query(PackageRequest).count() == 2


@pytest.mark.parametrize("stato", ["attivata", "rifiutata"])
def test_dopo_una_richiesta_chiusa_se_ne_puo_fare_un_altra(client, db, monkeypatch, stato):
    _cattura_notifiche_pacchetto(monkeypatch)
    utente = _cliente_discord(db)
    db.add(PackageRequest(user_id=utente.id, tipo="intro", stato=stato))
    db.commit()

    assert _chiedi(client, utente).status_code == 200

    assert db.query(PackageRequest).filter(PackageRequest.stato == "in_attesa").count() == 1


# ─── NOME E TAG (pezzo 9.2, voce 49) ──────────────────────────
# Il nome va nell'oggetto dell'email al coach, un header in cui Python
# rifiuta gli a-capo: l'email non partiva. Dal sito non arriva (campo su una
# riga, spazi ai bordi tolti da app.js), da una richiesta diretta sì.

def test_un_a_capo_nel_nome_della_consulenza_diventa_uno_spazio(client, db):
    res = client.post("/consulenze/", json={"nome": "Mario\nRossi", "email": "mario.acapo@example.com"})

    assert res.status_code == 200, res.text
    assert db.query(User).filter(User.email == "mario.acapo@example.com").one().nome == "Mario Rossi"


def test_un_nome_di_soli_spazi_viene_rifiutato(client, db):
    # Il nome è obbligatorio nella consulenza: "   " non è un nome, e un campo
    # vuoto nell'embed Discord farebbe rifiutare l'intero messaggio. Fino
    # alla voce 82a valeva anche per la richiesta di pacchetto, che oggi il
    # nome lo prende dall'account Discord.
    consulenza = client.post("/consulenze/", json={"nome": "   ", "email": "vuoto@example.com"})

    assert consulenza.status_code == 422
    assert db.query(User).count() == 0


def test_un_tag_discord_di_soli_spazi_vale_come_assente(client, db, monkeypatch):
    # Assente, l'embed mostra "non specificato"; di soli spazi arrivava così
    # a Discord, che rifiuta un campo vuoto.
    import backend.routers.consulenza as consulenza_router
    a_discord = []
    monkeypatch.setattr(consulenza_router, "invia_richiesta_consulenza_discord", lambda **kw: a_discord.append(kw))

    res = client.post("/consulenze/", json={"nome": "Luigi", "email": "luigi.tag@example.com", "discord_tag": "   "})

    assert res.status_code == 200, res.text
    assert a_discord[0]["discord_tag"] is None
