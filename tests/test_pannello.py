"""Regole del pannello (admin.js) controllate sul testo del file.

Il pannello chiama il server con il token solo da chiamaApi() (pezzo 6.1, voce 24).
Prima 14 chiamate su 23 di admin.js non guardavano l'esito: con il token
scaduto le liste restavano vuote o vecchie come se non ci fosse nulla, e una
modifica rifiutata dal server sembrava riuscita. chiamaApi() controlla l'esito
in un posto solo; questo test impedisce che una chiamata nuova la scavalchi.

escapeHtml() rende inerti anche le virgolette (pezzo 9.0, voce 67).

Il progetto non ha attrezzatura per eseguire JavaScript nei test: si controlla
il testo del file, e il comportamento si prova a mano in Chrome.
"""

import re
from pathlib import Path

ADMIN_JS = Path(__file__).resolve().parent.parent / "frontend" / "js" / "admin.js"


def test_ogni_chiamata_con_il_token_passa_da_chiama_api():
    # Per ogni riga con una chiamata diretta al server si annota la funzione
    # che la contiene (l'ultima definita sopra). Le righe di solo commento non
    # contano. Restano fuori chiamaApi stessa, il login (non ha ancora un
    # token, e una password sbagliata dà anch'essa 401) e il listino, che è
    # pubblico.
    funzione = None
    chiamanti = []
    for riga in ADMIN_JS.read_text(encoding="utf-8").splitlines():
        if riga.strip().startswith("//"):
            continue
        definizione = re.match(r"\s*(?:async\s+)?function\s+(\w+)", riga)
        if definizione:
            funzione = definizione.group(1)
        if "fetch(" in riga:
            chiamanti.append(funzione)

    assert sorted(chiamanti) == ["caricaListino", "chiamaApi", "login"]


def test_escape_html_rende_inerti_anche_le_virgolette():
    """
    Voce 67: renderVodLink mette il link VOD scritto dal cliente dentro
    href="...". Con le sole `<`, `>` e `&` sfuggite, un link come
    `https://x" onmouseover="..."` chiudeva l'attributo e ne apriva un altro
    con del codice, eseguito nel pannello con il token admin a portata.
    Si controlla il corpo della funzione, senza le righe di commento.
    """
    testo = ADMIN_JS.read_text(encoding="utf-8")
    inizio = testo.index("function escapeHtml(")
    corpo = testo[inizio:testo.index("\n}\n", inizio)]
    codice = "\n".join(r for r in corpo.splitlines() if not r.strip().startswith("//"))

    assert "&quot;" in codice
    assert "&#39;" in codice
