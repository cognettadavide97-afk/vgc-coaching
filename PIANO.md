# PIANO

Stato degli interventi. Analisi: `_archivio_audit/PIANO_ANALISI_2026-09.md` (voci 1-45) e
`_archivio_audit/ANALISI_2026-11.md` (verifica del 2026-11-09, voci 46-54, ordine di priorità); dalla 55 i
riferimenti stanno nella riga. Un intervento risolto si cancella da qui nello stesso commit che lo risolve, dove sta il dettaglio.

Decisioni (P1-P6: dettaglio nell'archivio 2026-09, riga 1328):
- P4 — `/docs`, `/redoc` e `/openapi.json` restano pubblici? (21, con la 31)
- P6a — `User.telefono`: campo nel form pubblico o migrazione che lo rimuove (36)
- P6b — `AvailabilityRule.attiva`: `PATCH` nel pannello o migrazione che la rimuove (36)

Aperti, in ordine di priorità (il numero è l'ordine di scoperta, non il rischio):
- [ ] 20 · R14 — Due formati di data e due fusi orari nel pannello: note (`admin.js:681`) e pacchetti (`:817`) in UTC
  grezzo, blocchi (`:1105-1106`) in aaaa-mm-gg
- [ ] 35 — Scope Google Calendar ridotto a calendar.events (`calendar_service.py:28`, serve riautorizzare). Dal pezzo 4
  la disponibilità legge Google: un errore nella nuova autorizzazione lascia il sito senza orari (503)
- [ ] 29 · C4 — Commenti che dicono altro dal codice, rimandi a documenti cancellati, motivazioni perse (§6). Oggi:
  `scheduler.py:324` (otto job: sono cinque), `backup_service.py:149-150` (uno al giorno: è settimanale),
  `calendar_service.py:111-113` contro `clients.py:117-119`, `models/users.py:14-16` contro `users.py:109-123`,
  `{used}` che riceve le sessioni residue (`app.js:631`), `alembic/env.py:19` (5 modelli su 8), `monitor.yml:18-22`,
  `ORE_INIZIO_VALIDE_2H` in `test_booking.py:24` e `test_percorsi_critici_ingresso.py:39`; README.md, STATO_PROGETTO.md,
  ANALISI_2026-08-31.md e REVISIONE_2026-09-01.md citati in `.env.example`, `scripts/reauth_*.py` e 5 file di test
- [ ] 18 · R12 — Percorsi relativi: il sito non parte se avviato fuori dalla radice
- [ ] 21 — /docs, /redoc e /openapi.json pubblici (decisione P4)
- [ ] 31 · C1b — GET /users/ non è chiamato da nessuna pagina (`users.py:59-61`): si fa con la 21
- [ ] 36 · C1d — telefono e attiva: completare o rimuovere (decisioni P6a, P6b)
- [ ] 54 — File inutili nel codice: Werkzeug in requirements.txt, alembic/README, regola obsoleta in .gitignore
- [ ] 47 — Riavvio del server a cavallo dell'orario di uno dei 3 job a orario fisso (`scheduler.py:429-463`): l'esecuzione
  si perde senza avviso (jobstore in memoria); il backup della domenica 04:00 UTC slitta di una settimana. Errori e
  ritardi sono coperti da `sorveglia_job`
- [ ] 68 — Login Discord: l'email di Discord entra in `users.email` (VARCHAR 100) senza controllo di lunghezza
  (`discord_auth.py:187-190`). Un account nuovo con email oltre 100 caratteri darebbe 1406, cioè un 500 sul callback.
  Non verificato che Discord ammetta email così lunghe. Trovato il 15/12 nel piano del 9.3
- [ ] 70 — L'avviso Discord di migrazione fallita contiene il testo grezzo dell'eccezione (`main.py:105-110`): un errore
  MySQL tipo "Duplicate entry" porterebbe dati di un cliente nel canale, e oltre 4096 caratteri l'avviso si perde.
  `sorveglia_job` manda solo il tipo d'errore (`scheduler.py:385`). Trovato il 15/12 nel piano del 9.4
- [ ] 72 — Due moduli pubblici (consulenza, pacchetto) inviati insieme con la stessa email nuova: `get_or_create_user`
  controlla e poi inserisce (`users.py:109-122`), il secondo urta l'unicità dell'email e riceve un 500. Nessun dato
  perso. Trovato nella prima analisi della 49, annotato il 15/12
- [ ] 73 — Nessun limite alla dimensione del corpo di una richiesta: i `max_length` del 9.3 si applicano dopo che il
  server ha letto tutto il JSON. Limite dello sportello di Railway non verificato. Trovato nella prima analisi della 49,
  annotato il 15/12

Decaduti il 2026-11-09 (motivi nel commit e nell'analisi 2026-11, §4): 10 13 15 16 17 19 28 34 42 43 45; il 37 in bd6d6f0.
Accorpati: 23→22 (risolta nel 5.2) · 27→29 (superata nel 4.6a, 0cef733) · 30→33 (risolta nel 5.3) · 32→29 · 41→40.
