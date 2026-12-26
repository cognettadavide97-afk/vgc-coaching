"""Listino: prezzi delle sessioni, catalogo dei pacchetti, nomi dei servizi.

Unico posto in cui vivono (decisione P5, pezzo 5.1): per cambiare un prezzo
si modifica soltanto questo file. Il server lo usa per prezzare prenotazioni
e pacchetti, e lo mostra al sito e al pannello con GET /listino/
(routers/listino.py). Il client non invia mai un prezzo: lo legge da qui per
mostrarlo, ma l'importo di una prenotazione lo decide sempre il server.

Prezzi in centesimi, come nel database: interi esatti, senza gli errori di
arrotondamento dei decimali binari (in Python 0.1 + 0.2 = 0.30000000000000004).
"""

# 20 EUR/ora lineare; le sessioni singole sono limitate a 1-2 ore, oltre
# esistono i pacchetti.
TABELLA_PREZZI = {1: 2000, 2: 4000}

# Valori fissi e non modificabili da una richiesta: chi chiede un pacchetto
# dal sito ne sceglie soltanto la chiave, e all'Attiva tutto il resto viene
# letto da qui. Le chiavi sono anche gli unici tipi accettati (TipoPacchetto
# in schemas/package.py).
# `prezzo_pieno_cents` è il prezzo barrato mostrato dal sito accanto a quello
# scontato: il server non lo usa per nessun calcolo.
CATALOGO_PACCHETTI = {
    "intro": {
        "nome": "Competitive Intro",
        "sessioni_totali": 2,
        "durata_sessione_ore": 2,
        "prezzo_cents": 7000,
        "prezzo_pieno_cents": 8000,
    },
    "team": {
        "nome": "Team Building Session",
        "sessioni_totali": 4,
        "durata_sessione_ore": 2,
        "prezzo_cents": 13000,
        "prezzo_pieno_cents": 16000,
    },
    "tour": {
        "nome": "Tournament Prep",
        "sessioni_totali": 6,
        "durata_sessione_ore": 2,
        "prezzo_cents": 19000,
        "prezzo_pieno_cents": 24000,
    },
}

# Nome leggibile di ogni servizio, per la chiave salvata nel database. Le
# chiavi sono anche gli unici servizi prenotabili (ServiceType in
# schemas/booking.py). Le traduzioni dei nomi per il sito restano in
# frontend/js/i18n.js: sono testi, non listino.
SERVICE_LABELS = {
    "vod_review": "VOD Review",
    "team_building": "Team Building",
    "bo3_sparring": "Bo3 Sparring",
    "tournament_prep": "Tournament Prep"
}
