# PIANO

Stato degli interventi. Analisi: `_archivio_audit/PIANO_ANALISI_2026-09.md` (voci 1-45) e
`_archivio_audit/ANALISI_2026-11.md` (verifica del 2026-11-09, voci 46-54, ordine di priorità); dalla 55 i
riferimenti stanno nella riga. Un intervento risolto si cancella da qui nello stesso commit che lo risolve, dove sta il dettaglio.

Aperti, in ordine di priorità (il numero è l'ordine di scoperta, non il rischio; riordinati il 25/12, con la voce 82
divisa nei suoi pezzi aperti, oggi 82h-82m: contesto e pezzi fatti della 82 dopo le due liste):
- [ ] 86 — Togliere la consulenza gratuita (richiesta dell'utente, 25/12). Fatto il 26/12 (86a): il modulo è uscito dal
  sito, senza niente al suo posto, e la privacy nomina la richiesta di pacchetto. Restano `POST /consulenze/`, le due
  email e l'avviso Discord (86b), e il login per email (86c: ricerca solo fra le righe senza Discord, messaggio proprio
  per il conflitto; decisioni del 26/12). Comprende la 72: `get_or_create_user`
  (`users.py:106-120`) serve solo alla consulenza, e due richieste inviate insieme con la stessa email nuova danno un
  500. Comprende anche il login Discord per email: quando non trova il `discord_id`, cerca per email anche fra le righe
  già collegate a un altro account Discord e ne cambia il collegamento (`discord_auth.py:177`, `:185`); una riga nuova
  con un'email già presa dà un 500 (`:188-191`). Senza consulenza, la ricerca per email serve solo alle righe vecchie
  senza Discord. Trovato nell'82g, annotato il 26/12
- [ ] 83 — Nessuna pagina del sito dice del diritto di recesso di 14 giorni per gli acquisti a distanza (Codice del
  Consumo artt. 49 e 52): se l'informazione manca, il termine si allunga di 12 mesi (art. 53). Da far vedere a un
  avvocato insieme alla 85 e all'eventuale scadenza commerciale (voce 82); non è un parere legale. Trovato nell'82f,
  annotato il 25/12
- [ ] 82h — Medio (voce 82): assegnazione doppia dal bottone 🎁. Dall'82b il server la rifiuta con 409 solo se c'è
  una richiesta in attesa dello stesso pacchetto; il modale non disattiva il bottone durante la chiamata (che
  comprende l'invio dell'email), e un secondo clic confermato prima della risposta crea due pacchetti (due incassi,
  due email)
- [ ] 82i — Medio (voce 82): limite di 2 prenotazioni attive anche per chi ha pagato un pacchetto (`booking.py:41`)
- [ ] 82j — Medio (voce 82): il sito parte da 1 ora e la casella del pacchetto parte non spuntata (`app.js:25`,
  `:630`): chi ha un pacchetto rischia di prenotare a prezzo pieno. Tutti i pacchetti hanno sessioni da 2 ore, e con
  1 ora la casella non compare; 🎁 Converti (82e) rimedia solo a una sessione da 2 ore ancora futura prenotata senza
  spuntare la casella: una da 1 ora va cancellata e rifatta, una già svolta resta a prezzo pieno
- [ ] 82k — Medio (voce 82): incasso alla data di assegnazione del pacchetto, non a quella del pagamento (oggi è la
  scelta della P8 in `incasso_service.py`: il coach assegna solo dopo aver incassato)
- [ ] 82l — Medio (voce 82): il coach non può prenotare per il cliente
- [ ] 85 — La privacy non parla dei pagamenti, che avvengono fuori dal sito (il pacchetto si attiva "dopo la conferma
  del pagamento", `pkg_request_sent` in `i18n.js`): non sono fra i dati raccolti (`privacy_data_p`) né fra i servizi
  esterni (`privacy_sharing_p`). Da far vedere a un avvocato insieme alla 83; non è un parere legale. Trovato
  nell'82f, annotato il 25/12 (era nella 83). Insieme alla 84: testi della privacy
- [ ] 70 — L'avviso Discord di migrazione fallita contiene il testo grezzo dell'eccezione (`main.py:105-110`): un errore
  MySQL tipo "Duplicate entry" porterebbe dati di un cliente nel canale, e oltre 4096 caratteri l'avviso si perde.
  `sorveglia_job` manda solo il tipo d'errore (`scheduler.py:385`). Trovato il 15/12 nel piano del 9.4. Insieme alla 76: stessa funzione
- [ ] 76 — `run_migrations` passa `DATABASE_URL` ad `alembic_cfg.set_main_option` (`main.py:92`), che legge `%` come
  interpolazione: una password con caratteri codificati (`%21`) fa fallire ogni migrazione all'avvio con un
  `ValueError` (provato il 17/12). Le password generate da Railway oggi non ne hanno. Trovato nella prova della 74,
  annotato il 17/12
- [ ] 75 — Testi del pannello senza limite di lunghezza nello schema, più lunghi di quanto MySQL accetti: un
  salvataggio troppo lungo dà 1406, cioè un 500, invece di un 422 con il campo. `BookingNoteUpdate.note`
  (`schemas/booking.py:125`) e `ClientNoteCreate.nota` (`schemas/client_note.py:11`) contro colonne TEXT (65.535
  byte, `models/booking.py:50`, `models/client_note.py:18`); `motivo` dei blocchi (`schemas/availability.py:69`)
  contro `String(200)` (`models/availability_exception.py:24`). Lo scrive solo il coach, e oltre 256 KiB oggi arriva
  il 413 della voce 73. Trovato nell'analisi della 73, annotato il 17/12
- [ ] 82m — Bassi (voce 82): contatore non correggibile; scelta casuale fra più pacchetti (`app.js:638`); il sito del
  cliente non mostra a quale pacchetto appartiene una sessione del suo storico
- [ ] 84 — Retention, due dettagli. Il login non conta come attività (`retention_service.py:60-67`): chi entra nel
  sito ma per 24 mesi non prenota, non compra e non chiede pacchetti viene anonimizzato, e al login dopo il callback
  non lo ritrova (`discord_id` vuoto, email anonimizzata) e crea una riga nuova senza lo storico
  (`discord_auth.py:164-188`); i crediti li protegge l'82f. È quello che dice la privacy, ma il cliente potrebbe non
  aspettarselo. La soglia è 30 × `RETENTION_MONTHS` giorni (`retention_service.py:41-44`, approssimazione voluta):
  720 giorni, circa 10 in meno dei 24 mesi promessi dalla privacy (`privacy_retention_p`). Trovato nell'82f,
  annotato il 25/12. Insieme alla 85: testi della privacy
- [ ] 29 · C4 — Commenti che dicono altro dal codice, rimandi a documenti cancellati, motivazioni perse (§6). Oggi:
  `scheduler.py:324` (otto job: sono cinque), `backup_service.py:243-244` (uno al giorno: è settimanale),
  `calendar_service.py:111-113` contro `clients.py:108-110`, `models/users.py:14-16` contro `users.py:106-119`,
  `{used}` che riceve le sessioni residue (`app.js:644`), `alembic/env.py:19` (5 modelli su 8), `monitor.yml:18-22`,
  `ORE_INIZIO_VALIDE_2H` in `test_booking.py:24` e `test_percorsi_critici_ingresso.py:39`; README.md, STATO_PROGETTO.md,
  ANALISI_2026-08-31.md e REVISIONE_2026-09-01.md citati in `.env.example`, `scripts/reauth_*.py` e 5 file di test;
  README citato in `style.css:74`; `reauth_drive.py:16-18` (nessun controllo del token Drive: c'è la sonda della domenica). Insieme alla 54: pulizia
- [ ] 54 — File inutili nel codice: Werkzeug in requirements.txt, alembic/README, regola obsoleta in .gitignore

Da osservare (si interviene solo dopo aver guardato; la 78 conviene farla presto: riguarda i backup):
- [ ] 78 — Da osservare: la procedura di ripristino (voce 74) dice che sul piano Hobby i file su Drive sono l'unica
  copia, ma la documentazione di Railway non lo conferma. Guardare, senza toccare, se il servizio MySQL ha la scheda
  Backups: se c'è, aggiungere un backup di Railway prima dell'import (passo 8, `backup_service.py`)
- [ ] 81 — Da osservare: due invii non ancora partiti dal vivo. L'email di attivazione del pacchetto (voce 80, a46b825,
  online dal 18/12): alla prima assegnazione da Clienti → 🎁 Pacchetto o da Richieste → Attiva, nei Deploy Logs: "Email di attivazione pacchetto inviata
  (pacchetto N)"; "Errore invio email di attivazione pacchetto" = invio fallito, il pacchetto resta assegnato
  (`email_service.py`, `invia_pacchetto_attivato`). Lo spostamento (79d, online dal 23/12): al primo 🕒 Sposta, nei
  Deploy Logs "Email di spostamento inviata (prenotazione N)" ed "Evento spostato (prenotazione N)", e in agenda
  l'evento all'ora nuova con titolo e promemoria di prima. Un errore dell'evento arriva anche come avviso Discord e
  frase nel messaggio del pannello; un errore dell'email solo nei Deploy Logs, "Errore invio email di spostamento
  (prenotazione N)", con il messaggio del pannello uguale a un successo. Si chiude con le due osservazioni

Voce 82 — Il metodo dei pacchetti è da rivedere (richiesta dell'utente, 18/12; mappa completa del 18/12 nel commit
che annota questa voce, d26b5cb). Tre cose che dovrebbero essere legate sono separate: la richiesta (salvata
dall'82b; fino all'82a-1 anche senza login e legata all'email scritta), il pacchetto (legato alla riga utente, senza
stato: `models/package.py:14-36`) e la prenotazione (legata all'account Discord: `discord_auth.py:164`). Pezzi aperti:
82h-82m, nella lista. Da progettare a pezzi, una decisione alla volta. Fatto il 18/12: 82a, niente più righe doppie
form/Discord (la richiesta chiede il login; il pannello assegna solo a righe con `discord_id`, anche contro le righe
anonimizzate). Fatto il 22/12: 82b (soluzione A), richieste salvate con stato in_attesa/attivata/rifiutata, sezione
Richieste con Attiva e Rifiuta (motivo facoltativo, nessuna email al cliente), protezione dal doppio clic con UPDATE
condizionale, 409 tradotto sul doppione in attesa, il bottone 🎁 rimanda a Richieste se c'è una richiesta in attesa
dello stesso pacchetto (eae4cca, 1d5ee5d, ffba7f4, 82b-4). Le richieste arrivate prima dell'82b-4 non sono in tabella:
si assegnano col 🎁. Fatto il 22-23/12: 82c, annullamento del pacchetto dal pannello (scheda Pacchetti → ✗ Annulla,
con nome del cliente e stato): data `annullato_at`, nessuna colonna stato; rimborso scritto dal coach fra 0 e il
prezzo, proposta la quota delle sessioni non usate (`storno_cents`); negli incassi movimento negativo alla data
dell'annullamento, mesi passati invariati; rifiutato con 409 che elenca le prenotazioni future; nessuna email al
cliente; la richiesta collegata resta "attivata" (300a8f7, f874dd0, b803945, 4c50d66, 613836e). Fatto il 23/12: 82d,
il pacchetto di ogni sessione nella lista Prenotazioni e nel CSV, le sessioni future di ogni pacchetto nella scheda
Pacchetti, e l'Annulla che con sessioni future avvisa subito invece di proporre il rimborso (82d). Fatto il 23/12:
82e, conversione di una prenotazione confermata, futura e a prezzo pieno in sessione del pacchetto (Prenotazioni →
🎁 Converti): prezzo a zero e una sessione scalata, pacchetto dello stesso cliente e della stessa durata scelto dal
coach, nessuna email; le sessioni già svolte restano a prezzo pieno (decisione del 23/12); la cancellazione rilegge il
pacchetto con un lock (5b2a966, c117623, 82e-3). Fatto il 23/12: spostamento (era la voce 79), solo dal pannello
(Prenotazioni → 🕒 Sposta) per le prenotazioni confermate e future, verso le ore libere secondo le regole del sito (una
sessione da 2 ore può partire a ogni ora: 18-20 → 19-21), ore vecchie e nuove nella stessa transazione, durata, prezzo
e pacchetto invariati, promemoria che riparte, email "Session rescheduled" al cliente, stesso evento Google spostato con
avviso Discord se non riesce (98e6ed9, ce0d72f, 90d91bf, 79d). Fatto il 24/12: 82f, la retention non anonimizza mai
chi ha sessioni da usare in un pacchetto non annullato, senza limite di tempo: un cliente sparito lo chiude il coach
con ✗ Annulla, e dalla notte dopo valgono i 24 mesi (decisioni C e A del 23-24/12); informativa privacy aggiornata; la
finestra dell'Annulla lo dice, con "fai prima il rimborso" (16d02b7, 82f-2). Fatto il 26/12: 82g, correzione
dell'email di un cliente dal pannello (Clienti → ✉️ Email), su sua richiesta, dopo un rimbalzo: solo per i clienti
collegati a Discord, perché per gli altri l'email decide a chi va la riga al primo accesso; mai per gli anonimizzati;
409 se l'indirizzo è già di un altro cliente; nessuna email al cliente, e la frase del sito accanto all'email resta
com'è (decisioni A, A, A, A del 25-26/12; 80ce358, 82g-2). Poi, solo se e quando si vorrà: una
scadenza commerciale dei pacchetti nuovi, dichiarata prima del pagamento e mai imposta a quelli già venduti, da far
vedere prima a un avvocato (una decadenza è presunta vessatoria, Codice del Consumo art. 33 c.2 lett. t; quadro nel
commit dell'82f-1)

Dopo le voci, rinviato il 18/12: restyling grafico a pezzi (colori in variabili CSS, pagine pubbliche, recensione.html,
pannello), con la direzione grafica decisa dall'utente.

Nota (23/12, solo da sapere, non da correggere): fra le 23:00 e mezzanotte ora di Roma due test della dashboard
(`test_la_dashboard_riassume_prenotazioni_incassi_e_voti`, `test_la_dashboard_mostra_le_ore_calcolate` in
`tests/test_percorsi_critici_uscita.py`) falliscono, perché `apri_ore` crea una regola 23:00-00:00 e "fino a
mezzanotte" vale come un'ora che finisce prima di cominciare. In quella fascia anche la CI fallisce e Railway non
pubblica: un push la sera si fa dopo mezzanotte, o si rilancia la CI dopo.

Nota (23/12, solo da sapere, non da correggere): due cancellazioni simultanee della stessa sessione di un pacchetto
(il coach dal pannello e il cliente dal sito nello stesso istante) restituiscono il credito due volte, e il cliente si
ritrova una sessione in più, se il pacchetto ha almeno un'altra sessione usata (con quella sola, la guardia
`sessioni_usate > 0` ferma il secondo -1). Entrambe leggono "confermata" con una SELECT normale, e il cambio di stato non è
condizionale (`routers/booking.py`, `cancella_prenotazione_cliente`; `routers/admin/bookings.py`, `aggiorna_stato`,
dove il commento "senza richieste concorrenti" non è più vero). Trovato dalla revisione dell'82e-1.

Nota (26/12, solo da sapere, non da correggere): al primo accesso con Discord un'email più lunga di 100 caratteri non
entra in `users.email` (VARCHAR 100, `discord_auth.py:188-191`) e dà un 500 sul callback (1406 su MySQL); non è
verificato che Discord ammetta email così lunghe. Era la voce 68: per scelta dell'utente non si corregge, e se accade si
allunga la colonna.

Decaduti il 2026-11-09 (motivi nel commit e nell'analisi 2026-11, §4): 10 13 15 16 17 19 28 34 42 43 45; il 37 in bd6d6f0.
Accorpati: 72→86 (26/12) · 23→22 (risolta nel 5.2) · 27→29 (superata nel 4.6a, 0cef733) · 30→33 (risolta nel 5.3) · 32→29 · 41→40.
