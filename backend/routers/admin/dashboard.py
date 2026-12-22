"""Metriche del pannello: dashboard sintetica e analytics sugli ultimi mesi."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from sqlalchemy import func
from datetime import datetime, timedelta, timezone
from backend.database import get_db
from backend.models.booking import Booking
from backend.models.review import Review
from backend.routers.admin import get_admin
from backend.services.calendar_service import CalendarioNonRaggiungibile
from backend.services.disponibilita_service import disponibilita_pubblica
from backend.services.timezone_service import utc_to_rome, ROME_TZ, ora_utc_naive, formatta_data_ora_rome
from backend.services.incasso_service import movimenti_incasso

router = APIRouter()


# ─── DASHBOARD ───────────────────────────────────────────────
@router.get("/dashboard")
def dashboard(
    admin: str = Depends(get_admin),
    db: Session = Depends(get_db)
):
    """Numeri di sintesi: prenotazioni, incassato, media voti, prossimi slot.

    La media dei voti considera tutte le recensioni ricevute, comprese
    quelle non ancora approvate: è un dato interno, diverso da quello
    mostrato nella vetrina pubblica.
    """
    # Una cancellata resta come riga con il suo stato: senza il filtro
    # gonfiava totale e "oggi" (voce 62). Il no-show conta: era una
    # prenotazione vera, e ha il suo riquadro nel tasso delle analytics.
    totale_prenotazioni = db.query(Booking).filter(Booking.status != "cancelled").count()

    # "Oggi" è il giorno solare italiano, non quello del server: i confini
    # si calcolano in ora locale e si convertono in UTC per il confronto.
    oggi_rome_inizio = datetime.now(timezone.utc).astimezone(ROME_TZ).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    oggi_utc_inizio = oggi_rome_inizio.astimezone(timezone.utc).replace(tzinfo=None)
    oggi_utc_fine = (oggi_rome_inizio + timedelta(days=1)).astimezone(timezone.utc).replace(tzinfo=None)

    # Sull'orario della prenotazione, senza join con slots: dal pezzo 4.3 la
    # prenotazione sa da sé quando avviene.
    prenotazioni_oggi = db.query(Booking).filter(
        Booking.status != "cancelled",
        Booking.start_time >= oggi_utc_inizio,
        Booking.start_time < oggi_utc_fine
    ).count()

    # Definizione unica di incasso (services/incasso_service.py): sessioni
    # svolte più pacchetti venduti, meno i rimborsi dei pacchetti annullati
    # (82c-4), la stessa di analytics e lista clienti.
    # Senza movimenti sum() dà 0, non None come la SUM di SQL su zero righe.
    totale_incassato = sum(m.cents for m in movimenti_incasso(db))

    # Le prime cinque ore che il sito vende davvero, dallo stesso calcolo
    # (pezzo 4.5): la tabella slots, letta fino ad allora e rimossa nel 4.6c,
    # non sapeva delle prenotazioni per orario.
    # Con Google giù si spegne solo questo riquadro, e vale None e non []:
    # "non lo so" non è "nessuna ora libera". La chiave tiene il vecchio nome
    # perché il pannello in cache dei browser la legge ancora.
    try:
        prossime_ore = [
            dict(zip(("data", "ora"), formatta_data_ora_rome(inizio)))
            for inizio in disponibilita_pubblica(db)[1][:5]
        ]
    except CalendarioNonRaggiungibile:
        prossime_ore = None

    media_voto = db.query(func.avg(Review.voto)).scalar()

    return {
        "totale_prenotazioni": totale_prenotazioni,
        "prenotazioni_oggi": prenotazioni_oggi,
        "totale_incassato_euro": totale_incassato / 100,
        "media_voto_recensioni": round(media_voto, 1) if media_voto is not None else None,
        "prossimi_slot_liberi": prossime_ore
    }

# ─── ANALYTICS ─────────────────────────────────────────────────
MESI_ITALIANI = ['Gen', 'Feb', 'Mar', 'Apr', 'Mag', 'Giu', 'Lug', 'Ago', 'Set', 'Ott', 'Nov', 'Dic']

# Finestra mobile: "12 mesi da oggi", non l'anno solare corrente.
MESI_FINESTRA_ANALYTICS = 12

@router.get("/analytics")
def analytics(
    admin: str = Depends(get_admin),
    db: Session = Depends(get_db)
):
    """Metriche sull'ultimo anno: sessioni, incassi, servizi, no-show, clienti.

    Tutte condividono la stessa finestra temporale, così i numeri restano
    confrontabili fra loro. Restituisce valori grezzi: la resa grafica è
    responsabilità del frontend.
    """
    # Chiavi (anno, mese) della finestra, dalla più vecchia. Il while
    # gestisce il passaggio all'anno precedente. Calcolate prima della
    # query perché servono a costruirne il filtro.
    oggi_rome = datetime.now(timezone.utc).astimezone(ROME_TZ)
    chiavi_mesi = []
    anno, mese = oggi_rome.year, oggi_rome.month
    for i in range(MESI_FINESTRA_ANALYTICS - 1, -1, -1):
        m = mese - i
        a = anno
        while m <= 0:
            m += 12
            a -= 1
        chiavi_mesi.append((a, m))

    # Il filtro sulla finestra vale per tutte le metriche, non solo per
    # quelle mensili: senza, la query caricherebbe in memoria l'intero
    # storico delle prenotazioni, con un costo che cresce senza limite.
    anno_inizio, mese_inizio = chiavi_mesi[0]
    inizio_finestra_rome = datetime(anno_inizio, mese_inizio, 1, tzinfo=ROME_TZ)
    inizio_finestra_utc = inizio_finestra_rome.astimezone(timezone.utc).replace(tzinfo=None)

    # Qui le metriche sulle prenotazioni si calcolano in Python su un solo
    # caricamento: le aggregazioni richieste (per mese, servizio e stato
    # insieme) sarebbero SQL elaborato, e su questi volumi il ciclo è più
    # leggibile. L'orario sta sulla prenotazione, quindi il ciclo non rilegge
    # nient'altro riga per riga. L'incasso viene dopo, da una fonte sua.
    prenotazioni = db.query(Booking).filter(
        Booking.start_time >= inizio_finestra_utc
    ).all()
    ora_utc = ora_utc_naive()

    # Accumulatori inizializzati a zero su tutti i mesi della finestra: i
    # mesi senza attività devono comparire comunque nel risultato.
    sessioni_per_mese = {k: 0 for k in chiavi_mesi}
    incasso_per_mese = {k: 0 for k in chiavi_mesi}
    servizi_conteggio = {}
    no_show_count = 0
    confirmed_passate_count = 0
    prenotazioni_per_utente = {}

    # Un solo passaggio aggiorna tutte le metriche sulle prenotazioni.
    for p in prenotazioni:
        rome_dt = utc_to_rome(p.start_time)
        chiave_mese = (rome_dt.year, rome_dt.month)

        if p.status == "confirmed" and chiave_mese in sessioni_per_mese:
            sessioni_per_mese[chiave_mese] += 1

        if p.status == "no_show":
            no_show_count += 1
        elif p.status == "confirmed" and p.start_time < ora_utc:
            confirmed_passate_count += 1

        # Servizi e clienti nuovi/ricorrenti non contano le cancellate: chi
        # prenota e poi cancella non ha chiesto quel servizio, e risultava
        # "ricorrente" con una sola sessione vera (voce 62).
        if p.status != "cancelled":
            servizi_conteggio[p.service_type] = servizi_conteggio.get(p.service_type, 0) + 1
            prenotazioni_per_utente[p.user_id] = prenotazioni_per_utente.get(p.user_id, 0) + 1

    # L'incasso non esce dal ciclo: comprende i pacchetti, che non sono
    # prenotazioni, i rimborsi dei pacchetti annullati, che possono portare
    # un mese sotto zero (82c-4), e solo le sessioni già svolte (definizione
    # unica in services/incasso_service.py, la stessa della dashboard). Il mese è
    # quello italiano: le 00:30 del primo novembre a Roma sono ancora il 31
    # ottobre in UTC, e raggruppando in UTC l'incasso cambierebbe mese.
    for m in movimenti_incasso(db, dal_utc=inizio_finestra_utc):
        rome_dt = utc_to_rome(m.data_utc)
        chiave_mese = (rome_dt.year, rome_dt.month)
        if chiave_mese in incasso_per_mese:
            incasso_per_mese[chiave_mese] += m.cents

    # Il tasso considera solo le sessioni già concluse: una prenotazione
    # futura non è né un successo né un no-show.
    totale_per_tasso = no_show_count + confirmed_passate_count
    tasso_no_show = round((no_show_count / totale_per_tasso) * 100, 1) if totale_per_tasso > 0 else 0

    clienti_nuovi = sum(1 for c in prenotazioni_per_utente.values() if c == 1)
    clienti_ricorrenti = sum(1 for c in prenotazioni_per_utente.values() if c > 1)

    def etichetta_mese(chiave):
        # Trasforma una chiave (2026, 8) nell'etichetta "Ago 2026".
        a, m = chiave
        return f"{MESI_ITALIANI[m - 1]} {a}"

    return {
        "sessioni_per_mese": [
            {"mese": etichetta_mese(k), "conteggio": sessioni_per_mese[k]}
            for k in chiavi_mesi
        ],
        "incasso_per_mese": [
            {"mese": etichetta_mese(k), "euro": incasso_per_mese[k] / 100}
            for k in chiavi_mesi
        ],
        "servizi_piu_richiesti": sorted(
            [{"servizio": k, "conteggio": v} for k, v in servizi_conteggio.items()],
            # Ordine decrescente per conteggio.
            key=lambda x: -x["conteggio"]
        ),
        "tasso_no_show_percento": tasso_no_show,
        "clienti_nuovi": clienti_nuovi,
        "clienti_ricorrenti": clienti_ricorrenti
    }
