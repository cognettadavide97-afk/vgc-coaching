// Script del pannello di amministrazione: dashboard, analytics,
// prenotazioni, clienti, disponibilità, richieste di pacchetto, pacchetti e
// recensioni.
//
// È il file più grande del frontend perché il pannello copre molte aree.
// Ogni sezione segue lo stesso schema: una funzione caricaX() che
// interroga l'API, costruisce l'HTML e lo inserisce nel contenitore.

// ─── TOKEN ───────────────────────────────────────────────────
// Il token vive solo in memoria: si perde ricaricando la pagina e il coach
// deve rifare il login. È deliberato — dà accesso ai dati di tutti i
// clienti e non merita la comodità di una sessione persistente.
let token = null;

// ─── PAGINAZIONE (helper condiviso da prenotazioni/clienti) ─
// tiene traccia della pagina corrente di ciascuna lista, cosi le azioni
// (nota, cambio stato, elimina...) possono ricaricare la stessa pagina
// invece di riportare sempre l'admin a pagina 1
const paginaCorrente = { prenotazioni: 1, clienti: 1, richieste: 1 };

// ─── AZIONI SU RIGHE (delegazione eventi, al posto di onclick inline) ─
// PERCHÉ esiste questo blocco: prima i bottoni "Note/Pacchetto/Elimina"
// dei clienti e "Nota" delle prenotazioni venivano generati interpolando
// dati del PUBBLICO (il nome del cliente, inserito nel form senza login)
// dentro un attributo onclick="funzione(id, 'NOME')". escapeHtml() non
// protegge l'apice singolo né il backslash — e proprio quei caratteri
// chiudono la stringa dentro l'onclick: un nome tipo  ');codice;//  faceva
// eseguire codice arbitrario nel browser del coach al click (XSS). Il
// .replace(/'/g, "\\'") che doveva difendere usava un escaping in stile
// JavaScript, che dentro un attributo HTML non ha alcun effetto.
//
// La cura NON è "escapare meglio", è NON mescolare più dato e codice: il
// bottone porta solo l'id (un numero, non iniettabile) in un attributo
// data-*, e un unico gestore agganciato al contenitore con addEventListener
// ("delegazione") legge quell'id, ritrova l'oggetto completo in una cache
// per-id, e chiama la funzione giusta. Il nome del cliente non entra più in
// nessun attributo né in nessuna stringa di codice.
//
// La cache viene riscritta a ogni caricamento pagina (indicizzata per id);
// le funzioni chiamate ricevono il nome via JavaScript normale (mai via
// HTML), e dove lo mostrano in un modale lo passano comunque da escapeHtml
// (contesto "contenuto", lì escapeHtml è la difesa giusta).
let clientiPerId = {};
let prenotazioniPerId = {};
let richiestePerId = {};
let pacchettiPerId = {};

function agganciaDelegato(container, gestore) {
    // Aggancia il gestore UNA VOLTA SOLA per contenitore: il listener sta
    // sul contenitore (che resta lo stesso), non sui bottoni (ricreati a
    // ogni innerHTML), quindi sopravvive ai re-render e non si duplica. Il
    // flag data-delegato evita di riagganciarlo a ogni caricaX().
    if (!container || container.dataset.delegato) return;
    container.addEventListener('click', gestore);
    container.dataset.delegato = '1';
}

function gestisciAzioneCliente(e) {
    const btn = e.target.closest('button[data-azione]');
    if (!btn) return;
    const id = Number(btn.dataset.id);
    const cliente = clientiPerId[id];
    if (!cliente) return;
    if (btn.dataset.azione === 'note') apriNoteCliente(id, cliente.nome);
    else if (btn.dataset.azione === 'email') correggiEmailCliente(cliente);
    else if (btn.dataset.azione === 'pacchetto') apriAssegnaPacchetto(id, cliente.nome);
    else if (btn.dataset.azione === 'elimina') eliminaCliente(id, cliente.nome);
}

function gestisciAzionePrenotazione(e) {
    const btn = e.target.closest('button[data-azione]');
    if (!btn) return;
    const id = Number(btn.dataset.id);
    if (btn.dataset.azione === 'cancella') {
        // Conferma solo qui e non sul no-show: la cancellazione non si annulla
        // (il server rifiuta ogni cambio di stato successivo) e rimette subito
        // in vendita l'orario; il no-show si corregge e non libera nulla.
        const p = prenotazioniPerId[id];
        const chi = p ? ` di ${p.cliente.nome} del ${p.slot.data} alle ${p.slot.ora}` : '';
        if (!confirm(`Cancellare la prenotazione #${id}${chi}? L'orario torna prenotabile dal pubblico e l'evento viene tolto dal calendario. Non si può annullare.`)) return;
        aggiornaStato(id, 'cancelled');
    }
    else if (btn.dataset.azione === 'noshow') aggiornaStato(id, 'no_show');
    else if (btn.dataset.azione === 'sposta') {
        const p = prenotazioniPerId[id];
        if (p) apriSposta(p);
    }
    else if (btn.dataset.azione === 'converti') {
        const p = prenotazioniPerId[id];
        if (p) apriConverti(p);
    }
    else if (btn.dataset.azione === 'nota') {
        const p = prenotazioniPerId[id];
        modificaNota(id, p ? (p.note_admin || '') : '');
    }
}

function renderPaginazione(dati, nomeFunzione) {
    // nomeFunzione è il nome della funzione che ricarica la lista,
    // interpolato negli onclick: è ciò che rende questo helper riusabile
    // dalle liste paginate invece di duplicarlo.
    if (dati.pagine_totali <= 1) return '';
    return `
        <div class="paginazione">
            <button class="btn-secondary" ${dati.pagina <= 1 ? 'disabled' : ''}
                onclick="${nomeFunzione}(${dati.pagina - 1})">← Precedente</button>
            <span>Pagina ${dati.pagina} di ${dati.pagine_totali} (${dati.totale} totali)</span>
            <button class="btn-secondary" ${dati.pagina >= dati.pagine_totali ? 'disabled' : ''}
                onclick="${nomeFunzione}(${dati.pagina + 1})">Successiva →</button>
        </div>
    `;
}

// ─── LOGIN ───────────────────────────────────────────────────
async function login() {
    const username = document.getElementById('login-username').value.trim();
    const password = document.getElementById('login-password').value.trim();
    const errore = document.getElementById('login-error');

    if (!username || !password) {
        errore.textContent = 'Inserisci username e password.';
        return;
    }

    try {
        // L'endpoint di login accetta form-urlencoded, non JSON: è il
        // formato previsto dallo standard OAuth2.
        const body = new URLSearchParams();
        body.append('username', username);
        body.append('password', password);

        const response = await fetch('/admin/login', {
            method: 'POST',
            headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
            body: body
        });

        if (!response.ok) {
            errore.textContent = 'Credenziali non valide.';
            return;
        }

        const data = await response.json();
        token = data.access_token;
        errore.textContent = ''; // toglie un eventuale "Sessione scaduta"

        // nasconde il login e mostra il pannello
        document.getElementById('login-screen').style.display = 'none';
        document.getElementById('admin-panel').style.display = 'flex';

        // Si ricarica la sezione rimasta aperta, non sempre la dashboard:
        // dopo una sessione scaduta (vedi chiamaApi) mostrerebbe ancora
        // l'errore o i dati di prima.
        caricaSezione(document.querySelector('.admin-section.active').id.replace('section-', ''));

    } catch (error) {
        errore.textContent = 'Errore di connessione.';
    }
}

// ─── LOGOUT ──────────────────────────────────────────────────
function logout() {
    token = null;
    document.getElementById('login-screen').style.display = 'flex';
    document.getElementById('admin-panel').style.display = 'none';
}

// ─── CHIAMATE AL SERVER ──────────────────────────────────────
// Ogni chiamata che porta il token passa da qui (pezzo 6.1, voce 24). Prima
// 14 chiamate su 23 non guardavano l'esito: con il token scaduto le liste
// restavano vuote o vecchie come se non ci fosse nulla, e una modifica
// rifiutata dal server sembrava riuscita. chiamaApi restituisce la risposta
// solo se è andata a buon fine; altrimenti lancia un errore con un messaggio
// leggibile e lo stato HTTP (errore.status), che chi chiama mostra: al posto
// della lista per una lettura (mostraErrore), con un avviso per una
// modifica. Restano fuori il login e il listino, che il token non lo usano.
// tests/test_pannello.py controlla che nessuna chiamata la scavalchi.
async function chiamaApi(url, opzioni = {}) {
    let res;
    try {
        res = await fetch(url, {
            ...opzioni,
            headers: {
                'Authorization': `Bearer ${token}`,
                'Content-Type': 'application/json'
            }
        });
    } catch (error) {
        // fetch fallisce solo se il server non risponde affatto: un errore
        // HTTP (404, 500...) arriva comunque come risposta, con res.ok falso.
        throw Object.assign(new Error('Errore di connessione: il server non risponde.'), { status: 0 });
    }
    if (res.ok) return res;

    // 401: token scaduto (dura 8 ore) o assente. Si torna al login con il
    // motivo scritto lì: anche se più chiamate falliscono insieme il coach
    // vede un messaggio solo, perché logout() rifatto non cambia nulla.
    if (res.status === 401) {
        const messaggio = 'Sessione scaduta: rifai il login.';
        logout();
        document.getElementById('login-error').textContent = messaggio;
        throw Object.assign(new Error(messaggio), { status: 401 });
    }

    // detail di FastAPI: una frase per un errore del server (HTTPException,
    // nel pannello già in italiano), una lista di problemi per dati rifiutati
    // dalla validazione (422), ognuno con il campo in fondo a `loc` (senza,
    // "Field required" ripetuto non direbbe quale manca). Un corpo che non è
    // JSON (per esempio la pagina d'errore del proxy di Railway) lascia solo
    // lo stato.
    // 413 è il tetto alla dimensione della richiesta (voce 73, CorpoLimitato
    // in main.py), il cui detail è un codice, non una frase: nel pannello ci
    // arriva solo una nota enorme.
    if (res.status === 413) {
        throw Object.assign(new Error('Testo troppo lungo: accorcialo e riprova.'), { status: 413 });
    }
    const { detail } = await res.json().catch(() => ({}));
    const messaggio = typeof detail === 'string' ? detail
        : Array.isArray(detail) ? detail.map(p => `${p.loc[p.loc.length - 1]}: ${p.msg}`).join('; ')
        : `Errore del server (${res.status}).`;
    throw Object.assign(new Error(messaggio), { status: res.status });
}

// Una lettura fallita mostra l'errore al posto dei dati: una lista vuota, o
// rimasta dalla visita precedente, direbbe una cosa falsa ("nessuna
// prenotazione"). Il messaggio può venire dal server: passa da escapeHtml.
function mostraErrore(container, errore) {
    console.error(errore);
    container.innerHTML = `<p class="error-msg">${escapeHtml(errore.message)}</p>`;
}

// naviga tra le sezioni del pannello
function showSection(nome) {
    document.querySelectorAll('.admin-section').forEach(s => s.classList.remove('active'));
    document.querySelectorAll('.nav-btn').forEach(b => b.classList.remove('active'));

    document.getElementById(`section-${nome}`).classList.add('active');
    event.currentTarget.classList.add('active');

    caricaSezione(nome);
}

// Separata da showSection perché serve anche a login(), che non ha un
// bottone cliccato (event.currentTarget) da evidenziare.
function caricaSezione(nome) {
    // Ogni cambio sezione ricarica i dati: evita di mostrare valori
    // rimasti in pagina da una visita precedente.
    if (nome === 'dashboard') caricaDashboard();
    if (nome === 'prenotazioni') caricaPrenotazioni();
    if (nome === 'clienti') caricaClienti();
    if (nome === 'disponibilita') {
        caricaRegole();
        caricaBlocchi();
        caricaAnteprima(0);
    }
    if (nome === 'richieste') caricaRichieste();
    if (nome === 'pacchetti') caricaPacchetti();
    if (nome === 'recensioni') caricaRecensioni();
}

const GIORNI_SETTIMANA = ['Lunedì', 'Martedì', 'Mercoledì', 'Giovedì', 'Venerdì', 'Sabato', 'Domenica'];
// L'ordine è vincolante: l'indice deve combaciare con la numerazione del
// backend (0=lunedì ... 6=domenica), perché la traduzione avviene per
// posizione.

// ─── LISTINO ─────────────────────────────────────────────────
// Nomi dei servizi e catalogo dei pacchetti arrivano da GET /listino/
// (decisione P5, pezzo 5.3): l'unica copia vive in
// services/listino_service.py, e qui non ce n'è nessuna. L'endpoint è
// pubblico, quindi si chiede all'apertura della pagina, senza token:
// mentre il coach scrive la password il listino è già arrivato.
let listino = null;

async function caricaListino() {
    try {
        const res = await fetch('/listino/');
        if (res.ok) listino = await res.json();
    } catch (error) {
        console.error('Errore listino:', error);
    }
}

// Senza listino si mostra la chiave grezza ("vod_review"), come per un
// servizio sconosciuto: il pannello resta usabile.
function nomeServizio(chiave) {
    return (listino && listino.servizi[chiave]) || chiave;
}

function nomePacchetto(tipo) {
    return (listino && listino.pacchetti[tipo] && listino.pacchetti[tipo].nome) || tipo;
}

// "2030-07-10" → "10/07/2030", il formato di date del resto del pannello.
// Per i blocchi, che sono giorni senza ora e senza fuso: si spostano i pezzi
// del testo e basta. new Date("2030-07-10") sarebbe una trappola: legge la
// data come mezzanotte UTC, e su un computer con un fuso dietro UTC (le
// Americhe) la mostrerebbe come 9 luglio (voce 20). Gli orari veri arrivano
// invece già in ora di Roma dal server: si convertono solo lì.
function formattaGiorno(iso) {
    const [anno, mese, giorno] = iso.split('-');
    return `${giorno}/${mese}/${anno}`;
}

// sfugge caratteri HTML per evitare che testo inserito dallo studente
// (link VOD, codice replay, ecc.) venga interpretato come markup nel pannello
function escapeHtml(str) {
    // Rende inerte il markup nei dati mostrati nel pannello. Serve perché
    // molti di questi valori (nome, note, link, codici) sono compilati dal
    // pubblico senza autenticazione.
    //
    // textContent → innerHTML sfugge solo <, > e &: basta dentro un elemento,
    // non dentro un attributo, dove sono le virgolette a chiudere il valore.
    // Fino al pezzo 9.0 (voce 67) era così, e renderVodLink metteva il link
    // del cliente in href="...": `https://x" onmouseover="..."` chiudeva
    // l'attributo e ne apriva un altro con del codice, eseguito nel pannello
    // con il token admin a portata. Ora sfugge anche " e ', e va bene in un
    // attributo tra virgolette. Resta inadatta a costruire codice (un
    // onclick, uno <script>): lì non si mette testo del pubblico.
    if (!str) return '';
    const div = document.createElement('div');
    div.textContent = str;
    return div.innerHTML.replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

// mostra il link VOD come anchor cliccabile solo se è davvero un URL http/https,
// altrimenti come testo semplice (sempre sfuggito)
function renderVodLink(link) {
    const safe = escapeHtml(link);
    // Accetta come link cliccabile solo http:// e https://. Il controllo
    // esiste per escludere schemi come javascript:, che in un attributo
    // href eseguirebbero codice invece di aprire una pagina.
    if (/^https?:\/\//i.test(link)) {
        return `<a href="${safe}" target="_blank" rel="noopener noreferrer">VOD ↗</a>`;
    }
    return safe;
}

// converte lo stato in un badge colorato
function badgeStato(stato) {
    const map = {
        'confirmed': '<span class="badge badge-confirmed">Confermato</span>',
        'cancelled': '<span class="badge badge-cancelled">Cancellato</span>',
        'no_show': '<span class="badge badge-no-show">No-show</span>'
    };
    // map[stato] cerca la chiave dentro l'oggetto — se "stato" non è
    // nessuna delle tre chiavi previste, map[stato] vale "undefined", e
    // "|| stato" fa da rete di sicurezza restituendo il valore originale
    // così com'è, invece di mostrare "undefined" nella pagina.
    return map[stato] || stato;
}

// ─── DASHBOARD ───────────────────────────────────────────────
async function caricaDashboard() {
    // Le due richieste sono indipendenti e partono insieme: attenderle in
    // sequenza raddoppierebbe il tempo di apertura del pannello.
    // caricaAnalytics gestisce già i propri errori.
    const analyticsPromise = caricaAnalytics();
    const container = document.getElementById('prossimi-slot');

    try {
        const res = await chiamaApi('/admin/dashboard');
        const data = await res.json();

        document.getElementById('stat-totale').textContent = data.totale_prenotazioni;
        document.getElementById('stat-oggi').textContent = data.prenotazioni_oggi;
        // .toFixed(2) formatta un numero con esattamente 2 cifre decimali
        // (es. 35 diventa "35.00") — utile qui perché stiamo mostrando un
        // importo in euro, che vogliamo sempre con i centesimi visibili.
        document.getElementById('stat-incassato').textContent = `€${data.totale_incassato_euro.toFixed(2)}`;
        document.getElementById('stat-voto-medio').textContent =
            data.media_voto_recensioni !== null ? `⭐ ${data.media_voto_recensioni}` : '—';

        // null e lista vuota sono due risposte diverse: null vuol dire che
        // Google non ha risposto e il server non sa quali ore siano libere,
        // [] che lo sa e non ce n'è nessuna (routers/admin/dashboard.py).
        if (data.prossimi_slot_liberi === null) {
            container.innerHTML = '<p style="color:#aaa">Google Calendar non raggiungibile: impossibile calcolare le ore in vendita.</p>';
        } else if (data.prossimi_slot_liberi.length === 0) {
            container.innerHTML = '<p style="color:#aaa">Nessuna ora in vendita.</p>';
        } else {
            container.innerHTML = `<div class="slot-list">${
                data.prossimi_slot_liberi.map(s => `
                    <div class="slot-item">
                        <span>📅 ${s.data}</span>
                        <span>🕐 ${s.ora}</span>
                    </div>
                `).join('')
            }</div>`;
        }
    } catch (errore) {
        // I numeri di una visita precedente resterebbero a schermo come
        // se fossero di adesso: si torna al trattino.
        ['stat-totale', 'stat-oggi', 'stat-incassato', 'stat-voto-medio']
            .forEach(id => { document.getElementById(id).textContent = '—'; });
        mostraErrore(container, errore);
    }

    await analyticsPromise;
}

function renderBarChart(container, dati, chiaveEtichetta, chiaveValore, formattatore) {
    // Grafico a barre senza librerie: div con larghezza percentuale.
    // Sufficiente per queste metriche e coerente con l'assenza di build.
    if (!container) return;
    // .every(...) restituisce true solo se TUTTI gli elementi dell'array
    // soddisfano la condizione — qui: "sono tutti i valori pari a zero?"
    // (cioè "non c'è ancora nessun dato interessante da mostrare").
    if (dati.length === 0 || dati.every(d => d[chiaveValore] === 0)) {
        container.innerHTML = '<p style="color:#aaa">Nessun dato ancora disponibile.</p>';
        return;
    }
    // Il massimo normalizza le barre al 100%. Il secondo argomento evita
    // una divisione per zero quando tutti i valori sono nulli.
    // Math.abs perché un valore può essere negativo: dalla voce 82c-4 il
    // mese in cui si rimborsa un pacchetto annullato può chiudersi sotto
    // zero. Una larghezza negativa il browser la scarta, e la barra
    // comparirebbe piena: la lunghezza segue quindi il valore senza segno,
    // e la classe "negativa" la colora diversamente.
    const max = Math.max(...dati.map(d => Math.abs(d[chiaveValore])), 1);
    container.innerHTML = dati.map(d => `
        <div class="bar-row">
            <span class="bar-label">${escapeHtml(String(d[chiaveEtichetta]))}</span>
            <div class="bar-track">
                <div class="bar-fill${d[chiaveValore] < 0 ? ' negativa' : ''}" style="width:${(Math.abs(d[chiaveValore]) / max) * 100}%"></div>
            </div>
            <span class="bar-value">${formattatore ? formattatore(d[chiaveValore]) : d[chiaveValore]}</span>
        </div>
    `).join('');
    // formattatore, se passato, personalizza la resa del valore (per
    // esempio l'importo in euro).
}

async function caricaAnalytics() {
    try {
        const res = await chiamaApi('/admin/analytics');
        const analytics = await res.json();

        document.getElementById('stat-no-show').textContent = `${analytics.tasso_no_show_percento}%`;
        document.getElementById('stat-clienti-nuovi').textContent = analytics.clienti_nuovi;
        document.getElementById('stat-clienti-ricorrenti').textContent = analytics.clienti_ricorrenti;

        renderBarChart(
            document.getElementById('chart-sessioni-mese'),
            analytics.sessioni_per_mese, 'mese', 'conteggio'
        );
        renderBarChart(
            document.getElementById('chart-incasso-mese'),
            analytics.incasso_per_mese, 'mese', 'euro',
            // Il segno meno davanti al simbolo dell'euro, non fra il simbolo e
            // le cifre come farebbe toFixed su un numero negativo.
            v => `${v < 0 ? '−' : ''}€${Math.abs(v).toFixed(2)}`
        );
        renderBarChart(
            document.getElementById('chart-servizi'),
            // renderBarChart mostra il campo così com'è: qui il codice tecnico
            // del servizio viene sostituito con la sua etichetta leggibile.
            analytics.servizi_piu_richiesti.map(s => ({ ...s, servizio: nomeServizio(s.servizio) })),
            'servizio', 'conteggio'
        );
    } catch (errore) {
        // Come per la dashboard: niente numeri o grafici vecchi. L'errore
        // compare una volta, sul primo grafico; gli altri si svuotano.
        ['stat-no-show', 'stat-clienti-nuovi', 'stat-clienti-ricorrenti']
            .forEach(id => { document.getElementById(id).textContent = '—'; });
        document.getElementById('chart-incasso-mese').innerHTML = '';
        document.getElementById('chart-servizi').innerHTML = '';
        mostraErrore(document.getElementById('chart-sessioni-mese'), errore);
    }
}

// ─── PRENOTAZIONI ────────────────────────────────────────────
async function caricaPrenotazioni(pagina = 1) {
    paginaCorrente.prenotazioni = pagina;
    const stato = document.getElementById('filtro-stato').value;
    const params = new URLSearchParams({ pagina: pagina, per_pagina: 20 });
    if (stato) params.set('stato', stato);
    const container = document.getElementById('lista-prenotazioni');

    try {
        // URLSearchParams gestisce da sé la codifica dei caratteri speciali.
        const res = await chiamaApi(`/admin/prenotazioni?${params}`);
        const dati = await res.json();
        const prenotazioni = dati.items;

        if (prenotazioni.length === 0) {
            container.innerHTML = '<p style="color:#aaa; padding:1rem">Nessuna prenotazione trovata.</p>';
            return;
        }

        container.innerHTML = `
            <table class="admin-table">
                <thead>
                    <tr>
                        <th>ID</th>
                        <th>Cliente</th>
                        <th>Servizio</th>
                        <th>Data</th>
                        <th>Durata</th>
                        <th>Prezzo</th>
                        <th>Risorse</th>
                        <th>Voto</th>
                        <th>Stato</th>
                        <th>Azioni</th>
                    </tr>
                </thead>
                <tbody>
                    ${prenotazioni.map(p => `
                        <tr>
                            <td>#${p.id}</td>
                            <td>
                                <strong>${escapeHtml(p.cliente.nome)}</strong><br>
                                <small style="color:#888">${escapeHtml(p.cliente.email)}</small>
                                ${p.cliente.discord ? `<br><small style="color:#888">Discord: ${escapeHtml(p.cliente.discord)}</small>` : ''}
                            </td>
                            <td>${escapeHtml(nomeServizio(p.servizio))}</td>
                            <td>${p.slot.data} ${p.slot.ora}</td>
                            <td>${p.durata_ore}h</td>
                            <td>
                                €${p.prezzo_euro.toFixed(2)}
                                ${p.pacchetto ? `<br><small style="color:#888">🎁 ${escapeHtml(nomePacchetto(p.pacchetto.tipo))} #${p.pacchetto.id}${p.pacchetto.annullato ? ' (annullato)' : ''}</small>` : ''}
                            </td>
                            <td style="font-size: 0.85rem;">
                                ${p.vod_link ? renderVodLink(p.vod_link) : ''}
                                ${p.vod_link && p.replay_code ? '<br>' : ''}
                                ${p.replay_code ? escapeHtml(p.replay_code) : ''}
                                ${!p.vod_link && !p.replay_code ? '—' : ''}
                            </td>
                            <td>${p.voto ? `⭐ ${p.voto}` : '—'}</td>
                            <td>${badgeStato(p.stato)}</td>
                            <td>
                                ${p.stato === 'confirmed' ? `
                                    <button class="action-btn action-cancel"
                                        data-azione="cancella" data-id="${p.id}">
                                        ✗ Cancella
                                    </button>
                                    <button class="action-btn action-no-show"
                                        data-azione="noshow" data-id="${p.id}">
                                        🚫 No-show
                                    </button>
                                ` : ''}
                                ${p.stato === 'confirmed' && p.futura ? `
                                    <button class="action-btn action-note"
                                        data-azione="sposta" data-id="${p.id}">
                                        🕒 Sposta
                                    </button>
                                ` : ''}
                                ${p.stato === 'confirmed' && p.futura && !p.pacchetto ? `
                                    <button class="action-btn action-note"
                                        data-azione="converti" data-id="${p.id}">
                                        🎁 Converti
                                    </button>
                                ` : ''}
                                <button class="action-btn action-note"
                                    data-azione="nota" data-id="${p.id}">
                                    📝 Nota
                                </button>
                            </td>
                        </tr>
                    `).join('')}
                </tbody>
            </table>
            ${renderPaginazione(dati, 'caricaPrenotazioni')}
        `;
        // I bottoni azione portano solo data-azione/data-id (vedi il blocco
        // "AZIONI SU RIGHE" in cima al file): la nota — testo potenzialmente
        // scritto dal coach, ma comunque una stringa qualsiasi — viene
        // ritrovata qui per id invece di essere interpolata in un onclick.
        prenotazioniPerId = {};
        prenotazioni.forEach(p => { prenotazioniPerId[p.id] = p; });
        agganciaDelegato(container, gestisciAzionePrenotazione);
    } catch (errore) {
        mostraErrore(container, errore);
    }
}

async function aggiornaStato(id, stato) {
    try {
        // nuovo_stato viaggia nel body JSON, non più come query param (vedi
        // BookingStatoUpdate in backend/schemas/booking.py) — uno stato
        // finiva altrimenti nei log di accesso del server/proxy.
        await chiamaApi(`/admin/prenotazioni/${id}/stato`, {
            method: 'PATCH',
            body: JSON.stringify({ nuovo_stato: stato })
        });
    } catch (errore) {
        alert(errore.message);
    }
    // Riuscita o no, si ricarica: un rifiuto (409) di solito vuol dire che
    // la lista a schermo era vecchia (routers/admin/bookings.py), e quella
    // ricaricata mostra lo stato vero.
    caricaPrenotazioni(paginaCorrente.prenotazioni);
}

async function modificaNota(id, notaAttuale) {
    // prompt è sufficiente per una modifica testuale rapida: non vale un
    // form dedicato.
    const nuovaNota = prompt('Nota interna (non visibile al cliente):', notaAttuale);
    if (nuovaNota === null) return;

    try {
        // note viaggia nel body JSON, non più come query param (vedi
        // BookingNoteUpdate in backend/schemas/booking.py) — un testo
        // potenzialmente sensibile su un cliente finiva altrimenti nei log
        // di accesso del server/proxy e nella cronologia del browser.
        await chiamaApi(`/admin/prenotazioni/${id}/note`, {
            method: 'PATCH',
            body: JSON.stringify({ note: nuovaNota })
        });
    } catch (errore) {
        alert(errore.message);
    }
    caricaPrenotazioni(paginaCorrente.prenotazioni); // come in aggiornaStato
}

// ─── CONVERSIONE IN SESSIONE DEL PACCHETTO (voce 82e-3) ──────
// Il bottone c'è solo sulle prenotazioni confermate, future ("futura" lo
// calcola il server, che ha l'orario in UTC) e a prezzo pieno. La finestra
// propone i pacchetti compatibili del cliente: suoi, non annullati, con
// sessioni rimaste e della stessa durata, le stesse regole che il server
// (POST /admin/prenotazioni/{id}/converti, 82e-2) ricontrolla alla conferma,
// perché la lista può essere vecchia.
function oreDurata(n) {
    return n === 1 ? '1 ora' : `${n} ore`;
}

async function apriConverti(p) {
    // I pacchetti si leggono adesso e non dalla scheda Pacchetti: il coach
    // può non averla mai aperta, e i contatori cambiano.
    let pacchetti;
    try {
        const res = await chiamaApi('/admin/pacchetti');
        pacchetti = await res.json();
    } catch (errore) {
        alert(errore.message);
        return;
    }
    const compatibili = pacchetti.filter(k =>
        k.user.id === p.cliente.id && !k.annullato_at
        && k.sessioni_usate < k.sessioni_totali && k.durata_sessione_ore === p.durata_ore);

    let overlay = document.getElementById('converti-modal-overlay');
    if (!overlay) {
        overlay = document.createElement('div');
        overlay.id = 'converti-modal-overlay';
        overlay.className = 'modal-overlay';
        document.body.appendChild(overlay);
    }

    // Nome, date e tipo passano da escapeHtml; id, contatori e durate sono
    // numeri del server.
    const sessione = `${escapeHtml(p.slot.data)} alle ${escapeHtml(p.slot.ora)} — ${oreDurata(p.durata_ore)} — €${p.prezzo_euro.toFixed(2)}`;

    if (!compatibili.length) {
        // Oggi tutti i pacchetti del listino hanno sessioni da 2 ore: per una
        // sessione da 1 ora "serve un pacchetto con sessioni da 1 ora"
        // manderebbe il coach a cercarne uno che non esiste. La durata si
        // legge dal listino del server, non da una copia qui (pezzo 5.3);
        // senza listino resta la frase generale.
        if (!listino) await caricaListino();
        const durataNelListino = !listino
            || Object.values(listino.pacchetti).some(k => k.durata_sessione_ore === p.durata_ore);
        const motivo = durataNelListino
            ? `serve un pacchetto del cliente, non annullato, con sessioni rimaste e con sessioni da ${oreDurata(p.durata_ore)}.`
            : `nessun pacchetto del listino ha sessioni da ${oreDurata(p.durata_ore)}, quindi questa sessione resta a prezzo pieno.`;
        overlay.innerHTML = `
            <div class="modal-card">
                <h3>🎁 Converti in sessione del pacchetto — ${escapeHtml(p.cliente.nome)}</h3>
                <p style="font-size: 0.9rem; margin-bottom: 0.75rem;">Sessione del ${sessione}</p>
                <p style="font-size: 0.9rem; margin-bottom: 1rem;">
                    Nessun pacchetto compatibile: ${motivo}
                </p>
                <div class="modal-actions">
                    <button class="btn-secondary" onclick="chiudiConverti()">Chiudi</button>
                </div>
            </div>
        `;
        overlay.style.display = 'flex';
        return;
    }

    // Con un solo pacchetto compatibile è già scelto (decisione del 23/12):
    // basta confermare. Con più pacchetti nessuno è scelto in partenza, così
    // il coach non converte nel primo per distrazione.
    const unico = compatibili.length === 1;
    overlay.innerHTML = `
        <div class="modal-card">
            <h3>🎁 Converti in sessione del pacchetto — ${escapeHtml(p.cliente.nome)}</h3>
            <p style="font-size: 0.9rem; margin-bottom: 0.75rem;">Sessione del ${sessione}</p>
            ${compatibili.map(k => `
                <label style="display:block; font-size: 0.9rem; margin-bottom: 0.5rem; cursor: pointer;">
                    <input type="radio" name="converti-pacchetto" value="${k.id}" ${unico ? 'checked' : ''}>
                    ${escapeHtml(nomePacchetto(k.tipo))} #${k.id} — sessioni usate ${k.sessioni_usate}/${k.sessioni_totali} → ${k.sessioni_usate + 1}/${k.sessioni_totali}
                    <br><small style="color:#888; margin-left: 1.4rem;">assegnato il ${escapeHtml(k.created_at)}</small>
                </label>
            `).join('')}
            <p style="font-size: 0.85rem; color: #888; margin: 0.5rem 0 1rem;">
                Il prezzo della sessione va a zero e il pacchetto scala una sessione: negli incassi resta solo il pacchetto. Finché la sessione è futura, il pacchetto non si può annullare. Il cliente non riceve email: avvisalo tu.
                La conversione non si può disfare: per tornare indietro si cancella la prenotazione (il credito torna al pacchetto) e il cliente riprenota.
            </p>
            <div class="modal-actions">
                <button class="btn-secondary" onclick="chiudiConverti()">Chiudi</button>
                <button class="btn-primary" id="converti-conferma">Conferma conversione</button>
            </div>
        </div>
    `;
    // La prenotazione arriva alla conferma via JavaScript, non da un
    // attributo HTML: come in apriAnnullaPacchetto.
    const conferma = overlay.querySelector('#converti-conferma');
    conferma.addEventListener('click', () => confermaConverti(p, conferma));
    overlay.style.display = 'flex';
}

async function confermaConverti(p, btn) {
    const scelto = document.querySelector('input[name="converti-pacchetto"]:checked');
    if (!scelto) {
        alert('Scegli il pacchetto.');
        return;
    }
    // Bottone spento durante la chiamata: la protezione vera dal doppio clic
    // sta nel server (la seconda conversione trova il pacchetto già
    // agganciato e riceve un 409).
    btn.disabled = true;
    try {
        await chiamaApi(`/admin/prenotazioni/${p.id}/converti`, {
            method: 'POST',
            body: JSON.stringify({ package_id: Number(scelto.value) })
        });
    } catch (errore) {
        // Un rifiuto vuol dire quasi sempre che la lista era vecchia
        // (sessione cancellata o iniziata, pacchetto annullato o esaurito):
        // la finestra si chiude e la lista ricaricata mostra lo stato vero.
        alert(errore.message);
        chiudiConverti();
        caricaPrenotazioni(paginaCorrente.prenotazioni);
        return;
    }
    chiudiConverti();
    alert('Sessione convertita.');
    caricaPrenotazioni(paginaCorrente.prenotazioni);
}

function chiudiConverti() {
    const overlay = document.getElementById('converti-modal-overlay');
    if (overlay) overlay.style.display = 'none';
}

// ─── SPOSTAMENTO DI UNA PRENOTAZIONE (voce 79d) ──────────────
// Il bottone c'è sulle prenotazioni confermate e future, le sole che il
// server sposta (POST /admin/prenotazioni/{id}/sposta, 79b), e lui
// ricontrolla tutto alla conferma. La finestra offre solo le ore che il
// server dà per libere (GET .../orari-liberi, 79a): le regole del sito, con
// le partenze a ogni ora anche per le sessioni da 2 ore. Ogni ora arriva
// già in ora di Roma per l'etichetta, e con `inizio` in UTC da rimandare
// così com'è: il pannello non converte fusi.
//
// Due variabili tengono l'ordine fra i clic. `aperturaSposta` conta le
// aperture: l'elenco può metterci qualche secondo (il server legge Google
// Calendar), e se intanto il coach clicca Sposta su un'altra riga deve
// vincere l'ultimo clic, non la risposta arrivata per ultima.
// `spostamentoInCorso` vale finché il server non ha risposto alla conferma:
// la finestra copre la lista al mouse, ma da tastiera un bottone Sposta resta
// raggiungibile, e un secondo spostamento partito in quell'attesa potrebbe
// arrivare a Google prima del primo (caso accettato nel 79c solo con due
// schede, vedi sposta_prenotazione).
let aperturaSposta = 0;
let spostamentoInCorso = false;

async function apriSposta(p) {
    if (spostamentoInCorso) {
        alert('Uno spostamento è ancora in corso: aspetta la sua risposta.');
        return;
    }
    const apertura = ++aperturaSposta;
    let orari;
    try {
        const res = await chiamaApi(`/admin/prenotazioni/${p.id}/orari-liberi`);
        orari = (await res.json()).orari;
        if (apertura !== aperturaSposta || spostamentoInCorso) return;
    } catch (errore) {
        // 409: la sessione è stata cancellata o è iniziata dopo l'ultima
        // lettura della lista, che ricaricata lo mostra. 503: Google non
        // risponde, e senza i suoi impegni l'elenco offrirebbe ore occupate.
        alert(errore.message);
        if (errore.status === 409) caricaPrenotazioni(paginaCorrente.prenotazioni);
        return;
    }

    let overlay = document.getElementById('sposta-modal-overlay');
    if (!overlay) {
        overlay = document.createElement('div');
        overlay.id = 'sposta-modal-overlay';
        overlay.className = 'modal-overlay';
        document.body.appendChild(overlay);
    }

    // Nome, date e ore passano da escapeHtml; id, durate e giorni della
    // settimana sono numeri del server.
    const sessione = `${escapeHtml(p.slot.data)} alle ${escapeHtml(p.slot.ora)} — ${oreDurata(p.durata_ore)}`;

    if (!orari.length) {
        overlay.innerHTML = `
            <div class="modal-card">
                <h3>🕒 Sposta la sessione — ${escapeHtml(p.cliente.nome)}</h3>
                <p style="font-size: 0.9rem; margin-bottom: 0.75rem;">Sessione del ${sessione}</p>
                <p style="font-size: 0.9rem; margin-bottom: 1rem;">
                    Nessuna ora libera per una sessione di ${oreDurata(p.durata_ore)} nei giorni prenotabili: controlla gli orari di disponibilità, i blocchi e gli impegni su Google Calendar.
                </p>
                <div class="modal-actions">
                    <button class="btn-secondary" onclick="chiudiSposta()">Chiudi</button>
                </div>
            </div>
        `;
        overlay.style.display = 'flex';
        return;
    }

    // Un gruppo per giorno, nell'ordine del server, che è cronologico. Il
    // valore di ogni opzione è la sua posizione nell'elenco e non l'orario:
    // alla conferma si rimanda `inizio` così come è arrivato. Nessuna ora è
    // scelta in partenza, così il coach non sposta alla prima per distrazione.
    const giorni = [];
    orari.forEach((o, i) => {
        const ultimo = giorni[giorni.length - 1];
        if (ultimo && ultimo.data === o.data) ultimo.ore.push(i);
        else giorni.push({ data: o.data, giorno: o.giorno_settimana, ore: [i] });
    });
    overlay.innerHTML = `
        <div class="modal-card">
            <h3>🕒 Sposta la sessione — ${escapeHtml(p.cliente.nome)}</h3>
            <p style="font-size: 0.9rem; margin-bottom: 0.75rem;">Sessione del ${sessione}</p>
            <label for="sposta-orario" style="font-size: 0.9rem; font-weight: 600;">Nuovo orario (ora italiana)</label>
            <select id="sposta-orario"
                style="padding: 0.5rem; border: 1.5px solid #ddd; border-radius: 8px; margin: 0.25rem 0 0.75rem;">
                <option value="" selected disabled>Scegli l'orario</option>
                ${giorni.map(g => `
                    <optgroup label="${GIORNI_SETTIMANA[g.giorno]} ${escapeHtml(g.data)}">
                        ${g.ore.map(i => `<option value="${i}">${escapeHtml(orari[i].ora)}</option>`).join('')}
                    </optgroup>
                `).join('')}
            </select>
            <p style="font-size: 0.85rem; color: #888; margin-bottom: 1rem;">
                Il cliente riceve un'email con l'ora vecchia e la nuova, l'evento su Google Calendar si sposta e il promemoria riparte. Durata, prezzo e pacchetto restano gli stessi.
            </p>
            <div class="modal-actions">
                <button class="btn-secondary" id="sposta-chiudi" onclick="chiudiSposta()">Chiudi</button>
                <button class="btn-primary" id="sposta-conferma">Conferma spostamento</button>
            </div>
        </div>
    `;
    // La prenotazione e l'elenco arrivano alla conferma via JavaScript, non
    // da un attributo HTML: come in apriConverti.
    const conferma = overlay.querySelector('#sposta-conferma');
    const chiudi = overlay.querySelector('#sposta-chiudi');
    conferma.addEventListener('click', () => confermaSposta(p, orari, conferma, chiudi));
    overlay.style.display = 'flex';
}

async function confermaSposta(p, orari, conferma, chiudi) {
    const scelta = document.getElementById('sposta-orario').value;
    if (scelta === '') {
        alert("Scegli l'orario nuovo.");
        return;
    }
    // Durante la chiamata la finestra non si riconferma e non si chiude, e
    // apriSposta non ne apre un'altra (spostamentoInCorso): dalla stessa
    // scheda non parte un secondo spostamento mentre il server manda l'email
    // e sposta l'evento. Arrivato a Google prima del primo, lascerebbe
    // l'evento all'ora sbagliata (caso accettato nel 79c, vedi
    // sposta_prenotazione). Dal doppio clic protegge comunque il server: il
    // secondo spostamento trova le ore già cambiate e riceve un rifiuto.
    conferma.disabled = true;
    chiudi.disabled = true;
    spostamentoInCorso = true;
    let messaggio;
    try {
        const res = await chiamaApi(`/admin/prenotazioni/${p.id}/sposta`, {
            method: 'POST',
            body: JSON.stringify({ start_time: orari[Number(scelta)].inizio })
        });
        // Il messaggio del server dice anche se l'evento Google non si è
        // spostato o manca: il coach deve leggerlo, non solo "fatto".
        messaggio = (await res.json()).message;
    } catch (errore) {
        // Un rifiuto vuol dire quasi sempre che lista o elenco erano vecchi
        // (sessione cancellata o iniziata, ora presa da un altro): la lista
        // ricaricata mostra lo stato vero, e la finestra riaperta le ore vere.
        messaggio = errore.message;
    }
    spostamentoInCorso = false;
    chiudiSposta();
    alert(messaggio);
    caricaPrenotazioni(paginaCorrente.prenotazioni);
}

function chiudiSposta() {
    const overlay = document.getElementById('sposta-modal-overlay');
    if (overlay) overlay.style.display = 'none';
}

// ─── CLIENTI ─────────────────────────────────────────────────
async function caricaClienti(pagina = 1) {
    paginaCorrente.clienti = pagina;
    const container = document.getElementById('lista-clienti');
    try {
        const res = await chiamaApi(`/admin/clienti?pagina=${pagina}&per_pagina=20`);
        const dati = await res.json();
        const clienti = dati.items;

        if (clienti.length === 0) {
            container.innerHTML = '<p style="color:#aaa; padding:1rem">Nessun cliente registrato.</p>';
            return;
        }

        container.innerHTML = `
            <table class="admin-table">
                <thead>
                    <tr>
                        <th>Nome</th>
                        <th>Email</th>
                        <th>Categoria</th>
                        <th>Discord</th>
                        <th>Sessioni</th>
                        <th>Totale speso</th>
                        <th>Registrato il</th>
                        <th>Azioni</th>
                    </tr>
                </thead>
                <tbody>
                    ${clienti.map(c => `
                        <tr>
                            <td><strong>${escapeHtml(c.nome)}</strong></td>
                            <td>${escapeHtml(c.email)}</td>
                            <td>${escapeHtml(c.categoria) || '—'}</td>
                            <td>${escapeHtml(c.discord) || '—'}</td>
                            <td>${c.sessioni_totali}</td>
                            <td>€${c.totale_speso_euro.toFixed(2)}</td>
                            <td>${c.registrato_il}</td>
                            <td>
                                <button class="action-btn action-note"
                                    data-azione="note" data-id="${c.id}">
                                    📋 Note (${c.note_totali})
                                </button>
                                <button class="action-btn action-note"
                                    data-azione="email" data-id="${c.id}">
                                    ✉️ Email
                                </button>
                                <button class="action-btn action-note"
                                    data-azione="pacchetto" data-id="${c.id}">
                                    🎁 Pacchetto
                                </button>
                                <button class="action-btn action-delete"
                                    data-azione="elimina" data-id="${c.id}">
                                    🗑️ Elimina
                                </button>
                            </td>
                        </tr>
                    `).join('')}
                </tbody>
            </table>
            ${renderPaginazione(dati, 'caricaClienti')}
        `;
        // Il nome del cliente (lo sceglie il cliente: username Discord o nome
        // del passo 2 della prenotazione; fino alla voce 86 anche il form di
        // consulenza, senza login) non è più interpolato negli onclick: i bottoni portano solo data-id, e
        // il gestore delegato ritrova il cliente qui per id — vedi il blocco
        // "AZIONI SU RIGHE" in cima al file per il perché (protezione XSS).
        clientiPerId = {};
        clienti.forEach(c => { clientiPerId[c.id] = c; });
        agganciaDelegato(container, gestisciAzioneCliente);
    } catch (errore) {
        mostraErrore(container, errore);
    }
}

// ─── CANCELLAZIONE CLIENTE (diritto all'oblio, Art. 17 GDPR) ──
async function eliminaCliente(userId, nomeCliente) {
    // Conferma esplicita che elenca cosa verrà eliminato: l'azione cancella
    // anche prenotazioni, note e recensioni, ed è irreversibile.
    if (!confirm(`Eliminare definitivamente ${nomeCliente} e TUTTI i suoi dati (prenotazioni, note, recensioni, richieste di pacchetto, pacchetti)? L'azione non è reversibile.`)) return;

    try {
        await chiamaApi(`/admin/clienti/${userId}`, { method: 'DELETE' });
        caricaClienti(paginaCorrente.clienti);
    } catch (errore) {
        alert(errore.message);
    }
}

// ─── CORREZIONE DELL'EMAIL (voce 82g) ─────────────────────────
// Per un cliente le cui email rimbalzano (caso del 18/12, 550 casella
// chiusa): il rifiuto arriva nella casella del coach, che chiede al cliente
// l'indirizzo giusto e lo scrive qui. Il bottone c'è per tutti, come 🎁
// Pacchetto: a decidere è il server (PATCH /admin/clienti/{id}/email, voce
// 82g-1), che rifiuta chi non è collegato a Discord, gli anonimizzati e un
// indirizzo già di un altro cliente, e il rifiuto arriva come avviso.
// prompt è sufficiente per un solo campo, come la nota della prenotazione.
// La conferma rimette sotto gli occhi vecchio e nuovo indirizzo: un errore
// di battitura qui manderebbe ogni email del cliente alla casella sbagliata,
// e il vecchio indirizzo non resta salvato da nessuna parte. prompt e
// confirm mostrano testo semplice, non HTML: nome ed email non passano da
// escapeHtml. Nessuna email al cliente (decisione 3 = A): lo avvisa il
// coach su Discord.
async function correggiEmailCliente(cliente) {
    const nuova = prompt(`Nuova email di ${cliente.nome}:`, cliente.email);
    if (nuova === null) return;
    if (!confirm(`Cambiare l'email di ${cliente.nome}?\n\nda: ${cliente.email}\na: ${nuova}\n\nDa ora conferme e promemoria andranno al nuovo indirizzo. Il cliente non riceve avvisi.`)) return;

    try {
        const res = await chiamaApi(`/admin/clienti/${cliente.id}/email`, {
            method: 'PATCH',
            body: JSON.stringify({ email: nuova })
        });
        alert((await res.json()).message);
    } catch (errore) {
        alert(errore.message);
    }
    // Riuscita o no, si ricarica: un rifiuto (409) di solito vuol dire che
    // la lista a schermo era vecchia, come in aggiornaStato.
    caricaClienti(paginaCorrente.clienti);
}

// ─── NOTE TECNICHE CLIENTE (mini-CRM) ─────────────────────────
async function apriNoteCliente(userId, nomeCliente) {
    // Il modale viene creato alla prima apertura e poi riusato.
    let overlay = document.getElementById('note-modal-overlay');
    if (!overlay) {
        overlay = document.createElement('div');
        overlay.id = 'note-modal-overlay';
        overlay.className = 'modal-overlay';
        document.body.appendChild(overlay);
    }

    overlay.innerHTML = `
        <div class="modal-card">
            <h3>📋 Note tecniche — ${escapeHtml(nomeCliente)}</h3>
            <div id="note-modal-lista"><p style="color:#aaa">Caricamento...</p></div>
            <textarea id="nuova-nota-testo" rows="3" placeholder="Es: Fatica a gestire i team Trick Room, rivedere i predict con Dondozo..."></textarea>
            <div class="modal-actions">
                <button class="btn-secondary" onclick="chiudiNoteCliente()">Chiudi</button>
                <button class="btn-primary" onclick="aggiungiNotaCliente(${userId})">+ Aggiungi nota</button>
            </div>
        </div>
    `;
    overlay.style.display = 'flex';

    await caricaNoteCliente(userId);
}

async function caricaNoteCliente(userId) {
    const container = document.getElementById('note-modal-lista');
    try {
        const res = await chiamaApi(`/admin/clienti/${userId}/note`);
        const note = await res.json();

        if (note.length === 0) {
            container.innerHTML = '<p style="color:#aaa">Nessuna nota ancora per questo cliente.</p>';
            return;
        }

        container.innerHTML = note.map(n => `
            <div class="nota-item">
                <div class="nota-data">${n.created_at}</div>
                <div class="nota-testo">${escapeHtml(n.nota)}</div>
            </div>
        `).join('');
        // Formattazione puramente testuale invece di ricostruire una data:
        // evita di reintrodurre l'ambiguità sul fuso orario.
    } catch (errore) {
        mostraErrore(container, errore);
    }
}

async function aggiungiNotaCliente(userId) {
    const campo = document.getElementById('nuova-nota-testo');
    const testo = campo.value.trim();
    if (!testo) return;

    try {
        await chiamaApi(`/admin/clienti/${userId}/note`, {
            method: 'POST',
            body: JSON.stringify({ nota: testo })
        });
    } catch (errore) {
        // Il testo resta nel campo: il coach non deve riscriverlo.
        alert(errore.message);
        return;
    }
    campo.value = '';
    await caricaNoteCliente(userId);
    caricaClienti(paginaCorrente.clienti); // aggiorna il conteggio note nella tabella
}

function chiudiNoteCliente() {
    const overlay = document.getElementById('note-modal-overlay');
    if (overlay) overlay.style.display = 'none';
}

// ─── PACCHETTI ───────────────────────────────────────────────
// Stesso pattern del modale note tecniche sopra (apriNoteCliente):
// un overlay creato una sola volta con document.createElement e poi
// riusato, riempito ogni volta con contenuto fresco.
async function apriAssegnaPacchetto(userId, nomeCliente) {
    // Senza listino non si vede cosa si assegna: un secondo tentativo, poi
    // ci si ferma. Un pacchetto assegnato per errore va corretto a mano.
    if (!listino) await caricaListino();
    if (!listino) {
        alert('Listino non caricato: ricarica la pagina.');
        return;
    }

    let overlay = document.getElementById('pacchetto-modal-overlay');
    if (!overlay) {
        overlay = document.createElement('div');
        overlay.id = 'pacchetto-modal-overlay';
        overlay.className = 'modal-overlay';
        document.body.appendChild(overlay);
    }

    overlay.innerHTML = `
        <div class="modal-card">
            <h3>🎁 Assegna pacchetto — ${escapeHtml(nomeCliente)}</h3>
            <p style="font-size: 0.85rem; color: #888;">
                Assegna SOLO dopo aver ricevuto il pagamento (concordato privatamente). Sessioni, durata e prezzo sono fissi dal catalogo, non modificabili qui.
            </p>
            ${Object.entries(listino.pacchetti).map(([chiave, p]) => `
                <button class="action-btn action-note pacchetto-scelta" style="width:100%; margin-bottom:0.5rem; text-align:left;"
                    data-tipo="${escapeHtml(chiave)}">
                    ${escapeHtml(p.nome)} — ${p.sessioni_totali} sessioni — €${(p.prezzo_cents / 100).toFixed(2)}
                </button>
            `).join('')}
            <div class="modal-actions">
                <button class="btn-secondary" onclick="chiudiAssegnaPacchetto()">Chiudi</button>
            </div>
        </div>
    `;
    // I bottoni del catalogo portano solo data-tipo (una chiave del listino
    // del server, intro/team/tour: fidata, non un dato del pubblico, e
    // comunque passata da escapeHtml); userId e nomeCliente restano in questa
    // funzione e arrivano ad assegnaPacchetto via JavaScript, senza mai
    // passare per un attributo HTML — così anche qui nessun dato del
    // cliente finisce dentro codice generato come stringa.
    overlay.querySelectorAll('.pacchetto-scelta').forEach(btn => {
        btn.addEventListener('click', () => assegnaPacchetto(userId, btn.dataset.tipo, nomeCliente));
    });
    overlay.style.display = 'flex';
}

async function assegnaPacchetto(userId, tipo, nomeCliente) {
    if (!confirm(`Confermi di aver già ricevuto il pagamento e vuoi assegnare "${nomePacchetto(tipo)}" a ${nomeCliente}?`)) return;

    try {
        await chiamaApi('/admin/pacchetti', {
            method: 'POST',
            body: JSON.stringify({ user_id: userId, tipo })
        });
    } catch (errore) {
        alert(errore.message);
        return;
    }
    chiudiAssegnaPacchetto();
    alert('Pacchetto assegnato.');
}

function chiudiAssegnaPacchetto() {
    const overlay = document.getElementById('pacchetto-modal-overlay');
    if (overlay) overlay.style.display = 'none';
}

async function caricaPacchetti() {
    const container = document.getElementById('lista-pacchetti');
    try {
        const res = await chiamaApi('/admin/pacchetti');
        const pacchetti = await res.json();

        if (pacchetti.length === 0) {
            container.innerHTML = '<p style="color:#aaa; padding:1rem">Nessun pacchetto assegnato ancora.</p>';
            return;
        }

        // Voce 82c-5: il cliente col nome e non con "#12", lo stato del
        // pacchetto e il bottone Annulla. Nome ed email passano da escapeHtml
        // come in Richieste; un pacchetto annullato resta in lista, in grigio,
        // con data e rimborso, e senza bottone.
        container.innerHTML = `
            <table class="admin-table">
                <thead>
                    <tr>
                        <th>Cliente</th>
                        <th>Tipo</th>
                        <th>Sessioni</th>
                        <th>Prezzo</th>
                        <th>Assegnato il</th>
                        <th>Stato</th>
                        <th>Azioni</th>
                    </tr>
                </thead>
                <tbody>
                    ${pacchetti.map(p => `
                        <tr${p.annullato_at ? ' class="riga-annullata"' : ''}>
                            <td>
                                <strong>${escapeHtml(p.user.nome)}</strong><br>
                                <small style="color:#888">${escapeHtml(p.user.email)}</small>
                            </td>
                            <td>${escapeHtml(nomePacchetto(p.tipo))}</td>
                            <td>${p.sessioni_usate}/${p.sessioni_totali}</td>
                            <td>€${(p.prezzo_cents / 100).toFixed(2)}</td>
                            <td>${p.created_at}</td>
                            <td>${badgePacchetto(p)}</td>
                            <td>
                                ${p.annullato_at ? '' : `
                                    <button class="action-btn action-cancel"
                                        data-azione="annulla" data-id="${p.id}">
                                        ✗ Annulla
                                    </button>
                                `}
                            </td>
                        </tr>
                    `).join('')}
                </tbody>
            </table>
        `;
        // Delegazione come per Richieste (blocco "AZIONI SU RIGHE" in cima al
        // file): il bottone porta solo l'id, il resto si ritrova qui.
        pacchettiPerId = {};
        pacchetti.forEach(p => { pacchettiPerId[p.id] = p; });
        agganciaDelegato(container, gestisciAzionePacchetto);
    } catch (errore) {
        mostraErrore(container, errore);
    }
}

// "Esaurito" si ricava dai contatori, come nel server (models/package.py):
// nessuna colonna stato.
function badgePacchetto(p) {
    if (p.annullato_at) {
        return `<span class="badge badge-cancelled">Annullato</span>
            <br><small style="color:#888">il ${p.annullato_at}</small>
            <br><small style="color:#888">rimborso €${(p.storno_cents / 100).toFixed(2)}</small>`;
    }
    const badge = p.sessioni_usate >= p.sessioni_totali
        ? '<span class="badge badge-no-show">Esaurito</span>'
        : '<span class="badge badge-confirmed">Attivo</span>';
    // Voce 82d: le sessioni in calendario del pacchetto, che prima non si
    // vedevano da nessuna parte.
    return badge + (p.prenotazioni_future.length
        ? `<br><small style="color:#888">📅 ${descriviFuture(p.prenotazioni_future)}</small>` : '');
}

// "1 sessione futura: 14/01/2027 18:00". Le date sono stringhe del server:
// passano comunque da escapeHtml, come ogni testo che finisce in innerHTML.
function descriviFuture(date) {
    const quante = date.length === 1 ? '1 sessione futura' : `${date.length} sessioni future`;
    return `${quante}: ${date.map(escapeHtml).join(', ')}`;
}

function gestisciAzionePacchetto(e) {
    const btn = e.target.closest('button[data-azione]');
    if (!btn) return;
    const pacchetto = pacchettiPerId[Number(btn.dataset.id)];
    if (!pacchetto) return;
    if (btn.dataset.azione === 'annulla') apriAnnullaPacchetto(pacchetto);
}

// ─── ANNULLA DEL PACCHETTO (voce 82c-5) ──────────────────────
// Il server (POST /admin/pacchetti/{id}/annulla, 82c-3) rifiuta un rimborso
// fuori da 0..prezzo, un pacchetto già annullato e uno con prenotazioni
// future, e risponde con una frase: qui la si mostra così com'è.
function apriAnnullaPacchetto(p) {
    let overlay = document.getElementById('annulla-modal-overlay');
    if (!overlay) {
        overlay = document.createElement('div');
        overlay.id = 'annulla-modal-overlay';
        overlay.className = 'modal-overlay';
        document.body.appendChild(overlay);
    }

    // Voce 82d: con prenotazioni future l'Annulla verrebbe rifiutato, quindi
    // il modale non propone un rimborso: avvisa subito e offre solo Chiudi.
    // La lista può essere vecchia (un cliente ha appena prenotato): per
    // questo il controllo vero resta nel server, alla conferma.
    if (p.prenotazioni_future.length) {
        overlay.innerHTML = `
            <div class="modal-card">
                <h3>✗ Annulla pacchetto — ${escapeHtml(p.user.nome)}</h3>
                <p style="font-size: 0.9rem; margin-bottom: 1rem;">
                    ${escapeHtml(nomePacchetto(p.tipo))}: ${descriviFuture(p.prenotazioni_future)}.
                    ${p.prenotazioni_future.length === 1 ? 'Cancellala' : 'Cancellale'} dalla sezione Prenotazioni, poi annulla il pacchetto.
                </p>
                <div class="modal-actions">
                    <button class="btn-secondary" onclick="chiudiAnnullaPacchetto()">Chiudi</button>
                </div>
            </div>
        `;
        overlay.style.display = 'flex';
        return;
    }

    // La proposta è la quota delle sessioni non usate (decisione 2): il
    // coach la corregge se ha concordato altro. Math.round porta a
    // centesimi interi, gli unici che il server accetta.
    const nonUsate = Math.max(p.sessioni_totali - p.sessioni_usate, 0);
    const proposta = p.sessioni_totali > 0 ? Math.round(p.prezzo_cents * nonUsate / p.sessioni_totali) : 0;

    // Tutti i valori nell'HTML sono numeri del server, tranne nome e tipo,
    // che passano da escapeHtml.
    // Voce 82f: le sessioni da usare proteggono il cliente dalla retention
    // (retention_service.py); annullato il pacchetto, dalla notte dopo valgono
    // i 24 mesi, e con l'anonimizzazione spariscono i dati per rimborsarlo.
    overlay.innerHTML = `
        <div class="modal-card">
            <h3>✗ Annulla pacchetto — ${escapeHtml(p.user.nome)}</h3>
            <p style="font-size: 0.9rem; margin-bottom: 0.75rem;">
                ${escapeHtml(nomePacchetto(p.tipo))} — ${p.sessioni_usate}/${p.sessioni_totali} sessioni usate — pagato €${(p.prezzo_cents / 100).toFixed(2)}
            </p>
            <label for="annulla-storno" style="font-size: 0.9rem; font-weight: 600;">Rimborso (€)</label>
            <input type="number" id="annulla-storno" min="0" max="${p.prezzo_cents / 100}" step="0.01"
                value="${(proposta / 100).toFixed(2)}"
                style="padding: 0.5rem; border: 1.5px solid #ddd; border-radius: 8px; margin: 0.25rem 0 0.25rem;">
            <small style="color:#888; margin-bottom: 0.75rem;">
                Proposta: quota delle sessioni non usate (${nonUsate} di ${p.sessioni_totali}). Da 0 al prezzo pagato.
            </small>
            <p style="font-size: 0.85rem; color: #888; margin-bottom: 0.5rem;">
                L'annullamento non si può disfare: il pacchetto non si spende più, il cliente non riceve email, e il rimborso esce dagli incassi con la data di oggi.
            </p>
            <p style="font-size: 0.85rem; color: #888; margin-bottom: 1rem;">
                Se il cliente non prenota, non chiede e non compra da oltre 24 mesi e non ha altri pacchetti con sessioni rimaste, la notte dopo l'annullamento nome, email e Discord vengono anonimizzati: <strong>fai prima il rimborso</strong>.
            </p>
            <div class="modal-actions">
                <button class="btn-secondary" onclick="chiudiAnnullaPacchetto()">Chiudi</button>
                <button class="btn-primary" id="annulla-conferma">Conferma annullamento</button>
            </div>
        </div>
    `;
    // Il pacchetto arriva alla conferma via JavaScript, non da un attributo
    // HTML: come in apriAssegnaPacchetto.
    const conferma = overlay.querySelector('#annulla-conferma');
    conferma.addEventListener('click', () => confermaAnnullaPacchetto(p, conferma));
    overlay.style.display = 'flex';
}

async function confermaAnnullaPacchetto(p, btn) {
    const euro = document.getElementById('annulla-storno').valueAsNumber;
    // valueAsNumber è NaN se il campo è vuoto o non è un numero.
    const centesimi = Math.round(euro * 100);
    if (!Number.isFinite(euro) || centesimi < 0 || centesimi > p.prezzo_cents) {
        alert(`Il rimborso va da 0 a €${(p.prezzo_cents / 100).toFixed(2)}.`);
        return;
    }
    // Bottone spento durante la chiamata, come in attivaRichiesta: la
    // protezione vera dal doppio clic sta nel server (un solo storno).
    btn.disabled = true;
    try {
        await chiamaApi(`/admin/pacchetti/${p.id}/annulla`, {
            method: 'POST',
            body: JSON.stringify({ storno_cents: centesimi })
        });
    } catch (errore) {
        alert(errore.message);
        // Un 409 non si risolve dal modale: "già annullato" vuol dire che la
        // lista era vecchia (un'altra scheda), e le prenotazioni future si
        // cancellano dalla sezione Prenotazioni. Il modale si chiude e resta
        // la lista aggiornata. Per gli altri errori (rimborso rifiutato,
        // connessione) resta aperto, per correggere e riprovare.
        if (errore.status === 409) chiudiAnnullaPacchetto();
        else btn.disabled = false;
        caricaPacchetti();
        return;
    }
    chiudiAnnullaPacchetto();
    alert('Pacchetto annullato.');
    caricaPacchetti();
}

function chiudiAnnullaPacchetto() {
    const overlay = document.getElementById('annulla-modal-overlay');
    if (overlay) overlay.style.display = 'none';
}

// ─── RICHIESTE DI PACCHETTO (voce 82b) ───────────────────────
// Le richieste che il sito salva quando un cliente chiede un pacchetto.
// "Attiva" assegna il pacchetto richiesto (POST .../attiva), "Rifiuta" chiude
// la richiesta con un motivo facoltativo che resta solo qui (POST
// .../rifiuta). Una richiesta si chiude una volta sola: il server rifiuta con
// 409 la seconda (_chiudi_richiesta in routers/admin/packages.py), anche da
// un'altra scheda aperta.
function badgeRichiesta(stato) {
    const map = {
        'in_attesa': '<span class="badge badge-pending">In attesa</span>',
        'attivata': '<span class="badge badge-confirmed">Attivata</span>',
        'rifiutata': '<span class="badge badge-cancelled">Rifiutata</span>'
    };
    return map[stato] || escapeHtml(stato);   // come badgeStato
}

// Senza listino si mostra la chiave grezza, come nomePacchetto.
function descriviPacchettoRichiesto(tipo) {
    const p = listino && listino.pacchetti[tipo];
    if (!p) return escapeHtml(tipo);
    return `${escapeHtml(p.nome)}<br><small style="color:#888">${p.sessioni_totali} sessioni — €${(p.prezzo_cents / 100).toFixed(2)}</small>`;
}

async function caricaRichieste(pagina = 1) {
    paginaCorrente.richieste = pagina;
    const stato = document.getElementById('filtro-richieste').value;
    const params = new URLSearchParams({ pagina: pagina, per_pagina: 20 });
    if (stato) params.set('stato', stato);
    const container = document.getElementById('lista-richieste');

    try {
        const res = await chiamaApi(`/admin/pacchetti-richieste?${params}`);
        const dati = await res.json();
        const richieste = dati.items;

        if (richieste.length === 0) {
            container.innerHTML = '<p style="color:#aaa; padding:1rem">Nessuna richiesta da mostrare.</p>';
            return;
        }

        // Il messaggio è scritto dal cliente: passa da escapeHtml, e
        // pre-wrap ne conserva gli a capo senza interpretarlo come HTML.
        container.innerHTML = `
            <table class="admin-table">
                <thead>
                    <tr>
                        <th>ID</th>
                        <th>Cliente</th>
                        <th>Pacchetto</th>
                        <th>Messaggio</th>
                        <th>Arrivata il</th>
                        <th>Stato</th>
                        <th>Azioni</th>
                    </tr>
                </thead>
                <tbody>
                    ${richieste.map(r => `
                        <tr>
                            <td>#${r.id}</td>
                            <td>
                                <strong>${escapeHtml(r.cliente.nome)}</strong><br>
                                <small style="color:#888">${escapeHtml(r.cliente.email)}</small>
                                ${r.cliente.discord ? `<br><small style="color:#888">Discord: ${escapeHtml(r.cliente.discord)}</small>` : ''}
                            </td>
                            <td>${descriviPacchettoRichiesto(r.tipo)}</td>
                            <td style="font-size: 0.85rem; white-space: pre-wrap;">${r.messaggio ? escapeHtml(r.messaggio) : '—'}</td>
                            <td>${r.creata_il}</td>
                            <td>
                                ${badgeRichiesta(r.stato)}
                                ${r.chiusa_il ? `<br><small style="color:#888">il ${r.chiusa_il}</small>` : ''}
                                ${r.package_id ? `<br><small style="color:#888">pacchetto #${r.package_id}</small>` : ''}
                                ${r.motivo ? `<br><small style="color:#888; white-space: pre-wrap;">${escapeHtml(r.motivo)}</small>` : ''}
                            </td>
                            <td>
                                ${r.stato === 'in_attesa' ? `
                                    <button class="action-btn action-confirm"
                                        data-azione="attiva" data-id="${r.id}">
                                        ✓ Attiva
                                    </button>
                                    <button class="action-btn action-cancel"
                                        data-azione="rifiuta" data-id="${r.id}">
                                        ✗ Rifiuta
                                    </button>
                                ` : ''}
                            </td>
                        </tr>
                    `).join('')}
                </tbody>
            </table>
            ${renderPaginazione(dati, 'caricaRichieste')}
        `;
        // Delegazione come per prenotazioni e clienti (blocco "AZIONI SU
        // RIGHE" in cima al file): i bottoni portano solo l'id, e nome del
        // cliente e tipo si ritrovano qui.
        richiestePerId = {};
        richieste.forEach(r => { richiestePerId[r.id] = r; });
        agganciaDelegato(container, gestisciAzioneRichiesta);
    } catch (errore) {
        mostraErrore(container, errore);
    }
}

function gestisciAzioneRichiesta(e) {
    const btn = e.target.closest('button[data-azione]');
    if (!btn) return;
    const richiesta = richiestePerId[Number(btn.dataset.id)];
    if (!richiesta) return;
    if (btn.dataset.azione === 'attiva') attivaRichiesta(richiesta, btn);
    else if (btn.dataset.azione === 'rifiuta') rifiutaRichiesta(richiesta, btn);
}

async function attivaRichiesta(richiesta, btn) {
    if (!confirm(`Confermi di aver già ricevuto il pagamento e vuoi attivare "${nomePacchetto(richiesta.tipo)}" per ${richiesta.cliente.nome}? Il cliente riceverà l'email di attivazione.`)) return;
    // Bottone spento durante la chiamata: un secondo clic non parte. La
    // protezione vera sta nel server (un doppio clic darebbe 409), questo
    // evita solo l'avviso inutile.
    btn.disabled = true;
    try {
        await chiamaApi(`/admin/pacchetti-richieste/${richiesta.id}/attiva`, { method: 'POST' });
        alert('Pacchetto attivato: il cliente riceve l\'email di attivazione.');
    } catch (errore) {
        alert(errore.message);
    }
    // Riuscita o no, si ricarica, come in aggiornaStato: un 409 vuol dire
    // che la lista a schermo era vecchia.
    caricaRichieste(paginaCorrente.richieste);
}

async function rifiutaRichiesta(richiesta, btn) {
    // prompt come per le note: Annulla (null) non fa nulla, un testo vuoto
    // rifiuta senza motivo. prompt non ha un limite di lunghezza: i 500
    // caratteri li fa rispettare il server, con un 422 che arriva come avviso.
    const motivo = prompt(`Rifiutare la richiesta #${richiesta.id} di ${richiesta.cliente.nome}? Il cliente non riceve email.\n\nMotivo (facoltativo, visibile solo nel pannello):`, '');
    if (motivo === null) return;
    btn.disabled = true;
    try {
        await chiamaApi(`/admin/pacchetti-richieste/${richiesta.id}/rifiuta`, {
            method: 'POST',
            body: JSON.stringify({ motivo })
        });
    } catch (errore) {
        alert(errore.message);
    }
    caricaRichieste(paginaCorrente.richieste);
}

// ─── RECENSIONI ──────────────────────────────────────────────
async function caricaRecensioni() {
    const container = document.getElementById('lista-recensioni');
    const filtro = document.getElementById('filtro-recensioni').value;
    try {
        const url = filtro ? `/admin/recensioni?approvata=${filtro}` : '/admin/recensioni';
        const res = await chiamaApi(url);
        const recensioni = await res.json();

        if (recensioni.length === 0) {
            container.innerHTML = '<p style="color:#aaa; padding:1rem">Nessuna recensione da mostrare.</p>';
            return;
        }

        container.innerHTML = `
            <table class="admin-table">
                <thead>
                    <tr>
                        <th>Cliente</th>
                        <th>Servizio</th>
                        <th>Voto</th>
                        <th>Commento</th>
                        <th>Data</th>
                        <th>Stato</th>
                        <th></th>
                    </tr>
                </thead>
                <tbody>
                    ${recensioni.map(r => `
                        <tr>
                            <td>${escapeHtml(r.cliente.nome)}<br><small style="color:#888">${escapeHtml(r.cliente.email)}</small></td>
                            <td>${escapeHtml(nomeServizio(r.servizio))}</td>
                            <td>${'⭐'.repeat(r.voto)}</td>
                            <td>${r.commento ? escapeHtml(r.commento) : '<span style="color:#aaa">—</span>'}</td>
                            <td>${r.created_at}</td>
                            <td>${r.approvata
                                ? '<span class="badge badge-confirmed">Approvata</span>'
                                : '<span class="badge badge-pending">In attesa</span>'}</td>
                            <td>
                                ${r.approvata
                                    ? `<button class="action-btn action-cancel" onclick="impostaApprovazioneRecensione(${r.id}, false)">Ritira</button>`
                                    : `<button class="action-btn action-confirm" onclick="impostaApprovazioneRecensione(${r.id}, true)">✓ Approva</button>`}
                            </td>
                        </tr>
                    `).join('')}
                </tbody>
            </table>
        `;
    } catch (errore) {
        mostraErrore(container, errore);
    }
}

async function impostaApprovazioneRecensione(id, approvata) {
    try {
        await chiamaApi(`/admin/recensioni/${id}`, {
            method: 'PATCH',
            body: JSON.stringify({ approvata })
        });
    } catch (errore) {
        alert(errore.message);
    }
    caricaRecensioni(); // riuscita o no, come in aggiornaStato
}

// ─── ANTEPRIMA SETTIMANALE ────────────────────────────────────
// Sostituisce la lista degli slot (pezzo 4.5): il sito non vende più slot
// salvati, ma ore calcolate a ogni richiesta, e l'anteprima mostra quelle.
// Il server decide lo stato di ogni ora con lo stesso calcolo del sito
// (anteprima_settimana in backend/services/disponibilita_service.py); qui
// si sceglie solo come mostrarlo.

// 0 = questa settimana, 1 = la prossima. Il limite in avanti lo tiene il
// server (422): ripeterlo qui sarebbe una costante duplicata da allineare.
let settimanaAnteprima = 0;

function etichettaOra(o) {
    // Un ramo per ogni stato del server. Il nome del cliente e il motivo
    // del blocco sono testo libero: passano da escapeHtml, che basta
    // perché finiscono nel contenuto dell'elemento e non in un attributo.
    switch (o.stato) {
        case 'in_vendita':
            return '<span class="badge badge-confirmed">In vendita</span>'
                + (o.da_due_ore ? ' anche da 2 ore' : '');
        case 'fuori_orizzonte':
            return '<span class="badge badge-no-show">Libera, non ancora in vendita</span>'
                + (o.da_due_ore ? ' anche da 2 ore' : '');
        case 'prenotata': {
            const p = o.prenotazione;
            const servizio = nomeServizio(p.servizio);
            return '<span class="badge badge-pending">Prenotata</span> '
                + `${escapeHtml(p.cliente)}, ${escapeHtml(servizio)}`
                + (p.stato === 'no_show' ? ' (no-show)' : '');
        }
        case 'bloccata':
            return '<span class="badge badge-cancelled">Bloccata</span>'
                + (o.motivo ? ` ${escapeHtml(o.motivo)}` : '');
        case 'google':
            return '<span class="badge badge-cancelled">Occupata su Google Calendar</span>';
        case 'passata':
            return '<span style="color:#aaa">Passata</span>';
        default:
            return escapeHtml(o.stato);
    }
}

async function caricaAnteprima(settimana) {
    const container = document.getElementById('anteprima');
    try {
        const res = await chiamaApi(`/admin/disponibilita/anteprima?settimana=${settimana}`);
        const dati = await res.json();
        settimanaAnteprima = dati.settimana;
        const giorni = dati.giorni;

        document.getElementById('anteprima-titolo').textContent =
            `Settimana dal ${giorni[0].data} al ${giorni[6].data}`;
        // La settimana in corso è la prima: indietro non si va.
        document.getElementById('anteprima-precedente').disabled = settimanaAnteprima === 0;

        // Una riga per ora; il giorno compare solo sulla prima delle sue
        // righe (rowspan), così la settimana si legge a colpo d'occhio.
        const righe = giorni.map(g => {
            const giorno = `${GIORNI_SETTIMANA[g.giorno_settimana]} ${g.data.slice(0, 5)}`;
            if (g.ore.length === 0) {
                return `<tr><td>${giorno}</td><td>—</td><td style="color:#aaa">Nessuna ora</td></tr>`;
            }
            return g.ore.map((o, i) => `
                <tr>
                    ${i === 0 ? `<td rowspan="${g.ore.length}">${giorno}</td>` : ''}
                    <td>${o.ora}</td>
                    <td>${etichettaOra(o)}</td>
                </tr>
            `).join('');
        }).join('');

        container.innerHTML = `
            <table class="admin-table" style="margin-top:1rem">
                <thead>
                    <tr>
                        <th>Giorno</th>
                        <th>Ora</th>
                        <th>Stato</th>
                    </tr>
                </thead>
                <tbody>${righe}</tbody>
            </table>
        `;
    } catch (errore) {
        // Il numero della settimana cambia solo se la risposta arriva: un
        // passo oltre il limite (422) lascia a schermo la settimana di prima.
        if (errore.status === 422) {
            alert('L\'anteprima non guarda oltre questa settimana.');
            return;
        }
        // 503 ("Google Calendar non raggiungibile"): senza gli impegni Google
        // l'anteprima mostrerebbe in vendita ore che il sito non offre,
        // quindi al suo posto compare l'errore.
        mostraErrore(container, errore);
    }
}

// ─── DISPONIBILITÀ RICORRENTE ─────────────────────────────────
async function caricaRegole() {
    const container = document.getElementById('lista-regole');
    try {
        const res = await chiamaApi('/admin/disponibilita/regole');
        const regole = await res.json();

        if (regole.length === 0) {
            container.innerHTML = '<p style="color:#aaa; margin-top:1rem">Nessuna regola ricorrente.</p>';
            return;
        }

        container.innerHTML = `
            <table class="admin-table" style="margin-top:1rem">
                <thead>
                    <tr>
                        <th>Giorno</th>
                        <th>Orario</th>
                        <th>Durata slot</th>
                        <th>Azioni</th>
                    </tr>
                </thead>
                <tbody>
                    ${regole.map(r => `
                        <tr>
                            <td>${GIORNI_SETTIMANA[r.giorno_settimana]}</td>
                            <td>${r.ora_inizio.slice(0, 5)} – ${r.ora_fine.slice(0, 5)}</td>
                            <td>${r.durata_slot_ore}h</td>
                            <td>
                                <button class="action-btn action-delete" onclick="eliminaRegola(${r.id})">
                                    🗑 Elimina
                                </button>
                            </td>
                        </tr>
                    `).join('')}
                </tbody>
            </table>
        `;
            // L'orario arriva con i secondi, che qui non servono.
    } catch (errore) {
        mostraErrore(container, errore);
    }
}

async function creaRegolaDisponibilita() {
    const giorno = document.getElementById('regola-giorno').value;
    const oraInizio = document.getElementById('regola-ora-inizio').value;
    const oraFine = document.getElementById('regola-ora-fine').value;

    if (!oraInizio || !oraFine) {
        alert('Inserisci ora di inizio e fine.');
        return;
    }

    try {
        await chiamaApi('/admin/disponibilita/regole', {
            method: 'POST',
            body: JSON.stringify({
                giorno_settimana: parseInt(giorno),
                ora_inizio: oraInizio,
                ora_fine: oraFine,
                durata_slot_ore: 1
            })
        });
    } catch (errore) {
        // Gli orari restano nel form, da correggere.
        alert(errore.message);
        return;
    }

    // Nessun numero da mostrare: le ore della regola non si generano, si
    // calcolano. L'effetto vero, ora per ora, lo dice l'anteprima.
    alert('Regola creata: le sue ore libere sono subito in vendita (l\'anteprima mostra fin dove).');
    caricaRegole();
    caricaAnteprima(settimanaAnteprima);
}

async function eliminaRegola(id) {
    if (!confirm('Eliminare questa regola? Le sue ore escono subito dalla vendita; le prenotazioni già fatte restano.')) return;

    try {
        await chiamaApi(`/admin/disponibilita/regole/${id}`, { method: 'DELETE' });
    } catch (errore) {
        alert(errore.message);
    }
    // Riuscita o no, come in aggiornaStato: un 404 vuol dire che la lista
    // era vecchia.
    caricaRegole();
    caricaAnteprima(settimanaAnteprima);
}

// ─── BLOCCHI ECCEZIONALI ───────────────────────────────────────
async function caricaBlocchi() {
    const container = document.getElementById('lista-blocchi');
    try {
        const res = await chiamaApi('/admin/disponibilita/blocchi');
        const blocchi = await res.json();

        if (blocchi.length === 0) {
            container.innerHTML = '<p style="color:#aaa; margin-top:1rem">Nessun blocco eccezionale.</p>';
            return;
        }

        container.innerHTML = `
            <table class="admin-table" style="margin-top:1rem">
                <thead>
                    <tr>
                        <th>Dal</th>
                        <th>Al</th>
                        <th>Motivo</th>
                        <th>Azioni</th>
                    </tr>
                </thead>
                <tbody>
                    ${blocchi.map(b => `
                        <tr>
                            <td>${formattaGiorno(b.data_inizio)}</td>
                            <td>${formattaGiorno(b.data_fine)}</td>
                            <td>${escapeHtml(b.motivo) || '—'}</td>
                            <td>
                                <button class="action-btn action-delete" onclick="eliminaBlocco(${b.id})">
                                    🗑 Elimina
                                </button>
                            </td>
                        </tr>
                    `).join('')}
                </tbody>
            </table>
        `;
    } catch (errore) {
        mostraErrore(container, errore);
    }
}

async function creaBloccoEccezionale() {
    const dataInizio = document.getElementById('blocco-data-inizio').value;
    const dataFine = document.getElementById('blocco-data-fine').value;
    const motivo = document.getElementById('blocco-motivo').value.trim();

    if (!dataInizio || !dataFine) {
        alert('Inserisci data di inizio e fine.');
        return;
    }

    try {
        await chiamaApi('/admin/disponibilita/blocchi', {
            method: 'POST',
            body: JSON.stringify({
                data_inizio: dataInizio,
                data_fine: dataFine,
                motivo: motivo || null
            })
        });
    } catch (errore) {
        // Date e motivo restano nel form, da correggere.
        alert(errore.message);
        return;
    }

    // Un blocco non cancella le prenotazioni già fatte in quei giorni:
    // restano nell'anteprima come "Prenotata".
    alert('Blocco creato: quei giorni escono subito dalla vendita. Le prenotazioni già fatte restano.');
    document.getElementById('blocco-motivo').value = '';
    caricaBlocchi();
    caricaAnteprima(settimanaAnteprima);
}

async function eliminaBlocco(id) {
    if (!confirm('Eliminare questo blocco? Quei giorni tornano subito in vendita, se una regola li prevede.')) return;

    try {
        await chiamaApi(`/admin/disponibilita/blocchi/${id}`, { method: 'DELETE' });
    } catch (errore) {
        alert(errore.message);
    }
    caricaBlocchi(); // riuscita o no, come in eliminaRegola
    caricaAnteprima(settimanaAnteprima);
}

// ─── EXPORT CSV ──────────────────────────────────────────────
async function exportCSV() {
    // il token va nell'header Authorization, non nell'URL:
    // scarichiamo il file via fetch e lo salviamo lato client.
    try {
        const res = await chiamaApi('/admin/export/csv');
        // Il CSV viene ricevuto come blob perché la richiesta deve portare
        // l'header di autenticazione: un link diretto non potrebbe farlo.
        const blob = await res.blob();
        const url = window.URL.createObjectURL(blob);
        // Link temporaneo usato solo per avviare il download.
        const a = document.createElement('a');
        a.href = url;
        a.download = 'prenotazioni.csv';
        document.body.appendChild(a);
        a.click();
        a.remove(); // il link non serve più, lo rimuoviamo subito dalla pagina
        // Rilascia la memoria occupata dal blob.
        window.URL.revokeObjectURL(url);
    } catch (errore) {
        alert(errore.message);
    }
}

// ─── AVVIO ───────────────────────────────────────────────────
// permette di fare login premendo Invio
document.addEventListener('DOMContentLoaded', () => {
    // Prima del login si carica solo il listino, che è pubblico (vedi
    // caricaListino); per il resto qui si abilita solo l'invio del form
    // con Invio.
    caricaListino();
    document.getElementById('login-password').addEventListener('keypress', (e) => {
        if (e.key === 'Enter') login();
    });
});
