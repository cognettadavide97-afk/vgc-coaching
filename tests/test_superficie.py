# Superficie minima: il server non espone quello che nessuno usa.
#
# Ogni indirizzo che risponde è una porta da sorvegliare, anche quando chiede
# la password. Qui stanno le porte chiuse di proposito, perché una modifica
# futura che le riapre si veda subito invece di passare inosservata:
#   - /docs, /redoc e /openapi.json (voce 21, decisione P4 = A): il catalogo
#     che FastAPI genera da solo elencava tutti gli indirizzi del server,
#     compresi i 18 dell'API del pannello (/admin/...). Non apriva niente,
#     perché tutti tranne il login chiedono il token, ma era una mappa
#     regalata a chi prova a entrare, e nessun cliente né il pannello la usa;
#   - GET /users/ (voce 31): l'elenco completo dei clienti, solo admin dal
#     2026-08-08, doppione di GET /admin/clienti che è quello che il pannello
#     chiama davvero;
#   - POST /users/ (voce 14, pezzo 8.3): la registrazione pubblica
#     restituiva il numero di un cliente a chiunque ne conoscesse l'email, e
#     con numero ed email si prenotava a suo nome;
#   - POST /consulenze/ (voce 86): la richiesta di call gratuita, senza
#     login, faceva partire dal Gmail del coach un'email verso un indirizzo
#     qualsiasi, 5 al minuto per IP. È stata tolta su richiesta del coach e si
#     può reintrodurre: se torna, questo test si aggiorna con lei, e torna la
#     domanda su chi può farla partire;
#   - lo scope di Google Calendar (voce 35): il sito crea, legge, sposta ed elimina
#     eventi, e chiede il permesso sugli eventi, non su tutto il calendario.

import pytest

from backend.services import calendar_service
from conftest import admin_headers


@pytest.mark.parametrize("percorso", ["/docs", "/redoc", "/openapi.json"])
def test_la_documentazione_automatica_non_e_pubblica(client, percorso):
    assert client.get(percorso).status_code == 404


def test_l_elenco_utenti_non_esiste_neanche_per_l_admin(client):
    # Con il token admin, non senza: senza login la risposta sarebbe 401 anche
    # con l'endpoint ancora presente, e il test passerebbe per il motivo sbagliato.
    assert client.get("/users/", headers=admin_headers()).status_code == 404


def test_la_registrazione_pubblica_non_esiste(client):
    # Fino alla voce 31 restava GET /users/ (solo admin), e un POST riceveva
    # 405, metodo non ammesso: tolto anche quello, l'indirizzo non esiste.
    assert client.post("/users/", json={"nome": "Attaccante", "email": "vittima@example.com"}).status_code == 404


def test_la_richiesta_di_consulenza_non_esiste(client):
    risposta = client.post("/consulenze/", json={"nome": "Mario", "email": "mario@example.com"})

    assert risposta.status_code == 404


def test_google_calendar_chiede_solo_il_permesso_sugli_eventi():
    assert calendar_service.SCOPES == ["https://www.googleapis.com/auth/calendar.events"]
