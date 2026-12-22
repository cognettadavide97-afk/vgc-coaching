# Percorsi critici — USCITA.
#
# Cosa il sistema manda fuori, e in che forma. Quattro destinazioni:
#
#   1. il browser pubblico   -> GET /disponibilita/ (orari con offset esplicito)
#   2. il pannello admin     -> GET /admin/dashboard (numeri di sintesi)
#   3. i servizi esterni     -> Google Calendar, Gmail, webhook Discord
#   4. Google Drive          -> il dump SQL del backup
#
# Nessun servizio esterno viene contattato davvero: al loro posto ci sono
# dei finti che registrano cosa avrebbero ricevuto. È esattamente il punto
# dei test di questo file — non "la chiamata riesce", ma "il contenuto
# spedito è quello atteso".
#
# Le asserzioni precedute da COMPORTAMENTO SOSPETTO fotografano un
# comportamento attuale discutibile, senza cambiarlo.

from datetime import datetime, timedelta, timezone

import logging

import pytest

from backend.models.booking import Booking
from backend.models.package import Package
from backend.models.review import Review
from backend.models.users import User
from backend.services import calendar_service, discord_service, email_service
from backend.services.backup_service import RIGHE_PER_INSERT, crea_dump_sql
from backend.services.timezone_service import ROME_TZ, formatta_data_ora_rome
from conftest import admin_headers, apri_ore

ORA = datetime.now(timezone.utc).replace(tzinfo=None)


def ora_piena_fra(settimane):
    """L'ora piena italiana di adesso, fra `settimane` settimane, in UTC naive.

    Si conta sull'orologio di Roma, come le regole: in UTC una settimana a
    cavallo del cambio dell'ora legale sposterebbe l'orario italiano di un'ora.
    """
    roma = ORA.replace(tzinfo=timezone.utc).astimezone(ROME_TZ).replace(minute=0, second=0, microsecond=0)
    return (roma + timedelta(weeks=settimane)).astimezone(timezone.utc).replace(tzinfo=None)


def crea_utente_db(db, email="cliente@example.com", nome="Cliente"):
    utente = User(nome=nome, email=email, categoria="senior")
    db.add(utente)
    db.commit()
    db.refresh(utente)
    return utente


# ─── 1. VERSO IL BROWSER PUBBLICO ────────────────────────────

def test_le_ore_pubbliche_escono_con_loffset_utc_esplicito(client, db):
    """Il database contiene orari senza fuso: l'API ne dichiara uno in uscita.

    Senza l'offset, il JavaScript del browser leggerebbe "13:00" come ora
    locale del dispositivo e mostrerebbe l'orario sbagliato a chiunque non
    sia su UTC (routers/disponibilita.py). Fino al pezzo 4.6b lo stesso test
    guardava GET /slots/.
    """
    apri_ore(db, datetime(2030, 7, 15, 13, 0))   # 15:00 italiane, ora legale

    res = client.get("/disponibilita/")

    assert res.status_code == 200, res.text
    # La regola è settimanale: il 15 luglio 2030 è una delle sue occorrenze,
    # non la prima.
    assert "2030-07-15T13:00:00+00:00" in res.json()["1"]


# ─── 2. VERSO IL PANNELLO ADMIN ──────────────────────────────

def test_la_dashboard_riassume_prenotazioni_incassi_e_voti(client, db):
    """I cinque numeri della schermata iniziale del pannello."""
    utente = crea_utente_db(db)
    # Fra una settimana, all'ora piena: l'occorrenza di oggi della stessa
    # regola settimanale è già iniziata, quindi la prima in vendita è questa.
    ora_libera = ora_piena_fra(1)
    apri_ore(db, ora_libera)

    confermata = Booking(user_id=utente.id, start_time=ORA - timedelta(days=3), duration_hours=1,
                         price_cents=2000, service_type="vod_review", status="confirmed")
    db.add(confermata)
    db.commit()
    db.refresh(confermata)
    db.add(Review(booking_id=confermata.id, voto=4, commento="Ottima", approvata=False))
    db.commit()

    res = client.get("/admin/dashboard", headers=admin_headers())

    assert res.status_code == 200, res.text
    dati = res.json()
    assert dati["totale_prenotazioni"] == 1
    assert dati["totale_incassato_euro"] == 20.0        # centesimi / 100
    # La media considera anche le recensioni non ancora approvate: è un
    # dato interno, diverso da quello della vetrina pubblica.
    assert dati["media_voto_recensioni"] == 4.0
    # Le prossime ore in vendita escono già formattate in ora italiana: le
    # prime cinque della lista pubblica, una a settimana per questa regola.
    data, ora = formatta_data_ora_rome(ora_libera)
    assert dati["prossimi_slot_liberi"][0] == {"data": data, "ora": ora}
    assert len(dati["prossimi_slot_liberi"]) == 5


def test_la_dashboard_mostra_le_ore_calcolate(client, db):
    """Pezzo 4.5a: i prossimi orari liberi sono quelli che il sito vende.

    Fino al 4.6b il test aggiungeva anche uno slot della vecchia tabella,
    senza una regola che lo prevedesse, per provare che la dashboard non lo
    mostrava.
    """
    ora_libera = ora_piena_fra(1)
    apri_ore(db, ora_libera)
    # Prenotata: la prima occorrenza esce dalla lista.
    utente = crea_utente_db(db)
    db.add(Booking(user_id=utente.id, start_time=ora_libera, duration_hours=1,
                   price_cents=2000, service_type="vod_review", status="confirmed"))
    db.commit()

    prossime = client.get("/admin/dashboard", headers=admin_headers()).json()["prossimi_slot_liberi"]

    data, ora = formatta_data_ora_rome(ora_piena_fra(2))
    assert prossime[0] == {"data": data, "ora": ora}


def test_con_google_giu_la_dashboard_risponde_senza_le_ore_libere(client, db, monkeypatch):
    """Si spegne un solo riquadro, non tutta la schermata iniziale."""
    from backend.services import disponibilita_service
    from backend.services.calendar_service import CalendarioNonRaggiungibile

    def esplode(da, a):
        raise CalendarioNonRaggiungibile()

    monkeypatch.setattr(disponibilita_service, "leggi_eventi_calendario", esplode)
    apri_ore(db, ora_piena_fra(1))

    res = client.get("/admin/dashboard", headers=admin_headers())

    assert res.status_code == 200, res.text
    # None e non []: "Google non risponde" non è "nessuna ora libera".
    assert res.json()["prossimi_slot_liberi"] is None


def test_la_dashboard_senza_dati_non_restituisce_valori_nulli_al_posto_degli_zeri(client, db):
    """Database vuoto: somma e media hanno comportamenti diversi."""
    res = client.get("/admin/dashboard", headers=admin_headers())

    dati = res.json()
    assert dati["totale_prenotazioni"] == 0
    assert dati["totale_incassato_euro"] == 0.0
    assert dati["prossimi_slot_liberi"] == []
    # La media resta None (nessuna recensione da mediare): il pannello deve
    # saper distinguere "nessun voto" da "voto zero".
    assert dati["media_voto_recensioni"] is None


def test_una_prenotazione_cancellata_sparisce_dagli_incassi_e_dal_totale(client, db):
    """Fino alla voce 62 il totale la contava ancora: questo test fissava il
    comportamento di allora (c8fc0ca). Ora né incasso né totale la vedono."""
    utente = crea_utente_db(db)
    db.add(Booking(user_id=utente.id, start_time=ORA + timedelta(days=7), duration_hours=1,
                   price_cents=2000, service_type="vod_review", status="cancelled"))
    db.commit()

    dati = client.get("/admin/dashboard", headers=admin_headers()).json()

    assert dati["totale_prenotazioni"] == 0
    assert dati["totale_incassato_euro"] == 0.0


# Incasso (decisione P8, backend/services/incasso_service.py): sessioni
# singole svolte + pacchetti per intero alla data di assegnazione. Dashboard,
# analytics e lista clienti devono raccontare la stessa storia.

def prepara_incassi(db):
    """Un pacchetto venduto e quattro prenotazioni, di cui una sola è incasso."""
    marco = crea_utente_db(db, email="marco@example.com", nome="Marco")
    luca = crea_utente_db(db, email="luca@example.com", nome="Luca")
    sara = crea_utente_db(db, email="sara@example.com", nome="Sara")
    db.add(Package(user_id=marco.id, tipo="team", sessioni_totali=4, sessioni_usate=0,
                   durata_sessione_ore=2, prezzo_cents=13000, created_at=ORA - timedelta(hours=2)))

    def prenotazione(utente, ore_da_adesso, prezzo_cents, stato):
        db.add(Booking(user_id=utente.id, start_time=ORA + timedelta(hours=ore_da_adesso), duration_hours=1,
                       price_cents=prezzo_cents, service_type="vod_review", status=stato))

    prenotazione(luca, -3, 4000, "cancelled")   # cancellata: mai incassata
    prenotazione(luca, +5, 2000, "confirmed")   # futura: non ancora svolta
    prenotazione(sara, -4, 2000, "no_show")     # no-show: non incassata
    prenotazione(luca, -1, 2000, "confirmed")   # svolta: incassata
    db.commit()


def test_la_dashboard_incassa_sessioni_svolte_e_pacchetti_venduti(client, db):
    prepara_incassi(db)

    dati = client.get("/admin/dashboard", headers=admin_headers()).json()

    assert dati["totale_incassato_euro"] == 150.0   # 130 del pacchetto + 20 della sessione svolta


def test_lincasso_per_mese_somma_lo_stesso_totale_della_dashboard(client, db):
    prepara_incassi(db)

    mesi = client.get("/admin/analytics", headers=admin_headers()).json()["incasso_per_mese"]

    assert sum(m["euro"] for m in mesi) == 150.0


def test_il_totale_speso_dei_clienti_segue_la_stessa_definizione(client, db):
    prepara_incassi(db)

    clienti = client.get("/admin/clienti", headers=admin_headers()).json()["items"]

    speso = {c["nome"]: c["totale_speso_euro"] for c in clienti}
    assert speso == {"Marco": 130.0, "Luca": 20.0, "Sara": 0.0}


def test_un_pacchetto_venduto_dopo_mezzanotte_del_primo_conta_nel_mese_italiano(client, db):
    """Il mese dell'incasso è quello italiano, non quello UTC del database.

    Le 00:30 del primo del mese in Italia sono in UTC ancora il giorno prima,
    cioè il mese precedente: raggruppando in UTC la vendita finirebbe lì.
    """
    oggi_roma = datetime.now(ROME_TZ)
    vendita = datetime(oggi_roma.year, oggi_roma.month, 1, 0, 30, tzinfo=ROME_TZ) \
        .astimezone(timezone.utc).replace(tzinfo=None)
    marco = crea_utente_db(db)
    db.add(Package(user_id=marco.id, tipo="intro", sessioni_totali=2, sessioni_usate=0,
                   durata_sessione_ore=2, prezzo_cents=7000, created_at=vendita))
    db.commit()

    mesi = client.get("/admin/analytics", headers=admin_headers()).json()["incasso_per_mese"]

    assert mesi[-1]["euro"] == 70.0   # mese corrente
    assert mesi[-2]["euro"] == 0.0    # non il precedente


# Il rimborso di un pacchetto annullato (voce 82c-4, decisione 3): un
# movimento negativo alla data dell'annullamento. La vendita resta intera
# nel suo mese, così i mesi già visti non cambiano.

def _primo_del_mese_alle_0030_utc():
    """Le 00:30 del primo di questo mese a Roma, in UTC naive: il giorno prima."""
    oggi_roma = datetime.now(ROME_TZ)
    return datetime(oggi_roma.year, oggi_roma.month, 1, 0, 30, tzinfo=ROME_TZ)         .astimezone(timezone.utc).replace(tzinfo=None)


def pacchetto_annullato(db, utente, venduto, annullato, storno_cents, prezzo_cents=7000):
    db.add(Package(user_id=utente.id, tipo="intro", sessioni_totali=2, sessioni_usate=0,
                   durata_sessione_ore=2, prezzo_cents=prezzo_cents, created_at=venduto,
                   annullato_at=annullato, storno_cents=storno_cents))
    db.commit()


def test_il_rimborso_e_un_movimento_negativo_alla_data_dell_annullamento(db):
    from backend.services.incasso_service import movimenti_incasso
    marco = crea_utente_db(db)
    venduto, annullato = ORA - timedelta(days=40), ORA - timedelta(days=2)
    pacchetto_annullato(db, marco, venduto, annullato, 3000)

    movimenti = sorted(movimenti_incasso(db))

    assert [tuple(m) for m in movimenti] == [(venduto, marco.id, 7000), (annullato, marco.id, -3000)]


def test_il_rimborso_rispetta_i_filtri_dei_movimenti(db):
    from backend.services.incasso_service import movimenti_incasso
    marco = crea_utente_db(db)
    luca = crea_utente_db(db, email="luca@example.com", nome="Luca")
    venduto, annullato = ORA - timedelta(days=40), ORA - timedelta(days=2)
    pacchetto_annullato(db, marco, venduto, annullato, 3000)

    # Venduto prima del "dal", annullato dopo: resta solo il rimborso.
    assert [m.cents for m in movimenti_incasso(db, dal_utc=ORA - timedelta(days=10))] == [-3000]
    # Annullato anche lui prima del "dal": niente.
    assert movimenti_incasso(db, dal_utc=ORA - timedelta(days=1)) == []
    # Il rimborso è del cliente del pacchetto.
    assert movimenti_incasso(db, user_ids=[luca.id]) == []
    assert sum(m.cents for m in movimenti_incasso(db, user_ids=[marco.id])) == 4000


def test_dashboard_e_clienti_tolgono_il_rimborso(client, db):
    marco = crea_utente_db(db, nome="Marco")
    pacchetto_annullato(db, marco, ORA - timedelta(days=40), ORA - timedelta(days=2), 3000)

    dashboard = client.get("/admin/dashboard", headers=admin_headers()).json()
    clienti = client.get("/admin/clienti", headers=admin_headers()).json()["items"]

    assert dashboard["totale_incassato_euro"] == 40.0
    assert {c["nome"]: c["totale_speso_euro"] for c in clienti} == {"Marco": 40.0}


def test_il_rimborso_scende_nel_mese_dell_annullamento_e_non_in_quello_della_vendita(client, db):
    """Venduto il mese scorso, annullato questo mese alle 00:30 del primo a
    Roma, che in UTC è ancora il mese scorso: il rimborso va nel mese
    italiano, e il mese corrente, senza altri incassi, diventa negativo."""
    marco = crea_utente_db(db)
    annullato = _primo_del_mese_alle_0030_utc()
    pacchetto_annullato(db, marco, annullato - timedelta(days=10), annullato, 3000)

    mesi = client.get("/admin/analytics", headers=admin_headers()).json()["incasso_per_mese"]

    assert mesi[-2]["euro"] == 70.0    # il mese della vendita non cambia
    assert mesi[-1]["euro"] == -30.0   # il mese dell'annullamento


def test_un_annullamento_senza_rimborso_non_cambia_l_incasso(client, db):
    marco = crea_utente_db(db)
    pacchetto_annullato(db, marco, ORA - timedelta(days=40), ORA - timedelta(days=2), 0)

    dashboard = client.get("/admin/dashboard", headers=admin_headers()).json()

    assert dashboard["totale_incassato_euro"] == 70.0


def test_uno_storno_vuoto_non_fa_fallire_la_dashboard(client, db):
    # Solo una correzione a mano nel database può scrivere la data senza lo
    # storno: -NULL farebbe sommare None, e la dashboard darebbe 500.
    marco = crea_utente_db(db)
    pacchetto_annullato(db, marco, ORA - timedelta(days=40), ORA - timedelta(days=2), None)

    res = client.get("/admin/dashboard", headers=admin_headers())

    assert res.status_code == 200, res.text
    assert res.json()["totale_incassato_euro"] == 70.0


# ─── 3. VERSO I SERVIZI ESTERNI ──────────────────────────────

class ServizioInsertFinto:
    """Imita service.events().insert(...).execute() e conserva il corpo inviato."""

    def __init__(self):
        self.corpo_inviato = None
        self.calendario_usato = None

    def events(self):
        return self

    def insert(self, calendarId=None, body=None):
        self.calendario_usato = calendarId
        self.corpo_inviato = body
        return self

    def execute(self):
        return {"id": "evento_google_123", "htmlLink": "https://calendar.google.com/evento"}


def test_levento_sul_calendario_viene_creato_in_ora_italiana_dichiarata(monkeypatch):
    """Qui, a differenza del resto del progetto, non si converte in UTC.

    L'API di Google accetta un orario locale accompagnato dal nome del
    fuso, quindi l'orario italiano viene spedito così com'è insieme a
    "Europe/Rome" (vedi crea_evento_calendario in calendar_service.py).
    """
    servizio = ServizioInsertFinto()
    monkeypatch.setattr(calendar_service, "get_calendar_service", lambda: servizio)

    event_id = calendar_service.crea_evento_calendario(
        nome_cliente="Mario Rossi",
        categoria="senior",
        data_slot="15/07/2030",
        ora_slot="15:00",
        durata_ore=2,
        riferimento="prenotazione 1",
    )

    assert event_id == "evento_google_123"
    corpo = servizio.corpo_inviato
    assert corpo["start"] == {"dateTime": "2030-07-15T15:00:00", "timeZone": "Europe/Rome"}
    # La fine è calcolata dalla durata: 15:00 + 2 ore.
    assert corpo["end"] == {"dateTime": "2030-07-15T17:00:00", "timeZone": "Europe/Rome"}

    # Fino alla voce 39 il titolo aveva nome e cognome, e la descrizione
    # email e note in chiaro (era marcato COMPORTAMENTO SOSPETTO). Google
    # Calendar non viene ripulito né dall'anonimizzazione dei 24 mesi né
    # dalla cancellazione su richiesta, quindi lì restavano per sempre.
    # Ora solo il nome di battesimo e il numero della prenotazione.
    assert corpo["summary"] == "Coaching VGC — Mario"
    assert "Rossi" not in corpo["summary"] + corpo["description"]
    assert "prenotazione 1" in corpo["description"]


def test_l_evento_non_puo_ricevere_email_e_note():
    """Tolte dalla firma, non si possono rimettere nell'evento per sbaglio: Python si ferma."""
    with pytest.raises(TypeError):
        calendar_service.crea_evento_calendario(
            nome_cliente="Mario Rossi", categoria="senior", data_slot="15/07/2030",
            ora_slot="15:00", durata_ore=1, riferimento="prenotazione 1",
            email_cliente="mario@example.com", note_cliente="Vorrei rivedere la finale",
        )


def test_se_google_calendar_fallisce_la_prenotazione_resta_senza_evento(client, db, monkeypatch):
    """L'errore non viene propagato: si perde solo l'evento, non la prenotazione."""
    def esplode():
        raise RuntimeError("Google non raggiungibile")

    monkeypatch.setattr(calendar_service, "get_calendar_service", esplode)

    event_id = calendar_service.crea_evento_calendario(
        nome_cliente="Mario", categoria="senior",
        data_slot="15/07/2030", ora_slot="15:00", durata_ore=1,
        riferimento="prenotazione 1",
    )

    # None non distingue "Google ha rifiutato" da "l'evento non è stato
    # richiesto", ma create_booking lo chiede sempre: lì None vuol dire
    # guasto. Fino alla voce 12 la prenotazione restava con
    # calendar_event_id nullo e nessuno veniva avvisato, e il coach
    # scopriva la sessione mancante solo guardando l'agenda. Ora
    # create_booking manda un avviso con il numero della prenotazione
    # (test_se_l_evento_non_si_crea_il_coach_viene_avvisato, test_booking.py).
    assert event_id is None


@pytest.mark.parametrize("riesce", [True, False], ids=["riuscito", "fallito"])
def test_il_log_dell_evento_ha_il_riferimento_e_non_il_cliente(monkeypatch, caplog, riesce):
    """Stessa regola delle email al cliente (voce 50): il log dice quale prenotazione, non di chi."""
    def servizio():
        if not riesce:
            raise RuntimeError("Google non raggiungibile")
        return ServizioInsertFinto()

    monkeypatch.setattr(calendar_service, "get_calendar_service", servizio)
    caplog.set_level(logging.INFO, logger="backend.services.calendar_service")

    calendar_service.crea_evento_calendario(
        nome_cliente="Mario Rossi", categoria="senior",
        data_slot="15/07/2030", ora_slot="15:00", durata_ore=1,
        riferimento="prenotazione 42",
    )

    assert "prenotazione 42" in caplog.text
    assert "Rossi" not in caplog.text


class InvioEmailFinto:
    """Registra ogni email che sarebbe partita, invece di spedirla."""

    def __init__(self):
        self.inviate = []

    def __call__(self, destinatario, oggetto, corpo_html):
        self.inviate.append({
            "destinatario": destinatario,
            "oggetto": oggetto,
            "corpo": corpo_html,
        })


@pytest.fixture
def email_spedite(monkeypatch):
    finto = InvioEmailFinto()
    monkeypatch.setattr(email_service, "_invia_via_gmail", finto)
    return finto


def test_il_promemoria_al_cliente_contiene_data_ora_e_durata(email_spedite):
    """L'email che parte dallo scheduler poche ore prima della sessione."""
    email_service.invia_promemoria_cliente(
        email_cliente="mario@example.com", nome_cliente="Mario",
        data_slot="15/07/2030", ora_slot="15:00", durata=2,
        riferimento="prenotazione 1",
    )

    assert len(email_spedite.inviate) == 1
    email = email_spedite.inviate[0]
    assert email["destinatario"] == "mario@example.com"
    assert email["oggetto"] == "Reminder: your VGC coaching session is coming up"
    assert "15/07/2030" in email["corpo"]
    assert "2 hours" in email["corpo"]   # plurale calcolato dalla durata


def test_la_richiesta_di_recensione_contiene_il_link_con_il_token(email_spedite):
    """Il link è l'unica credenziale che autorizza a lasciare la recensione."""
    link = "https://esempio.it/static/recensione.html?booking_id=7&token=abc123"

    email_service.invia_richiesta_recensione(
        email_cliente="mario@example.com", nome_cliente="Mario", link_recensione=link,
        riferimento="prenotazione 7",
    )

    corpo = email_spedite.inviate[0]["corpo"]
    assert f'href="{link}"' in corpo


def test_unemail_non_partita_non_interrompe_chi_lha_richiesta(monkeypatch):
    """Ogni funzione di invio cattura le proprie eccezioni."""
    def esplode(*args, **kwargs):
        raise RuntimeError("Gmail non raggiungibile")

    monkeypatch.setattr(email_service, "_invia_via_gmail", esplode)

    # Fino al caso 2 della voce 39 la funzione non restituiva nulla, e un
    # promemoria mai arrivato risultava comunque "reminder_sent"
    # (backend/scheduler.py). Ora restituisce l'esito: lo scheduler segna
    # come inviato solo ciò che è partito e riprova il resto.
    assert email_service.invia_promemoria_cliente(
        email_cliente="mario@example.com", nome_cliente="Mario",
        data_slot="15/07/2030", ora_slot="15:00", durata=1,
        riferimento="prenotazione 1",
    ) is False


class PostFinto:
    """Sostituisce requests.post e conserva l'ultima chiamata."""

    def __init__(self):
        self.chiamate = []

    def __call__(self, url, json=None, timeout=None):
        self.chiamate.append({"url": url, "json": json, "timeout": timeout})

        class Risposta:
            def raise_for_status(self_non_usato):
                return None

        return Risposta()


def test_la_notifica_discord_traduce_il_servizio_in_etichetta_leggibile(monkeypatch):
    """Il valore salvato nel database non è quello mostrato nel messaggio."""
    post = PostFinto()
    monkeypatch.setattr(discord_service, "requests", type("M", (), {"post": staticmethod(post)}))
    monkeypatch.setattr(discord_service, "DISCORD_WEBHOOK_URL", "https://discord.test/webhook")

    discord_service.invia_notifica_discord(
        nome_cliente="Mario", discord_tag=None, service_type="vod_review",
        data_slot="15/07/2030", ora_slot="15:00", durata_ore=1, note_cliente=None,
    )

    assert len(post.chiamate) == 1
    chiamata = post.chiamate[0]
    # Il timeout è obbligatorio: questa chiamata avviene dentro la
    # richiesta di prenotazione del cliente.
    assert chiamata["timeout"] == 5
    campi = {c["name"]: c["value"] for c in chiamata["json"]["embeds"][0]["fields"]}
    assert campi["Servizio"] == "VOD Review"
    # I campi vuoti hanno un segnaposto, non restano vuoti.
    assert campi["Discord"] == "non specificato"
    assert campi["Note"] == "nessuna"


def test_il_promemoria_discord_porta_servizio_e_note_entro_il_limite_di_discord(monkeypatch):
    """
    È il messaggio con cui il coach si prepara alla sessione, ora che le
    note non sono più sul calendario (voce 39). Discord rifiuta l'intero
    messaggio se il valore di un campo supera 1024 caratteri, e un team
    incollato per intero in formato Showdown li supera facilmente.
    """
    post = PostFinto()
    monkeypatch.setattr(discord_service, "requests", type("M", (), {"post": staticmethod(post)}))
    monkeypatch.setattr(discord_service, "DISCORD_WEBHOOK_URL", "https://discord.test/webhook")
    team_incollato = "Indeedee-F @ Psychic Seed\nAbility: Psychic Surge\n" * 60

    discord_service.invia_promemoria_discord(
        nome_cliente="Mario", discord_tag="mario_vgc", service_type="vod_review",
        data_slot="15/07/2030", ora_slot="15:00", note_cliente=team_incollato,
    )

    assert len(team_incollato) > 1024
    campi = {c["name"]: c["value"] for c in post.chiamate[0]["json"]["embeds"][0]["fields"]}
    assert campi["Servizio"] == "VOD Review"
    assert len(campi["Note"]) <= 1024
    assert campi["Note"].startswith("Indeedee-F @ Psychic Seed")
    assert campi["Note"].endswith(discord_service.CODA_ANTEPRIMA)


@pytest.mark.parametrize("invia, argomenti, campo", [
    (discord_service.invia_notifica_discord,
     dict(service_type="vod_review", data_slot="15/07/2030", ora_slot="15:00", durata_ore=1),
     "Note"),
    (discord_service.invia_richiesta_consulenza_discord,
     dict(email_cliente="mario@example.com"),
     "Messaggio"),
    (discord_service.invia_richiesta_pacchetto_discord,
     dict(email_cliente="mario@example.com", nome_pacchetto="Pacchetto 5"),
     "Messaggio"),
])
def test_un_testo_lungo_del_cliente_non_fa_perdere_la_notifica_discord(monkeypatch, invia, argomenti, campo):
    """
    Voce 49: Discord rifiuta con un 400 l'intero messaggio se un campo
    supera 1024 caratteri, e il coach non saprebbe della prenotazione o
    della richiesta. Note e messaggi sono testo libero del cliente: escono
    tagliati con `_anteprima`, come nel promemoria.
    """
    post = PostFinto()
    monkeypatch.setattr(discord_service, "requests", type("M", (), {"post": staticmethod(post)}))
    monkeypatch.setattr(discord_service, "DISCORD_WEBHOOK_URL", "https://discord.test/webhook")
    team_incollato = "Indeedee-F @ Psychic Seed\nAbility: Psychic Surge\n" * 60
    testo = {"note_cliente" if campo == "Note" else "messaggio": team_incollato}

    invia(nome_cliente="Mario", discord_tag="mario_vgc", **argomenti, **testo)

    campi = {c["name"]: c["value"] for c in post.chiamate[0]["json"]["embeds"][0]["fields"]}
    assert len(campi[campo]) <= 1024
    assert campi[campo].endswith(discord_service.CODA_ANTEPRIMA)


LINK_FALSO = "[Conferma la sessione](https://evil.example)"


@pytest.mark.parametrize("invia, argomenti, campo_testo", [
    (discord_service.invia_notifica_discord,
     dict(service_type="vod_review", data_slot="15/07/2030", ora_slot="15:00", durata_ore=1),
     "note_cliente"),
    (discord_service.invia_promemoria_discord,
     dict(service_type="vod_review", data_slot="15/07/2030", ora_slot="15:00"),
     "note_cliente"),
    (discord_service.invia_richiesta_consulenza_discord,
     dict(email_cliente="mario@example.com"),
     "messaggio"),
    (discord_service.invia_richiesta_pacchetto_discord,
     dict(email_cliente="mario@example.com", nome_pacchetto="Pacchetto 5"),
     "messaggio"),
], ids=["prenotazione", "promemoria", "consulenza", "pacchetto"])
def test_un_link_mascherato_del_cliente_arriva_come_testo(monkeypatch, invia, argomenti, campo_testo):
    """
    Voce 49, pezzo 9.4: nel canale del coach un "[testo](url)" scritto dal
    cliente diventava un link cliccabile, dentro un messaggio che sembra del
    sistema. La consulenza non chiede il login (il pacchetto lo chiede dalla
    voce 82a, ma il messaggio resta testo libero di un estraneo): chiunque
    poteva farlo. Con un backslash davanti a "[" Discord mostra il testo identico,
    ma non cliccabile.
    """
    post = PostFinto()
    monkeypatch.setattr(discord_service, "requests", type("M", (), {"post": staticmethod(post)}))
    monkeypatch.setattr(discord_service, "DISCORD_WEBHOOK_URL", "https://discord.test/webhook")

    invia(nome_cliente=LINK_FALSO, discord_tag=LINK_FALSO, **argomenti, **{campo_testo: LINK_FALSO})

    neutralizzato = "\\" + LINK_FALSO
    for campo in post.chiamate[0]["json"]["embeds"][0]["fields"]:
        if campo["name"] in ("Cliente", "Discord", "Note", "Messaggio"):
            assert campo["value"] == neutralizzato, campo["name"]


def test_un_backslash_del_cliente_non_riaccende_il_link(monkeypatch):
    # "\[x](u)" con un solo backslash in più diventerebbe "\\[x](u)": per
    # Discord un backslash letterale seguito da un link vero. Anche il
    # backslash del cliente va raddoppiato.
    post = PostFinto()
    monkeypatch.setattr(discord_service, "requests", type("M", (), {"post": staticmethod(post)}))
    monkeypatch.setattr(discord_service, "DISCORD_WEBHOOK_URL", "https://discord.test/webhook")

    discord_service.invia_richiesta_consulenza_discord(
        nome_cliente="Mario", email_cliente="mario@example.com", discord_tag=None,
        messaggio="\\[x](https://evil.example)",
    )

    campi = {c["name"]: c["value"] for c in post.chiamate[0]["json"]["embeds"][0]["fields"]}
    assert campi["Messaggio"] == "\\\\\\[x](https://evil.example)"


def test_un_testo_che_si_allunga_resta_entro_il_limite_di_discord(monkeypatch):
    # Neutralizzare raddoppia ogni "[": 2000 caratteri (il massimo dei
    # moduli) ne diventano 4000. Il taglio a 1024 va fatto dopo.
    post = PostFinto()
    monkeypatch.setattr(discord_service, "requests", type("M", (), {"post": staticmethod(post)}))
    monkeypatch.setattr(discord_service, "DISCORD_WEBHOOK_URL", "https://discord.test/webhook")

    discord_service.invia_richiesta_consulenza_discord(
        nome_cliente="Mario", email_cliente="mario@example.com", discord_tag=None, messaggio="[" * 2000,
    )

    campi = {c["name"]: c["value"] for c in post.chiamate[0]["json"]["embeds"][0]["fields"]}
    assert len(campi["Messaggio"]) <= 1024
    assert campi["Messaggio"].endswith("… (testo completo nell'email)")


def test_senza_webhook_configurato_la_notifica_discord_viene_saltata(monkeypatch):
    """Un'installazione senza Discord non deve fallire, solo non notificare."""
    post = PostFinto()
    monkeypatch.setattr(discord_service, "requests", type("M", (), {"post": staticmethod(post)}))
    monkeypatch.setattr(discord_service, "DISCORD_WEBHOOK_URL", None)

    discord_service.invia_notifica_discord(
        nome_cliente="Mario", discord_tag="mario#1234", service_type="vod_review",
        data_slot="15/07/2030", ora_slot="15:00", durata_ore=1,
    )

    assert post.chiamate == []


# ─── 4. VERSO GOOGLE DRIVE: il dump del backup ───────────────
#
# crea_dump_sql parla direttamente al driver del database con sintassi
# MySQL (SHOW TABLES, SHOW CREATE TABLE): non è eseguibile sullo SQLite
# della suite. Il finto qui sotto riproduce le sole risposte che la
# funzione si aspetta, così il FORMATO del file prodotto resta verificato.

class CursoreFinto:
    def __init__(self, tabelle):
        self._tabelle = tabelle
        self._risultato = None
        self.description = None

    def execute(self, sql):
        if sql == "SHOW TABLES":
            self._risultato = [(nome,) for nome in self._tabelle]
            self.description = None
        elif sql.startswith("SHOW CREATE TABLE"):
            nome = sql.split("`")[1]
            self._risultato = (nome, f"CREATE TABLE `{nome}` (`id` int)")
        elif sql.startswith("SELECT"):
            nome = sql.split("`")[1]
            self._risultato = self._tabelle[nome]
            self.description = [("id",), ("valore",)]

    def fetchall(self):
        return self._risultato

    def fetchone(self):
        return self._risultato


class ConnessioneFinta:
    def __init__(self, tabelle):
        self._tabelle = tabelle
        self.chiusa = False

    def cursor(self):
        return CursoreFinto(self._tabelle)

    def escape(self, valore):
        if valore is None:
            return "NULL"
        if isinstance(valore, str):
            return f"'{valore}'"
        return str(valore)

    def close(self):
        self.chiusa = True


class EngineFinto:
    def __init__(self, tabelle):
        self.connessione = ConnessioneFinta(tabelle)

    def raw_connection(self):
        return self.connessione


def test_il_dump_disattiva_i_vincoli_e_ricrea_ogni_tabella():
    """Struttura del file .sql caricato su Drive."""
    engine = EngineFinto({"users": [(1, "mario"), (2, None)]})

    dump = crea_dump_sql(engine)

    righe = dump.splitlines()
    assert righe[0] == "-- Backup automatico VGC Coaching"
    # I vincoli vanno disattivati durante il ripristino: le tabelle si
    # ricreano in ordine alfabetico, non in ordine di dipendenza.
    assert righe[2] == "SET FOREIGN_KEY_CHECKS=0;"
    assert dump.rstrip().endswith("SET FOREIGN_KEY_CHECKS=1;")
    assert "DROP TABLE IF EXISTS `users`;" in dump
    assert "CREATE TABLE `users` (`id` int);" in dump
    # I valori passano da connessione.escape: le stringhe vengono quotate,
    # i None diventano NULL.
    assert "INSERT INTO `users` (`id`, `valore`) VALUES (1, 'mario'), (2, NULL);" in dump
    # La connessione viene sempre chiusa (blocco finally).
    assert engine.connessione.chiusa is True


def test_il_dump_dichiara_la_codifica_prima_delle_tabelle():
    """Senza SET NAMES il client mysql sceglie da sé la codifica e, su
    Windows, ripristina accenti ed emoji corrotti senza dare errori."""
    engine = EngineFinto({"users": [(1, "è")]})

    righe = crea_dump_sql(engine).splitlines()

    assert "SET NAMES utf8mb4;" in righe
    assert righe.index("SET NAMES utf8mb4;") < righe.index("CREATE TABLE `users` (`id` int);")


def test_le_tabelle_grandi_vengono_spezzate_in_piu_insert():
    """Un INSERT per riga renderebbe il ripristino lentissimo: si va a blocchi."""
    righe_finte = [(i, f"riga{i}") for i in range(RIGHE_PER_INSERT + 1)]
    engine = EngineFinto({"bookings": righe_finte})

    dump = crea_dump_sql(engine)

    assert dump.count("INSERT INTO `bookings`") == 2


def test_una_tabella_vuota_non_produce_nessun_insert():
    engine = EngineFinto({"reviews": []})

    dump = crea_dump_sql(engine)

    assert "INSERT INTO `reviews`" not in dump
    # Struttura sì, però: una tabella vuota va comunque ricreata.
    assert "CREATE TABLE `reviews`" in dump



def test_l_avviso_discord_di_una_richiesta_dice_dove_evaderla(monkeypatch):
    # Voce 82b-4: stessa riga dell'email al coach.
    post = PostFinto()
    monkeypatch.setattr(discord_service, "requests", type("M", (), {"post": staticmethod(post)}))
    monkeypatch.setattr(discord_service, "DISCORD_WEBHOOK_URL", "https://discord.test/webhook")

    discord_service.invia_richiesta_pacchetto_discord(
        nome_cliente="Mario", email_cliente="mario@example.com", discord_tag="mario_vgc",
        nome_pacchetto="Pacchetto 5", messaggio=None
    )

    campi = {c["name"]: c["value"] for c in post.chiamate[0]["json"]["embeds"][0]["fields"]}
    assert campi["Prossimo passo"] == discord_service.PROSSIMO_PASSO_RICHIESTA
