"""Endpoint pubblico delle ore prenotabili (decisione P9, pezzo 4.4).

Sostituisce, per il sito, la lettura della tabella slots: le ore si
calcolano a ogni richiesta da regole, blocchi, prenotazioni e impegni Google
(services/disponibilita_service.py). GET /slots/, rimasta per le pagine
vecchie nella cache dei browser, è sparita nel pezzo 4.6b.
"""

from datetime import timezone
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from backend.database import get_db
from backend.rate_limit import limiter
from backend.services.calendar_service import CalendarioNonRaggiungibile
from backend.services.disponibilita_service import disponibilita_pubblica

router = APIRouter(prefix="/disponibilita", tags=["Disponibilità"])


# Ogni chiamata legge il calendario Google. Senza limite, uno script che la
# ripete farebbe superare le letture che Google concede: da lì il 503 qui
# sotto arriverebbe a tutti, e con lui le prenotazioni, che riverificano
# l'orario su Google (voce 48, pezzo 7.2b). 30 e non 5 come negli altri
# endpoint pubblici: un visitatore ne fa una all'apertura e una dopo una
# cancellazione o un orario preso da altri, e dietro lo stesso IP di un
# operatore mobile possono esserci più clienti. Il contatore vive nella
# memoria del processo: con più processi (--workers, o WEB_CONCURRENCY che
# uvicorn legge dall'ambiente) ognuno avrebbe il suo, e il limite si
# moltiplicherebbe.
@router.get("/")
@limiter.limit("30/minute")
def get_disponibilita(request: Request, db: Session = Depends(get_db)):
    """Inizi prenotabili per durata: {"1": [...], "2": [...]}, ordinati.

    Pubblico: serve al form di prenotazione, che non richiede login. Gli
    orari portano l'offset UTC esplicito: nel database sono naive, e senza
    offset il JavaScript li leggerebbe nel fuso del browser, sbagliando
    l'orario mostrato.
    """
    try:
        libere = disponibilita_pubblica(db)
    except CalendarioNonRaggiungibile:
        # Nel dubbio nessun orario (decisione del pezzo 4.1): un'agenda
        # Google letta come vuota metterebbe in vendita ore occupate.
        raise HTTPException(status_code=503, detail="disponibilita_non_raggiungibile")
    return {
        str(durata): [inizio.replace(tzinfo=timezone.utc).isoformat() for inizio in inizi]
        for durata, inizi in libere.items()
    }
