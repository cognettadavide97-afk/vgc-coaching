# Copre la regola di cache dei file del sito (backend/main.py, voce 46,
# pezzo 5.0): pagine e file di /static escono con `Cache-Control: no-cache`.
#
# Senza quell'intestazione il browser stimava da solo per quanto riusare una
# copia senza chiedere al server (freschezza euristica, circa il 10% del
# tempo trascorso dall'ultima modifica): dopo un rilascio poteva tenere lo
# script vecchio accanto alla pagina nuova. `no-cache` non vieta di salvare:
# obbliga a chiedere prima di ogni uso, e la domanda costa poco perché un
# file invariato riceve un 304 senza contenuto.

import pytest


@pytest.mark.parametrize("percorso", [
    "/",
    "/about",
    "/privacy",
    "/admin-panel",
    "/static/js/app.js",
    "/static/recensione.html",
])
def test_pagine_e_file_statici_chiedono_di_ricontrollare_sempre(client, percorso):
    res = client.get(percorso)

    assert res.status_code == 200
    assert res.headers["cache-control"] == "no-cache"


def test_un_file_invariato_ricontrollato_riceve_un_304_senza_contenuto(client):
    """Ricontrollare a ogni uso è sostenibile solo se la risposta a "è
    cambiato?" è vuota quando il file è lo stesso: il browser manda
    l'impronta della sua copia (ETag) e il server risponde 304."""
    prima = client.get("/static/js/app.js")

    res = client.get("/static/js/app.js", headers={"If-None-Match": prima.headers["etag"]})

    assert res.status_code == 304
    assert res.content == b""
    assert res.headers["cache-control"] == "no-cache"
