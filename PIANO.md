# PIANO

Stato degli interventi. Analisi: `_archivio_audit/PIANO_ANALISI_2026-09.md` (voci 1-45) e
`_archivio_audit/ANALISI_2026-11.md` (verifica del 2026-11-09, voci 46-54, ordine di priorità); dalla 55 i
riferimenti stanno nella riga. Un intervento risolto si cancella da qui nello stesso commit che lo risolve, dove sta il dettaglio.

Decisioni (P1-P6: dettaglio nell'archivio 2026-09, riga 1328):
- P3 — Prenotare senza login: login obbligatorio, conferma via email, tetto giornaliero o commenti resi onesti (14)
- P4 — `/docs`, `/redoc` e `/openapi.json` restano pubblici? (21, con la 31)
- P6a — `User.telefono`: campo nel form pubblico o migrazione che lo rimuove (36)
- P6b — `AvailabilityRule.attiva`: `PATCH` nel pannello o migrazione che la rimuove (36)
- P11 = B (30/11) — Orari mostrati al cliente: il sito nell'ora del suo dispositivo, storico compreso; pannello ed email
  al coach in ora di Roma; email al cliente in ora di Roma con l'offset UTC del giorno della sessione, "15:00 (UTC+1)" (64)

Aperti, in ordine di priorità (il numero è l'ordine di scoperta, non il rischio):
- [ ] 64 — Orari al cliente su due orologi: il sito mostra l'ora del dispositivo, lo storico (`users.py:85-91` → `app.js:251`)
  e le email di conferma e promemoria (`email_service.py:139`, `:179`) l'ora di Roma senza dirlo: da Londra si prenotano
  le 14:00 e si leggono le 15:00. Si risolve con P11; `start_time_iso` è già nella risposta dello storico (`users.py:95`)
- [ ] 48 — `GET /disponibilita/` non ha rate limit e legge Google a ogni visita (`routers/disponibilita.py:19-20`): pezzo
  7.2b. L'IP del cliente da X-Real-IP è in `main.py` (7.2a); da verificare in produzione: `/disponibilita` reindirizza
  a `https://`, con `?misura=pc|telefono` l'IP dei Deploy Logs coincide con lo srcIp degli HTTP Logs, e una richiesta
  con `X-Real-IP: 203.0.113.7` mostra l'IP vero (se mostra 203.0.113.7, Railway non protegge l'etichetta: revert)
- [ ] 66 — Railway costruisce con Railpack, che ignora `nixpacks.toml` (verificato il 30/11: builder Railpack, Custom Start
  Command `uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-8000}` nella dashboard). Python in produzione: senza
  `.python-version`, `runtime.txt` o `RAILPACK_PYTHON_VERSION` Railpack usa 3.13.2, contro 3.11 di venv e CI (da confermare
  dai Build Logs). Falsi su questo `CLAUDE.md:12`, `tests.yml:25-27`, `requirements-dev.txt:2`; `nixpacks.toml` è un file morto
- [ ] 61 — Backup su Drive anteriori al deploy del 2026-11-11 (`bbe099b`, SET NAMES): finché restano, il ripristino va fatto
  con `--default-character-set=utf8mb4` o accenti ed emoji tornano corrotti senza errori. Ricontrollo del 15/11 fatto.
  Lunedì 14/12, dopo il backup di domenica 13/12 alle 04:00 UTC (la pulizia dei 30 giorni gira solo con il backup), nella
  cartella su Drive dell'altro account: nessun file anteriore al 13/11 e `SET NAMES utf8mb4;` alla riga 4 in tutti, e la
  voce si chiude. Se il backup del 13/12 è saltato (47), il ricontrollo slitta al 21/12
- [ ] 20 · R14 — Due formati di data e due fusi orari nel pannello: note (`admin.js:681`) e pacchetti (`:817`) in UTC
  grezzo, blocchi (`:1105-1106`) in aaaa-mm-gg
- [ ] 62 — Prenotazioni cancellate contate come le altre: colonna "Sessioni" della lista clienti (`clients.py:49-55`)
  e dashboard (`dashboard.py:31` totale, `:43-46` oggi, `:142` servizi, `:149` clienti nuovi e ricorrenti)
- [ ] 49 — Input pubblici senza limiti: max_length, a-capo nel nome, token di recensione non ASCII
- [ ] 14 · R1+R2 — Identità dell'ospite = email pubblica, limite di prenotazioni aggirabile (decisione P3)
- [ ] 53 — Railway: variabili sul solo servizio app, GMAIL_HEALTHCHECK_INTERVAL_HOURS, https, MYSQL_PUBLIC_URL,
  Healthcheck Path non configurato (30/11: il traffico passa alla nuova versione appena parte, senza chiedere `/health`;
  si imposta dalla dashboard, perché `railway.toml` non è più letto dal 2027-01-01)
  (proxy TCP spento, verificato il 2026-11-12: si accende solo per una misura e si rispegne)
- [ ] 35 — Scope Google Calendar ridotto a calendar.events (`calendar_service.py:28`, serve riautorizzare). Dal pezzo 4
  la disponibilità legge Google: un errore nella nuova autorizzazione lascia il sito senza orari (503)
- [ ] 29 · C4 — Commenti che dicono altro dal codice, rimandi a documenti cancellati, motivazioni perse (§6). Oggi:
  `scheduler.py:324` (otto job: sono cinque), `backup_service.py:149-150` (uno al giorno: è settimanale),
  `calendar_service.py:111-113` contro `clients.py:117-119`, `models/users.py:14-16` contro `users.py:107-121`,
  `{used}` che riceve le sessioni residue (`app.js:484`), `alembic/env.py:19` (5 modelli su 8), `monitor.yml:18-22`,
  `ORE_INIZIO_VALIDE_2H` in `test_booking.py:23` e `test_percorsi_critici_ingresso.py:36`; README.md, STATO_PROGETTO.md,
  ANALISI_2026-08-31.md e REVISIONE_2026-09-01.md citati in `.env.example`, `scripts/reauth_*.py` e 5 file di test
- [ ] 18 · R12 — Percorsi relativi: il sito non parte se avviato fuori dalla radice
- [ ] 21 — /docs, /redoc e /openapi.json pubblici (decisione P4)
- [ ] 31 · C1b — GET /users/ non è chiamato da nessuna pagina (`users.py:58-60`): si fa con la 21
- [ ] 36 · C1d — telefono e attiva: completare o rimuovere (decisioni P6a, P6b)
- [ ] 54 — File inutili nel codice: Werkzeug in requirements.txt, alembic/README, regola obsoleta in .gitignore
- [ ] 47 — Riavvio del server a cavallo dell'orario di uno dei 3 job a orario fisso (`scheduler.py:429-463`): l'esecuzione
  si perde senza avviso (jobstore in memoria); il backup della domenica 04:00 UTC slitta di una settimana. Errori e
  ritardi sono coperti da `sorveglia_job`

Decaduti il 2026-11-09 (motivi nel commit e nell'analisi 2026-11, §4): 10 13 15 16 17 19 28 34 42 43 45; il 37 in bd6d6f0.
Accorpati: 23→22 (risolta nel 5.2) · 27→29 (superata nel 4.6a, 0cef733) · 30→33 (risolta nel 5.3) · 32→29 · 41→40 · 44→14.
