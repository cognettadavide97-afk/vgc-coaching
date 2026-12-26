"""Assegnazione e consultazione dei pacchetti di sessioni, e richieste di pacchetto.

Un pacchetto nasce in due modi: dal bottone «Pacchetto» della scheda Clienti
(POST /admin/pacchetti), per chi lo chiede in privato su Discord, oppure
attivando una richiesta arrivata dal sito (voce 82b). Le due strade usano
le stesse funzioni private qui sotto: stessa guardia, stessi prezzi dal
catalogo, stessa email. Il bottone ha un controllo in più: se il cliente ha
una richiesta in attesa dello stesso pacchetto, rimanda all'Attiva (82b-4).

Un pacchetto finisce con l'Annulla (voce 82c-3): non si spende più, e il
rimborso concordato in privato esce dagli incassi.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session, contains_eager, joinedload
from backend.database import get_db
from backend.models.users import User
from backend.models.package import Package
from backend.models.package_request import PackageRequest
from backend.models.booking import Booking
from backend.schemas.package import PackageCreate, PackageResponse, PackageListItem, AnnullamentoPacchetto
from backend.schemas.pacchetto_richiesta import RifiutoRichiesta
from backend.routers.admin import get_admin
from backend.services.listino_service import CATALOGO_PACCHETTI
from backend.services.email_service import invia_pacchetto_attivato
from backend.services.pagination_service import pagina_e_offset, busta_paginazione
from backend.services.timezone_service import formatta_data_ora_rome, ora_utc_naive
from typing import List, Literal, Optional

router = APIRouter()


def _verifica_assegnabile(utente: User):
    """Rifiuta con 409 un cliente a cui un pacchetto non comparirebbe mai."""
    # Voce 82a-2: si assegna solo a righe collegate a Discord. Il pacchetto si
    # spende solo col login, e una riga senza discord_id (cliente del modulo di
    # consulenza, tolto nella voce 86, o di quello di richiesta prima
    # dell'82a) lo riceverebbe solo se un
    # giorno il cliente accedesse con un'email Discord identica: il coach non
    # può saperlo. Fino all'82a-2 lo tamponava un consiglio nell'email di
    # attivazione, inutile per chi aveva già fatto login. Il rifiuto chiude
    # anche le righe anonimizzate, a cui la retention toglie il discord_id.
    # 409 come le guardie di admin/bookings.py: conflitto con lo stato del
    # cliente. Nel pannello il detail arriva come avviso.
    if not utente.discord_id:
        raise HTTPException(
            status_code=409,
            detail="Il cliente non ha mai fatto l'accesso con Discord: chiedigli di accedere al sito, poi assegna il pacchetto."
        )


def _nuovo_pacchetto(db: Session, user_id: int, tipo: str) -> Package:
    """Crea il pacchetto con le condizioni del catalogo, senza commit.

    Sessioni, durata e prezzo sono letti dal catalogo in base al tipo, mai
    accettati dal client: le condizioni del pacchetto non sono alterabili
    da una richiesta. Il commit lo fa il chiamante, insieme alle sue altre
    scritture.
    """
    dati_catalogo = CATALOGO_PACCHETTI[tipo]
    pacchetto = Package(
        user_id=user_id,
        tipo=tipo,
        sessioni_totali=dati_catalogo["sessioni_totali"],
        durata_sessione_ore=dati_catalogo["durata_sessione_ore"],
        prezzo_cents=dati_catalogo["prezzo_cents"]
    )
    db.add(pacchetto)
    return pacchetto


def _avvisa_attivazione(utente: User, pacchetto: Package):
    """Email al cliente: il pacchetto è spendibile (voce 80).

    Da chiamare dopo il commit: il pacchetto è pagato, e un guasto di Gmail
    non deve annullarlo (l'invio comunque non solleva eccezioni). Senza
    questa email il cliente non sapeva quando poteva spenderlo.
    """
    invia_pacchetto_attivato(
        email_cliente=utente.email,
        nome_cliente=utente.nome,
        nome_pacchetto=CATALOGO_PACCHETTI[pacchetto.tipo]["nome"],
        sessioni_totali=pacchetto.sessioni_totali,
        durata_sessione_ore=pacchetto.durata_sessione_ore,
        riferimento=f"pacchetto {pacchetto.id}"
    )


# Il pagamento avviene fuori dall'applicazione: il pacchetto va assegnato
# solo dopo averlo incassato. Da quel momento il cliente lo vede fra i
# propri pacchetti attivi e può spenderne le sessioni.
@router.get("/pacchetti", response_model=List[PackageListItem])
def lista_pacchetti(
    admin: str = Depends(get_admin),
    db: Session = Depends(get_db)
):
    """Tutti i pacchetti assegnati, più recenti prima, con il loro cliente
    e le loro prenotazioni future."""
    # joinedload: il cliente arriva nella stessa query, con un JOIN. Letto
    # pigramente da Pydantic, ogni riga farebbe una query in più. A parità
    # di secondo (DATETIME di MySQL non ha frazioni) decide l'id.
    pacchetti = db.query(Package).options(joinedload(Package.user)) \
        .order_by(Package.created_at.desc(), Package.id.desc()).all()

    # Le prenotazioni future di tutti i pacchetti in una query sola,
    # raggruppate qui (voce 82d). "Futura" con le stesse regole di
    # annulla_pacchetto qui sotto (non cancellata, non ancora iniziata),
    # così la scheda avvisa esattamente quando l'Annulla rifiuterebbe:
    # tests/test_admin.py controlla che le due risposte coincidano. Senza
    # lock: è solo un'informazione, e alla conferma decide l'Annulla.
    future = {}
    for package_id, inizio in db.query(Booking.package_id, Booking.start_time).filter(
        Booking.package_id.isnot(None),
        Booking.status != "cancelled",
        Booking.start_time > ora_utc_naive()
    ).order_by(Booking.start_time).all():
        future.setdefault(package_id, []).append(" ".join(formatta_data_ora_rome(inizio)))

    return [
        PackageListItem.model_validate(p).model_copy(update={"prenotazioni_future": future.get(p.id, [])})
        for p in pacchetti
    ]

@router.post("/pacchetti", response_model=PackageResponse)
def crea_pacchetto(
    pacchetto: PackageCreate,
    admin: str = Depends(get_admin),
    db: Session = Depends(get_db)
):
    """Assegna a un cliente un pacchetto del catalogo."""
    utente = db.query(User).filter(User.id == pacchetto.user_id).first()
    if not utente:
        raise HTTPException(status_code=404, detail="Cliente non trovato")
    _verifica_assegnabile(utente)

    # Voce 82b-4: con una richiesta in attesa dello stesso pacchetto, il
    # pacchetto si assegna con l'Attiva, che chiude anche la richiesta. Dal
    # bottone nascerebbe il pacchetto lasciando la richiesta aperta, e un
    # Attiva successivo ne creerebbe un secondo, con due incassi. Solo qui e
    # non nell'Attiva, dove la richiesta in attesa è proprio quella. È una
    # lettura e poi una scrittura, non un UPDATE condizionale come
    # _chiudi_richiesta: un 🎁 e un Attiva davvero simultanei passerebbero
    # entrambi, ma li fa la stessa persona.
    richiesta_aperta = db.query(PackageRequest.id).filter(
        PackageRequest.user_id == utente.id,
        PackageRequest.tipo == pacchetto.tipo,
        PackageRequest.stato == "in_attesa"
    ).first()
    if richiesta_aperta:
        raise HTTPException(
            status_code=409,
            detail="Il cliente ha già una richiesta in attesa per questo pacchetto: attivala dalla sezione Richieste, così la richiesta si chiude."
        )

    db_pacchetto = _nuovo_pacchetto(db, utente.id, pacchetto.tipo)
    db.commit()
    db.refresh(db_pacchetto)

    _avvisa_attivazione(utente, db_pacchetto)
    return db_pacchetto


@router.post("/pacchetti/{pacchetto_id}/annulla", response_model=PackageResponse)
def annulla_pacchetto(
    pacchetto_id: int,
    dati: AnnullamentoPacchetto,
    admin: str = Depends(get_admin),
    db: Session = Depends(get_db)
):
    """Annulla un pacchetto e registra il rimborso concordato (voce 82c).

    Da quel momento il pacchetto non compare più fra quelli del cliente e
    non si spende (82c-2). Rifiutato finché il pacchetto ha prenotazioni
    future (decisione 4): si cancellano prima dalla sezione Prenotazioni.
    Nessuna email al cliente (decisione 5), e la richiesta da cui il
    pacchetto è nato resta "attivata".
    """
    pacchetto = db.query(Package).filter(Package.id == pacchetto_id).first()
    if not pacchetto:
        raise HTTPException(status_code=404, detail="Pacchetto non trovato")

    # Il prezzo non cambia dopo la creazione: leggerlo qui, prima del lock,
    # va bene. 400 con una frase, come gli altri controlli di merito del
    # pannello (availability.py, clients.py); il 422 resta della forma. Su un
    # pacchetto già annullato un rimborso oltre il prezzo riceve questo 400 e
    # non il 409: nessun danno, e il pannello propone sempre un importo valido.
    if dati.storno_cents > pacchetto.prezzo_cents:
        raise HTTPException(
            status_code=400,
            detail=f"Il rimborso non può superare il prezzo del pacchetto (€{pacchetto.prezzo_cents / 100:.2f})."
        )

    # Primo: l'annullamento, con un solo UPDATE che contiene la condizione,
    # come _chiudi_richiesta. Due Annulla (doppio clic, due schede) si
    # mettono in fila sul lock della riga, e il secondo non trova più
    # annullato_at vuoto: un solo storno. Anche create_booking scala il
    # credito con un UPDATE su questa riga, prima di inserire la
    # prenotazione: da qui al commit nessuna prenotazione nuova del
    # pacchetto può salvarsi, e una che arriva dopo trova il pacchetto
    # annullato (pacchetto_esaurito). rowcount conta le righe trovate
    # (FOUND_ROWS); 0 vuol dire già annullato, o, in un caso che richiede
    # l'oblio del cliente nello stesso istante da un'altra scheda,
    # cancellato: il messaggio direbbe "già annullato", accettato.
    annullati = db.query(Package).filter(
        Package.id == pacchetto_id,
        Package.annullato_at.is_(None)
    ).update({Package.annullato_at: ora_utc_naive(), Package.storno_cents: dati.storno_cents},
             synchronize_session=False)
    if annullati == 0:
        db.rollback()
        raise HTTPException(status_code=409, detail="Il pacchetto è già stato annullato: ricarica la lista.")

    # Poi, con la riga bloccata, le prenotazioni future. Due regole, tutte e
    # due necessarie:
    # - DOPO l'UPDATE: una prenotazione che create_booking salva mentre
    #   l'Annulla aspetta il lock esiste solo da quel momento;
    # - con una lettura con lock condiviso (with_for_update(read=True): FOR
    #   SHARE su MySQL 8 e successivi, LOCK IN SHARE MODE prima; SQLite la
    #   ignora). Su MySQL (REPEATABLE READ) una SELECT normale legge la
    #   fotografia scattata dalla prima lettura della transazione, cioè
    #   quella del pacchetto qui sopra, e non vedrebbe quella prenotazione.
    #   La lettura con lock legge l'ultimo dato salvato, come l'UPDATE.
    # Senza l'una o l'altra nascerebbe una sessione futura su un pacchetto
    # annullato. "Diversa da cancelled" e non "confirmed": un no_show futuro,
    # segnato per errore, può tornare confirmed (admin/bookings.py).
    # "Futura" come per la cancellazione del cliente: una sessione già
    # iniziata è usata e non blocca.
    future = db.query(Booking.start_time).filter(
        Booking.package_id == pacchetto_id,
        Booking.status != "cancelled",
        Booking.start_time > ora_utc_naive()
    ).order_by(Booking.start_time).with_for_update(read=True).all()
    if future:
        # Il rollback toglie anche data e storno appena scritti.
        db.rollback()
        # Data e ora di ciascuna (decisione del 22/12): fino all'82d la
        # lista Prenotazioni non dice a quale pacchetto appartiene una
        # prenotazione, e con il solo numero il coach dovrebbe indovinare.
        date = ", ".join(" ".join(formatta_data_ora_rome(riga.start_time)) for riga in future)
        if len(future) == 1:
            quante, cancellale = "1 prenotazione futura", "cancellala"
        else:
            quante, cancellale = f"{len(future)} prenotazioni future", "cancellale"
        raise HTTPException(
            status_code=409,
            detail=f"Il pacchetto ha {quante} ({date}): {cancellale} dalla sezione Prenotazioni, poi annulla il pacchetto."
        )

    db.commit()
    db.refresh(pacchetto)
    return pacchetto


# ─── RICHIESTE DI PACCHETTO (voce 82b) ──────────────────────
# Le salva il sito (routers/pacchetti_richieste.py). Il coach le evade da
# qui, dopo il pagamento concordato in privato: Attiva assegna il pacchetto
# richiesto, Rifiuta chiude la richiesta con un motivo facoltativo. Le
# chiuse restano come storico.

StatoRichiesta = Literal["in_attesa", "attivata", "rifiutata"]


@router.get("/pacchetti-richieste")
def lista_richieste(
    admin: str = Depends(get_admin),
    db: Session = Depends(get_db),
    stato: Optional[StatoRichiesta] = None,
    pagina: int = 1,
    per_pagina: int = 20
):
    """Elenca le richieste paginate, più recenti prima, con i dati del cliente."""
    pagina, per_pagina, offset = pagina_e_offset(pagina, per_pagina)

    # Come la lista prenotazioni: contains_eager fa riusare l'utente del
    # join invece di rileggerlo riga per riga.
    query = db.query(PackageRequest).join(User).options(contains_eager(PackageRequest.user))
    if stato:
        query = query.filter(PackageRequest.stato == stato)

    totale = query.count()
    # A parità di secondo (DATETIME di MySQL non ha frazioni) decide l'id.
    richieste = query.order_by(PackageRequest.created_at.desc(), PackageRequest.id.desc()) \
        .offset(offset) \
        .limit(per_pagina) \
        .all()

    # Ora italiana come tutto il pannello (voce 20): nel database le date
    # sono UTC naive. chiusa_at è vuota finché la richiesta è in attesa.
    def in_ora_di_roma(valore):
        return " ".join(formatta_data_ora_rome(valore)) if valore else None

    risultato = [{
        "id": r.id,
        "stato": r.stato,
        "tipo": r.tipo,
        "messaggio": r.messaggio,
        "motivo": r.motivo,
        "package_id": r.package_id,
        "cliente": {
            "id": r.user.id,
            "nome": r.user.nome,
            "email": r.user.email,
            "discord": r.user.discord_tag
        },
        "creata_il": in_ora_di_roma(r.created_at),
        "chiusa_il": in_ora_di_roma(r.chiusa_at)
    } for r in richieste]

    return busta_paginazione(risultato, totale, pagina, per_pagina)


def _chiudi_richiesta(db: Session, richiesta_id: int, valori: dict) -> None:
    """Chiude la richiesta solo se è ancora in attesa, altrimenti 409.

    È la protezione dal doppio clic: non una lettura e poi una scrittura,
    ma un solo UPDATE che contiene la condizione, come la riserva del
    credito in create_booking (routers/booking.py). Su MySQL l'UPDATE legge
    l'ultimo dato salvato e prende il lock della riga: di due attivazioni
    simultanee, la seconda aspetta la prima e poi non trova più "in_attesa".
    rowcount conta le righe TROVATE dal WHERE (SQLAlchemy accende
    FOUND_ROWS su MySQL), e qui ogni riga trovata cambia stato: 0 vuol dire
    che la richiesta era già chiusa. Il lock dura pochi millisecondi,
    perché l'email parte dopo il commit (voci 11-12).
    """
    chiuse = db.query(PackageRequest).filter(
        PackageRequest.id == richiesta_id,
        PackageRequest.stato == "in_attesa"
    ).update({**valori, PackageRequest.chiusa_at: ora_utc_naive()}, synchronize_session=False)
    if chiuse == 0:
        db.rollback()
        raise HTTPException(status_code=409, detail="La richiesta è già stata chiusa: ricarica la lista.")


@router.post("/pacchetti-richieste/{richiesta_id}/attiva", response_model=PackageResponse)
def attiva_richiesta(
    richiesta_id: int,
    admin: str = Depends(get_admin),
    db: Session = Depends(get_db)
):
    """Assegna il pacchetto richiesto e chiude la richiesta come attivata.

    Solo il tipo richiesto: per un pacchetto diverso si rifiuta la richiesta
    con un motivo e si usa il bottone «Pacchetto» della scheda Clienti.
    """
    richiesta = db.query(PackageRequest).options(joinedload(PackageRequest.user)) \
        .filter(PackageRequest.id == richiesta_id).first()
    if not richiesta:
        raise HTTPException(status_code=404, detail="Richiesta non trovata")

    # Prima le verifiche, poi le scritture: un rifiuto qui lascia la
    # richiesta in attesa, senza niente da annullare.
    utente = richiesta.user
    _verifica_assegnabile(utente)
    if richiesta.tipo not in CATALOGO_PACCHETTI:
        raise HTTPException(
            status_code=409,
            detail="Il pacchetto richiesto non è più in listino: rifiuta la richiesta e assegnane un altro dalla scheda Clienti."
        )

    # Prima la chiusura condizionale, poi il pacchetto, come in
    # create_booking: chi perde la gara non inserisce niente. Tutto nella
    # stessa transazione: un errore dopo l'UPDATE chiude la sessione senza
    # commit (database.py) e la richiesta torna in attesa.
    _chiudi_richiesta(db, richiesta_id, {PackageRequest.stato: "attivata"})
    pacchetto = _nuovo_pacchetto(db, utente.id, richiesta.tipo)
    # Il flush assegna l'id al pacchetto: con autoflush=False (database.py)
    # non succederebbe prima del commit.
    db.flush()
    db.query(PackageRequest).filter(PackageRequest.id == richiesta_id) \
        .update({PackageRequest.package_id: pacchetto.id}, synchronize_session=False)
    db.commit()
    db.refresh(pacchetto)

    _avvisa_attivazione(utente, pacchetto)
    return pacchetto


@router.post("/pacchetti-richieste/{richiesta_id}/rifiuta")
def rifiuta_richiesta(
    richiesta_id: int,
    dati: RifiutoRichiesta,
    admin: str = Depends(get_admin),
    db: Session = Depends(get_db)
):
    """Chiude la richiesta come rifiutata, senza pacchetto e senza email."""
    if not db.query(PackageRequest.id).filter(PackageRequest.id == richiesta_id).first():
        raise HTTPException(status_code=404, detail="Richiesta non trovata")

    _chiudi_richiesta(db, richiesta_id, {PackageRequest.stato: "rifiutata", PackageRequest.motivo: dati.motivo})
    db.commit()
    return {"message": "Richiesta rifiutata"}
