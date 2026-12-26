# CLAUDE.md

## Comandi

```bash
./venv/Scripts/python.exe -m pytest     # suite completa, copertura di backend/
./venv/Scripts/python.exe -m uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

Sempre dalla radice del repository, **sempre tramite il venv**: il `python` di sistema è 3.14 e non ha le
dipendenze (`pytest` nudo fallisce con `ModuleNotFoundError: sqlalchemy`). Il venv è **Python 3.11.9**, la
stessa minor che `.python-version` fissa per il deploy su Railway. Nessun build: il frontend non ha bundler;
le migrazioni girano da sole all'avvio.

Ripristino di un backup del database: procedura in cima a `backend/services/backup_service.py` (voce 74).

**Ogni push su `master` va in produzione su Railway, se i test della CI passano** ("Wait for CI" attivo dal 2026-11-11; deployment verificati su GitHub il 2026-11-09): prima
di pushare, `git log origin/master..master` dice cosa parte. Niente push la domenica fra le 03:00 e le 04:30 UTC: i job
hanno il jobstore in memoria, e un riavvio a cavallo di sonda delle credenziali (03:30) o backup (04:00) li salta
senza avviso, e il backup slitta di una settimana (voce 47, accettata). Dopo 60 giorni senza push GitHub spegne il
monitor di produzione (`monitor.yml`): si riattiva da Actions → Enable workflow, mai con commit finti.

## Orari

Nel database i `DateTime` sono **naive in UTC**. Si converte solo ai bordi, via
`services/timezone_service.py`: uscita pubblica in UTC esplicito (il sito la mostra nell'ora del dispositivo
del cliente, con il suo offset in riepilogo e storico: `formatOffset` di `app.js`), pannello ed email in ora di
Roma; nelle email al cliente, accanto all'ora, l'offset UTC del giorno della sessione: "15:00 (UTC+1)"
d'inverno, "(UTC+2)" d'estate (P11, `ora_rome_con_offset`).
**Non convertire altrove.**

## Punti delicati

Prima di cambiare una di queste funzioni leggi il commento sopra il codice: lì c'è il perché di scelte che sembrano
superflue (un `flush`, un ordine di scritture, un lock, una riga in cima a un file). Nelle funzioni che scrivono sul
database contano l'ordine delle scritture e i lock di MySQL, che la suite su SQLite (una sola connessione) non vede:
un errore lì lascia la suite verde e si scopre solo con due richieste insieme, quindi si prova sul MySQL locale.
Una funzione nuova con la stessa delicatezza si aggiunge qui, con il perché nel suo commento.
Le voci citate dai commenti: 1-45 in `_archivio_audit/PIANO_ANALISI_2026-09.md`, 46-54 in
`_archivio_audit/ANALISI_2026-11.md`, dalla 55 nel commit; i documenti cancellati il 2026-09-11:
`git show 2f912d2:_archivio_docs/<file>`.

- `routers/admin/clients.py` — `elimina_cliente`
- `routers/admin/bookings.py` — `aggiorna_stato`, `converti_in_sessione_del_pacchetto`, `sposta_prenotazione`
- `routers/admin/packages.py` — `_chiudi_richiesta`, `annulla_pacchetto`
- `routers/booking.py` — `create_booking`, dal commit in poi (evento Google)
- `routers/discord_auth.py` — `discord_callback`, dalla ricerca del cliente al commit
- `services/booking_service.py` — `libera_slot_prenotazione`, `restituisci_credito_pacchetto`
- `services/google_oauth_service.py` — `credenziali_oauth_google`
- `scheduler.py` — `TOLLERANZA_RITARDI` e `BackgroundScheduler` senza fuso orario
- `main.py` — `CorpoLimitato` e la sua posizione fra i middleware
- `tests/conftest.py` — le righe in cima, prima di ogni import del backend, e le fixture automatiche

Due regole valgono ovunque:

- **I commenti didattici spiegano il *perché*: non rimuoverli.** Non sono rumore da ripulire in un refactor: sono il
  solo posto in cui vivono le ragioni dei punti qui sopra. Un perché diventato falso si corregge, non si cancella.
- Il listino sta solo in `services/listino_service.py` (P5).

## Regole di lavoro

- Prima di modificare codice, **descrivi il piano e attendi conferma esplicita**.
- Dopo ogni modifica, **esegui la suite e mostra l'output reale** del comando.
