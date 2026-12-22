# PIANO

Stato degli interventi. Analisi: `_archivio_audit/PIANO_ANALISI_2026-09.md` (voci 1-45) e
`_archivio_audit/ANALISI_2026-11.md` (verifica del 2026-11-09, voci 46-54, ordine di priorità); dalla 55 i
riferimenti stanno nella riga. Un intervento risolto si cancella da qui nello stesso commit che lo risolve, dove sta il dettaglio.

Aperti, in ordine di priorità (il numero è l'ordine di scoperta, non il rischio; riordinati il 18/12):
- [ ] 82 — Priorità alta, comprende la 79. Il metodo dei pacchetti è da rivedere (richiesta dell'utente, 18/12; mappa
  completa del 18/12 nel commit che annota questa voce). Tre cose che dovrebbero essere legate sono separate: la
  richiesta (salvata dall'82b; fino all'82a-1 anche senza login e legata all'email scritta), il pacchetto (legato
  alla riga utente, senza stato: `models/package.py:14-36`) e la prenotazione (legata all'account Discord:
  `discord_auth.py:164`). Difetti alti: pacchetto non annullabile né stornabile (solo GET e POST,
  `admin/packages.py:20,28`; FK senza ondelete, `models/booking.py:62`) e regola mancante per le sue prenotazioni
  future; email del cliente non correggibile (caso 550 del 18/12); sessione a prezzo
  pieno non convertibile in sessione del pacchetto, che altrimenti conta due volte negli incassi
  (`incasso_service.py:45-49`). Medi: incasso alla data di assegnazione; nessuna scadenza, la retention perde i crediti
  residui (`retention_service.py:48-60`); assegnazione doppia dal bottone 🎁 (chiusa dall'82b solo quando c'è una
  richiesta in attesa dello stesso pacchetto; il modale non disattiva il bottone durante la chiamata); il sito parte da 1 ora e la casella del pacchetto parte
  non spuntata (`app.js:25`, `:630`); limite di 2 prenotazioni attive anche per chi ha pagato (`booking.py:41`); il
  coach non può prenotare per il cliente; legame pacchetto-prenotazioni invisibile. Bassi: contatore non correggibile,
  scelta casuale fra più pacchetti (`app.js:638`). Da progettare a pezzi, una decisione alla volta. Fatto il 18/12:
  82a, niente più righe doppie form/Discord (la richiesta chiede il login; il pannello assegna solo a righe con
  `discord_id`, anche contro le righe anonimizzate). Fatto il 22/12: 82b (soluzione A), richieste salvate con stato
  in_attesa/attivata/rifiutata, sezione Richieste con Attiva e Rifiuta (motivo facoltativo, nessuna email al
  cliente), protezione dal doppio clic con UPDATE condizionale, 409 tradotto sul doppione in attesa, il bottone 🎁
  rimanda a Richieste se c'è una richiesta in attesa dello stesso pacchetto (eae4cca, 1d5ee5d, ffba7f4, 82b-4). Le
  richieste arrivate prima dell'82b-4 non sono in tabella: si assegnano col 🎁. In corso, 82c annullamento del
  pacchetto (decisioni del 22/12): annullato = data `annullato_at`, nessuna colonna stato ("esaurito" resta
  calcolato); rimborso scritto dal coach fra 0 e il prezzo, con la quota proporzionale proposta (`storno_cents`);
  negli incassi movimento negativo alla data dell'annullamento, mesi passati invariati (controllare il grafico mensile
  con una barra negativa); Annulla rifiutato con 409 e il numero delle prenotazioni future finché ce ne sono (si
  cancellano dal pannello); nessuna email al cliente; la richiesta collegata resta "attivata". Sotto-pezzi: 82c-1
  colonne (fatto); 82c-2 un pacchetto annullato non si vede e non si spende (anche nell'UPDATE condizionale della
  riserva) (fatto); 82c-3 POST /admin/pacchetti/{id}/annulla, con il 409 che elenca data e ora delle prenotazioni
  future (decisione del 22/12) e PackageResponse già esteso con annullato_at e storno_cents (fatto); 82c-4 storno
  negli incassi come movimento negativo in `movimenti_incasso`, barra negativa grigia nel grafico mensile (fatto); 82c-5 bottone Annulla nella scheda Pacchetti, con il nome del
  cliente (solo frontend). Poi: 82d scheda Pacchetti leggibile e pacchetto
  visibile in prenotazioni e CSV; 82e conversione di una prenotazione in sessione del pacchetto e spostamento (79);
  82f, rimandato il 22/12 (caso limite): scadenza dei pacchetti e sessioni pagate perse con l'anonimizzazione dopo 24
  mesi, da decidere insieme con una regola commerciale (sito ed email oggi non parlano di scadenze; rischio concreto
  dal 2028 circa)
- [ ] 81 — Da osservare: l'email di attivazione del pacchetto (voce 80, a46b825, online dal 18/12) non è ancora partita
  dal vivo. Alla prima assegnazione da Clienti → 🎁 Pacchetto o da Richieste → Attiva, nei Deploy Logs: "Email di attivazione pacchetto inviata
  (pacchetto N)"; "Errore invio email di attivazione pacchetto" = invio fallito, il pacchetto resta assegnato
  (`email_service.py`, `invia_pacchetto_attivato`). Si chiude con l'osservazione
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
- [ ] 72 — Due richieste di consulenza inviate insieme con la stessa email nuova: `get_or_create_user` controlla e poi
  inserisce (`users.py:106-118`), la seconda urta l'unicità dell'email e riceve un 500. Nessun dato perso. Dall'82a-1
  la richiesta di pacchetto non passa più di qui. Trovato nella prima analisi della 49, annotato il 15/12
- [ ] 68 — Login Discord: l'email di Discord entra in `users.email` (VARCHAR 100) senza controllo di lunghezza
  (`discord_auth.py:188-191`). Un account nuovo con email oltre 100 caratteri darebbe 1406, cioè un 500 sul callback.
  Non verificato che Discord ammetta email così lunghe. Trovato il 15/12 nel piano del 9.3. Insieme alla 75: stesso difetto, lunghezza contro colonna
- [ ] 75 — Testi del pannello senza limite di lunghezza nello schema, più lunghi di quanto MySQL accetti: un
  salvataggio troppo lungo dà 1406, cioè un 500, invece di un 422 con il campo. `BookingNoteUpdate.note`
  (`schemas/booking.py:125`) e `ClientNoteCreate.nota` (`schemas/client_note.py:11`) contro colonne TEXT (65.535
  byte, `models/booking.py:50`, `models/client_note.py:18`); `motivo` dei blocchi (`schemas/availability.py:69`)
  contro `String(200)` (`models/availability_exception.py:24`). Lo scrive solo il coach, e oltre 256 KiB oggi arriva
  il 413 della voce 73. Trovato nell'analisi della 73, annotato il 17/12
- [ ] 29 · C4 — Commenti che dicono altro dal codice, rimandi a documenti cancellati, motivazioni perse (§6). Oggi:
  `scheduler.py:324` (otto job: sono cinque), `backup_service.py:243-244` (uno al giorno: è settimanale),
  `calendar_service.py:111-113` contro `clients.py:108-110`, `models/users.py:14-16` contro `users.py:106-119`,
  `{used}` che riceve le sessioni residue (`app.js:644`), `alembic/env.py:19` (5 modelli su 8), `monitor.yml:18-22`,
  `ORE_INIZIO_VALIDE_2H` in `test_booking.py:24` e `test_percorsi_critici_ingresso.py:39`; README.md, STATO_PROGETTO.md,
  ANALISI_2026-08-31.md e REVISIONE_2026-09-01.md citati in `.env.example`, `scripts/reauth_*.py` e 5 file di test;
  README citato in `style.css:74`; `reauth_drive.py:16-18` (nessun controllo del token Drive: c'è la sonda della domenica). Insieme alla 54: pulizia
- [ ] 54 — File inutili nel codice: Werkzeug in requirements.txt, alembic/README, regola obsoleta in .gitignore

Dopo le voci, rinviato il 18/12: restyling grafico a pezzi (colori in variabili CSS, pagine pubbliche, recensione.html,
pannello), con la direzione grafica decisa dall'utente.

Decaduti il 2026-11-09 (motivi nel commit e nell'analisi 2026-11, §4): 10 13 15 16 17 19 28 34 42 43 45; il 37 in bd6d6f0.
Accorpati: 23→22 (risolta nel 5.2) · 27→29 (superata nel 4.6a, 0cef733) · 30→33 (risolta nel 5.3) · 32→29 · 41→40.
