# Copre anonimizza_clienti_inattivi (backend/services/retention_service.py),
# il job di data retention che gira ogni notte da backend/scheduler.py
# (controlla_e_anonimizza_clienti_inattivi). I model vengono creati
# direttamente sul database di test (non via API) per poter controllare a
# mano le date "created_at", altrimenti sempre valorizzate con l'ora corrente
# al momento vero dell'inserimento — vedi tests/conftest.py per come sono
# preparati client/db.

from datetime import datetime, timedelta, timezone

from backend.models.users import User
from backend.models.booking import Booking
from backend.models.package import Package
from backend.services.retention_service import anonimizza_clienti_inattivi, SUFFISSO_EMAIL_ANONIMIZZATA

ORA = datetime.now(timezone.utc).replace(tzinfo=None)
VECCHIO = ORA - timedelta(days=800)   # oltre 24 mesi fa
RECENTE = ORA - timedelta(days=10)


def crea_utente_db(db, created_at, email="cliente@example.com", anonimizzato_at=None,
                   discord_id="123456789"):
    utente = User(
        nome="Cliente Test",
        email=email,
        discord_tag="clientetest",
        discord_id=discord_id,
        created_at=created_at,
        anonimizzato_at=anonimizzato_at
    )
    db.add(utente)
    db.commit()
    db.refresh(utente)
    return utente


def test_anonimizza_cliente_inattivo_da_piu_di_24_mesi(db):
    utente = crea_utente_db(db, created_at=VECCHIO)

    anonimizzati = anonimizza_clienti_inattivi(db)

    assert anonimizzati == 1
    db.refresh(utente)
    assert utente.nome == "Cliente anonimizzato"
    assert utente.email.endswith(SUFFISSO_EMAIL_ANONIMIZZATA)
    assert utente.discord_tag is None
    assert utente.discord_id is None
    assert utente.anonimizzato_at is not None


def test_non_anonimizza_cliente_con_prenotazione_recente(db):
    # Cliente registrato oltre 24 mesi fa, ma con una prenotazione recente:
    # l'ultima attività vince sulla data di registrazione, quindi non deve
    # essere toccato.
    utente = crea_utente_db(db, created_at=VECCHIO)

    prenotazione = Booking(
        user_id=utente.id,
        start_time=ORA + timedelta(days=5),
        duration_hours=1,
        price_cents=2000,
        service_type="vod_review",
        created_at=RECENTE
    )
    db.add(prenotazione)
    db.commit()

    anonimizzati = anonimizza_clienti_inattivi(db)

    assert anonimizzati == 0
    db.refresh(utente)
    assert utente.nome == "Cliente Test"
    assert utente.email == "cliente@example.com"


def test_non_anonimizza_cliente_con_pacchetto_recente(db):
    # Il pacchetto è annullato apposta: senza sessioni da usare a
    # proteggerlo (voce 82f), a tenere attivo il cliente resta solo la data
    # dell'acquisto, la "package purchase" promessa dall'informativa.
    utente = crea_utente_db(db, created_at=VECCHIO)

    pacchetto = Package(
        user_id=utente.id,
        tipo="intro",
        sessioni_totali=2,
        prezzo_cents=7000,
        created_at=RECENTE,
        annullato_at=RECENTE
    )
    db.add(pacchetto)
    db.commit()

    anonimizzati = anonimizza_clienti_inattivi(db)

    assert anonimizzati == 0
    db.refresh(utente)
    assert utente.email == "cliente@example.com"


def test_non_ri_anonimizza_un_cliente_gia_anonimizzato(db):
    # "Già anonimizzato" si riconosce da anonimizzato_at valorizzata (una
    # colonna vera), non più da una convenzione sul formato dell'email.
    crea_utente_db(
        db, created_at=VECCHIO,
        email=f"anonimizzato-1{SUFFISSO_EMAIL_ANONIMIZZATA}",
        anonimizzato_at=VECCHIO
    )

    anonimizzati = anonimizza_clienti_inattivi(db)

    assert anonimizzati == 0


def test_non_anonimizza_cliente_con_richiesta_di_pacchetto_recente(db):
    """Voce 82b-1: la richiesta conta come attività, come una prenotazione.
    Senza, un cliente registrato da anni che chiede un pacchetto oggi
    verrebbe anonimizzato stanotte, e perderebbe il discord_id che serve
    ad attivarglielo."""
    from backend.models.package_request import PackageRequest
    utente = crea_utente_db(db, created_at=VECCHIO)
    db.add(PackageRequest(user_id=utente.id, tipo="intro", created_at=RECENTE))
    db.commit()

    assert anonimizza_clienti_inattivi(db) == 0


def test_l_anonimizzazione_svuota_i_testi_della_richiesta_e_la_conserva(db):
    """Il messaggio è testo del cliente, il motivo testo del coach: come le
    note della prenotazione, si svuotano. La riga resta per lo storico."""
    from backend.models.package_request import PackageRequest
    utente = crea_utente_db(db, created_at=VECCHIO)
    richiesta = PackageRequest(user_id=utente.id, tipo="intro", stato="rifiutata",
                               messaggio="Sono Mario Rossi, 333 1234567", motivo="Mario non ha pagato",
                               created_at=VECCHIO)
    db.add(richiesta)
    db.commit()

    assert anonimizza_clienti_inattivi(db) == 1

    db.refresh(richiesta)
    assert richiesta.messaggio is None
    assert richiesta.motivo is None
    assert richiesta.stato == "rifiutata"


# ─── CREDITI DI UN PACCHETTO (voce 82f) ──────────────────────────

def _pacchetto_vecchio(db, utente, usate, annullato=False):
    """Un pacchetto da 4 sessioni assegnato oltre 24 mesi fa: la sua data di
    creazione da sola non tiene più attivo il cliente."""
    db.add(Package(
        user_id=utente.id, tipo="team", sessioni_totali=4, sessioni_usate=usate,
        prezzo_cents=13000, created_at=VECCHIO,
        annullato_at=VECCHIO if annullato else None,
    ))
    db.commit()


def test_non_anonimizza_chi_ha_sessioni_di_pacchetto_da_usare(db):
    """Voce 82f: le sessioni pagate e non usate sono un contratto ancora
    aperto. Anonimizzato, il cliente rientrerebbe con Discord su una riga
    nuova, senza crediti, e il pacchetto resterebbe a un "Cliente
    anonimizzato" che nessuno sa più chi fosse."""
    utente = crea_utente_db(db, created_at=VECCHIO)
    _pacchetto_vecchio(db, utente, usate=1)

    assert anonimizza_clienti_inattivi(db) == 0
    db.refresh(utente)
    assert utente.discord_id == "123456789"
    assert utente.anonimizzato_at is None


def test_anonimizza_chi_ha_usato_tutte_le_sessioni_del_pacchetto(db):
    utente = crea_utente_db(db, created_at=VECCHIO)
    _pacchetto_vecchio(db, utente, usate=4)

    assert anonimizza_clienti_inattivi(db) == 1


def test_anonimizza_chi_ha_sessioni_solo_in_un_pacchetto_annullato(db):
    """L'annullamento chiude il contratto (decisione 2 = A dell'82f): è il
    modo con cui il coach chiude un cliente sparito."""
    utente = crea_utente_db(db, created_at=VECCHIO)
    _pacchetto_vecchio(db, utente, usate=1, annullato=True)

    assert anonimizza_clienti_inattivi(db) == 1


def test_basta_un_pacchetto_con_sessioni_da_usare(db):
    """Uno esaurito e uno annullato non tolgono la protezione data da un
    terzo pacchetto con sessioni rimaste."""
    utente = crea_utente_db(db, created_at=VECCHIO)
    _pacchetto_vecchio(db, utente, usate=4)
    _pacchetto_vecchio(db, utente, usate=0, annullato=True)
    _pacchetto_vecchio(db, utente, usate=3)

    assert anonimizza_clienti_inattivi(db) == 0


def test_nella_stessa_notte_il_cliente_protetto_resta_intatto(db):
    """Le note si ripuliscono con statement di massa sugli id raccolti nel
    ciclo: il cliente con crediti non deve finire in quella lista, o
    perderebbe le note pur conservando nome ed email."""
    from backend.models.client_note import ClientNote
    protetto = crea_utente_db(db, created_at=VECCHIO, email="protetto@example.com", discord_id="111")
    sparito = crea_utente_db(db, created_at=VECCHIO, email="sparito@example.com", discord_id="222")
    _pacchetto_vecchio(db, protetto, usate=2)
    db.add_all([ClientNote(user_id=protetto.id, nota="Nota del protetto", created_at=VECCHIO),
                ClientNote(user_id=sparito.id, nota="Nota dello sparito", created_at=VECCHIO)])
    db.commit()

    assert anonimizza_clienti_inattivi(db) == 1

    db.refresh(protetto)
    db.refresh(sparito)
    assert protetto.email == "protetto@example.com"
    assert sparito.anonimizzato_at is not None
    assert [n.nota for n in db.query(ClientNote).all()] == ["Nota del protetto"]
