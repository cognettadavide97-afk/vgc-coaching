// Script della pagina pubblica: wizard di prenotazione in tre step, login
// via Discord (necessario per prenotare, decisione P3) e richiesta di
// pacchetti. Fino alla voce 86 anche la richiesta di consulenza gratuita.
// JavaScript senza framework né build step.
//
// Le funzioni t() e tf() vengono da i18n.js, caricato prima di questo
// file: ogni testo mostrato all'utente deve passare da lì.
//
// Principio valido per tutto il file: i controlli fatti qui servono a
// costruire un'interfaccia coerente, non a garantire correttezza. Il
// backend riverifica tutto, perché l'interfaccia è scavalcabile.

// ─── STATO GLOBALE ───────────────────────────────────────────
// Qui salviamo tutto quello che l'utente sceglie durante il flusso
const state = {
    selectedStart: null,     // inizio scelto: stringa ISO con il fuso, come arriva dal server
    // Default 1 ora, allineato al bottone "active" in index.html.
    //
    // Non è una preferenza estetica: la vista da 2 ore mostra soltanto gli
    // inizi delle sessioni lunghe, ogni 2 ore dall'inizio di ogni regola del
    // coach (le 15 e le 17 con una regola 15-19), quindi partendo da 2 ore
    // il visitatore vedrebbe una parte sola della disponibilità, senza
    // nessun indizio del perché. Un orario "insolito" -- le 16:00, per dire --
    // sembrerebbe non esistere.
    selectedHours: 1,        // durata scelta; il prezzo si legge dal listino (prezzoSessione)
    selectedService: 'vod_review', // tipo di servizio scelto
    profilo: null,              // il cliente da GET /users/me ({ id, nome, email, categoria, ... }); null senza login
    // I due pacchetti sono righe di GET /users/pacchetti-attivi, con tutti i
    // loro campi (id, user_id, nome, sessioni_totali, sessioni_usate,
    // sessioni_residue, durata_sessione_ore).
    pacchettoAttivo: null,      // il pacchetto della durata scelta, se il cliente ne ha uno
    pacchettoAltraDurata: null, // se nessuno ha la durata scelta, il primo degli altri, per l'avviso (voce 82j)
    pacchettoRichiestaTipo: null, // "intro"/"team"/"tour" scelto nella vetrina pacchetti
    pacchettoRichiestaNome: null  // nome leggibile dello stesso pacchetto, per il messaggio di riepilogo
};

// Etichette leggibili per servizio/stato prenotazione, prese dal
// dizionario multilingua invece che scritte qui a mano — così cambiano
// da sole quando l'utente cambia lingua (vedi setLang in i18n.js).
function getServiceLabel(servizio) {
    return t(`service_${servizio}`);
}

function getStatusLabel(stato) {
    return t(`status_${stato}`);
}

// ─── LISTINO ──────────────────────────────────────────────────
// Prezzi e nomi dei pacchetti arrivano da GET /listino/ (decisione P5,
// pezzo 5.2): l'unica copia vive in services/listino_service.py, e qui non
// ce n'è nessuna. Solo per mostrarli: l'importo di una prenotazione lo
// decide sempre il server.
//
// Gli elementi che li mostrano non hanno data-i18n: applyTranslations()
// ne sostituirebbe tutto il testo con il modello tradotto, cancellando il
// prezzo. Li ridisegna mostraListino(), all'avvio e a ogni cambio lingua.
let listino = null;

// Centesimi, come nel database, in euro con il simbolo davanti, come
// scritto finora sul sito; i decimali solo se ci sono (1950 → 19.50).
function formatEuro(centesimi) {
    const euro = centesimi / 100;
    return '€' + (Number.isInteger(euro) ? euro : euro.toFixed(2));
}

// "—" finché il listino non c'è: meglio un trattino di un "€NaN".
function prezzoSessione(ore) {
    const centesimi = listino ? listino.sessioni[String(ore)] : undefined;
    return centesimi === undefined ? '—' : formatEuro(centesimi);
}

function mostraListino() {
    document.querySelectorAll('.duration-btn').forEach(btn => {
        btn.textContent = tf(`duration_${btn.dataset.hours}h`, { price: prezzoSessione(btn.dataset.hours) });
    });
    if (!listino) return;
    document.querySelectorAll('.pacchetto-select-btn').forEach(btn => {
        const pacchetto = listino.pacchetti[btn.dataset.tipo];
        const card = btn.closest('.pacchetto-card');
        card.querySelector('h3').textContent = pacchetto.nome;
        card.querySelector('.pacchetto-dettagli').textContent = tf('pkg_details', {
            sessioni: pacchetto.sessioni_totali,
            ore: pacchetto.durata_sessione_ore
        });
        // Prezzo pieno barrato accanto a quello scontato. Con textContent e
        // un <s> creato a parte, non con innerHTML: nessun testo del server
        // viene mai interpretato come HTML.
        const pieno = document.createElement('s');
        pieno.textContent = formatEuro(pacchetto.prezzo_pieno_cents);
        card.querySelector('.pacchetto-prezzo').replaceChildren(pieno, ` ${formatEuro(pacchetto.prezzo_cents)}`);
    });
}

// Senza listino la conferma e i pacchetti restano disattivati (partono
// così in index.html): si prenoterebbe o si chiederebbe un pacchetto
// senza vederne il prezzo. Lo si dice, come per gli orari non caricati.
async function caricaListino() {
    mostraListino(); // i "—" nella lingua scelta, intanto che si aspetta
    try {
        const res = await fetch('/listino/');
        if (!res.ok) throw new Error('Price list not loaded');
        listino = await res.json();
    } catch (error) {
        document.querySelectorAll('.listino-errore').forEach(el => { el.style.display = 'block'; });
        return;
    }
    mostraListino();
    aggiornaRiepilogo();
    document.getElementById('btn-confirm').disabled = false;
    document.querySelectorAll('.pacchetto-select-btn').forEach(btn => { btn.disabled = false; });
}

// ─── LOGIN DISCORD (necessario per prenotare) ────────────────
// Dal pezzo 8.2 il wizard non offre più la prenotazione da ospite
// (decisione P3, voce 14): chi la faceva dichiarava un'email che nessuno
// verificava, e con l'email di un cliente si poteva prenotare a suo nome.
// Il login dà un'identità garantita da Discord.

// Il token di sessione non è accessibile da qui: vive in un cookie
// httpOnly impostato dal server, che il browser allega da solo alle
// richieste verso questa origine. Nessuno script può leggerlo, nemmeno
// questo.
//
// studentLoggedIn è quindi solo lo stato dedotto dalle risposte del
// server, usato per decidere cosa mostrare in pagina. Non è il token.
let studentLoggedIn = false;

function escapeHtmlPublic(str) {
    // Rende inerte il markup nei valori inseriti in pagina con innerHTML.
    // Necessaria perché i testi provengono da campi compilati dagli utenti.
    // Il div non viene mai inserito nel documento: serve solo a farsi
    // restituire dal browser la versione con le entità già sostituite.
    if (!str) return '';
    const div = document.createElement('div');
    div.textContent = str;
    return div.innerHTML;
}

// leggiErrore(res), che traduce gli errori del server, sta in i18n.js:
// la usa anche la pagina recensione (pezzo 6.3).

async function initDiscordLogin() {
    // Il ritorno dal login Discord non passa più da un parametro nell'URL:
    // il cookie è già stato impostato dal server. Resta da gestire il solo
    // caso di errore.
    const urlParams = new URLSearchParams(window.location.search);
    const erroreDiscord = urlParams.get('discord_error');

    if (erroreDiscord) {
        window.history.replaceState({}, '', window.location.pathname);
        // Quando il cliente può rimediare da solo (email assente o non
        // verificata su Discord, email già di un altro cliente dalla voce
        // 86c) il server manda un codice con la sua traduzione; "1", o un valore sconosciuto, è l'errore generico
        // (pezzo 8.1). t() restituisce la chiave stessa se manca la traduzione.
        const chiave = `errore_${erroreDiscord}`;
        alert(t(chiave) !== chiave ? t(chiave) : t('discord_login_failed'));
    }

    // Il cookie non è leggibile da JavaScript, quindi lo stato di login si
    // deduce dall'esito della richiesta: un 401 fa mostrare il pulsante.
    await loadStudentProfile();
}

function showLoginButton() {
    document.getElementById('discord-login-bar').innerHTML = `
        <a href="/auth/discord/login" class="discord-login-btn">
            ${t('discord_login_btn')}
        </a>
    `;
    aggiornaPulsanteContinua();
}

// Il pulsante del passo 1 dice cosa succede al clic: senza login si passa
// da Discord. Ha anche data-i18n="continue_btn", per il testo prima che si
// sappia se c'è un login: applyTranslations() lo rimette a "Continua" a ogni
// cambio lingua, e il gestore di 'langchange' in fondo al file lo ricorregge.
// È il punto raggiunto in entrambi gli stati di login, quindi aggiorna anche
// il form del pacchetto, che ha lo stesso problema.
function aggiornaPulsanteContinua() {
    document.getElementById('btn-to-step2').textContent =
        t(studentLoggedIn ? 'continue_btn' : 'continue_login_btn');
    aggiornaFormPacchetto();
}

// Dalla voce 82a chiedere un pacchetto richiede il login: senza, il bottone
// dice che si passa da Discord e il messaggio resta nascosto, perché il
// redirect al login lo perderebbe.
function aggiornaFormPacchetto() {
    document.getElementById('btn-invia-pacchetto').textContent =
        t(studentLoggedIn ? 'pkg_request_submit' : 'pkg_request_login_btn');
    document.getElementById('pacchetto-messaggio').closest('.form-group').style.display =
        studentLoggedIn ? '' : 'none';
}

// La scelta fatta prima di andare su Discord, per ritrovarla al ritorno:
// il login riporta su "/", cioè a una pagina nuova, con lo stato vuoto.
// sessionStorage vive quanto la scheda, e ripristinaScelta lo svuota al
// primo tentativo: una scelta vecchia non ricompare in una visita successiva.
const CHIAVE_SCELTA = 'prenotazione_in_corso';

function vaiAlLogin() {
    const scelta = {
        inizio: state.selectedStart,
        ore: state.selectedHours,
        servizio: state.selectedService,
        // Vuoti se si arriva dal passo 1; compilati se la sessione è
        // scaduta alla conferma, e allora non si devono riscrivere.
        nome: document.getElementById('nome').value,
        categoria: document.getElementById('categoria').value,
        note: document.getElementById('note').value,
        vod: document.getElementById('vod-link').value,
        replay: document.getElementById('replay-code').value
    };
    // Senza sessionStorage (navigazione privata di alcuni browser) il login
    // funziona lo stesso: si perde solo la scelta.
    try {
        sessionStorage.setItem(CHIAVE_SCELTA, JSON.stringify(scelta));
    } catch (error) { /* la scelta si perde, il login no */ }
    window.location.href = '/auth/discord/login';
}

// Al ritorno da Discord: rimette la scelta e porta al passo 2. Va chiamata
// quando sono arrivati sia gli orari sia il profilo (vedi l'avvio in fondo):
// prima, un cliente con il login sembrerebbe senza, e l'orario scelto
// sembrerebbe non esserci più.
function ripristinaScelta(orariCaricati) {
    let scelta = null;
    try {
        scelta = JSON.parse(sessionStorage.getItem(CHIAVE_SCELTA));
        sessionStorage.removeItem(CHIAVE_SCELTA);
    } catch (error) {
        return;
    }
    // Login rifiutato o annullato: il cliente riparte dal passo 1, con
    // l'avviso di initDiscordLogin. Orari non caricati: l'errore è già a
    // schermo, e dire "orario non più disponibile" sarebbe falso.
    if (!scelta || !studentLoggedIn || !orariCaricati) return;

    // Durata e servizio solo fra quelli che la pagina offre: il valore
    // salvato è un testo qualsiasi, e non entra in un selettore CSS.
    const pulsanteDurata = Array.from(document.querySelectorAll('.duration-btn'))
        .find(btn => btn.dataset.hours === String(scelta.ore));
    const pulsanteServizio = Array.from(document.querySelectorAll('.service-btn'))
        .find(btn => btn.dataset.service === scelta.servizio);
    if (pulsanteDurata) {
        document.querySelectorAll('.duration-btn').forEach(b => b.classList.remove('active'));
        pulsanteDurata.classList.add('active');
        state.selectedHours = parseInt(pulsanteDurata.dataset.hours);
    }
    if (pulsanteServizio) {
        document.querySelectorAll('.service-btn').forEach(b => b.classList.remove('active'));
        pulsanteServizio.classList.add('active');
        state.selectedService = pulsanteServizio.dataset.service;
    }
    renderSlots();

    // I campi del passo 2 scritti prima di una sessione scaduta: vuoti,
    // lasciano quelli del profilo.
    if (scelta.nome) document.getElementById('nome').value = scelta.nome;
    if (scelta.categoria) document.getElementById('categoria').value = scelta.categoria;
    document.getElementById('note').value = scelta.note || '';
    document.getElementById('vod-link').value = scelta.vod || '';
    document.getElementById('replay-code').value = scelta.replay || '';

    const card = Array.from(document.querySelectorAll('.slot-card'))
        .find(c => c.dataset.start === scelta.inizio);
    if (!card) {
        // Preso da un altro cliente, o già iniziato, mentre si era su Discord.
        alert(t('choice_no_longer_available'));
        return;
    }
    selectSlot(scelta.inizio, card);
    showStep('step-2');
}

async function loadStudentProfile() {
    try {
        // Le due richieste partono insieme: usano lo stesso cookie e non
        // dipendono l'una dall'altra, quindi attenderle in sequenza
        // raddoppierebbe l'attesa a ogni caricamento per un utente loggato.
        // loadBookingHistory gestisce già i propri errori.
        const prenotazioniPromise = loadBookingHistory();

        // Nessun header da allegare qui: se esiste un cookie di sessione
        // valido, il browser lo manda da solo (stessa origine della
        // pagina) — vedi il commento su studentLoggedIn in cima al file.
        const res = await fetch('/users/me');

        if (!res.ok) {
            // nessun cookie valido (mai loggato, oppure token scaduto):
            // torna al bottone di login
            studentLoggedIn = false;
            showLoginButton();
            return;
        }

        studentLoggedIn = true;
        aggiornaPulsanteContinua();

        const profilo = await res.json();
        // Il form si compila solo al primo caricamento: questa funzione
        // gira di nuovo a ogni cambio lingua, e riscriverebbe il nome che il
        // cliente ha appena corretto nel passo 2.
        const primoCaricamento = !state.profilo;
        state.profilo = profilo;

        if (primoCaricamento) {
            // Nome modificabile: per chi è nato dal login è lo username
            // Discord, e finisce nell'evento del calendario e nelle email.
            // Email in sola lettura: è quella dell'account Discord, a cui
            // arrivano le conferme. La categoria vuota resta vuota ("—"),
            // invece di diventare la prima della lista senza che il cliente
            // l'abbia scelta.
            document.getElementById('nome').value = profilo.nome || '';
            document.getElementById('email').value = profilo.email || '';
            document.getElementById('categoria').value = profilo.categoria || '';
        }

        const prenotazioni = await prenotazioniPromise;

        document.getElementById('discord-login-bar').innerHTML = `
            <div class="login-bar-content">
                <span>👋 ${t('welcome_back')} <strong>${escapeHtmlPublic(profilo.nome)}</strong>!</span>
                ${prenotazioni === null ? `<span>${t('bookings_load_failed')}</span>` : ''}
                ${prenotazioni && prenotazioni.length > 0 ? `
                    <button class="link-btn" onclick="toggleBookingHistory()">
                        ${t('your_bookings')} (${prenotazioni.length})
                    </button>
                ` : ''}
                <button class="link-btn" onclick="logoutStudent()">${t('log_out')}</button>
            </div>
            <div id="storico-prenotazioni" style="display:none"></div>
        `;

        if (prenotazioni && prenotazioni.length > 0) {
            renderBookingHistory(prenotazioni);
        }
    } catch (error) {
        console.error('Errore caricamento profilo Discord:', error);
        studentLoggedIn = false;
        showLoginButton();
    }
}

// null, non [], se le prenotazioni non arrivano: una lista vuota direbbe
// "nessuna prenotazione" e farebbe sparire i pulsanti "Cancella" senza un
// perché (voce 25). Chi la usa mostra bookings_load_failed al suo posto.
async function loadBookingHistory() {
    try {
        const res = await fetch('/users/me/prenotazioni');
        if (!res.ok) return null;
        return await res.json();
    } catch (error) {
        return null;
    }
}

function renderBookingHistory(prenotazioni) {
    const container = document.getElementById('storico-prenotazioni');
    if (!container) return;
    if (prenotazioni === null) {
        container.innerHTML = `<p>${t('bookings_load_failed')}</p>`;
        return;
    }

    // Il pulsante compare solo per le prenotazioni ancora annullabili. Il
    // backend rifà comunque il controllo: qui decide solo cosa mostrare.
    const ora = Date.now();

    container.innerHTML = `
        <ul class="storico-lista">
            ${prenotazioni.map(p => {
                const cancellabile = p.stato === 'confirmed' && new Date(p.start_time_iso).getTime() > ora;
                return `
                <li>
                    ${getServiceLabel(p.servizio)} — ${formatDate(p.start_time_iso)} ${t('at_time_connector')} ${formatTime(p.start_time_iso)} (${formatOffset(p.start_time_iso)})
                    <span class="storico-stato storico-stato-${p.stato}">${getStatusLabel(p.stato)}</span>
                    ${cancellabile ? `
                        <button class="link-btn storico-cancella" onclick="cancellaPrenotazione(${p.id})">
                            ${t('cancel_booking')}
                        </button>
                    ` : ''}
                </li>
            `;
            }).join('')}
        </ul>
    `;
}

async function cancellaPrenotazione(bookingId) {
    // Conferma esplicita: l'azione libera l'ora ed elimina l'evento sul
    // calendario, e non è reversibile.
    if (!confirm(t('confirm_cancel_booking'))) return;

    try {
        const res = await fetch(`/bookings/${bookingId}/cancella`, {
            method: 'PATCH'
        });
        if (!res.ok) {
            alert((await leggiErrore(res)).messaggio);
            return;
        }
        // Ricarica sia lo storico (mostra "cancelled" al posto del bottone)
        // sia gli orari dello step 1 (quello appena liberato torna prenotabile).
        const prenotazioni = await loadBookingHistory();
        renderBookingHistory(prenotazioni);
        loadSlots();
    } catch (error) {
        alert(t('generic_error'));
    }
}

function toggleBookingHistory() {
    const container = document.getElementById('storico-prenotazioni');
    if (container) {
        container.style.display = container.style.display === 'none' ? 'block' : 'none';
    }
}

async function logoutStudent() {
    // Un cookie httpOnly non è cancellabile lato client: il logout richiede
    // una chiamata al server.
    try {
        await fetch('/auth/discord/logout', { method: 'POST' });
    } catch (error) {
        console.error('Errore durante il logout:', error);
    }
    studentLoggedIn = false;
    showLoginButton();
    // Senza login non si prenota: si torna al passo 1, e i dati del
    // profilo spariscono dal form (su un computer condiviso li vedrebbe il
    // prossimo).
    state.profilo = null;
    ['nome', 'email', 'categoria', 'pacchetto-messaggio'].forEach(id => { document.getElementById(id).value = ''; });
    // Anche la scelta riparte da zero, con gli orari ricaricati: dopo una
    // prenotazione appena fatta, l'orario preso resterebbe selezionato.
    state.selectedStart = null;
    document.getElementById('btn-to-step2').disabled = true;
    showStep('step-1');
    loadSlots();
}

// ─── UTILITÀ ─────────────────────────────────────────────────
// Formatta una data ISO in formato leggibile, nella lingua corrente
function formatDate(isoString) {
    // isoString arriva con l'offset UTC esplicito, quindi rappresenta un
    // istante preciso e non un orario ambiguo.
    const date = new Date(isoString);
    // Senza timezone esplicita il browser usa quella del dispositivo: è
    // così che un utente all'estero vede l'orario corretto per sé. Il
    // locale controlla solo la lingua del formato.
    const locale = currentLang === 'it' ? 'it-IT' : 'en-GB';
    return date.toLocaleDateString(locale, {
        weekday: 'long',
        day: 'numeric',
        month: 'long',
        year: 'numeric'
    });
}

function formatTime(isoString) {
    const date = new Date(isoString);
    const locale = currentLang === 'it' ? 'it-IT' : 'en-GB';
    return date.toLocaleTimeString(locale, {
        hour: '2-digit',
        minute: '2-digit'
    });
}

// L'offset UTC del dispositivo in quella data: "UTC+1", "UTC-5", "UTC+5:30".
// Sta accanto all'ora nel riepilogo e nello storico (P11, voce 64): le email
// scrivono l'ora italiana con il suo offset, "15:00 (UTC+1)", e con l'offset
// anche qui il cliente riconosce in "14:00 (UTC+0)" lo stesso istante. Si
// calcola sulla data della sessione e non su oggi, perché l'ora legale
// cambia in date diverse da un paese all'altro.
function formatOffset(isoString) {
    // getTimezoneOffset dà i minuti da aggiungere all'ora locale per avere
    // l'UTC, cioè l'offset con il segno opposto: -60 a Roma d'inverno.
    const minuti = -new Date(isoString).getTimezoneOffset();
    const segno = minuti < 0 ? '-' : '+';
    const ore = Math.floor(Math.abs(minuti) / 60);
    const resto = Math.abs(minuti) % 60;
    return `UTC${segno}${ore}${resto ? ':' + String(resto).padStart(2, '0') : ''}`;
}

// Naviga tra gli step
function showStep(stepId) {

    // nasconde tutti gli step
    document.querySelectorAll('.step-content').forEach(s => s.classList.remove('active'));
    document.querySelectorAll('.step').forEach(s => s.classList.remove('active'));

    // mostra lo step richiesto
    document.getElementById(stepId).classList.add('active');

    // aggiorna la barra degli step
    const stepNumber = stepId.replace('step-', '');
    if (!isNaN(stepNumber)) {
        document.getElementById(`step-indicator-${stepNumber}`)?.classList.add('active');
        // marca i precedenti come completati
        for (let i = 1; i < parseInt(stepNumber); i++) {
            document.getElementById(`step-indicator-${i}`)?.classList.add('completed');
        }
    }

    // scrolla in cima
    window.scrollTo({ top: 0, behavior: 'smooth' });
}

// ─── STEP 1: CARICA GLI ORARI ─────────────────────────────────
// Il server calcola gli inizi liberi per ciascuna durata (GET
// /disponibilita/, decisione P9): regole del coach, blocchi, prenotazioni e
// impegni del suo calendario Google. Qui si mostra solo la lista della
// durata scelta, senza ricalcolare nulla; alla prenotazione il server
// riverifica comunque l'orario, perché l'interfaccia è scavalcabile.
let orariDisponibili = { "1": [], "2": [] };

async function loadSlots() {
    try {
        const response = await fetch('/disponibilita/');
        // 503 quando Google non risponde: nel dubbio il server non offre
        // orari. Trattarlo come una lista vuota direbbe "nessun orario
        // disponibile", che non è vero: è un errore, e lo si dice.
        if (!response.ok) throw new Error('Availability not loaded');
        orariDisponibili = await response.json();
        renderSlots();
        return true;
    } catch (error) {
        document.getElementById('slots-container').innerHTML =
            `<p class="loading">${t('error_loading_slots')}</p>`;
        return false;
    }
}

function renderSlots() {
    const container = document.getElementById('slots-container');

    // Le sessioni da 2 ore hanno una lista loro: non sono "due ore da 1
    // libere di fila", perché partono solo ogni 2 ore dall'inizio della
    // regola. Le sceglie il server; qui non si combina niente.
    const inizi = orariDisponibili[String(state.selectedHours)] || [];

    if (inizi.length === 0) {
        container.innerHTML = `<p class="loading">${t('no_slots')}</p>`;
        return;
    }

    container.innerHTML = inizi.map(inizio => `
        <button type="button" class="slot-card" data-start="${inizio}" onclick="selectSlot('${inizio}', this)">
            <div class="slot-date">${formatDate(inizio)}</div>
            <div class="slot-time">${formatTime(inizio)}</div>
        </button>
    `).join('');
    // L'attributo onclick riceve solo una stringa ISO generata dal backend:
    // nessun dato compilato dall'utente entra qui. data-start serve a
    // ritrovare la card al ritorno da Discord (ripristinaScelta).
}

// Quando l'utente clicca un orario, o quando ripristinaScelta lo rimette.
// La card arriva come parametro e non da `event`, che esiste solo durante
// un clic.
function selectSlot(startTime, card) {
    state.selectedStart = startTime;

    // rimuove la selezione precedente
    document.querySelectorAll('.slot-card').forEach(c => c.classList.remove('selected'));

    card.classList.add('selected');

    // abilita il pulsante continua
    document.getElementById('btn-to-step2').disabled = false;
}

// Gestione bottoni servizio
document.querySelectorAll('.service-btn').forEach(btn => {
    btn.addEventListener('click', () => {
        document.querySelectorAll('.service-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        state.selectedService = btn.dataset.service;
    });
});

// Gestione bottoni durata
document.querySelectorAll('.duration-btn').forEach(btn => {
    btn.addEventListener('click', () => {
        document.querySelectorAll('.duration-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        state.selectedHours = parseInt(btn.dataset.hours);

        // cambiando durata, gli orari mostrati cambiano: la selezione
        // precedente potrebbe non essere più valida/visibile
        state.selectedStart = null;
        document.getElementById('btn-to-step2').disabled = true;
        renderSlots();
    });
});

// Pulsante continua step 1 → step 2, passando da Discord se manca il login.
document.getElementById('btn-to-step2').addEventListener('click', async () => {
    // Il profilo arriva insieme agli orari: senza aspettarlo, chi ha già il
    // login ma clicca prima della risposta verrebbe mandato su Discord per
    // niente.
    await avvio;
    if (!studentLoggedIn) {
        vaiAlLogin();
        return;
    }
    showStep('step-2');
});

// ─── STEP 2: FORM DATI ────────────────────────────────────────
document.getElementById('btn-back-1').addEventListener('click', () => {
    showStep('step-1');
});

// Aggiorna la riga del totale nel riepilogo, tenendo conto del checkbox
// "usa pacchetto" (se presente e selezionato, la sessione è gratis).
function aggiornaPrezzoRiepilogo() {
    const checkbox = document.getElementById('usa-pacchetto');
    const usaPacchetto = checkbox && checkbox.checked;
    document.getElementById('summary-price').textContent = usaPacchetto ? t('free_package') : prezzoSessione(state.selectedHours);
}

// Scrive i testi del riepilogo che dipendono dal pacchetto: l'etichetta del
// checkbox e l'avviso per la durata diversa. Contengono nome e numeri, quindi
// non hanno data-i18n: li scrive questa funzione, chiamata da
// controllaPacchettoAttivo e, al cambio lingua, dal gestore di 'langchange'.
// Fino all'82j-2 l'etichetta restava nella lingua di prima fino al successivo
// ingresso nel riepilogo.
function scriviTestiPacchetto() {
    if (state.pacchettoAttivo) {
        document.getElementById('pacchetto-attivo-testo').textContent = tf('use_package_session', {
            name: state.pacchettoAttivo.nome,
            used: state.pacchettoAttivo.sessioni_residue,
            total: state.pacchettoAttivo.sessioni_totali
        });
    }
    if (state.pacchettoAltraDurata) {
        const ore = state.pacchettoAltraDurata.durata_sessione_ore;
        document.getElementById('pacchetto-altra-durata').textContent = tf('package_other_duration', {
            name: state.pacchettoAltraDurata.nome,
            duration: `${ore} ${ore > 1 ? t('unit_hours') : t('unit_hour')}`
        });
    }
}

// Mostra il checkbox "usa pacchetto" se lo studente ha un pacchetto
// compatibile con la durata scelta. Da chiamare solo a login effettuato:
// l'endpoint identifica l'utente dal cookie e non accetta più un'email
// come parametro.
//
// Quando compare, il checkbox parte spuntato (voce 82j): chi ha scelto la
// durata del suo pacchetto quasi sempre vuole usarlo, e fino all'82j chi
// non lo spuntava pagava a prezzo pieno una sessione già pagata. L'errore
// opposto, un credito usato da chi voleva pagare, il cliente lo rimedia da
// solo finché la sessione non inizia: la cancella, il credito torna (P7) e
// riprenota senza spunta. La spunta torna a ogni ingresso nel riepilogo,
// anche se il cliente l'aveva tolta prima di tornare indietro: ricordarla
// vorrebbe stato in più per un caso raro, e il totale "Gratis" e la casella
// spuntata si vedono appena sopra il bottone di conferma.
async function controllaPacchettoAttivo() {
    const box = document.getElementById('pacchetto-attivo-box');
    const checkbox = document.getElementById('usa-pacchetto');
    const avviso = document.getElementById('pacchetti-verifica-fallita');
    const altraDurata = document.getElementById('pacchetto-altra-durata');
    // L'azzeramento serve anche con la spunta automatica: il totale
    // (aggiornaPrezzoRiepilogo) guarda solo il checkbox, quindi una spunta
    // rimasta da un ingresso precedente, senza un pacchetto compatibile,
    // mostrerebbe "Gratis" su una prenotazione che parte a prezzo pieno.
    state.pacchettoAttivo = null;
    state.pacchettoAltraDurata = null;
    checkbox.checked = false;
    box.style.display = 'none';
    avviso.style.display = 'none';
    altraDurata.style.display = 'none';

    try {
        const res = await fetch('/users/pacchetti-attivi');
        if (!res.ok) throw new Error('Packages not checked');
        const pacchetti = await res.json();
        const compatibile = pacchetti.find(p => p.durata_sessione_ore === state.selectedHours);
        if (!compatibile) {
            // Pacchetti ci sono, ma di un'altra durata: lo si dice (voce 82j),
            // invece di lasciar pagare a prezzo pieno senza saperlo chi con
            // l'altra durata avrebbe la sessione già pagata. Non blocca: chi
            // vuole davvero questa durata conferma. Con più pacchetti si nomina
            // il primo, e oggi hanno tutti la stessa durata.
            if (pacchetti.length > 0) {
                state.pacchettoAltraDurata = pacchetti[0];
                scriviTestiPacchetto();
                altraDurata.style.display = 'block';
            }
            return;
        }

        state.pacchettoAttivo = compatibile;
        scriviTestiPacchetto();
        // Senza evento 'change': il totale lo riscrive aggiornaRiepilogo, che
        // il 'Continua' del passo 2 chiama subito dopo questa funzione.
        checkbox.checked = true;
        box.style.display = 'block';
    } catch (error) {
        // Non si sa se lo studente ha un pacchetto: lo si dice, invece di
        // concludere "nessuno" e lasciarlo pagare a prezzo pieno senza
        // saperlo (voce 25). La prenotazione resta possibile.
        avviso.style.display = 'block';
    }
}

document.getElementById('usa-pacchetto').addEventListener('change', aggiornaPrezzoRiepilogo);

// Richiamata anche al cambio lingua, quando lo step 3 è già visibile.
function aggiornaRiepilogo() {
    if (!state.selectedStart) return;
    const nome = document.getElementById('nome').value.trim();
    const email = document.getElementById('email').value.trim();

    document.getElementById('summary-slot').textContent =
        `${formatDate(state.selectedStart)} ${t('at_time_connector')} ${formatTime(state.selectedStart)} (${formatOffset(state.selectedStart)})`;
    document.getElementById('summary-service').textContent = getServiceLabel(state.selectedService);
    document.getElementById('summary-duration').textContent =
        `${state.selectedHours} ${state.selectedHours > 1 ? t('unit_hours') : t('unit_hour')}`;
    document.getElementById('summary-nome').textContent = nome;
    document.getElementById('summary-email').textContent = email;
    aggiornaPrezzoRiepilogo();
}

document.getElementById('btn-to-step3').addEventListener('click', async () => {
    // validazione base: l'email viene dal profilo, il nome lo scrive il cliente
    if (!document.getElementById('nome').value.trim()) {
        alert(t('name_required'));
        return;
    }

    // Al passo 2 si arriva solo con il login (dal pezzo 8.2), e i pacchetti
    // si leggono con l'identità del cookie: nessun ospite da escludere.
    await controllaPacchettoAttivo();
    aggiornaRiepilogo();

    showStep('step-3');
});

// ─── STEP 3: CONFERMA ─────────────────────────────────────────
document.getElementById('btn-back-2').addEventListener('click', () => {
    showStep('step-2');
});

document.getElementById('btn-confirm').addEventListener('click', async () => {
    const btn = document.getElementById('btn-confirm');
    btn.disabled = true;
    btn.textContent = t('sending');
        // Disabilita il pulsante per evitare un doppio invio.

    // Qualsiasi errore riabilita il pulsante e mostra un messaggio, invece
    // di lasciare l'utente bloccato sullo stato di invio.
    const riprova = messaggio => {
        alert(messaggio);
        btn.disabled = false;
        btn.textContent = t('confirm_booking');
    };

    // Il logout riporta al passo 1, quindi qui il profilo c'è; se mancasse,
    // senza login non si prenota (pulsante rimesso com'era: vedi sotto).
    if (!state.profilo) {
        btn.disabled = false;
        btn.textContent = t('confirm_booking');
        return vaiAlLogin();
    }

    try {
        // La spunta la mette il sito quando c'è un pacchetto della durata
        // scelta (voce 82j), e il cliente la lascia o la toglie: è la sua
        // intenzione, non un permesso. Proprietà e capienza del pacchetto
        // sono riverificate dal server.
        const checkboxPacchetto = document.getElementById('usa-pacchetto');
        const packageId = (checkboxPacchetto.checked && state.pacchettoAttivo) ? state.pacchettoAttivo.id : null;

        // Nessun header di autenticazione: il cookie di sessione viaggia da
        // solo, ed è da lì che il server prende l'identità del cliente.
        // Fino al pezzo 8.2 qui c'era prima un POST /users/, che restituiva
        // il numero di un cliente a chiunque ne conoscesse l'email (voce 14).
        const bookingResponse = await fetch('/bookings/', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                // Chi prenota non si scrive qui: è il cliente del cookie
                // (pezzo 8.3). Fino ad allora c'erano anche numero ed email
                // del profilo, che il server di prima richiedeva. Nome e
                // categoria il server li salva sul profilo.
                nome: document.getElementById('nome').value.trim(),
                categoria: document.getElementById('categoria').value || null,
                start_time: state.selectedStart,
                duration_hours: state.selectedHours,
                service_type: state.selectedService,
                note_cliente: document.getElementById('note').value.trim(),
                vod_link: document.getElementById('vod-link').value.trim(),
                replay_code: document.getElementById('replay-code').value.trim(),
                package_id: packageId
            })
        });

        if (!bookingResponse.ok) {
            const { codice, messaggio } = await leggiErrore(bookingResponse);
            // Sessione scaduta mentre si compilava il form (il cookie dura 8
            // ore): la barra in alto direbbe ancora "Bentornato", e riprovare
            // non servirebbe. Dopo l'avviso si rifà il login, e al ritorno la
            // scelta e i campi del passo 2 sono ancora lì (vaiAlLogin).
            if (codice === 'login_richiesto') {
                alert(messaggio);
                // Il pulsante torna com'era: tornando indietro da Discord il
                // browser può mostrare questa pagina dalla sua cache, senza
                // ricaricarla, e resterebbe fermo su "Invio in corso…".
                btn.disabled = false;
                btn.textContent = t('confirm_booking');
                vaiAlLogin();
                return;
            }
            riprova(messaggio);
            // Orario preso da un altro cliente nel frattempo, o già iniziato:
            // riprovarlo non serve (prima il sito diceva solo "Riprova").
            // Si torna agli orari, ricaricati, per sceglierne un altro.
            if (codice === 'orario_non_disponibile' || codice === 'orario_passato') {
                state.selectedStart = null;
                document.getElementById('btn-to-step2').disabled = true;
                showStep('step-1');
                loadSlots();
            }
            return;
        }

        // successo
        showStep('step-success');

    } catch (error) {
        riprova(t('generic_error')); // il server non ha risposto
    }
});

// ─── SELEZIONE PACCHETTO ───────────────────────────────────────
// I pulsanti delle card aprono un unico form condiviso, ricordando quale
// pacchetto è stato scelto. Non attiva nulla: invia una richiesta che il
// coach evade dopo il pagamento. Serve il login (voce 82a). Fino alla voce
// 86 c'era qui sopra anche la consulenza gratuita, l'unico modulo senza
// login: se un giorno torna, va registrata con un controllo sull'elemento,
// perché un getElementById nullo a questo livello ferma tutto lo script
// che segue (pacchetti, lingua, avvio).
document.querySelectorAll('.pacchetto-select-btn').forEach(btn => {
    btn.addEventListener('click', () => {
        state.pacchettoRichiestaTipo = btn.dataset.tipo;
        // Il bottone si attiva solo quando il listino è arrivato (caricaListino).
        state.pacchettoRichiestaNome = listino.pacchetti[btn.dataset.tipo].nome;

        document.getElementById('pacchetto-selezionato-nome').textContent = state.pacchettoRichiestaNome;
        const form = document.getElementById('pacchetto-form');
        form.style.display = 'block';
        document.getElementById('pacchetto-esito').textContent = '';
        form.scrollIntoView({ behavior: 'smooth', block: 'center' });
    });
});

document.getElementById('btn-invia-pacchetto').addEventListener('click', async () => {
    const btn = document.getElementById('btn-invia-pacchetto');
    const esito = document.getElementById('pacchetto-esito');

    // Disattivato prima dell'attesa: un doppio clic mentre il profilo arriva
    // farebbe partire due richieste. Dall'82b-4 la seconda, se arriva dopo
    // la prima, riceve un 409; due davvero simultanee farebbero due righe
    // nella sezione Richieste, due email e due messaggi al coach.
    btn.disabled = true;

    // Come il "Continua" del passo 1: senza aspettare il profilo, chi ha già
    // il login verrebbe mandato su Discord per niente. Non vaiAlLogin(): la
    // scelta che salva è quella della prenotazione, e al ritorno
    // ripristinaScelta segnalerebbe un orario "non più disponibile". Al
    // ritorno da Discord il pacchetto si riseleziona dalla card: ricordarlo
    // chiederebbe un secondo ripristino, che aspetti anche il listino.
    await avvio;
    if (!studentLoggedIn) {
        btn.disabled = false;
        window.location.href = '/auth/discord/login';
        return;
    }

    btn.textContent = t('sending');

    try {
        const res = await fetch('/pacchetti-richieste/', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            // Nome, email e tag li prende il server dall'account (voce 82a).
            body: JSON.stringify({
                tipo: state.pacchettoRichiestaTipo,
                messaggio: document.getElementById('pacchetto-messaggio').value.trim()
            })
        });

        if (!res.ok) {
            // Un testo troppo lungo (422), troppe richieste (429) o un
            // pacchetto già richiesto e in attesa (409, voce 82b-4) hanno il
            // loro messaggio: "Riprova" non basterebbe a risolverle. Una
            // sessione scaduta nel frattempo riporta il form allo stato senza
            // login, con il bottone che porta su Discord.
            const { codice, messaggio } = await leggiErrore(res);
            if (codice === 'login_richiesto') {
                studentLoggedIn = false;
                showLoginButton();
            }
            esito.textContent = messaggio;
            return;
        }

        // Non un generico "ti contatteremo a breve" (era il request_sent della
        // call gratuita, tolta nella voce 86): il pacchetto lo attiva il coach
        // dopo il pagamento, e il cliente deve saperlo prima di prenotare
        // (voce 80).
        esito.textContent = t('pkg_request_sent');
        document.getElementById('pacchetto-form').querySelectorAll('input, textarea').forEach(el => el.value = '');
    } catch (error) {
        esito.textContent = t('generic_error');
    } finally {
        btn.disabled = false;
        aggiornaFormPacchetto();
    }
});

// ─── CAMBIO LINGUA ─────────────────────────────────────────────
// i18n.js ritraduce da solo gli elementi con data-i18n. Qui si
// ridisegnano i contenuti generati da questo file, che non ne hanno.
document.addEventListener('langchange', () => {
    mostraListino();
    renderSlots();
    aggiornaRiepilogo();
    // Etichetta del checkbox del pacchetto e avviso per la durata diversa.
    scriviTestiPacchetto();
    // La barra di login è costruita interamente qui: senza attributi
    // data-i18n va ricostruita a mano in entrambi gli stati.
    if (studentLoggedIn) {
        loadStudentProfile();
    } else {
        showLoginButton();
    }
});

// ─── AVVIO ────────────────────────────────────────────────────
// Orari e profilo partono insieme; il clic su "Continua" e il ripristino
// della scelta al ritorno da Discord aspettano tutti e due (pezzo 8.2).
let avvio = null;

document.addEventListener('DOMContentLoaded', () => {
    caricaListino();
    avvio = Promise.all([loadSlots(), initDiscordLogin()]);
    avvio.then(([orariCaricati]) => ripristinaScelta(orariCaricati));
});
