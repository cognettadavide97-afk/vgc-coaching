"""Endpoint pubblico del listino (decisione P5, pezzo 5.1).

Sito e pannello leggono da qui prezzi, pacchetti e nomi dei servizi invece
di tenerne una copia propria: services/listino_service.py resta l'unico
posto da modificare.
"""

from fastapi import APIRouter
from backend.services.listino_service import CATALOGO_PACCHETTI, SERVICE_LABELS, TABELLA_PREZZI

router = APIRouter(prefix="/listino", tags=["Listino"])


@router.get("/")
def get_listino():
    """Prezzi in centesimi: {"sessioni": {"1": ..., "2": ...}, "pacchetti": {...}, "servizi": {...}}.

    Pubblico: i prezzi sono già scritti sul sito, e il form di prenotazione
    non richiede login. Le durate diventano stringhe perché le chiavi di un
    oggetto JSON lo sono sempre: la conversione è scritta qui, come in
    GET /disponibilita/, invece di lasciarla implicita al serializzatore.
    """
    return {
        "sessioni": {str(ore): prezzo for ore, prezzo in TABELLA_PREZZI.items()},
        "pacchetti": CATALOGO_PACCHETTI,
        "servizi": SERVICE_LABELS,
    }
