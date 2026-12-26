# Copre DELETE /admin/clienti/{id} (backend/routers/admin/clients.py), l'endpoint
# che implementa il diritto alla cancellazione (Art. 17 GDPR): deve
# eliminare cliente, prenotazioni, recensioni, note tecniche e pacchetti
# collegati, e liberare l'ora di ogni prenotazione ancora "confirmed".
# Vedi tests/conftest.py per come sono preparati client/db e perché le
# integrazioni esterne sono finte in tutti questi test.

import csv
import io
import itertools

import pytest
from datetime import datetime, timedelta, timezone

from backend.models.users import User
from backend.models.booking import Booking
from backend.models.ora_prenotata import OraPrenotata
from backend.models.client_note import ClientNote
from backend.models.package import Package
from backend.services.timezone_service import ROME_TZ
from conftest import TestingSessionLocal, admin_headers, apri_ore, iso, studente_cookies

INIZIO = datetime(2030, 1, 7, 12, 0, 0)


_DISCORD_ID = itertools.count(1)


def crea_utente(client, nome="Mario Rossi", email="mario@example.com"):
    """Cliente già registrato, come dopo il primo login Discord.

    Fino al pezzo 8.3 nasceva da POST /users/, tolto con il login
    obbligatorio: la riga si scrive con la sessione dei test (vedi
    crea_utente in tests/test_booking.py). Id ed email servono a
    studente_cookies per prenotare.
    """
    # discord_id come lo scrive il login, unico per riga: dalla voce 82a-2 il
    # pannello assegna pacchetti solo a righe collegate a Discord.
    with TestingSessionLocal() as sessione:
        utente = User(nome=nome, email=email, categoria="senior", discord_tag="mario#0001",
                      discord_id=f"discord-{next(_DISCORD_ID)}")
        sessione.add(utente)
        sessione.commit()
        return {"id": utente.id, "email": utente.email}


def test_elimina_cliente_rimuove_tutti_i_dati_collegati(client, db):
    utente = crea_utente(client)

    apri_ore(db, INIZIO)

    prenotazione = client.post("/bookings/", cookies=studente_cookies(utente["id"], utente["email"]), json={
        "start_time": iso(INIZIO),
        "duration_hours": 1,
        "service_type": "vod_review"
    }).json()

    # Nota tecnica e pacchetto assegnati dall'admin, per verificare che
    # l'eliminazione li travolga entrambi insieme al cliente.
    client.post(f"/admin/clienti/{utente['id']}/note", headers=admin_headers(), json={"nota": "Attenzione ai turni veloci"})
    pacchetto = client.post("/admin/pacchetti", headers=admin_headers(), json={"user_id": utente["id"], "tipo": "intro"})
    assert pacchetto.status_code == 200, pacchetto.text

    res = client.delete(f"/admin/clienti/{utente['id']}", headers=admin_headers())
    assert res.status_code == 200, res.text

    assert db.query(User).filter(User.id == utente["id"]).first() is None
    assert db.query(Booking).filter(Booking.id == prenotazione["id"]).first() is None
    assert db.query(ClientNote).filter(ClientNote.user_id == utente["id"]).count() == 0
    assert db.query(Package).filter(Package.user_id == utente["id"]).count() == 0

    # L'ora occupata dalla prenotazione "confirmed" deve tornare libera,
    # esattamente come farebbe una cancellazione singola (vedi
    # libera_slot_prenotazione in backend/services/booking_service.py).
    assert db.query(OraPrenotata).count() == 0


def test_elimina_cliente_con_richieste_di_pacchetto(client, db):
    """Voce 82b-1. Una richiesta in attesa referenzia il cliente: senza
    cancellarla prima, db.delete(cliente) farebbe scrivere all'ORM NULL in
    user_id (1048 su MySQL). Una richiesta attivata referenzia anche il
    pacchetto, e bloccherebbe la sua cancellazione (1451)."""
    from backend.models.package_request import PackageRequest
    utente = crea_utente(client)
    pacchetto = Package(user_id=utente["id"], tipo="intro", sessioni_totali=2,
                        durata_sessione_ore=2, prezzo_cents=7000)
    db.add(pacchetto)
    db.commit()
    db.add_all([
        PackageRequest(user_id=utente["id"], tipo="team", messaggio="Ciao"),
        PackageRequest(user_id=utente["id"], tipo="intro", stato="attivata", package_id=pacchetto.id),
    ])
    db.commit()

    res = client.delete(f"/admin/clienti/{utente['id']}", headers=admin_headers())

    assert res.status_code == 200, res.text
    assert db.query(PackageRequest).count() == 0
    assert db.query(Package).count() == 0
    assert db.query(User).filter(User.id == utente["id"]).first() is None


def test_elimina_cliente_inesistente_restituisce_404(client, db):
    res = client.delete("/admin/clienti/9999", headers=admin_headers())
    assert res.status_code == 404


def test_elimina_cliente_richiede_login_admin(client, db):
    utente = crea_utente(client)
    res = client.delete(f"/admin/clienti/{utente['id']}")
    assert res.status_code == 401


def test_export_csv_richiede_admin(client, db):
    res = client.get("/admin/export/csv")
    assert res.status_code == 401


def test_export_csv_contiene_le_prenotazioni(client, db):
    utente = crea_utente(client, nome="Federica Test", email="federica.test@example.com")

    apri_ore(db, INIZIO)

    client.post("/bookings/", cookies=studente_cookies(utente["id"], utente["email"]), json={
        "start_time": iso(INIZIO),
        "duration_hours": 1,
        "service_type": "vod_review"
    })

    res = client.get("/admin/export/csv", headers=admin_headers())

    assert res.status_code == 200
    assert "text/csv" in res.headers["content-type"]
    assert "attachment" in res.headers["content-disposition"]

    corpo = res.content.decode("utf-8-sig")  # BOM (vedi export_csv in admin.py), va tolto per confrontare il testo
    assert "Federica Test" in corpo
    assert "federica.test@example.com" in corpo


def test_export_csv_neutralizza_le_formule_scritte_dal_pubblico(client, db):
    """Voce 71: nome e note arrivano dal pubblico e Excel esegue come formula
    ogni cella che comincia con = + - @ (CSV injection). Con un apostrofo
    davanti la cella resta testo; numeri e date non si toccano."""
    nome_ostile = '=HYPERLINK("https://example.com","rimborso")'
    utente = crea_utente(client, nome=nome_ostile, email="formula@example.com")
    with TestingSessionLocal() as sessione:
        sessione.add(Booking(
            user_id=utente["id"], start_time=INIZIO, duration_hours=1,
            price_cents=2000, service_type="vod_review", status="confirmed",
            note_cliente="+1+1", note_admin="@SUM(A1)",
        ))
        sessione.commit()

    res = client.get("/admin/export/csv", headers=admin_headers())

    righe = list(csv.reader(io.StringIO(res.content.decode("utf-8-sig"))))
    intestazione, riga = righe[0], righe[1]
    assert riga[intestazione.index("Nome Cliente")] == "'" + nome_ostile
    assert riga[intestazione.index("Note Cliente")] == "'+1+1"
    assert riga[intestazione.index("Note Admin")] == "'@SUM(A1)"
    assert riga[intestazione.index("Email")] == "formula@example.com"
    assert riga[intestazione.index("Prezzo (€)")] == "20.0"


def _prenotazioni_di_oggi_con_una_cancellata():
    """Mario: confermata, cancellata e no-show oggi; Luigi: solo una cancellata.

    Voce 62: dashboard, analytics e lista clienti contavano le cancellate
    come le altre. Il no-show resta contato (decisione A del 2026-12-15):
    era una prenotazione vera, e ha già il suo riquadro nel tasso.
    """
    mezzogiorno_roma = datetime.now(timezone.utc).astimezone(ROME_TZ).replace(
        hour=12, minute=0, second=0, microsecond=0
    )
    with TestingSessionLocal() as sessione:
        mario = User(nome="Mario", email="mario@example.com", categoria="senior")
        luigi = User(nome="Luigi", email="luigi@example.com", categoria="senior")
        sessione.add_all([mario, luigi])
        sessione.flush()
        for utente, ore_dopo, stato in [
            (mario, 0, "confirmed"), (mario, 1, "cancelled"), (mario, 2, "no_show"),
            (luigi, 3, "cancelled"),
        ]:
            inizio = (mezzogiorno_roma + timedelta(hours=ore_dopo)).astimezone(timezone.utc)
            sessione.add(Booking(
                user_id=utente.id, start_time=inizio.replace(tzinfo=None), duration_hours=1,
                price_cents=2000, service_type="vod_review", status=stato,
            ))
        sessione.commit()
        return mario.id, luigi.id


def test_dashboard_e_analytics_non_contano_le_cancellate(client, db):
    _prenotazioni_di_oggi_con_una_cancellata()

    dashboard = client.get("/admin/dashboard", headers=admin_headers()).json()
    analytics = client.get("/admin/analytics", headers=admin_headers()).json()

    assert dashboard["totale_prenotazioni"] == 2
    assert dashboard["prenotazioni_oggi"] == 2
    assert analytics["servizi_piu_richiesti"] == [{"servizio": "vod_review", "conteggio": 2}]
    # Luigi ha solo cancellato: non è un cliente nuovo. Mario ne ha due.
    assert analytics["clienti_nuovi"] == 0
    assert analytics["clienti_ricorrenti"] == 1


def test_la_colonna_sessioni_non_conta_le_cancellate(client, db):
    mario_id, luigi_id = _prenotazioni_di_oggi_con_una_cancellata()

    clienti = client.get("/admin/clienti", headers=admin_headers()).json()["items"]
    sessioni = {c["id"]: c["sessioni_totali"] for c in clienti}

    assert sessioni == {mario_id: 2, luigi_id: 0}


def test_analytics_esclude_prenotazioni_oltre_i_12_mesi(client, db):
    """
    ANALISI_2026-08-31.md, Area Dati: prima del fix, servizi_piu_richiesti/
    tasso_no_show_percento/clienti_nuovi-ricorrenti includevano TUTTA la
    storia delle prenotazioni (nessun limite temporale), a differenza di
    sessioni_per_mese/incasso_per_mese, già limitati alla finestra —
    decisione esplicita: ora tutte e sei le metriche condividono la stessa
    finestra (12 mesi, MESI_FINESTRA_ANALYTICS in
    backend/routers/admin/dashboard.py). Creiamo la prenotazione
    direttamente sul DB (non via POST /bookings/, che rifiuta orari nel
    passato) per simulare una sessione avvenuta ben oltre 12 mesi fa.
    """
    utente = crea_utente(client, email="storico@example.com")

    prenotazione_vecchia = Booking(
        user_id=utente["id"],
        start_time=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=400),
        duration_hours=1, price_cents=2000,
        service_type="bo3_sparring", status="no_show"
    )
    db.add(prenotazione_vecchia)
    db.commit()

    res = client.get("/admin/analytics", headers=admin_headers())
    assert res.status_code == 200, res.text
    dati = res.json()

    # "bo3_sparring" non deve comparire tra i servizi più richiesti: l'unica
    # prenotazione con questo servizio è oltre la finestra di 12 mesi.
    servizi = [s["servizio"] for s in dati["servizi_piu_richiesti"]]
    assert "bo3_sparring" not in servizi

    # Il no_show vecchio non deve contribuire al tasso di no-show — con
    # nessun'altra prenotazione nel DB di test, il tasso resta 0.
    assert dati["tasso_no_show_percento"] == 0

    # Il cliente non deve comparire né tra i nuovi né tra i ricorrenti,
    # perché la sua unica prenotazione è fuori finestra.
    assert dati["clienti_nuovi"] == 0
    assert dati["clienti_ricorrenti"] == 0


def test_analytics_calcola_correttamente_le_metriche(client, db):
    """
    ANALISI_2026-08-31.md, Area Test: test_analytics_esclude_prenotazioni_oltre_i_12_mesi
    copre solo il confine della finestra — questo test verifica che i
    NUMERI calcolati da dati noti siano quelli giusti (tasso di no-show,
    servizio più richiesto, clienti nuovi vs ricorrenti, incasso totale).
    Le date usate sono tutte "N giorni fa" (mai un mese/anno fisso), per
    non dipendere da quando la suite viene eseguita: le assert non fanno
    mai riferimento a un mese specifico, solo a totali aggregati su tutti
    i mesi restituiti — così restano corrette indipendentemente da come i
    tre giorni scelti si distribuiscono nei bucket mensili.
    """
    utente_1 = crea_utente(client, nome="Cliente Uno", email="uno@example.com")
    utente_2 = crea_utente(client, nome="Cliente Due", email="due@example.com")
    ora = datetime.now(timezone.utc).replace(tzinfo=None)

    def giorni_fa(giorni):
        return ora - timedelta(days=giorni)

    # utente_1: una sola prenotazione, confermata e già passata → "cliente nuovo".
    db.add(Booking(
        user_id=utente_1["id"], start_time=giorni_fa(5),
        duration_hours=1, price_cents=2000,
        service_type="vod_review", status="confirmed"
    ))
    # utente_2: due prenotazioni → "cliente ricorrente" — una confermata e
    # passata, una no_show (entrambe entro la finestra di 12 mesi).
    db.add(Booking(
        user_id=utente_2["id"], start_time=giorni_fa(10),
        duration_hours=1, price_cents=4000,
        service_type="team_building", status="confirmed"
    ))
    db.add(Booking(
        user_id=utente_2["id"], start_time=giorni_fa(3),
        duration_hours=1, price_cents=2000,
        service_type="vod_review", status="no_show"
    ))
    db.commit()

    res = client.get("/admin/analytics", headers=admin_headers())
    assert res.status_code == 200, res.text
    dati = res.json()

    # 2 prenotazioni confermate e già concluse, 1 no_show → tasso di
    # no-show = 1 / (1 + 2) * 100 = 33.3.
    assert dati["tasso_no_show_percento"] == 33.3

    # vod_review compare 2 volte (utente_1 + il no_show di utente_2),
    # team_building 1 sola volta — vod_review deve essere il più richiesto.
    assert dati["servizi_piu_richiesti"][0] == {"servizio": "vod_review", "conteggio": 2}

    # utente_1 ha una sola prenotazione (nuovo), utente_2 ne ha due (ricorrente).
    assert dati["clienti_nuovi"] == 1
    assert dati["clienti_ricorrenti"] == 1

    # Incasso totale sommato su tutti i mesi restituiti: solo le due
    # prenotazioni CONFERMATE contano (il no_show non genera incasso).
    incasso_totale = sum(m["euro"] for m in dati["incasso_per_mese"])
    assert incasso_totale == 60.0


def test_aggiorna_stato_prenotazione(client, db):
    """
    ANALISI_2026-08-31.md, Area Back-end: nuovo_stato viaggiava come query
    param, ora nel body JSON (BookingStatoUpdate) — questa rotta non
    aveva nessuna copertura prima di questo cambio di contratto.
    """
    utente = crea_utente(client)
    apri_ore(db, INIZIO)

    prenotazione = client.post("/bookings/", cookies=studente_cookies(utente["id"], utente["email"]), json={
        "start_time": iso(INIZIO),
        "duration_hours": 1,
        "service_type": "vod_review"
    }).json()

    res = client.patch(
        f"/admin/prenotazioni/{prenotazione['id']}/stato",
        headers=admin_headers(),
        json={"nuovo_stato": "no_show"}
    )
    assert res.status_code == 200, res.text

    db_prenotazione = db.query(Booking).filter(Booking.id == prenotazione["id"]).first()
    assert db_prenotazione.status == "no_show"


def test_aggiorna_stato_rifiuta_valore_non_valido(client, db):
    """Literal in BookingStatoUpdate rifiuta uno stato inventato con 422, prima ancora di eseguire l'endpoint."""
    utente = crea_utente(client)
    apri_ore(db, INIZIO)

    prenotazione = client.post("/bookings/", cookies=studente_cookies(utente["id"], utente["email"]), json={
        "start_time": iso(INIZIO),
        "duration_hours": 1,
        "service_type": "vod_review"
    }).json()

    res = client.patch(
        f"/admin/prenotazioni/{prenotazione['id']}/stato",
        headers=admin_headers(),
        json={"nuovo_stato": "stato-inventato"}
    )
    assert res.status_code == 422


def test_aggiorna_note_prenotazione(client, db):
    """ANALISI_2026-08-31.md, Area Sicurezza: note viaggiava come query param, ora nel body JSON (BookingNoteUpdate)."""
    utente = crea_utente(client)
    apri_ore(db, INIZIO)

    prenotazione = client.post("/bookings/", cookies=studente_cookies(utente["id"], utente["email"]), json={
        "start_time": iso(INIZIO),
        "duration_hours": 1,
        "service_type": "vod_review"
    }).json()

    res = client.patch(
        f"/admin/prenotazioni/{prenotazione['id']}/note",
        headers=admin_headers(),
        json={"note": "Cliente puntuale, buon feeling"}
    )
    assert res.status_code == 200, res.text

    db_prenotazione = db.query(Booking).filter(Booking.id == prenotazione["id"]).first()
    assert db_prenotazione.note_admin == "Cliente puntuale, buon feeling"


# ─── Fuso orario delle date di creazione ──────────────────────
#
# Fino al 2026-09-07 gli orari di sessione erano convertiti in ora italiana
# e le date di creazione no: il pannello mostrava le due cose in due fusi
# diversi, sfalsate di un'ora d'inverno e di due d'estate. Non se ne
# accorgeva nessun test perché nessuno guardava il valore, solo la forma.
#
# Gli orari qui sono scelti a cavallo della mezzanotte apposta: con la
# conversione sbagliata non cambierebbe solo l'ora, cambierebbe il giorno —
# così un'eventuale regressione salta all'occhio invece di nascondersi in
# uno scarto di sessanta minuti.

def test_data_creazione_prenotazione_in_ora_italiana(client, db):
    utente = crea_utente(client)
    prenotazione = Booking(
        user_id=utente["id"], start_time=datetime(2026, 7, 20, 12, 0),
        duration_hours=1, price_cents=2000, service_type="vod_review",
        # 22:30 UTC del 14 luglio = 00:30 del 15 luglio in Italia (CEST, UTC+2).
        created_at=datetime(2026, 7, 14, 22, 30)
    )
    db.add(prenotazione)
    db.commit()

    res = client.get("/admin/prenotazioni", headers=admin_headers())

    assert res.status_code == 200
    assert res.json()["items"][0]["creata_il"] == "15/07/2026 00:30"


def test_data_registrazione_cliente_in_ora_italiana(client, db):
    utente_id = crea_utente(client)["id"]
    utente = db.query(User).filter(User.id == utente_id).first()
    # 23:30 UTC del 14 gennaio = 00:30 del 15 gennaio in Italia (CET, UTC+1).
    utente.created_at = datetime(2026, 1, 14, 23, 30)
    db.commit()

    res = client.get("/admin/clienti", headers=admin_headers())

    assert res.status_code == 200
    assert res.json()["items"][0]["registrato_il"] == "15/01/2026"


# Voce 20: note e pacchetti erano le due viste rimaste fuori, e il pannello
# le mostrava in UTC grezzo ritagliato dal JS ("2026-01-14 23:30").

def test_data_nota_cliente_in_ora_italiana(client, db):
    utente_id = crea_utente(client)["id"]
    # 23:30 UTC del 14 gennaio = 00:30 del 15 gennaio in Italia (CET, UTC+1).
    db.add(ClientNote(user_id=utente_id, nota="Prova", created_at=datetime(2026, 1, 14, 23, 30)))
    db.commit()

    res = client.get(f"/admin/clienti/{utente_id}/note", headers=admin_headers())

    assert res.status_code == 200
    assert res.json()[0]["created_at"] == "15/01/2026 00:30"


def test_data_pacchetto_in_ora_italiana(client, db):
    utente_id = crea_utente(client)["id"]
    # 22:30 UTC del 14 luglio = 00:30 del 15 luglio in Italia (CEST, UTC+2).
    db.add(Package(user_id=utente_id, tipo="intro", sessioni_totali=3, durata_sessione_ore=1,
                   prezzo_cents=5000, created_at=datetime(2026, 7, 14, 22, 30)))
    db.commit()

    res = client.get("/admin/pacchetti", headers=admin_headers())

    assert res.status_code == 200
    assert res.json()[0]["created_at"] == "15/07/2026 00:30"


def test_assegnare_un_pacchetto_avvisa_il_cliente(client, db, monkeypatch):
    """Voce 80: senza questa email il cliente non sapeva quando il pacchetto
    diventava spendibile, e prenotava prima a prezzo pieno."""
    import backend.routers.admin.packages as packages_router
    inviate = []
    monkeypatch.setattr(packages_router, "invia_pacchetto_attivato", lambda **kwargs: inviate.append(kwargs))
    utente = crea_utente(client)

    res = client.post("/admin/pacchetti", headers=admin_headers(),
                      json={"user_id": utente["id"], "tipo": "intro"})

    assert res.status_code == 200, res.text
    assert len(inviate) == 1
    assert inviate[0]["email_cliente"] == "mario@example.com"
    assert inviate[0]["nome_pacchetto"] == "Competitive Intro"
    assert inviate[0]["sessioni_totali"] == res.json()["sessioni_totali"]
    assert inviate[0]["durata_sessione_ore"] == res.json()["durata_sessione_ore"]
    assert inviate[0]["riferimento"] == f"pacchetto {res.json()['id']}"


def test_il_pacchetto_resta_assegnato_se_l_email_non_parte(client, db, monkeypatch):
    """Il pacchetto è pagato: un guasto di Gmail non deve annullarlo."""
    import backend.routers.admin.packages as packages_router
    import backend.services.email_service as email_service

    def gmail_guasto(destinatario, oggetto, corpo_html):
        raise RuntimeError("Gmail non raggiungibile")

    monkeypatch.setattr(packages_router, "invia_pacchetto_attivato", email_service.invia_pacchetto_attivato)
    monkeypatch.setattr(email_service, "_invia_via_gmail", gmail_guasto)
    utente = crea_utente(client)

    res = client.post("/admin/pacchetti", headers=admin_headers(),
                      json={"user_id": utente["id"], "tipo": "intro"})

    assert res.status_code == 200, res.text
    assert db.query(Package).filter(Package.user_id == utente["id"]).count() == 1


def test_non_si_assegna_un_pacchetto_a_un_cliente_senza_discord(client, db, monkeypatch):
    """Voce 82a-2: il pacchetto si spende solo col login, e una riga senza
    discord_id lo riceverebbe solo se un giorno il cliente accedesse con
    un'email Discord identica. Vale anche per le righe anonimizzate, a cui
    la retention toglie il discord_id."""
    import backend.routers.admin.packages as packages_router
    inviate = []
    monkeypatch.setattr(packages_router, "invia_pacchetto_attivato", lambda **kwargs: inviate.append(kwargs))
    utente = User(nome="Luigi", email="luigi.consulenza@example.com")
    db.add(utente)
    db.commit()

    res = client.post("/admin/pacchetti", headers=admin_headers(),
                      json={"user_id": utente.id, "tipo": "intro"})

    assert res.status_code == 409
    assert "Discord" in res.json()["detail"]
    assert db.query(Package).count() == 0
    assert inviate == []


def test_la_lista_clienti_non_contiene_il_telefono(client, db):
    """Voce 36 (P6a = A): il pannello non lo mostrava, e nessun modulo lo raccoglie."""
    crea_utente(client)

    cliente = client.get("/admin/clienti", headers=admin_headers()).json()["items"][0]

    assert "telefono" not in cliente


# ─── EMAIL DEL CLIENTE (voce 82g) ─────────────────────────────
# Il caso del 18/12: la conferma di una prenotazione è tornata indietro con
# 550 (casella chiusa), e l'email salvata al primo login Discord si poteva
# cambiare solo sul database. Decisioni del 25-26/12: la corregge il coach dal
# pannello, su richiesta del cliente (1 = A); solo sulle righe collegate a
# Discord, dove l'email è un recapito e non l'identità (2 = A); nessuna email
# al cliente (3 = A). Che un login Discord successivo non la riscriva lo prova
# già tests/test_discord_auth.py.

def _correggi_email(client, user_id, corpo, headers=None):
    return client.patch(f"/admin/clienti/{user_id}/email",
                        headers=admin_headers() if headers is None else headers, json=corpo)


def _email_salvata(db, user_id):
    # La sessione dei test ha già letto la riga: senza expire_all
    # restituirebbe il valore di prima dell'endpoint.
    db.expire_all()
    return db.get(User, user_id).email


def test_il_coach_corregge_l_email_di_un_cliente(client, db):
    utente = crea_utente(client)

    res = _correggi_email(client, utente["id"], {"email": "Mario.Nuova@Example.com"})

    assert res.status_code == 200, res.text
    assert res.json()["message"] == "Email di Mario Rossi aggiornata."
    # Minuscola come ogni email che entra nel sistema (EmailNormalizzata).
    assert _email_salvata(db, utente["id"]) == "mario.nuova@example.com"


def test_dopo_la_correzione_la_conferma_va_al_nuovo_indirizzo(client, db, monkeypatch):
    """Le email al cliente leggono l'indirizzo dalla riga quando partono: non
    ce n'è una copia da aggiornare. Il cookie aperto prima della correzione
    porta ancora l'email vecchia (claim sub), ma il cliente si ritrova per
    numero (get_studente_opzionale in routers/users.py)."""
    import backend.routers.booking as booking_router
    al_cliente = []
    monkeypatch.setattr(booking_router, "invia_conferma_cliente", lambda **kw: al_cliente.append(kw))
    utente = crea_utente(client)
    cookie_di_prima = studente_cookies(utente["id"], utente["email"])
    assert _correggi_email(client, utente["id"], {"email": "mario.nuova@example.com"}).status_code == 200
    apri_ore(db, INIZIO)

    res = client.post("/bookings/", cookies=cookie_di_prima, json={
        "start_time": iso(INIZIO), "duration_hours": 1, "service_type": "vod_review"
    })

    assert res.status_code == 200, res.text
    assert al_cliente[0]["email_cliente"] == "mario.nuova@example.com"


def test_non_si_corregge_l_email_di_un_cliente_senza_discord(client, db):
    """Decisione 2 = A: senza discord_id l'email è l'identità della riga, che
    al primo login Discord va a chi ha quell'email (routers/discord_auth.py).
    Correggerla deciderebbe a chi andrà."""
    utente = User(nome="Luigi", email="luigi.consulenza@example.com")
    db.add(utente)
    db.commit()

    res = _correggi_email(client, utente.id, {"email": "luigi@example.com"})

    assert res.status_code == 409
    assert res.json()["detail"] == ("Il cliente non ha mai fatto l'accesso con Discord: la sua email decide a chi "
                                    "andrà la riga al primo accesso, e non si corregge dal pannello.")
    assert _email_salvata(db, utente.id) == "luigi.consulenza@example.com"


def test_non_si_corregge_l_email_di_un_cliente_anonimizzato(client, db):
    # La retention toglie anche il discord_id: il messaggio dice il motivo vero.
    utente = User(nome="Cliente anonimizzato", email="anonimizzato-1@anonimizzato.local",
                  anonimizzato_at=datetime(2026, 12, 1))
    db.add(utente)
    db.commit()

    res = _correggi_email(client, utente.id, {"email": "luigi@example.com"})

    assert res.status_code == 409
    assert res.json()["detail"] == "Il cliente è anonimizzato: i suoi dati non si correggono più."
    assert _email_salvata(db, utente.id) == "anonimizzato-1@anonimizzato.local"


def test_un_email_gia_di_un_altro_cliente_riceve_409(client, db):
    """Caso realistico: dopo il rimbalzo il nuovo indirizzo è già su
    un'altra riga, nata da un vecchio modulo senza login (fino alla voce 86
    anche la consulenza). Il coach controlla e decide: l'unione delle due
    righe non c'è. Il nuovo indirizzo arriva con le maiuscole: il confronto
    avviene dopo il minuscolo."""
    utente = crea_utente(client)
    altro = User(nome="Mario Vecchio", email="mario.nuova@example.com")
    db.add(altro)
    db.commit()

    res = _correggi_email(client, utente["id"], {"email": "Mario.Nuova@example.com"})

    assert res.status_code == 409
    assert res.json()["detail"] == f"L'email è già del cliente Mario Vecchio (#{altro.id})."
    assert _email_salvata(db, utente["id"]) == "mario@example.com"


def test_la_stessa_email_riceve_400(client, db):
    utente = crea_utente(client)

    res = _correggi_email(client, utente["id"], {"email": "MARIO@example.com"})

    assert res.status_code == 400
    assert res.json()["detail"] == "L'email è già questa."


@pytest.mark.parametrize("corpo", [
    {},
    {"email": ""},
    {"email": "non-una-email"},
    {"email": "a" * 89 + "@example.com"},
    # Una lettera accentata scritta per sbaglio: MySQL la confonderebbe con
    # quella senza accento, e Gmail non saprebbe spedirla (CorrezioneEmail).
    {"email": "mariò@example.com"},
], ids=["vuoto", "stringa_vuota", "non_email", "101_caratteri", "accentata"])
def test_un_email_non_valida_riceve_422(client, db, corpo):
    utente = crea_utente(client)

    res = _correggi_email(client, utente["id"], corpo)

    assert res.status_code == 422
    assert _email_salvata(db, utente["id"]) == "mario@example.com"


def test_correggere_l_email_di_un_cliente_inesistente_riceve_404(client, db):
    res = _correggi_email(client, 9999, {"email": "luigi@example.com"})

    assert (res.status_code, res.json()["detail"]) == (404, "Cliente non trovato")


def test_correggere_l_email_richiede_l_admin(client, db):
    # Anche il cliente stesso, con il suo cookie, riceve 401 (decisione 1 = A).
    utente = crea_utente(client)

    senza_login = _correggi_email(client, utente["id"], {"email": "luigi@example.com"}, headers={})
    da_cliente = client.patch(f"/admin/clienti/{utente['id']}/email", json={"email": "luigi@example.com"},
                              cookies=studente_cookies(utente["id"], utente["email"]))

    assert (senza_login.status_code, da_cliente.status_code) == (401, 401)
    assert _email_salvata(db, utente["id"]) == "mario@example.com"


# Gare: come in test_una_prenotazione_salvata_durante_l_annullamento_lo_ferma,
# un "intruso" scrive subito prima dell'UPDATE della riga, cioè fra i controlli
# iniziali e la scrittura, quando su MySQL scriverebbe un'altra richiesta. Su
# SQLite c'è una sola connessione: l'intruso scrive nella stessa transazione, e
# il rollback del 409 toglie anche le sue modifiche. I lock veri si provano sul
# MySQL locale.

def _con_intruso_prima_dell_update(sql, azione):
    from sqlalchemy import event
    from conftest import TEST_ENGINE
    scattato = []

    def intruso(conn, cursor, statement, parameters, context, executemany):
        if not scattato and statement.lstrip().upper().startswith("UPDATE USERS"):
            scattato.append(True)
            altro = conn.connection.cursor()
            altro.execute(sql)
            altro.close()

    event.listen(TEST_ENGINE, "before_cursor_execute", intruso)
    try:
        res = azione()
    finally:
        event.remove(TEST_ENGINE, "before_cursor_execute", intruso)
    assert scattato, "l'intruso non è scattato: il test non prova nulla"
    return res


def test_un_email_presa_da_un_altro_nel_frattempo_riceve_409(client, db):
    """Un primo login Discord salva lo stesso indirizzo
    dopo il controllo: il vincolo di unicità ferma l'UPDATE, e il pannello
    riceve un 409 invece di un 500 con l'indirizzo nel log (voce 50)."""
    utente = crea_utente(client)
    sql = "INSERT INTO users (nome, email) VALUES ('Luigi', 'mario.nuova@example.com')"

    res = _con_intruso_prima_dell_update(
        sql, lambda: _correggi_email(client, utente["id"], {"email": "mario.nuova@example.com"}))

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == "L'email è appena stata salvata per un altro cliente: ricarica la lista."
    assert _email_salvata(db, utente["id"]) == "mario@example.com"


@pytest.mark.parametrize("modifica", [
    "UPDATE users SET nome = 'Cliente anonimizzato', email = 'anonimizzato-{id}@anonimizzato.local', "
    "discord_id = NULL, anonimizzato_at = '2026-12-26 03:01:00.000000' WHERE id = {id}",
    "DELETE FROM users WHERE id = {id}",
], ids=["anonimizzato", "eliminato"])
def test_un_cliente_anonimizzato_o_eliminato_nel_frattempo_non_riceve_l_email(client, db, modifica):
    """La retention delle 03:01 UTC, o l'Elimina da un'altra scheda, arriva
    dopo i controlli: l'UPDATE ha la condizione dentro e non trova la riga.
    Senza, una riga appena anonimizzata tornerebbe ad avere un'email vera."""
    utente = crea_utente(client)

    res = _con_intruso_prima_dell_update(
        modifica.format(id=utente["id"]),
        lambda: _correggi_email(client, utente["id"], {"email": "mario.nuova@example.com"}))

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == "Il cliente è cambiato mentre salvavi (anonimizzato o eliminato): ricarica la lista."
    assert _email_salvata(db, utente["id"]) == "mario@example.com"



# ─── RICHIESTE DI PACCHETTO (voce 82b-2) ──────────────────────
# Le richieste salvate dal sito (dall'82b-4) si evadono dal pannello: Attiva
# assegna il pacchetto richiesto, Rifiuta chiude la richiesta con un motivo
# facoltativo. Ogni richiesta si chiude una volta sola.

def crea_richiesta(db, user_id, tipo="intro", **campi):
    from backend.models.package_request import PackageRequest
    richiesta = PackageRequest(user_id=user_id, tipo=tipo, **campi)
    db.add(richiesta)
    db.commit()
    db.refresh(richiesta)
    return richiesta


def _cattura_attivazioni(monkeypatch):
    import backend.routers.admin.packages as packages_router
    inviate = []
    monkeypatch.setattr(packages_router, "invia_pacchetto_attivato", lambda **kwargs: inviate.append(kwargs))
    return inviate


def test_la_lista_delle_richieste_richiede_l_admin(client, db):
    assert client.get("/admin/pacchetti-richieste").status_code == 401


def test_la_lista_delle_richieste_filtra_per_stato_in_ora_di_roma(client, db):
    utente = crea_utente(client)
    # 22:30 UTC del 14 luglio = 00:30 del 15 luglio in Italia (CEST, UTC+2).
    crea_richiesta(db, utente["id"], messaggio="Vorrei il pacchetto", created_at=datetime(2026, 7, 14, 22, 30))
    crea_richiesta(db, utente["id"], tipo="team", stato="rifiutata", motivo="Non ha pagato",
                   chiusa_at=datetime(2026, 7, 16, 8, 0))

    tutte = client.get("/admin/pacchetti-richieste", headers=admin_headers()).json()
    in_attesa = client.get("/admin/pacchetti-richieste?stato=in_attesa", headers=admin_headers()).json()

    assert tutte["totale"] == 2
    assert in_attesa["totale"] == 1
    richiesta = in_attesa["items"][0]
    assert richiesta["stato"] == "in_attesa"
    assert richiesta["tipo"] == "intro"
    assert richiesta["messaggio"] == "Vorrei il pacchetto"
    assert richiesta["creata_il"] == "15/07/2026 00:30"
    assert richiesta["chiusa_il"] is None
    assert richiesta["cliente"]["email"] == "mario@example.com"
    rifiutata = next(r for r in tutte["items"] if r["stato"] == "rifiutata")
    assert rifiutata["motivo"] == "Non ha pagato"
    assert rifiutata["chiusa_il"] == "16/07/2026 10:00"


def test_uno_stato_sconosciuto_nella_lista_riceve_422(client, db):
    res = client.get("/admin/pacchetti-richieste?stato=boh", headers=admin_headers())
    assert res.status_code == 422


def test_attivare_una_richiesta_assegna_il_pacchetto_richiesto(client, db, monkeypatch):
    inviate = _cattura_attivazioni(monkeypatch)
    utente = crea_utente(client)
    richiesta = crea_richiesta(db, utente["id"], tipo="team")

    res = client.post(f"/admin/pacchetti-richieste/{richiesta.id}/attiva", headers=admin_headers())

    assert res.status_code == 200, res.text
    pacchetto = db.query(Package).one()
    assert pacchetto.tipo == "team"
    assert pacchetto.user_id == utente["id"]
    db.refresh(richiesta)
    assert richiesta.stato == "attivata"
    assert richiesta.package_id == pacchetto.id
    assert richiesta.chiusa_at is not None
    assert len(inviate) == 1
    assert inviate[0]["riferimento"] == f"pacchetto {pacchetto.id}"


def test_una_richiesta_si_attiva_una_volta_sola(client, db, monkeypatch):
    # Doppio clic, o due schede aperte: un solo pacchetto, una sola email,
    # un solo incasso.
    inviate = _cattura_attivazioni(monkeypatch)
    utente = crea_utente(client)
    richiesta = crea_richiesta(db, utente["id"])

    primo = client.post(f"/admin/pacchetti-richieste/{richiesta.id}/attiva", headers=admin_headers())
    secondo = client.post(f"/admin/pacchetti-richieste/{richiesta.id}/attiva", headers=admin_headers())

    assert primo.status_code == 200, primo.text
    assert secondo.status_code == 409
    assert db.query(Package).count() == 1
    assert len(inviate) == 1


def test_la_gara_fra_due_attivazioni_la_vince_una_sola(client, db, monkeypatch):
    """Due attivazioni simultanee: la seconda legge la richiesta ancora in
    attesa, ma prima che scriva la prima l'ha già chiusa. Il gancio sulla
    verifica del cliente, che sta fra la lettura e la scrittura, chiude la
    richiesta da un'altra sessione e fa il commit: l'UPDATE condizionale
    non trova più "in_attesa" e la richiesta perde, senza pacchetto."""
    import backend.routers.admin.packages as packages_router
    inviate = _cattura_attivazioni(monkeypatch)
    utente = crea_utente(client)
    richiesta = crea_richiesta(db, utente["id"])
    verifica_vera = packages_router._verifica_assegnabile

    def verifica_mentre_un_altro_attiva(cliente):
        verifica_vera(cliente)
        from backend.models.package_request import PackageRequest
        with TestingSessionLocal() as altra:
            altra.query(PackageRequest).filter(PackageRequest.id == richiesta.id).update({"stato": "attivata"})
            altra.commit()

    monkeypatch.setattr(packages_router, "_verifica_assegnabile", verifica_mentre_un_altro_attiva)

    res = client.post(f"/admin/pacchetti-richieste/{richiesta.id}/attiva", headers=admin_headers())

    assert res.status_code == 409
    assert db.query(Package).count() == 0
    assert inviate == []


def test_attivare_per_un_cliente_senza_discord_lascia_la_richiesta_in_attesa(client, db, monkeypatch):
    inviate = _cattura_attivazioni(monkeypatch)
    utente = User(nome="Luigi", email="luigi.richiesta@example.com")
    db.add(utente)
    db.commit()
    richiesta = crea_richiesta(db, utente.id)

    res = client.post(f"/admin/pacchetti-richieste/{richiesta.id}/attiva", headers=admin_headers())

    assert res.status_code == 409
    assert "Discord" in res.json()["detail"]
    db.refresh(richiesta)
    assert richiesta.stato == "in_attesa"
    assert db.query(Package).count() == 0
    assert inviate == []


def test_attivare_un_tipo_uscito_dal_catalogo_riceve_409(client, db, monkeypatch):
    # Una richiesta salvata con un tipo che il listino non ha più: un
    # KeyError sarebbe un 500.
    _cattura_attivazioni(monkeypatch)
    utente = crea_utente(client)
    richiesta = crea_richiesta(db, utente["id"], tipo="vecchio")

    res = client.post(f"/admin/pacchetti-richieste/{richiesta.id}/attiva", headers=admin_headers())

    assert res.status_code == 409
    db.refresh(richiesta)
    assert richiesta.stato == "in_attesa"


@pytest.mark.parametrize("corpo, motivo_salvato", [
    ({"motivo": "  Non ha pagato  "}, "Non ha pagato"),
    ({"motivo": "   "}, None),
    ({}, None),
], ids=["con_motivo", "motivo_vuoto", "senza_motivo"])
def test_rifiutare_una_richiesta_la_chiude_senza_pacchetto(client, db, monkeypatch, corpo, motivo_salvato):
    inviate = _cattura_attivazioni(monkeypatch)
    utente = crea_utente(client)
    richiesta = crea_richiesta(db, utente["id"])

    res = client.post(f"/admin/pacchetti-richieste/{richiesta.id}/rifiuta", headers=admin_headers(), json=corpo)

    assert res.status_code == 200, res.text
    db.refresh(richiesta)
    assert richiesta.stato == "rifiutata"
    assert richiesta.motivo == motivo_salvato
    assert richiesta.chiusa_at is not None
    assert db.query(Package).count() == 0
    assert inviate == []


def test_un_motivo_troppo_lungo_riceve_422(client, db):
    utente = crea_utente(client)
    richiesta = crea_richiesta(db, utente["id"])

    res = client.post(f"/admin/pacchetti-richieste/{richiesta.id}/rifiuta", headers=admin_headers(),
                      json={"motivo": "x" * 501})

    assert res.status_code == 422
    db.refresh(richiesta)
    assert richiesta.stato == "in_attesa"


@pytest.mark.parametrize("prima, poi", [
    ("attiva", "rifiuta"), ("rifiuta", "attiva"), ("rifiuta", "rifiuta"),
])
def test_una_richiesta_chiusa_non_si_riapre(client, db, monkeypatch, prima, poi):
    _cattura_attivazioni(monkeypatch)
    utente = crea_utente(client)
    richiesta = crea_richiesta(db, utente["id"])

    assert client.post(f"/admin/pacchetti-richieste/{richiesta.id}/{prima}", headers=admin_headers(), json={}).status_code == 200
    res = client.post(f"/admin/pacchetti-richieste/{richiesta.id}/{poi}", headers=admin_headers(), json={})

    assert res.status_code == 409
    assert db.query(Package).count() == (1 if prima == "attiva" else 0)


@pytest.mark.parametrize("azione", ["attiva", "rifiuta"])
def test_una_richiesta_inesistente_riceve_404(client, db, azione):
    res = client.post(f"/admin/pacchetti-richieste/999/{azione}", headers=admin_headers(), json={})
    assert res.status_code == 404


@pytest.mark.parametrize("azione", ["attiva", "rifiuta"])
def test_attiva_e_rifiuta_richiedono_l_admin(client, db, azione):
    res = client.post(f"/admin/pacchetti-richieste/1/{azione}", json={})
    assert res.status_code == 401



# ─── GUARDIA SUL BOTTONE «PACCHETTO» (voce 82b-4) ─────────────
# Con una richiesta in attesa dello stesso tipo, il pacchetto si assegna
# dall'Attiva: dal bottone nascerebbe il pacchetto lasciando la richiesta
# aperta, e un Attiva successivo ne creerebbe un secondo.

def test_il_bottone_pacchetto_rimanda_alla_richiesta_in_attesa(client, db, monkeypatch):
    inviate = _cattura_attivazioni(monkeypatch)
    utente = crea_utente(client)
    richiesta = crea_richiesta(db, utente["id"], tipo="team")

    res = client.post("/admin/pacchetti", headers=admin_headers(), json={"user_id": utente["id"], "tipo": "team"})

    assert res.status_code == 409
    assert "Richieste" in res.json()["detail"]
    assert db.query(Package).count() == 0
    assert inviate == []
    db.refresh(richiesta)
    assert richiesta.stato == "in_attesa"


@pytest.mark.parametrize("tipo_richiesta, stato", [("intro", "in_attesa"), ("team", "attivata"), ("team", "rifiutata")],
                         ids=["altro_tipo", "attivata", "rifiutata"])
def test_il_bottone_pacchetto_ignora_le_altre_richieste(client, db, monkeypatch, tipo_richiesta, stato):
    _cattura_attivazioni(monkeypatch)
    utente = crea_utente(client)
    crea_richiesta(db, utente["id"], tipo=tipo_richiesta, stato=stato)

    res = client.post("/admin/pacchetti", headers=admin_headers(), json={"user_id": utente["id"], "tipo": "team"})

    assert res.status_code == 200, res.text
    assert db.query(Package).count() == 1



# ─── ANNULLAMENTO DEL PACCHETTO, LO SPAZIO (voce 82c-1) ───────
# Un pacchetto nasce valido: data di annullamento e storno vuoti. Li
# scriverà solo l'Annulla dell'82c-3.

@pytest.mark.parametrize("via", ["bottone", "attiva"])
def test_un_pacchetto_nuovo_non_e_annullato(client, db, monkeypatch, via):
    _cattura_attivazioni(monkeypatch)
    utente = crea_utente(client)
    if via == "bottone":
        res = client.post("/admin/pacchetti", headers=admin_headers(), json={"user_id": utente["id"], "tipo": "intro"})
    else:
        richiesta = crea_richiesta(db, utente["id"])
        res = client.post(f"/admin/pacchetti-richieste/{richiesta.id}/attiva", headers=admin_headers())

    assert res.status_code == 200, res.text
    pacchetto = db.query(Package).one()
    assert pacchetto.annullato_at is None
    assert pacchetto.storno_cents is None


# ─── ANNULLA DEL PACCHETTO (voce 82c-3) ───────────────────────
# Decisioni del 22/12: il rimborso lo scrive il coach, da 0 al prezzo; con
# prenotazioni future l'Annulla si rifiuta e le elenca (numero, data e ora);
# nessuna email al cliente; la richiesta collegata resta "attivata". Un
# pacchetto si annulla una volta sola, come una richiesta si chiude una volta
# sola.

PRENOTAZIONE_FUTURA = datetime(2030, 1, 7, 12, 0, 0)  # 13:00 a Roma (CET)


def _pacchetto_da_annullare(db, user_id, prezzo_cents=7000):
    pacchetto = Package(user_id=user_id, tipo="intro", sessioni_totali=2, sessioni_usate=0,
                        durata_sessione_ore=2, prezzo_cents=prezzo_cents)
    db.add(pacchetto)
    db.commit()
    db.refresh(pacchetto)
    return pacchetto


def _prenotazione_del_pacchetto(db, user_id, pacchetto_id, inizio, stato="confirmed"):
    prenotazione = Booking(user_id=user_id, start_time=inizio, duration_hours=2, price_cents=0,
                           service_type="team_building", status=stato, package_id=pacchetto_id)
    db.add(prenotazione)
    db.commit()
    return prenotazione


def _annulla(client, pacchetto_id, corpo):
    return client.post(f"/admin/pacchetti/{pacchetto_id}/annulla", headers=admin_headers(), json=corpo)


def _stato_annullamento(db, pacchetto_id):
    # La sessione dei test ha già letto il pacchetto: senza expire_all
    # restituirebbe i valori di prima dell'endpoint.
    db.expire_all()
    pacchetto = db.get(Package, pacchetto_id)
    return pacchetto.annullato_at, pacchetto.storno_cents


def test_annullare_un_pacchetto_salva_data_e_rimborso(client, db, monkeypatch):
    from backend.services.timezone_service import formatta_data_ora_rome
    inviate = _cattura_attivazioni(monkeypatch)
    utente = crea_utente(client)
    pacchetto = _pacchetto_da_annullare(db, utente["id"])
    richiesta = crea_richiesta(db, utente["id"], stato="attivata", package_id=pacchetto.id)

    res = _annulla(client, pacchetto.id, {"storno_cents": 3500})

    assert res.status_code == 200, res.text
    annullato_at, storno = _stato_annullamento(db, pacchetto.id)
    assert annullato_at is not None
    assert storno == 3500
    # Ora di Roma come created_at (voce 20): confronto con il valore salvato,
    # non con un'ora calcolata a parte che potrebbe cadere nel minuto dopo.
    assert res.json()["annullato_at"] == " ".join(formatta_data_ora_rome(annullato_at))
    assert res.json()["storno_cents"] == 3500
    # Decisione 5: nessuna email. La richiesta collegata resta com'era.
    assert inviate == []
    db.refresh(richiesta)
    assert richiesta.stato == "attivata"


@pytest.mark.parametrize("storno", [0, 7000])
def test_il_rimborso_va_da_zero_al_prezzo(client, db, storno):
    # 0: annullamento senza rimborso. Il prezzo intero: pacchetto assegnato
    # per errore.
    utente = crea_utente(client)
    pacchetto = _pacchetto_da_annullare(db, utente["id"])

    res = _annulla(client, pacchetto.id, {"storno_cents": storno})

    assert res.status_code == 200, res.text
    assert _stato_annullamento(db, pacchetto.id)[1] == storno


def test_un_rimborso_oltre_il_prezzo_e_rifiutato(client, db):
    utente = crea_utente(client)
    pacchetto = _pacchetto_da_annullare(db, utente["id"])

    res = _annulla(client, pacchetto.id, {"storno_cents": 7001})

    assert res.status_code == 400
    assert res.json()["detail"] == "Il rimborso non può superare il prezzo del pacchetto (€70.00)."
    assert _stato_annullamento(db, pacchetto.id) == (None, None)


# true, "500" e 5.0 Pydantic li convertirebbe da sé (in 1, 500 e 5): un
# bug del pannello che manda false registrerebbe un rimborso di 0.
@pytest.mark.parametrize("corpo", [
    {}, {"storno_cents": -1}, {"storno_cents": None}, {"storno_cents": True}, {"storno_cents": False},
    {"storno_cents": "500"}, {"storno_cents": 5.0}, {"storno_cents": 5.5},
])
def test_un_rimborso_non_valido_riceve_422(client, db, corpo):
    utente = crea_utente(client)
    pacchetto = _pacchetto_da_annullare(db, utente["id"])

    res = _annulla(client, pacchetto.id, corpo)

    assert res.status_code == 422
    assert _stato_annullamento(db, pacchetto.id) == (None, None)


def test_annullare_un_pacchetto_inesistente_riceve_404(client, db):
    res = _annulla(client, 999, {"storno_cents": 0})

    assert res.status_code == 404
    assert res.json()["detail"] == "Pacchetto non trovato"


def test_annullare_richiede_l_admin(client, db):
    utente = crea_utente(client)
    pacchetto = _pacchetto_da_annullare(db, utente["id"])

    res = client.post(f"/admin/pacchetti/{pacchetto.id}/annulla", json={"storno_cents": 0})

    assert res.status_code == 401
    assert _stato_annullamento(db, pacchetto.id) == (None, None)


def test_un_pacchetto_si_annulla_una_volta_sola(client, db):
    # Doppio clic, o due schede aperte: un solo storno, quello del primo.
    utente = crea_utente(client)
    pacchetto = _pacchetto_da_annullare(db, utente["id"])

    primo = _annulla(client, pacchetto.id, {"storno_cents": 3500})
    secondo = _annulla(client, pacchetto.id, {"storno_cents": 7000})

    assert primo.status_code == 200, primo.text
    assert secondo.status_code == 409
    assert secondo.json()["detail"] == "Il pacchetto è già stato annullato: ricarica la lista."
    assert _stato_annullamento(db, pacchetto.id)[1] == 3500


def test_una_prenotazione_futura_blocca_l_annullamento(client, db):
    utente = crea_utente(client)
    pacchetto = _pacchetto_da_annullare(db, utente["id"])
    _prenotazione_del_pacchetto(db, utente["id"], pacchetto.id, PRENOTAZIONE_FUTURA)

    res = _annulla(client, pacchetto.id, {"storno_cents": 3500})

    assert res.status_code == 409
    assert res.json()["detail"] == ("Il pacchetto ha 1 prenotazione futura (07/01/2030 13:00): "
                                    "cancellala dalla sezione Prenotazioni, poi annulla il pacchetto.")
    # Il rollback toglie anche data e storno già scritti dall'UPDATE.
    assert _stato_annullamento(db, pacchetto.id) == (None, None)


def test_le_prenotazioni_future_sono_elencate_in_ordine(client, db):
    # Anche un no_show futuro blocca: segnato per errore, può tornare
    # confirmed (transizione ammessa in admin/bookings.py).
    utente = crea_utente(client)
    pacchetto = _pacchetto_da_annullare(db, utente["id"])
    _prenotazione_del_pacchetto(db, utente["id"], pacchetto.id, PRENOTAZIONE_FUTURA + timedelta(days=7), stato="no_show")
    _prenotazione_del_pacchetto(db, utente["id"], pacchetto.id, PRENOTAZIONE_FUTURA)
    # Senza questo indice SQLite legge le righe nell'ordine di inserimento,
    # come MySQL quando passa dall'indice della chiave esterna package_id.
    # Con l'indice le darebbe già ordinate per data, e il test passerebbe
    # anche senza l'order_by dell'endpoint. Lo schema si ricrea a ogni test.
    from sqlalchemy import text
    db.execute(text("DROP INDEX ix_bookings_start_time"))
    db.commit()

    res = _annulla(client, pacchetto.id, {"storno_cents": 0})

    assert res.status_code == 409
    assert res.json()["detail"] == ("Il pacchetto ha 2 prenotazioni future (07/01/2030 13:00, 14/01/2030 13:00): "
                                    "cancellale dalla sezione Prenotazioni, poi annulla il pacchetto.")
    assert _stato_annullamento(db, pacchetto.id) == (None, None)


@pytest.mark.parametrize("caso", ["passata", "futura_cancellata", "futura_di_un_altro_pacchetto"])
def test_le_altre_prenotazioni_non_bloccano(client, db, caso):
    # Una prenotazione passata è una sessione usata; una cancellata ha già
    # restituito il credito; quella di un altro pacchetto non c'entra.
    utente = crea_utente(client)
    pacchetto = _pacchetto_da_annullare(db, utente["id"])
    if caso == "passata":
        _prenotazione_del_pacchetto(db, utente["id"], pacchetto.id, datetime(2020, 1, 7, 12, 0))
    elif caso == "futura_cancellata":
        _prenotazione_del_pacchetto(db, utente["id"], pacchetto.id, PRENOTAZIONE_FUTURA, stato="cancelled")
    else:
        altro = _pacchetto_da_annullare(db, utente["id"])
        _prenotazione_del_pacchetto(db, utente["id"], altro.id, PRENOTAZIONE_FUTURA)

    res = _annulla(client, pacchetto.id, {"storno_cents": 0})

    assert res.status_code == 200, res.text


def test_una_prenotazione_salvata_durante_l_annullamento_lo_ferma(client, db):
    """Il conteggio delle prenotazioni future viene DOPO l'UPDATE che blocca
    la riga del pacchetto. L'"intruso" scatta subito prima di quell'UPDATE e
    inserisce una prenotazione futura, come create_booking che la salva
    proprio allora: contata prima dell'UPDATE sfuggirebbe, e nascerebbe una
    sessione futura su un pacchetto annullato. Su SQLite c'è una sola
    connessione, quindi il test prova l'ordine ma non il lock condiviso del
    conteggio: quello si prova sul MySQL locale. La prenotazione dell'intruso
    sta nella stessa transazione, e sparisce con il rollback del 409."""
    from sqlalchemy import event
    from conftest import TEST_ENGINE
    utente = crea_utente(client)
    pacchetto = _pacchetto_da_annullare(db, utente["id"])
    scattato = []

    def intruso(conn, cursor, statement, parameters, context, executemany):
        if not scattato and statement.lstrip().upper().startswith("UPDATE PACKAGES"):
            scattato.append(True)
            altro = conn.connection.cursor()
            # Formato di SQLAlchemy per i DateTime su SQLite: confrontato come
            # testo, un formato diverso sbaglierebbe il "dopo adesso".
            altro.execute(
                "INSERT INTO bookings (user_id, start_time, duration_hours, price_cents, service_type, status, "
                "package_id, reminder_sent, review_email_sent) VALUES (?, ?, 2, 0, 'team_building', 'confirmed', ?, 0, 0)",
                (utente["id"], PRENOTAZIONE_FUTURA.strftime("%Y-%m-%d %H:%M:%S.%f"), pacchetto.id))
            altro.close()

    event.listen(TEST_ENGINE, "before_cursor_execute", intruso)
    try:
        res = _annulla(client, pacchetto.id, {"storno_cents": 3500})
    finally:
        event.remove(TEST_ENGINE, "before_cursor_execute", intruso)

    assert scattato, "l'intruso non è scattato: il test non prova nulla"
    assert res.status_code == 409, res.text
    assert "1 prenotazione futura" in res.json()["detail"]
    assert _stato_annullamento(db, pacchetto.id) == (None, None)


def test_un_pacchetto_annullato_sparisce_dai_pacchetti_del_cliente(client, db):
    utente = crea_utente(client)
    pacchetto = _pacchetto_da_annullare(db, utente["id"])
    cookies = studente_cookies(utente["id"], utente["email"])
    assert len(client.get("/users/pacchetti-attivi", cookies=cookies).json()) == 1

    assert _annulla(client, pacchetto.id, {"storno_cents": 0}).status_code == 200

    assert client.get("/users/pacchetti-attivi", cookies=cookies).json() == []


def test_la_lista_pacchetti_mostra_l_annullamento(client, db):
    utente = crea_utente(client)
    valido = _pacchetto_da_annullare(db, utente["id"])
    annullato = _pacchetto_da_annullare(db, utente["id"])
    assert _annulla(client, annullato.id, {"storno_cents": 1200}).status_code == 200

    pacchetti = {p["id"]: p for p in client.get("/admin/pacchetti", headers=admin_headers()).json()}

    assert pacchetti[valido.id]["annullato_at"] is None
    assert pacchetti[valido.id]["storno_cents"] is None
    assert pacchetti[annullato.id]["annullato_at"] is not None
    assert pacchetti[annullato.id]["storno_cents"] == 1200


# ─── SCHEDA PACCHETTI CON IL CLIENTE (voce 82c-5) ─────────────
# L'Annulla è un'azione sui soldi: il pannello deve dire di chi è il
# pacchetto, non solo "#12".

def test_la_lista_pacchetti_dice_di_chi_e_il_pacchetto(client, db):
    utente = crea_utente(client, nome="Mario Rossi", email="mario@example.com")
    _pacchetto_da_annullare(db, utente["id"])

    pacchetto = client.get("/admin/pacchetti", headers=admin_headers()).json()[0]

    assert pacchetto["user"] == {"id": utente["id"], "nome": "Mario Rossi", "email": "mario@example.com"}


def test_la_lista_pacchetti_legge_i_clienti_in_una_sola_query(client, db):
    # Con il cliente letto pigramente, riga per riga, venti pacchetti
    # farebbero ventuno query: joinedload li prende tutti con un JOIN.
    from sqlalchemy import event
    from conftest import TEST_ENGINE
    for n in range(3):
        utente = crea_utente(client, nome=f"Cliente {n}", email=f"cliente{n}@example.com")
        _pacchetto_da_annullare(db, utente["id"])
    db.expire_all()
    select = []

    def conta(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            select.append(statement)

    event.listen(TEST_ENGINE, "before_cursor_execute", conta)
    try:
        res = client.get("/admin/pacchetti", headers=admin_headers())
    finally:
        event.remove(TEST_ENGINE, "before_cursor_execute", conta)

    assert res.status_code == 200
    assert {p["user"]["nome"] for p in res.json()} == {"Cliente 0", "Cliente 1", "Cliente 2"}
    # Due: i pacchetti con i clienti, e dall'82d le prenotazioni future di
    # tutti i pacchetti. Con i clienti letti uno per uno sarebbero cinque.
    assert len(select) == 2, select


# ─── LEGAME PACCHETTO-PRENOTAZIONI VISIBILE (voce 82d) ────────
# Una sessione pagata col pacchetto compariva solo come "€0.00", e la
# scheda Pacchetti non diceva quali sessioni aveva in calendario.

def _conta_select(client, url):
    from sqlalchemy import event
    from conftest import TEST_ENGINE
    select = []

    def conta(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            select.append(statement)

    event.listen(TEST_ENGINE, "before_cursor_execute", conta)
    try:
        res = client.get(url, headers=admin_headers())
    finally:
        event.remove(TEST_ENGINE, "before_cursor_execute", conta)
    assert res.status_code == 200, res.text
    return res, len(select)


def test_la_lista_prenotazioni_dice_di_quale_pacchetto_e_la_sessione(client, db):
    utente = crea_utente(client)
    pacchetto = _pacchetto_da_annullare(db, utente["id"])
    _prenotazione_del_pacchetto(db, utente["id"], pacchetto.id, PRENOTAZIONE_FUTURA)
    db.add(Booking(user_id=utente["id"], start_time=PRENOTAZIONE_FUTURA + timedelta(days=1), duration_hours=1,
                   price_cents=2000, service_type="vod_review", status="confirmed"))
    db.commit()

    righe = client.get("/admin/prenotazioni", headers=admin_headers()).json()["items"]

    per_prezzo = {r["prezzo_euro"]: r["pacchetto"] for r in righe}
    assert per_prezzo[0.0] == {"id": pacchetto.id, "tipo": "intro", "annullato": False}
    assert per_prezzo[20.0] is None


def test_la_lista_prenotazioni_dice_se_il_pacchetto_e_annullato(client, db):
    utente = crea_utente(client)
    pacchetto = _pacchetto_da_annullare(db, utente["id"])
    _prenotazione_del_pacchetto(db, utente["id"], pacchetto.id, datetime(2020, 1, 7, 12, 0))
    assert _annulla(client, pacchetto.id, {"storno_cents": 0}).status_code == 200

    riga = client.get("/admin/prenotazioni", headers=admin_headers()).json()["items"][0]

    assert riga["pacchetto"]["annullato"] is True


def test_la_lista_prenotazioni_non_rilegge_il_pacchetto_riga_per_riga(client, db):
    # Il numero di query non deve crescere con le righe: con il pacchetto
    # letto pigramente, ogni prenotazione ne aggiungerebbe una.
    utente = crea_utente(client)
    pacchetto = _pacchetto_da_annullare(db, utente["id"])
    _prenotazione_del_pacchetto(db, utente["id"], pacchetto.id, PRENOTAZIONE_FUTURA)
    db.expire_all()
    _, con_una = _conta_select(client, "/admin/prenotazioni")

    for n in range(1, 3):
        altro = _pacchetto_da_annullare(db, utente["id"])
        _prenotazione_del_pacchetto(db, utente["id"], altro.id, PRENOTAZIONE_FUTURA + timedelta(days=n))
    db.expire_all()
    res, con_tre = _conta_select(client, "/admin/prenotazioni")

    assert len(res.json()["items"]) == 3
    assert con_tre == con_una


def test_il_csv_ha_la_colonna_del_pacchetto(client, db):
    utente = crea_utente(client)
    pacchetto = _pacchetto_da_annullare(db, utente["id"])
    _prenotazione_del_pacchetto(db, utente["id"], pacchetto.id, PRENOTAZIONE_FUTURA)
    db.add(Booking(user_id=utente["id"], start_time=PRENOTAZIONE_FUTURA + timedelta(days=1), duration_hours=1,
                   price_cents=2000, service_type="vod_review", status="confirmed"))
    db.commit()

    res = client.get("/admin/export/csv", headers=admin_headers())

    righe = list(csv.reader(io.StringIO(res.content.decode("utf-8-sig"))))
    intestazione = righe[0]
    colonna = {r[intestazione.index("Prezzo (€)")]: r[intestazione.index("Pacchetto")] for r in righe[1:]}
    assert colonna == {"0.0": f"Competitive Intro #{pacchetto.id}", "20.0": ""}


def test_il_csv_non_rilegge_il_pacchetto_riga_per_riga(client, db):
    # L'export non è paginato: senza joinedload ogni pacchetto distinto
    # costerebbe una query in più.
    utente = crea_utente(client)
    pacchetto = _pacchetto_da_annullare(db, utente["id"])
    _prenotazione_del_pacchetto(db, utente["id"], pacchetto.id, PRENOTAZIONE_FUTURA)
    db.expire_all()
    _, con_uno = _conta_select(client, "/admin/export/csv")

    for n in range(1, 3):
        altro = _pacchetto_da_annullare(db, utente["id"])
        _prenotazione_del_pacchetto(db, utente["id"], altro.id, PRENOTAZIONE_FUTURA + timedelta(days=n))
    db.expire_all()
    _, con_tre = _conta_select(client, "/admin/export/csv")

    assert con_tre == con_uno


def test_la_lista_pacchetti_elenca_le_prenotazioni_future(client, db):
    # Solo le future e non cancellate del pacchetto, in ordine: le stesse
    # che l'Annulla rifiuterebbe. Un no_show futuro conta, come nell'Annulla.
    utente = crea_utente(client)
    pacchetto = _pacchetto_da_annullare(db, utente["id"])
    altro = _pacchetto_da_annullare(db, utente["id"])
    _prenotazione_del_pacchetto(db, utente["id"], pacchetto.id, PRENOTAZIONE_FUTURA + timedelta(days=7), stato="no_show")
    _prenotazione_del_pacchetto(db, utente["id"], pacchetto.id, PRENOTAZIONE_FUTURA)
    _prenotazione_del_pacchetto(db, utente["id"], pacchetto.id, PRENOTAZIONE_FUTURA + timedelta(days=1), stato="cancelled")
    _prenotazione_del_pacchetto(db, utente["id"], pacchetto.id, datetime(2020, 1, 7, 12, 0))
    _prenotazione_del_pacchetto(db, utente["id"], altro.id, PRENOTAZIONE_FUTURA + timedelta(days=2))
    # Come in test_le_prenotazioni_future_sono_elencate_in_ordine: con
    # l'indice SQLite darebbe le date già in ordine anche senza order_by.
    from sqlalchemy import text
    db.execute(text("DROP INDEX ix_bookings_start_time"))
    db.commit()

    pacchetti = {p["id"]: p for p in client.get("/admin/pacchetti", headers=admin_headers()).json()}

    assert pacchetti[pacchetto.id]["prenotazioni_future"] == ["07/01/2030 13:00", "14/01/2030 13:00"]
    assert pacchetti[altro.id]["prenotazioni_future"] == ["09/01/2030 13:00"]
    # Lista e Annulla dicono la stessa cosa.
    res = _annulla(client, pacchetto.id, {"storno_cents": 0})
    assert res.status_code == 409
    assert "(07/01/2030 13:00, 14/01/2030 13:00)" in res.json()["detail"]


def test_un_pacchetto_senza_prenotazioni_future_ha_la_lista_vuota(client, db):
    utente = crea_utente(client)
    _pacchetto_da_annullare(db, utente["id"])

    pacchetto = client.get("/admin/pacchetti", headers=admin_headers()).json()[0]

    assert pacchetto["prenotazioni_future"] == []


def test_la_lista_pacchetti_legge_le_prenotazioni_in_una_sola_query(client, db):
    utente = crea_utente(client)
    for n in range(3):
        p = _pacchetto_da_annullare(db, utente["id"])
        _prenotazione_del_pacchetto(db, utente["id"], p.id, PRENOTAZIONE_FUTURA + timedelta(days=n))
    db.expire_all()

    res, select = _conta_select(client, "/admin/pacchetti")

    assert all(len(p["prenotazioni_future"]) == 1 for p in res.json())
    # Una per i pacchetti con i clienti, una per tutte le prenotazioni future.
    assert select == 2
