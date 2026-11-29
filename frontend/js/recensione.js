// Script della pagina di recensione, raggiunta dal link inviato per email
// dopo la sessione. L'autorizzazione è il token nella query string: senza
// quello, o senza booking_id, il form non viene nemmeno mostrato.
//
// t() e leggiErrore() vengono da i18n.js, caricato prima di questo file
// (pezzo 6.3): ogni testo mostrato passa da lì. Un esito già a schermo
// resta nella lingua in cui è comparso anche se poi la si cambia.

const urlParams = new URLSearchParams(window.location.search);
const bookingId = urlParams.get('booking_id');
const token = urlParams.get('token');

let votoSelezionato = null;

const bottoniVoto = document.querySelectorAll('#voto-buttons .duration-btn');
bottoniVoto.forEach(btn => {
    btn.addEventListener('click', () => {
        bottoniVoto.forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        votoSelezionato = parseInt(btn.dataset.voto);
    });
});

function mostraEsito(messaggio, nascondiForm) {
    document.getElementById('recensione-esito').textContent = messaggio;
    if (nascondiForm) {
        document.getElementById('recensione-form-box').style.display = 'none';
    }
}

document.getElementById('btn-invia-recensione').addEventListener('click', async () => {
    if (!bookingId || !token) {
        mostraEsito(t('errore_link_non_valido'), true);
        return;
    }
    if (!votoSelezionato) {
        alert(t('review_select_rating'));
        return;
    }

    const btn = document.getElementById('btn-invia-recensione');
    btn.disabled = true;
    btn.textContent = t('sending');

    try {
        const res = await fetch(`/bookings/${bookingId}/recensione`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                token,
                voto: votoSelezionato,
                commento: document.getElementById('commento').value.trim()
            })
        });

        if (!res.ok) {
            // Codice del server (link_non_valido, recensione_gia_lasciata),
            // 422 o 429, tradotto nella lingua scelta (decisione P10).
            const { codice, messaggio } = await leggiErrore(res);
            // Con un link sbagliato o una recensione già lasciata riprovare
            // non serve: il modulo sparisce. Gli altri errori lo lasciano.
            const definitivo = codice === 'link_non_valido' || codice === 'recensione_gia_lasciata';
            mostraEsito(messaggio, definitivo);
            if (!definitivo) riattiva(btn);
            return;
        }

        mostraEsito(t('review_thanks'), true);
    } catch (error) {
        mostraEsito(t('generic_error'), false); // il server non ha risposto
        riattiva(btn);
    }
});

function riattiva(btn) {
    btn.disabled = false;
    btn.textContent = t('review_submit');
}

// Link senza parametri: stesso messaggio del server per un link sbagliato.
if (!bookingId || !token) {
    mostraEsito(t('errore_link_non_valido'), true);
}
