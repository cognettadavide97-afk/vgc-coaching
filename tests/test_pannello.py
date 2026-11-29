"""Il pannello chiama il server con il token solo da chiamaApi() (pezzo 6.1, voce 24).

Prima 14 chiamate su 23 di admin.js non guardavano l'esito: con il token
scaduto le liste restavano vuote o vecchie come se non ci fosse nulla, e una
modifica rifiutata dal server sembrava riuscita. chiamaApi() controlla l'esito
in un posto solo; questo test impedisce che una chiamata nuova la scavalchi.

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
