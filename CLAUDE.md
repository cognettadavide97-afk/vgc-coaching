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

## NON TOCCARE SENZA CHIEDERE

Le motivazioni sono nell'intervento fra parentesi: voci 1-45 in `_archivio_audit/PIANO_ANALISI_2026-09.md`,
46-54 in `_archivio_audit/ANALISI_2026-11.md`; dalla 55, e per i pezzi (4.4, 4.6c), nel commit. Leggerle prima.
I documenti cancellati il 2026-09-11, citati da alcuni commenti: `git show 2f912d2:_archivio_docs/<file>`.

- `routers/admin/clients.py` — il `db.flush()` prima dei tre bulk delete; toglierlo rompe la FK
  `package_id` su MySQL con un 1451 sull'endpoint del diritto all'oblio (B1, intervento 2). Le richieste di
  pacchetto si cancellano prima dei pacchetti: una attivata li referenzia (1451), e una in attesa lasciata lì fa
  scrivere all'ORM NULL nel suo `user_id` al `db.delete(cliente)` (1048), provati sul MySQL locale (82b-1).
- `routers/admin/bookings.py` — le due guardie 409 prima di `libera_slot_prenotazione`: senza, una
  prenotazione cancellata tornerebbe attiva senza la sua ora in `ore_prenotate`, e con l'ora già presa
  da un altro cliente si avrebbero due prenotazioni alla stessa ora (B3, intervento 3; motivo aggiornato nel 4.6c).
- `routers/admin/bookings.py` — `converti_in_sessione_del_pacchetto`: prima l'UPDATE condizionale sul pacchetto
  (+1, non annullato, con sessioni rimaste), poi quello sulla prenotazione con `status='confirmed'`, `package_id`
  vuoto e inizio futuro; con 0 righe in uno dei due, rollback di entrambi. Le letture iniziali danno i messaggi, e
  sono l'unico controllo di cliente e durata, che non cambiano mai. Il pacchetto per primo mette la conversione in fila con `create_booking` e l'Annulla; senza
  "confirmed" nella seconda condizione una cancellazione che ha già riletto con il suo lock
  (`restituisci_credito_pacchetto`, 82e-1) lascerebbe il pacchetto su una prenotazione cancellata, con il
  credito speso (82e-2, provato sul MySQL locale).
- `routers/admin/bookings.py` — `sposta_prenotazione`: Google letto prima di ogni scrittura, poi la DELETE delle ore
  vecchie per chiave primaria (tutte o 409), l'UPDATE condizionale della prenotazione (confermata, all'orario letto,
  futura) e infine l'INSERT delle ore nuove; con 0 righe o IntegrityError, rollback. È l'ordine delle cancellazioni
  (prima le ore, poi la prenotazione): invertito dà il deadlock 1213 contro una cancellazione; la DELETE per
  `booking_id` prende un gap lock che ferma le prenotazioni di altre ore; l'INSERT prima dell'UPDATE dà il 1213
  dell'82e-1. Resta, accettato, il 1213 di una cancellazione che arriva fra DELETE e INSERT di uno spostamento
  verso un'ora precedente (79b, tutto provato sul MySQL locale). Email e patch dell'evento Google solo dopo il
  commit, con l'id dell'evento riletto lì: dentro la transazione terrebbero i lock per tutta l'attesa di Google (79c).
- `services/booking_service.py` — l'id evento si azzera **solo** se Google conferma la cancellazione;
  le ore si liberano comunque (R5, intervento 7).
- `services/booking_service.py` — `restituisci_credito_pacchetto`: quando la prenotazione letta dal chiamante è a
  prezzo pieno, rilegge `package_id` con `with_for_update()` esclusivo, chiamata dopo `libera_slot_prenotazione` e
  subito prima del commit. Con una SELECT normale (la fotografia di REPEATABLE READ) una conversione del coach
  arrivata durante la cancellazione lascia speso il credito; con `read=True` la scrittura dello stato al commit va in
  deadlock (1213) con una conversione in coda; chiamata prima di Google, il lock resta aperto per tutta l'attesa
  (82e-1, provato sul MySQL locale).
- `services/google_oauth_service.py` — chiave di cache `(refresh_token, client_id)` e `raise` sul
  token vuoto: separano Gmail da Drive (R17, intervento 6).
- `routers/booking.py:261-301` — l'evento Google Calendar si crea **dopo** il commit e le notifiche: dentro la
  transazione teneva il lock su slot e credito fino a 60 s contro i 50 s di attesa di MySQL, e chi prenotava lo
  stesso slot riceveva un 500 (R4, voci 11-12, provato sul MySQL locale). L'id si salva solo se la prenotazione
  è ancora `confirmed`, altrimenti l'evento si elimina: una cancellazione arrivata durante la chiamata non lo trova.
- `routers/admin/packages.py` — `_chiudi_richiesta`: la richiesta si chiude con un solo UPDATE che contiene
  `stato='in_attesa'`, e solo se trova la riga nasce il pacchetto, nella stessa transazione; l'email parte dopo il
  commit. Separare lettura e scrittura, o creare il pacchetto prima, fa nascere due pacchetti (e due incassi) da un
  doppio clic o da due schede aperte (82b-2).
- `routers/admin/packages.py` — `annulla_pacchetto`: prima l'UPDATE condizionale su `annullato_at` vuoto, poi il
  conteggio delle prenotazioni future con `with_for_update(read=True)`. Contate prima dell'UPDATE, o con una SELECT
  normale (che su REPEATABLE READ legge la fotografia della prima lettura), una prenotazione salvata da
  `create_booking` mentre l'Annulla aspetta il lock sfugge, e resta una sessione futura su un pacchetto annullato
  (82c-3, provato sul MySQL locale).
- `scheduler.py:38-48` e `:399` — env var lette a livello di modulo e `BackgroundScheduler(job_defaults=...)`
  senza timezone: toccarlo sposta l'orario reale di tutti i job (R11/D3, interventi 13/17).
  `TOLLERANZA_RITARDI` (`misfire_grace_time=None`) fa partire in ritardo invece di saltare: con il default di
  1 s un avviso di `sorveglia_job` farebbe saltare gli altri job (voce 47).
- `routers/admin/__init__.py` — `get_admin` e l'import dei sotto-router in fondo (D1/D2, 15/16).
- `main.py:239-318` — `CorpoLimitato`, il tetto di 256 KiB al corpo delle richieste (voce 73). Si registra
  **prima** di `ClienteDietroRailway`, così sta dentro di lui: spostato più fuori, il log di un 413 mostra l'IP dello
  sportello. Il 413 lo risponde il middleware stesso: un'`HTTPException` sollevata dal receive, dietro
  `SlowAPIMiddleware`, diventa un 400. Una disconnessione a metà invio va passata all'app: uscire senza risposta
  lascia `rivalida_sempre_i_file` senza risposta e scrive un traceback nel log. La soglia è una decisione (17/12):
  la nota più lunga del pannello in JSON sta sotto i 128 KiB.
- `tests/conftest.py` — il listener `PRAGMA foreign_keys=ON` allinea SQLite a MySQL sui vincoli, ma
  collation, bulk delete e locking di riga restano diversi: si prova sul MySQL locale. Le righe in cima,
  **prima di ogni import del backend**, svuotano le 11 credenziali delle integrazioni e puntano
  `DATABASE_URL` a SQLite: spostate dopo gli import non hanno più effetto. La fixture `rete_esterna_bloccata`
  fa fallire ogni connessione fuori dal loopback (voce 51). Le dodici funzioni no-op di
  `integrazioni_esterne_finte` restano solo per log puliti: una suite verde non dice nulla su quelle
  integrazioni. `agenda_google_vuota` e `orizzonte_aperto` invece servono al funzionamento (4.4): senza,
  ogni prenotazione dei test darebbe 503 o cadrebbe fuori orizzonte. Lo schema dei test nasce da
  `create_all`, non dalle migrazioni.
- **I commenti didattici spiegano il *perché*: non rimuoverli.** Non sono rumore da ripulire in un
  refactor — sono il solo posto in cui vivono le ragioni di metà delle voci qui sopra.
- Il listino sta solo in `services/listino_service.py` (P5).

## Regole di lavoro

- Prima di modificare codice, **descrivi il piano e attendi conferma esplicita**.
- Dopo ogni modifica, **esegui la suite e mostra l'output reale** del comando.
