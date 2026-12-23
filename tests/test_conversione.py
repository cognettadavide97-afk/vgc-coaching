# Copre la conversione di una prenotazione a prezzo pieno in sessione di un
# pacchetto (voce 82e-2): POST /admin/prenotazioni/{id}/converti in
# backend/routers/admin/bookings.py, con i "perché" nei commenti lì. Solo
# sessioni confermate e future (decisione del 23/12): una sessione già svolta
# resta a prezzo pieno. Vedi tests/conftest.py per come sono preparati
# client/db e perché le integrazioni esterne sono finte in tutti questi test.

from datetime import datetime, timedelta

import pytest
from sqlalchemy import event

from backend.models.booking import Booking
from backend.models.ora_prenotata import OraPrenotata
from backend.models.package import Package
from backend.models.users import User
from backend.services.incasso_service import movimenti_incasso
from conftest import TEST_ENGINE, admin_headers, studente_cookies

FUTURA = datetime(2030, 1, 7, 12, 0)  # 13:00 a Roma (CET)
PASSATA = datetime(2020, 1, 7, 12, 0)


def _cliente(db, n=1):
    utente = User(nome=f"Cliente {n}", email=f"cliente{n}@example.com", discord_id=f"conv-{n}",
                  discord_tag=f"cliente#{n:04d}")
    db.add(utente)
    db.commit()
    return utente


def _pacchetto(db, user_id, durata=2, usate=0, totali=4, annullato=False):
    pacchetto = Package(user_id=user_id, tipo="team", sessioni_totali=totali, sessioni_usate=usate,
                        durata_sessione_ore=durata, prezzo_cents=13000,
                        annullato_at=datetime(2026, 12, 1) if annullato else None)
    db.add(pacchetto)
    db.commit()
    return pacchetto


def _prenotazione(db, user_id, inizio=FUTURA, durata=2, stato="confirmed", package_id=None):
    """Prenotazione a prezzo pieno (20 euro l'ora) con le sue ore vendute."""
    prenotazione = Booking(user_id=user_id, start_time=inizio, duration_hours=durata,
                           price_cents=0 if package_id else 2000 * durata, service_type="vod_review",
                           status=stato, package_id=package_id)
    db.add(prenotazione)
    db.commit()
    if stato != "cancelled":
        db.add_all([OraPrenotata(inizio=inizio + timedelta(hours=h), booking_id=prenotazione.id)
                    for h in range(durata)])
        db.commit()
    return prenotazione


def _converti(client, prenotazione_id, corpo, headers=None):
    return client.post(f"/admin/prenotazioni/{prenotazione_id}/converti",
                       headers=admin_headers() if headers is None else headers, json=corpo)


def _stato(db, prenotazione_id, pacchetto_id):
    """(prezzo, pacchetto, stato) della prenotazione e sessioni usate del pacchetto.

    La sessione dei test ha già letto le righe: senza expire_all
    restituirebbe i valori di prima dell'endpoint."""
    db.expire_all()
    b = db.get(Booking, prenotazione_id)
    return (b.price_cents, b.package_id, b.status), db.get(Package, pacchetto_id).sessioni_usate


def test_la_conversione_azzera_il_prezzo_e_scala_il_credito(client, db):
    cliente = _cliente(db)
    pacchetto = _pacchetto(db, cliente.id, usate=1)
    prenotazione = _prenotazione(db, cliente.id)

    res = _converti(client, prenotazione.id, {"package_id": pacchetto.id})

    assert res.status_code == 200, res.text
    assert _stato(db, prenotazione.id, pacchetto.id) == ((0, pacchetto.id, "confirmed"), 2)
    # Le ore vendute restano della prenotazione: l'orario non cambia.
    assert db.query(OraPrenotata).filter(OraPrenotata.booking_id == prenotazione.id).count() == 2
    # Il pannello la mostra come sessione del pacchetto, e il pacchetto la
    # elenca fra le sue sessioni future (82d): blocca l'Annulla finché c'è.
    riga = client.get("/admin/prenotazioni", headers=admin_headers()).json()["items"][0]
    assert riga["prezzo_euro"] == 0 and riga["pacchetto"]["id"] == pacchetto.id
    voce = next(p for p in client.get("/admin/pacchetti", headers=admin_headers()).json() if p["id"] == pacchetto.id)
    assert voce["prenotazioni_future"] == ["07/01/2030 13:00"]


def test_dopo_la_conversione_la_sessione_non_conta_due_volte_negli_incassi(client, db):
    """Il difetto da cui nasce la voce: pacchetto da 130 euro e sessione da 40
    pagata a parte risultavano 170. Convertita, quando la sessione si svolge
    conta zero: resta il solo pacchetto."""
    cliente = _cliente(db)
    pacchetto = _pacchetto(db, cliente.id)
    prenotazione = _prenotazione(db, cliente.id)
    assert _converti(client, prenotazione.id, {"package_id": pacchetto.id}).status_code == 200

    # La sessione si svolge: la si porta nel passato.
    db.expire_all()
    db.get(Booking, prenotazione.id).start_time = PASSATA
    db.commit()

    assert sum(m.cents for m in movimenti_incasso(db, user_ids=[cliente.id])) == 13000


def test_cancellare_una_sessione_convertita_restituisce_il_credito(client, db):
    cliente = _cliente(db)
    pacchetto = _pacchetto(db, cliente.id)
    prenotazione = _prenotazione(db, cliente.id)
    assert _converti(client, prenotazione.id, {"package_id": pacchetto.id}).status_code == 200

    res = client.patch(f"/bookings/{prenotazione.id}/cancella", cookies=studente_cookies(cliente.id, cliente.email))

    assert res.status_code == 200, res.text
    assert _stato(db, prenotazione.id, pacchetto.id) == ((0, pacchetto.id, "cancelled"), 0)


def test_la_seconda_conversione_della_stessa_sessione_viene_rifiutata(client, db):
    """Doppio clic o due schede: il credito si scala una volta sola."""
    cliente = _cliente(db)
    pacchetto = _pacchetto(db, cliente.id)
    prenotazione = _prenotazione(db, cliente.id)

    primo = _converti(client, prenotazione.id, {"package_id": pacchetto.id})
    secondo = _converti(client, prenotazione.id, {"package_id": pacchetto.id})

    assert primo.status_code == 200, primo.text
    assert secondo.status_code == 409
    assert secondo.json()["detail"] == f"La sessione è già del pacchetto #{pacchetto.id}: ricarica la lista."
    assert _stato(db, prenotazione.id, pacchetto.id)[1] == 1


@pytest.mark.parametrize("stato, inizio, messaggio", [
    ("cancelled", FUTURA, "La prenotazione è cancellata: si convertono solo quelle confermate."),
    ("no_show", FUTURA, "La prenotazione è segnata come no-show: si convertono solo quelle confermate."),
    ("confirmed", PASSATA, "La sessione è già iniziata: si convertono solo le sessioni future."),
])
def test_si_convertono_solo_le_sessioni_confermate_e_future(client, db, stato, inizio, messaggio):
    cliente = _cliente(db)
    pacchetto = _pacchetto(db, cliente.id)
    prenotazione = _prenotazione(db, cliente.id, inizio=inizio, stato=stato)

    res = _converti(client, prenotazione.id, {"package_id": pacchetto.id})

    assert res.status_code == 409
    assert res.json()["detail"] == messaggio
    assert _stato(db, prenotazione.id, pacchetto.id) == ((4000, None, stato), 0)


def test_una_sessione_appena_iniziata_non_si_converte(client, db, monkeypatch):
    """Il confine: "futura" vuol dire non ancora iniziata, come per la
    cancellazione del cliente. Una sessione iniziata un minuto fa conta già
    negli incassi del suo mese."""
    import backend.routers.admin.bookings as bookings_router
    cliente = _cliente(db)
    pacchetto = _pacchetto(db, cliente.id)
    prenotazione = _prenotazione(db, cliente.id)
    monkeypatch.setattr(bookings_router, "ora_utc_naive", lambda: FUTURA + timedelta(minutes=1))

    res = _converti(client, prenotazione.id, {"package_id": pacchetto.id})

    assert res.status_code == 409
    # Il messaggio dice che a rifiutare è il controllo iniziale: sbagliato
    # quello, la condizione dell'UPDATE fermerebbe lo stesso la conversione,
    # ma con "ricarica la lista", e il test non se ne accorgerebbe.
    assert res.json()["detail"] == "La sessione è già iniziata: si convertono solo le sessioni future."
    assert _stato(db, prenotazione.id, pacchetto.id) == ((4000, None, "confirmed"), 0)


@pytest.mark.parametrize("caso, codice, messaggio", [
    ("altro_cliente", 400, "Il pacchetto è di un altro cliente."),
    ("durata_diversa", 400, "La sessione dura 1 ora e il pacchetto ha sessioni da 2 ore."),
    ("annullato", 409, "Il pacchetto è annullato: ricarica la lista."),
    ("esaurito", 409, "Il pacchetto non ha più sessioni da usare: ricarica la lista."),
])
def test_il_pacchetto_deve_essere_del_cliente_valido_e_della_stessa_durata(client, db, caso, codice, messaggio):
    cliente = _cliente(db)
    altro = _cliente(db, 2)
    pacchetto = _pacchetto(db, altro.id if caso == "altro_cliente" else cliente.id,
                           usate=4 if caso == "esaurito" else 0, annullato=caso == "annullato")
    prenotazione = _prenotazione(db, cliente.id, durata=1 if caso == "durata_diversa" else 2)
    prima = _stato(db, prenotazione.id, pacchetto.id)

    res = _converti(client, prenotazione.id, {"package_id": pacchetto.id})

    assert res.status_code == codice
    assert res.json()["detail"] == messaggio
    assert _stato(db, prenotazione.id, pacchetto.id) == prima


def test_prenotazione_o_pacchetto_inesistenti_danno_404(client, db):
    cliente = _cliente(db)
    pacchetto = _pacchetto(db, cliente.id)
    prenotazione = _prenotazione(db, cliente.id)

    senza_prenotazione = _converti(client, 999, {"package_id": pacchetto.id})
    senza_pacchetto = _converti(client, prenotazione.id, {"package_id": 999})

    assert (senza_prenotazione.status_code, senza_prenotazione.json()["detail"]) == (404, "Prenotazione non trovata")
    assert (senza_pacchetto.status_code, senza_pacchetto.json()["detail"]) == (404, "Pacchetto non trovato")


@pytest.mark.parametrize("corpo", [{}, {"package_id": "1"}, {"package_id": True}, {"package_id": 1.0}])
def test_un_corpo_non_valido_da_422(client, db, corpo):
    cliente = _cliente(db)
    _pacchetto(db, cliente.id)
    prenotazione = _prenotazione(db, cliente.id)

    assert _converti(client, prenotazione.id, corpo).status_code == 422


def test_la_conversione_e_solo_del_coach(client, db):
    cliente = _cliente(db)
    pacchetto = _pacchetto(db, cliente.id)
    prenotazione = _prenotazione(db, cliente.id)

    res = _converti(client, prenotazione.id, {"package_id": pacchetto.id}, headers={})

    assert res.status_code == 401
    assert _stato(db, prenotazione.id, pacchetto.id) == ((4000, None, "confirmed"), 0)


# ─── Gare: le condizioni stanno dentro le scritture ──────────
# Come per l'Annulla (tests/test_admin.py), un "intruso" cambia le righe fra
# i controlli iniziali e le scritture, cioè quando su MySQL le cambierebbe
# un'altra richiesta. Su SQLite c'è una sola connessione: l'intruso scrive
# nella stessa transazione, e il rollback del 409 toglie anche le sue
# modifiche. I lock veri si provano sul MySQL locale.

def _con_intruso(prima_di, sql, azione):
    """Esegue `sql` (parametri già dentro) subito prima della prima istruzione
    che comincia con `prima_di`, poi restituisce il risultato di `azione`."""
    scattato = []

    def intruso(conn, cursor, statement, parameters, context, executemany):
        if not scattato and statement.lstrip().upper().startswith(prima_di):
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


@pytest.mark.parametrize("modifica", [
    "annullato_at = '2026-12-23 10:00:00.000000'",
    "sessioni_usate = sessioni_totali",
])
def test_un_pacchetto_annullato_o_esaurito_nel_frattempo_ferma_la_conversione(client, db, modifica):
    """L'Annulla del coach o l'ultima prenotazione del cliente arrivano dopo i
    controlli: l'UPDATE del pacchetto non trova la riga, e nulla cambia."""
    cliente = _cliente(db)
    pacchetto = _pacchetto(db, cliente.id)
    prenotazione = _prenotazione(db, cliente.id)
    pacchetto_id, prenotazione_id = pacchetto.id, prenotazione.id

    res = _con_intruso("UPDATE PACKAGES", f"UPDATE packages SET {modifica} WHERE id = {pacchetto_id}",
                       lambda: _converti(client, prenotazione_id, {"package_id": pacchetto_id}))

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == "Il pacchetto è cambiato nel frattempo (annullato o esaurito): ricarica la lista."
    assert _stato(db, prenotazione_id, pacchetto_id) == ((4000, None, "confirmed"), 0)


@pytest.mark.parametrize("modifica", [
    "status = 'cancelled'",
    "package_id = {altro}, price_cents = 0",
    "start_time = '2020-01-07 12:00:00.000000'",
])
def test_una_prenotazione_cambiata_nel_frattempo_annulla_anche_il_credito_scalato(client, db, modifica):
    """La cancellazione del cliente, una conversione da un'altra scheda o
    l'inizio della sessione arrivano dopo il +1 al pacchetto: l'UPDATE della
    prenotazione non trova la riga, e il rollback toglie anche il +1. È il
    patto con restituisci_credito_pacchetto (82e-1): senza "confirmed" nella
    condizione, una prenotazione appena cancellata riceverebbe il pacchetto
    e il suo credito resterebbe speso."""
    cliente = _cliente(db)
    pacchetto = _pacchetto(db, cliente.id)
    altro = _pacchetto(db, cliente.id)
    prenotazione = _prenotazione(db, cliente.id)
    pacchetto_id, prenotazione_id = pacchetto.id, prenotazione.id
    sql = f"UPDATE bookings SET {modifica.format(altro=altro.id)} WHERE id = {prenotazione_id}"

    res = _con_intruso("UPDATE BOOKINGS", sql, lambda: _converti(client, prenotazione_id, {"package_id": pacchetto_id}))

    assert res.status_code == 409, res.text
    assert res.json()["detail"] == ("La prenotazione è cambiata nel frattempo (cancellata, già convertita o iniziata): "
                                    "ricarica la lista.")
    assert _stato(db, prenotazione_id, pacchetto_id) == ((4000, None, "confirmed"), 0)


@pytest.mark.parametrize("adesso, attesa", [
    (FUTURA - timedelta(minutes=1), True),
    (FUTURA, False),
])
def test_la_lista_prenotazioni_dice_se_la_sessione_e_futura(client, db, monkeypatch, adesso, attesa):
    """Il pannello mostrerà Converti solo sulle sessioni future (82e-3): il
    confronto con l'ora lo fa il server, che ha l'orario in UTC. Al confine
    vale la stessa regola della conversione: dall'inizio in poi non è più
    futura."""
    import backend.routers.admin.bookings as bookings_router
    cliente = _cliente(db)
    prenotazione = _prenotazione(db, cliente.id)
    monkeypatch.setattr(bookings_router, "ora_utc_naive", lambda: adesso)

    righe = client.get("/admin/prenotazioni", headers=admin_headers()).json()["items"]

    assert righe[0]["id"] == prenotazione.id
    assert righe[0]["futura"] is attesa
