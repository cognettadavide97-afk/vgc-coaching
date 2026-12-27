// Traduzione italiano/inglese delle pagine pubbliche: index.html,
// about.html, privacy.html e recensione.html. Nessuna libreria: il progetto non ha un
// build step. Il pannello di amministrazione non lo carica, resta in
// italiano.
//
// I testi statici portano un attributo data-i18n con la chiave del
// dizionario e vengono sostituiti da applyTranslations(); i testi generati
// a runtime chiamano invece t() o tf() direttamente.
//
// Aggiungere una voce significa aggiungerla a ENTRAMBE le lingue: una
// chiave presente in una sola viene resa con la chiave stessa.

const TRANSLATIONS = {
    en: {
        // Navigazione condivisa
        nav_book: 'Book a Session',
        nav_about: 'Meet the Coach',
        nav_privacy: 'Privacy Policy',

        // Login Discord (frontend/js/app.js costruisce questo HTML a runtime)
        discord_login_btn: 'Log in with Discord',
        welcome_back: 'Welcome back,',
        your_bookings: 'Your bookings',
        log_out: 'Log out',
        discord_login_failed: 'Discord login failed: please try again.',
        cancel_booking: 'Cancel',
        confirm_cancel_booking: 'Cancel this booking? The time slot will be freed up and this cannot be undone.',

        // Etichette dei moduli (step 2 e richiesta di pacchetto; fino alla
        // voce 86 anche la consulenza gratuita)
        label_email_required: 'Email *',
        label_message_optional: 'Message (optional)',

        // Barra degli step
        step_choose_slot: 'Choose slot',
        step_your_details: 'Your details',
        step_confirm: 'Confirm',

        // Step 1
        step1_title: 'Choose date and time',
        step1_subtitle: 'Select an available slot for your session',
        loading_slots: 'Loading available slots...',
        no_slots: 'No slots available for this duration. Try a different duration.',
        error_loading_slots: 'Error loading slots.',
        session_type: 'Session type',
        session_duration: 'Session duration',
        // {price} lo riempie app.js con il prezzo letto da GET /listino/.
        duration_1h: '1 hour — {price}',
        duration_2h: '2 hours — {price}',
        continue_btn: 'Continue →',
        continue_login_btn: 'Log in with Discord and continue →',
        choice_no_longer_available: 'The time you chose is no longer available: please choose another one.',

        // Servizi (stessa terminologia del materiale promozionale del coach)
        service_vod_review: 'VOD Review',
        service_team_building: 'Team Building',
        service_bo3_sparring: 'Bo3 Sparring',
        service_tournament_prep: 'Tournament Prep',

        // Step 2
        step2_title: 'Your details',
        step2_subtitle: 'Enter your information to complete the booking',
        label_full_name: 'Full name *',
        label_category: 'Category',
        label_notes: 'Notes (current team, goals...)',
        notes_placeholder: "E.g.: I use a Trick Room team with Indeedee-F, I struggle handling fast turns...",
        label_vod_link: 'VOD link (optional)',
        label_replay_code: 'Showdown replay code (optional)',
        back_btn: '← Back',

        // Step 3
        step3_title: 'Booking summary',
        step3_subtitle: 'Review your details before confirming',
        summary_date: 'Date and time',
        summary_service: 'Service',
        summary_duration: 'Duration',
        summary_name: 'Name',
        summary_email: 'Email',
        summary_total: 'Total',
        confirm_booking: '✓ Confirm booking',
        sending: 'Sending...',
        free_package: 'Free (package)',
        prices_unavailable: 'Prices could not be loaded: please reload the page in a moment.',
        use_package_session: 'Use a session from the "{name}" package ({used}/{total} remaining) — Free',
        package_other_duration: 'Your "{name}" package covers sessions of {duration}, so this session is charged at the regular price. To use the package, go back to step 1 and choose that duration.',
        name_required: 'Please enter your name.',
        email_from_discord: 'Booking confirmations are sent to this address, saved from your Discord account the first time you logged in.',
        generic_error: 'An error occurred. Please try again.',
        // Messaggi decisi dal sito, non dal server (vedi leggiErrore in fondo al file).
        invalid_data_error: 'Please check the details you entered (for example the email).',
        text_too_long_error: 'One of the texts you wrote is too long: please shorten it and try again.',
        too_many_requests_error: 'Too many requests: please try again in a minute.',
        packages_check_failed: "We couldn't check your packages: if you have one, reload the page before confirming.",
        bookings_load_failed: "Your bookings couldn't be loaded: please reload the page.",
        // Errori dal server: la chiave è errore_ + il codice che il server
        // manda nel detail (decisione P10, pezzo 6.2), o nel ?discord_error=
        // del ritorno dal login (pezzo 8.1). Solo i codici del server hanno
        // questo prefisso; tests/test_codici_errore.py controlla che ognuno
        // sia tradotto in entrambe le lingue.
        errore_orario_passato: 'That time has already started: please choose another one.',
        errore_orario_non_disponibile: 'That time is no longer available: please choose another one.',
        errore_troppe_prenotazioni_attive: 'You already have the maximum number of active bookings: cancel one, or wait until a session is over.',
        errore_disponibilita_non_raggiungibile: "Availability can't be checked right now: please try again in a few minutes.",
        errore_pacchetto_esaurito: 'Your package has no sessions left: you can book at the regular price.',
        errore_pacchetto_durata_diversa: 'Your package covers sessions of a different length: choose that duration, or book without the package.',
        errore_pacchetto_non_trovato: 'Package not found: please reload the page and try again.',
        errore_sessione_gia_passata: 'This session has already taken place and can no longer be cancelled.',
        errore_prenotazione_non_attiva: 'This booking is no longer active: please reload the page.',
        errore_prenotazione_non_trovata: 'Booking not found: please reload the page.',
        errore_prenotazione_altrui: 'This booking belongs to another account.',
        errore_login_richiesto: 'Your session has expired: please log in with Discord again.',
        errore_richiesta_pacchetto_in_attesa: 'There is already a pending request for this package: it will be activated once payment has been confirmed, and you will be notified by email.',
        errore_link_non_valido: 'This link is not valid: please open the full link from the email you received.',
        errore_recensione_gia_lasciata: "You've already left a review for this session: thank you!",
        errore_discord_senza_email: 'Your Discord account has no email address: add one in Discord (User Settings → My Account), verify it, then log in again.',
        errore_discord_email_non_verificata: "The email on your Discord account isn't verified yet: verify it from the message Discord sent you (or from User Settings → My Account), then log in again.",
        errore_discord_email_gia_usata: 'The email on your Discord account is already used by another client. Log in with the Discord account you used the first time, or contact the coach.',
        at_time_connector: 'at',
        unit_hour: 'hour',
        unit_hours: 'hours',

        // Step 4 (successo)
        success_title: 'Booking confirmed!',
        success_text: "We've sent you a confirmation email with all the session details.",
        book_another: 'Book another session',

        // Pacchetti
        packages_title: 'Packages',
        packages_subtitle: 'More sessions, discounted price — select one below to request it; for questions, message me on Discord',
        // Un modello solo per i tre pacchetti: numeri da GET /listino/.
        pkg_details: '{sessioni} sessions, {ore} hours each',
        pkg_intro_li1: 'Game fundamentals',
        pkg_intro_li2: 'Replay analysis: mistakes and reads',
        pkg_intro_li3: 'Dynamic ladder sessions',
        pkg_team_li1: 'From concept to a finished team',
        pkg_team_li2: 'Testing sessions',
        pkg_team_li3: 'Final review and optimisation',
        pkg_tour_li1: 'Current meta analysis and team study',
        pkg_tour_li2: 'Flowcharts and working documents',
        pkg_tour_li3: 'Final check and review before the event',
        pkg_footer: 'Every session includes a written recap — on Discord, ENG/ITA',
        pkg_select_btn: 'Select this package',
        pkg_selected_label: 'Selected package:',
        pkg_request_submit: 'Request this package',
        pkg_request_login_btn: 'Log in with Discord to request this package',
        pkg_request_sent: 'Request sent. The package is not active yet: it will be activated once payment has been confirmed, and you will be notified by email. Sessions booked before activation are charged at the regular price.',

        // About the coach
        about_tagline: 'VGC competitor & coach',
        about_bio: "I've been competing in the Pokémon VGC scene since 2017, with results ranging from regional Top 8s to a national title. Today I split my time between tournament play and coaching — helping players of every level build better teams, sharpen their in-game decisions, and prepare with a clear plan for their next event.",
        about_results_tag: 'RESULTS',
        result_finalist: 'Finalist',
        result_champion: 'Champion',
        result_3rd: '3rd',
        reviews_title: 'Client Reviews',
        reviews_subtitle: 'Reviews from past students will appear here soon.',
        reviews_placeholder: 'No reviews to show yet.',
        // Pagina recensione (recensione.html, dal link nell'email)
        review_heading: 'Leave a review',
        review_subtitle: 'Your rating helps us improve — it only takes a minute.',
        review_rating: 'Rating',
        review_comment_label: 'Comment (optional)',
        review_comment_placeholder: 'Tell us how it went...',
        review_submit: 'Submit review',
        review_select_rating: 'Please select a rating from 1 to 5.',
        review_thanks: 'Thanks for your feedback!',

        // Privacy policy (frontend/privacy.html)
        privacy_page_title: 'Privacy Policy',
        privacy_updated: 'Last updated: 26 December 2026',
        privacy_intro: 'This page explains, in plain language, what personal data DesuVGC Coaching collects through this website, why, and what rights you have over it, in accordance with the EU General Data Protection Regulation (GDPR, Regulation (EU) 2016/679).',
        privacy_controller_h: 'Data controller',
        privacy_controller_p: 'The data controller is Davide Cognetta ("DesuVGC"), who runs this coaching service. For any question or request about your personal data, write to:',
        privacy_data_h: 'What data is collected',
        privacy_data_p: 'When you book a session, request a package, or leave a review, the following data may be collected: full name, email address, Discord tag, the experience level you select (junior, senior or master), notes about your current team and goals that you choose to share, and details of the sessions you book (date, time, service, price). To book a session you log in with Discord: we receive your Discord account ID, username and email address. The email is saved the first time you log in, and booking confirmations are sent to it.',
        privacy_purpose_h: 'Why this data is processed',
        privacy_purpose_p: "This data is used to manage your bookings and deliver the coaching sessions you request, and to send you related communications (confirmations, reminders). This processing is based on performing the service you requested (GDPR Art. 6(1)(b)). If you submit a review, it is published on the public reviews page only after the coach approves it — publication is based on your consent (GDPR Art. 6(1)(a)), which you can withdraw at any time by contacting us.",
        privacy_sharing_h: 'Who this data is shared with',
        privacy_sharing_p: "Some of your data is shared with third-party services that support this site: Google (Gmail API for confirmation/reminder emails, Google Calendar to keep the coach's availability up to date) and Discord (a private webhook notifies the coach of new bookings — including your name, Discord tag, and any notes you left; Discord OAuth is also used for the login required to book). These providers process data under their own privacy policies; none of them are used for advertising or resold to other parties.",
        privacy_retention_h: 'How long data is kept',
        privacy_retention_p: "Booking and client data is kept for as long as your relationship with the coaching service is active, including the whole time you have sessions left to use in an active package. If you have no package sessions left to use, and you make no booking, package purchase or package request for 24 consecutive months, your identifying data (name, email, Discord contact) is automatically anonymised — booking records are kept in anonymous form only, for the coach's own revenue and session statistics. You can also ask for your data to be deleted sooner at any time — see \"Your rights\" below.",
        privacy_rights_h: 'Your rights',
        privacy_rights_p: 'Under the GDPR you have the right to access, correct, delete, or export your personal data, and to object to or restrict its processing. To exercise any of these rights, contact us at the email address above; we will respond as soon as possible. You also have the right to lodge a complaint with the Italian data protection authority (Garante per la protezione dei dati personali, www.garanteprivacy.it) if you believe your data has been processed unlawfully.',
        privacy_security_h: 'Security measures',
        privacy_security_p: "Access to the coach's admin panel is protected by a password (stored as a cryptographic hash, never in plain text) and by a limit on login attempts to prevent automated attacks. Data is transmitted over an encrypted (HTTPS) connection.",
        privacy_minors_h: 'Minors',
        privacy_minors_p: 'This service is open to players of all ages. If you are under 14, you can book with your own Discord account, but only after a parent or legal guardian has given their consent to the booking and to the processing of your data, as required by Italian law implementing the GDPR. If you are not yet old enough to have a Discord account, the booking must be made by your parent, from their own account.',
        privacy_changes_h: 'Changes to this policy',
        privacy_changes_p: 'This page may be updated from time to time to reflect changes to the service or to data protection requirements. The date at the top of the page shows the last update.',

        status_confirmed: 'Confirmed',
        status_cancelled: 'Cancelled',
        status_no_show: 'No-show'
    },
    it: {
        nav_book: 'Prenota una sessione',
        nav_about: 'Conosci il coach',
        nav_privacy: 'Informativa Privacy',

        discord_login_btn: 'Accedi con Discord',
        welcome_back: 'Bentornato,',
        your_bookings: 'Le tue prenotazioni',
        log_out: 'Esci',
        discord_login_failed: 'Accesso con Discord non riuscito: riprova.',
        cancel_booking: 'Cancella',
        confirm_cancel_booking: 'Cancellare questa prenotazione? Lo slot orario tornerà libero e l\'azione non è reversibile.',

        label_email_required: 'Email *',
        label_message_optional: 'Messaggio (opzionale)',

        step_choose_slot: 'Scegli slot',
        step_your_details: 'I tuoi dati',
        step_confirm: 'Conferma',

        step1_title: 'Scegli data e orario',
        step1_subtitle: 'Seleziona uno slot disponibile per la tua sessione',
        loading_slots: 'Caricamento slot disponibili...',
        no_slots: 'Nessuno slot disponibile per questa durata. Prova un\'altra durata.',
        error_loading_slots: 'Errore nel caricamento degli slot.',
        session_type: 'Tipo di sessione',
        session_duration: 'Durata sessione',
        duration_1h: '1 ora — {price}',
        duration_2h: '2 ore — {price}',
        continue_btn: 'Continua →',
        continue_login_btn: 'Accedi con Discord e continua →',
        choice_no_longer_available: "L'orario che avevi scelto non è più disponibile: scegline un altro.",

        service_vod_review: 'Analisi Replay',
        service_team_building: 'Teambuilding',
        service_bo3_sparring: 'Bo3 Sparring',
        service_tournament_prep: 'Preparazione Torneo',

        step2_title: 'I tuoi dati',
        step2_subtitle: 'Inserisci le tue informazioni per completare la prenotazione',
        label_full_name: 'Nome completo *',
        label_category: 'Categoria',
        label_notes: 'Note (team attuale, obiettivi...)',
        notes_placeholder: 'Es: uso un team Trick Room con Indeedee-F, ho problemi con la gestione dei turni veloci...',
        label_vod_link: 'Link VOD (opzionale)',
        label_replay_code: 'Codice replay Showdown (opzionale)',
        back_btn: '← Indietro',

        step3_title: 'Riepilogo prenotazione',
        step3_subtitle: 'Controlla i dati prima di confermare',
        summary_date: 'Data e orario',
        summary_service: 'Servizio',
        summary_duration: 'Durata',
        summary_name: 'Nome',
        summary_email: 'Email',
        summary_total: 'Totale',
        confirm_booking: '✓ Conferma prenotazione',
        sending: 'Invio in corso...',
        free_package: 'Gratis (pacchetto)',
        prices_unavailable: 'Non è stato possibile caricare i prezzi: ricarica la pagina tra poco.',
        use_package_session: 'Usa una sessione dal pacchetto "{name}" ({used}/{total} rimanenti) — Gratis',
        package_other_duration: 'Il tuo pacchetto "{name}" copre sessioni da {duration}, quindi questa sessione si paga a prezzo pieno. Per usare il pacchetto torna al passo 1 e scegli quella durata.',
        name_required: 'Inserisci il tuo nome.',
        email_from_discord: 'Le conferme arrivano a questo indirizzo, preso dal tuo account Discord al primo accesso.',
        generic_error: 'Si è verificato un errore. Riprova.',
        invalid_data_error: "Controlla i dati inseriti (per esempio l'email).",
        text_too_long_error: 'Uno dei testi che hai scritto è troppo lungo: accorcialo e riprova.',
        too_many_requests_error: 'Troppe richieste: riprova tra un minuto.',
        packages_check_failed: 'Non è stato possibile verificare i tuoi pacchetti: se ne hai uno, ricarica la pagina prima di confermare.',
        bookings_load_failed: 'Non è stato possibile caricare le tue prenotazioni: ricarica la pagina.',
        errore_orario_passato: "Quell'orario è già iniziato: scegline un altro.",
        errore_orario_non_disponibile: "Quell'orario non è più disponibile: scegline un altro.",
        errore_troppe_prenotazioni_attive: 'Hai già il numero massimo di prenotazioni attive: cancellane una o aspetta che una sessione sia passata.',
        errore_disponibilita_non_raggiungibile: 'Al momento non è possibile verificare la disponibilità: riprova tra qualche minuto.',
        errore_pacchetto_esaurito: 'Il tuo pacchetto non ha più sessioni: puoi prenotare a prezzo pieno.',
        errore_pacchetto_durata_diversa: "Il tuo pacchetto copre sessioni di un'altra durata: scegli quella durata oppure prenota senza pacchetto.",
        errore_pacchetto_non_trovato: 'Pacchetto non trovato: ricarica la pagina e riprova.',
        errore_sessione_gia_passata: 'Questa sessione si è già svolta e non si può più cancellare.',
        errore_prenotazione_non_attiva: 'Questa prenotazione non è più attiva: ricarica la pagina.',
        errore_prenotazione_non_trovata: 'Prenotazione non trovata: ricarica la pagina.',
        errore_prenotazione_altrui: 'Questa prenotazione appartiene a un altro account.',
        errore_login_richiesto: 'La sessione è scaduta: accedi di nuovo con Discord.',
        errore_richiesta_pacchetto_in_attesa: "Per questo pacchetto è già presente una richiesta in attesa: il pacchetto verrà attivato dopo la conferma del pagamento e l'attivazione sarà comunicata via email.",
        errore_link_non_valido: "Questo link non è valido: apri quello completo dell'email che hai ricevuto.",
        errore_recensione_gia_lasciata: 'Hai già lasciato una recensione per questa sessione: grazie!',
        errore_discord_senza_email: "Il tuo account Discord non ha un indirizzo email: aggiungilo su Discord (Impostazioni utente → Il mio account), verificalo e poi accedi di nuovo.",
        errore_discord_email_non_verificata: "L'email del tuo account Discord non è ancora verificata: verificala dal messaggio che ti ha mandato Discord (o da Impostazioni utente → Il mio account), poi accedi di nuovo.",
        errore_discord_email_gia_usata: "L'email del tuo account Discord è già usata da un altro cliente. Entra con l'account Discord che hai usato la prima volta, oppure contatta il coach.",
        at_time_connector: 'alle',
        unit_hour: 'ora',
        unit_hours: 'ore',

        success_title: 'Prenotazione confermata!',
        success_text: 'Ti abbiamo inviato una email di conferma con tutti i dettagli della sessione.',
        book_another: "Prenota un'altra sessione",

        packages_title: 'Pacchetti',
        packages_subtitle: 'Più sessioni, prezzo scontato — selezionane uno qui sotto per richiederlo; per domande scrivimi su Discord',
        pkg_details: '{sessioni} sessioni, {ore} ore ciascuna',
        pkg_intro_li1: 'Fondamentali di gioco',
        pkg_intro_li2: 'Analisi replay: errori e letture',
        pkg_intro_li3: 'Sessioni dinamiche in ladder',
        pkg_team_li1: 'Dal concept al team finito',
        pkg_team_li2: 'Sessioni di test',
        pkg_team_li3: 'Revisione e ottimizzazione finale',
        pkg_tour_li1: 'Analisi meta attuale e studio team',
        pkg_tour_li2: 'Flowchart e documenti di lavoro',
        pkg_tour_li3: "Check e revisione finale prima dell'evento",
        pkg_footer: 'Ogni sessione include un recap scritto — su Discord, ENG/ITA',
        pkg_select_btn: 'Seleziona questo pacchetto',
        pkg_selected_label: 'Pacchetto selezionato:',
        pkg_request_submit: 'Richiedi questo pacchetto',
        pkg_request_login_btn: 'Accedi con Discord per richiedere il pacchetto',
        pkg_request_sent: "Richiesta inviata. Il pacchetto non è ancora attivo: verrà attivato dopo la conferma del pagamento e l'attivazione sarà comunicata via email. Le sessioni prenotate prima dell'attivazione si intendono a prezzo pieno.",

        about_tagline: 'Giocatore e coach VGC',
        about_bio: 'Gioco a livello competitivo nel circuito VGC di Pokémon dal 2017, con risultati che vanno da Top 8 nei regionali a un titolo nazionale. Oggi divido il mio tempo tra i tornei e il coaching — aiuto giocatori di ogni livello a costruire team più solidi, affinare le scelte in game e prepararsi con un piano chiaro per il prossimo evento.',
        about_results_tag: 'RISULTATI',
        result_finalist: 'Finalista',
        result_champion: 'Campione',
        result_3rd: '3°',
        reviews_title: 'Recensioni dei clienti',
        reviews_subtitle: 'Le recensioni degli studenti passati appariranno presto qui.',
        reviews_placeholder: 'Nessuna recensione da mostrare ancora.',
        review_heading: 'Lascia una recensione',
        review_subtitle: 'Il tuo voto ci aiuta a migliorare: ci vuole un minuto.',
        review_rating: 'Voto',
        review_comment_label: 'Commento (facoltativo)',
        review_comment_placeholder: 'Raccontaci come è andata...',
        review_submit: 'Invia recensione',
        review_select_rating: 'Scegli un voto da 1 a 5.',
        review_thanks: 'Grazie per il tuo feedback!',

        // Informativa privacy (frontend/privacy.html)
        privacy_page_title: 'Informativa sulla Privacy',
        privacy_updated: 'Ultimo aggiornamento: 26 dicembre 2026',
        privacy_intro: 'Questa pagina spiega, in modo semplice, quali dati personali DesuVGC Coaching raccoglie tramite questo sito, per quali finalità, e quali diritti hai su di essi, in conformità al Regolamento (UE) 2016/679 (GDPR).',
        privacy_controller_h: 'Titolare del trattamento',
        privacy_controller_p: 'Il titolare del trattamento è Davide Cognetta ("DesuVGC"), che gestisce personalmente questo servizio di coaching. Per qualsiasi domanda o richiesta relativa ai tuoi dati personali, scrivi a:',
        privacy_data_h: 'Quali dati vengono raccolti',
        privacy_data_p: 'Quando prenoti una sessione, richiedi un pacchetto o lasci una recensione, possono essere raccolti: nome e cognome, indirizzo email, tag Discord, la fascia di esperienza che selezioni (junior, senior o master), note sul tuo team attuale e sui tuoi obiettivi che scegli di condividere, e i dettagli delle sessioni prenotate (data, ora, servizio, prezzo). Per prenotare accedi con Discord: riceviamo l\'ID, il nome utente e l\'indirizzo email del tuo account Discord. L\'email viene salvata al primo accesso, e le conferme di prenotazione arrivano lì.',
        privacy_purpose_h: 'Perché questi dati vengono trattati',
        privacy_purpose_p: 'Questi dati servono per gestire le tue prenotazioni ed erogare le sessioni di coaching richieste, e per inviarti le comunicazioni relative (conferme, promemoria). Questo trattamento si basa sull\'esecuzione del servizio da te richiesto (art. 6.1.b GDPR). Se invii una recensione, questa viene pubblicata nella pagina pubblica solo dopo l\'approvazione del coach — la pubblicazione si basa sul tuo consenso (art. 6.1.a GDPR), che puoi ritirare in qualsiasi momento contattandoci.',
        privacy_sharing_h: 'Con chi vengono condivisi questi dati',
        privacy_sharing_p: 'Alcuni tuoi dati sono condivisi con servizi di terze parti che supportano il sito: Google (API Gmail per le email di conferma/promemoria, Google Calendar per tenere aggiornata la disponibilità del coach) e Discord (un webhook privato avvisa il coach di ogni nuova prenotazione — incluso il tuo nome, il tag Discord ed eventuali note lasciate; Discord OAuth viene usato anche per l\'accesso, necessario per prenotare). Questi fornitori trattano i dati secondo le proprie informative privacy; nessuno di essi viene usato per pubblicità o rivende i dati a terzi.',
        privacy_retention_h: 'Per quanto tempo i dati vengono conservati',
        privacy_retention_p: 'I dati di prenotazione e cliente vengono conservati finché la tua relazione con il servizio di coaching è attiva, compreso tutto il tempo in cui hai sessioni da usare in un pacchetto attivo. Se non hai sessioni di pacchetto da usare e per 24 mesi consecutivi non fai nessuna prenotazione, nessun acquisto di pacchetti e nessuna richiesta di pacchetto, i tuoi dati identificativi (nome, email, contatto Discord) vengono anonimizzati automaticamente — le prenotazioni restano solo in forma anonima, per le statistiche di incasso e sessioni del coach. Puoi comunque chiedere la cancellazione dei tuoi dati anche prima — vedi "I tuoi diritti" qui sotto.',
        privacy_rights_h: 'I tuoi diritti',
        privacy_rights_p: 'In base al GDPR hai diritto di accedere, correggere, cancellare o esportare i tuoi dati personali, e di opporti o chiederne la limitazione del trattamento. Per esercitare uno di questi diritti, scrivici all\'indirizzo email sopra indicato; risponderemo il prima possibile. Hai inoltre diritto di proporre reclamo al Garante per la protezione dei dati personali (www.garanteprivacy.it) se ritieni che i tuoi dati siano stati trattati in modo illecito.',
        privacy_security_h: 'Misure di sicurezza',
        privacy_security_p: 'L\'accesso al pannello admin del coach è protetto da una password (salvata come hash crittografico, mai in chiaro) e da un limite ai tentativi di accesso per prevenire attacchi automatizzati. I dati vengono trasmessi tramite connessione cifrata (HTTPS).',
        privacy_minors_h: 'Minori',
        privacy_minors_p: 'Questo servizio è aperto a giocatori di ogni età. Se hai meno di 14 anni puoi prenotare con il tuo account Discord, ma solo dopo che un genitore o tutore legale ha dato il suo consenso alla prenotazione e al trattamento dei tuoi dati, come richiesto dalla normativa italiana di attuazione del GDPR. Se non hai ancora l\'età minima per avere un account Discord, la prenotazione va fatta dal genitore, dal suo account.',
        privacy_changes_h: 'Modifiche a questa informativa',
        privacy_changes_p: 'Questa pagina può essere aggiornata periodicamente per riflettere cambiamenti nel servizio o negli obblighi in materia di protezione dei dati. La data in alto alla pagina indica l\'ultimo aggiornamento.',

        status_confirmed: 'Confermato',
        status_cancelled: 'Cancellato',
        status_no_show: 'No-show'
    }
};

// Preferenza salvata da una visita precedente, altrimenti la lingua del
// browser, altrimenti inglese.
let currentLang = localStorage.getItem('lang') || (navigator.language.startsWith('it') ? 'it' : 'en');

// Restituisce il testo tradotto. Una chiave assente viene restituita così
// com'è: l'errore resta visibile a schermo invece di produrre un testo
// vuoto che passerebbe inosservato.
function t(chiave) {
    return (TRANSLATIONS[currentLang] && TRANSLATIONS[currentLang][chiave]) || chiave;
}

// Come t(), ma sostituisce i segnaposto {nome} con i valori passati, per
// le frasi con una parte dinamica.
function tf(chiave, valori) {
    let testo = t(chiave);
    for (const nomeSegnaposto in valori) {
        testo = testo.replace(`{${nomeSegnaposto}}`, valori[nomeSegnaposto]);
    }
    return testo;
}

// ─── ERRORI DAL SERVER ────────────────────────────────────────
// Il server non scrive frasi per il pubblico: nel detail manda un codice
// ("orario_non_disponibile"), che qui diventa il messaggio della chiave
// errore_<codice> di TRANSLATIONS, nella lingua scelta (decisione P10, pezzo
// 6.2). Restituisce anche il codice, per chi deve reagire a un errore
// preciso (vedi la conferma della prenotazione in app.js). Sta qui e non in
// app.js perché la usa anche recensione.js (pezzo 6.3): una copia per
// pagina sarebbe da tenere allineata a mano. Un codice senza
// traduzione, o una risposta senza codice, dà il messaggio generico:
// meglio generico che una parola tecnica a schermo.
async function leggiErrore(res) {
    // 429 viene dal limitatore delle richieste (slowapi), che non usa
    // detail; un 422 senza codice è la validazione di FastAPI, che rifiuta
    // un dato del modulo: un'email scritta male, oppure (dal pezzo 9.3b) un
    // testo oltre il limite dello schema. Il secondo caso Pydantic lo segnala
    // con type "string_too_long", e ha il suo messaggio: "controlla l'email"
    // porterebbe fuori strada chi ha scritto note troppo lunghe. Un'email
    // troppo lunga dà invece type "too_long", e il messaggio dell'email.
    // 413 è il tetto alla dimensione della richiesta (voce 73, CorpoLimitato
    // in main.py): da un modulo vero ci arriva solo chi ha incollato un testo
    // enorme, quindi il messaggio è quello del testo troppo lungo.
    if (res.status === 429) return { codice: null, messaggio: t('too_many_requests_error') };
    if (res.status === 413) return { codice: null, messaggio: t('text_too_long_error') };
    const { detail } = await res.json().catch(() => ({}));
    if (Array.isArray(detail) && detail.some(e => e.type === 'string_too_long')) {
        return { codice: null, messaggio: t('text_too_long_error') };
    }
    if (typeof detail !== 'string') {
        return { codice: null, messaggio: t(res.status === 422 ? 'invalid_data_error' : 'generic_error') };
    }
    // t() restituisce la chiave stessa se manca la traduzione.
    const chiave = `errore_${detail}`;
    return { codice: detail, messaggio: t(chiave) !== chiave ? t(chiave) : t('generic_error') };
}

// Applica la traduzione a tutta la pagina. Da richiamare all'avvio e a
// ogni cambio di lingua.
function applyTranslations() {
    document.querySelectorAll('[data-i18n]').forEach(el => {
        el.textContent = t(el.dataset.i18n);
    });
    // Attributo separato per i placeholder: non sono contenuto
    // dell'elemento e textContent non li raggiunge.
    document.querySelectorAll('[data-i18n-placeholder]').forEach(el => {
        el.placeholder = t(el.dataset.i18nPlaceholder);
    });
    document.documentElement.lang = currentLang;

    document.querySelectorAll('.lang-btn').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.lang === currentLang);
    });
}

function setLang(lang) {
    currentLang = lang;
    localStorage.setItem('lang', lang);
    applyTranslations();
    // I contenuti già generati a runtime (slot caricati, riepilogo
    // compilato) non hanno un attributo data-i18n da riapplicare: l'evento
    // avvisa app.js di ridisegnarli.
    document.dispatchEvent(new CustomEvent('langchange'));
}

document.addEventListener('DOMContentLoaded', applyTranslations);
