# PIANO

Stato degli interventi. Analisi: `_archivio_audit/PIANO_ANALISI_2026-09.md` (voci 1-45) e
`_archivio_audit/ANALISI_2026-11.md` (verifica del 2026-11-09, voci 46-54, ordine di priorità); dalla 55 i
riferimenti stanno nella riga. Un intervento risolto si cancella da qui nello stesso commit che lo risolve, dove sta il dettaglio.

Aperti, in ordine di priorità (il numero è l'ordine di scoperta, non il rischio; riordinati il 18/12):
- [ ] 80 — Priorità alta. Il cliente che chiede un pacchetto non sa che deve aspettarne l'attivazione: il sito dice solo
  "Richiesta inviata! Ti contatteremo a breve." (`i18n.js:147`, `:311`), l'email "We'll get in touch shortly to arrange
  payment" (`email_service.py:315`), e quando il coach assegna il pacchetto (`admin/packages.py`) non parte nulla. Il
  18/12 un cliente ha prenotato come sessione singola quella che credeva la prima del pacchetto. Da fare: testi che
  dicono che il pacchetto non è attivo e che una prenotazione fatta prima si paga a prezzo pieno; email al cliente
  all'assegnazione. Scartato l'avviso sulla pagina di prenotazione: le richieste non sono salvate, servirebbe una tabella
- [ ] 79 — Priorità alta. Non esiste lo spostamento di una prenotazione: oggi si annulla e il cliente riprenota, e nel
  mezzo l'ora nuova può prenderla un altro. Lo spostamento deve riservare l'ora nuova e liberare la vecchia nella stessa
  transazione (stessa riserva di `create_booking`) e spostare l'evento su Google Calendar. Prima decisione aperta: chi
  sposta (A solo il coach dal pannello, consigliata; B anche il cliente dal sito). Chiesto il 18/12
- [ ] 78 — Da osservare: la procedura di ripristino (voce 74) dice che sul piano Hobby i file su Drive sono l'unica
  copia, ma la documentazione di Railway non lo conferma. Guardare, senza toccare, se il servizio MySQL ha la scheda
  Backups: se c'è, aggiungere un backup di Railway prima dell'import (passo 8, `backup_service.py`)
- [ ] 70 — L'avviso Discord di migrazione fallita contiene il testo grezzo dell'eccezione (`main.py:105-110`): un errore
  MySQL tipo "Duplicate entry" porterebbe dati di un cliente nel canale, e oltre 4096 caratteri l'avviso si perde.
  `sorveglia_job` manda solo il tipo d'errore (`scheduler.py:385`). Trovato il 15/12 nel piano del 9.4. Insieme alla 76: stessa funzione
- [ ] 76 — `run_migrations` passa `DATABASE_URL` ad `alembic_cfg.set_main_option` (`main.py:92`), che legge `%` come
  interpolazione: una password con caratteri codificati (`%21`) fa fallire ogni migrazione all'avvio con un
  `ValueError` (provato il 17/12). Le password generate da Railway oggi non ne hanno. Trovato nella prova della 74,
  annotato il 17/12
- [ ] 72 — Due moduli pubblici (consulenza, pacchetto) inviati insieme con la stessa email nuova: `get_or_create_user`
  controlla e poi inserisce (`users.py:105-117`), il secondo urta l'unicità dell'email e riceve un 500. Nessun dato
  perso. Trovato nella prima analisi della 49, annotato il 15/12
- [ ] 68 — Login Discord: l'email di Discord entra in `users.email` (VARCHAR 100) senza controllo di lunghezza
  (`discord_auth.py:187-190`). Un account nuovo con email oltre 100 caratteri darebbe 1406, cioè un 500 sul callback.
  Non verificato che Discord ammetta email così lunghe. Trovato il 15/12 nel piano del 9.3. Insieme alla 75: stesso difetto, lunghezza contro colonna
- [ ] 75 — Testi del pannello senza limite di lunghezza nello schema, più lunghi di quanto MySQL accetti: un
  salvataggio troppo lungo dà 1406, cioè un 500, invece di un 422 con il campo. `BookingNoteUpdate.note`
  (`schemas/booking.py:125`) e `ClientNoteCreate.nota` (`schemas/client_note.py:11`) contro colonne TEXT (65.535
  byte, `models/booking.py:50`, `models/client_note.py:18`); `motivo` dei blocchi (`schemas/availability.py:69`)
  contro `String(200)` (`models/availability_exception.py:24`). Lo scrive solo il coach, e oltre 256 KiB oggi arriva
  il 413 della voce 73. Trovato nell'analisi della 73, annotato il 17/12
- [ ] 29 · C4 — Commenti che dicono altro dal codice, rimandi a documenti cancellati, motivazioni perse (§6). Oggi:
  `scheduler.py:324` (otto job: sono cinque), `backup_service.py:243-244` (uno al giorno: è settimanale),
  `calendar_service.py:111-113` contro `clients.py:108-110`, `models/users.py:14-16` contro `users.py:105-118`,
  `{used}` che riceve le sessioni residue (`app.js:631`), `alembic/env.py:19` (5 modelli su 8), `monitor.yml:18-22`,
  `ORE_INIZIO_VALIDE_2H` in `test_booking.py:24` e `test_percorsi_critici_ingresso.py:39`; README.md, STATO_PROGETTO.md,
  ANALISI_2026-08-31.md e REVISIONE_2026-09-01.md citati in `.env.example`, `scripts/reauth_*.py` e 5 file di test;
  README citato in `style.css:74`; `reauth_drive.py:16-18` (nessun controllo del token Drive: c'è la sonda della domenica). Insieme alla 54: pulizia
- [ ] 54 — File inutili nel codice: Werkzeug in requirements.txt, alembic/README, regola obsoleta in .gitignore

Dopo le voci, rinviato il 18/12: restyling grafico a pezzi (colori in variabili CSS, pagine pubbliche, recensione.html,
pannello), con la direzione grafica decisa dall'utente.

Decaduti il 2026-11-09 (motivi nel commit e nell'analisi 2026-11, §4): 10 13 15 16 17 19 28 34 42 43 45; il 37 in bd6d6f0.
Accorpati: 23→22 (risolta nel 5.2) · 27→29 (superata nel 4.6a, 0cef733) · 30→33 (risolta nel 5.3) · 32→29 · 41→40.
