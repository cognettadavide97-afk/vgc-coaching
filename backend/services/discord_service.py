"""Notifiche verso il canale Discord del coach, tramite webhook.

Il webhook è un URL segreto su cui una semplice richiesta HTTP diventa un
messaggio nel canale: evita di dover registrare e mantenere un bot.

Nessuna funzione di questo modulo solleva eccezioni verso il chiamante: le
notifiche sono accessorie e un problema con Discord non deve mai far
fallire l'operazione che le ha generate.
"""

import os
import logging
import requests
from dotenv import load_dotenv

# Etichette leggibili per i valori salvati nel database, dal listino. La
# lettura usa .get(chiave, chiave), quindi un servizio non previsto viene
# mostrato con il suo valore grezzo invece di sollevare un errore.
from backend.services.listino_service import SERVICE_LABELS
from backend.services.email_service import PROSSIMO_PASSO_RICHIESTA

load_dotenv()

DISCORD_WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL")

logger = logging.getLogger(__name__)

# Discord rifiuta l'intero messaggio, con un errore 400, se il valore di un
# campo supera 1024 caratteri. Note e messaggi dei clienti arrivano fino a
# 2000 (TestoLibero, pezzo 9.3b), e un team incollato per intero in formato
# Showdown supera i 1024 facilmente: meglio un'anteprima tagliata che
# nessun messaggio. La coda rimanda all'email al coach, partita prima di
# questa notifica: è l'unico posto con il testo intero delle note di
# prenotazione e del messaggio della consulenza. Fino al pezzo 9.4 rimandava
# al pannello, che quei testi non li mostra. Il messaggio di una richiesta di
# pacchetto, dall'82b-4, è intero anche nella sezione Richieste del pannello.
LIMITE_CAMPO_DISCORD = 1024
CODA_ANTEPRIMA = "… (testo completo nell'email)"


def _neutralizza_link(testo: str) -> str:
    r"""Rende non cliccabile un link mascherato "[testo](url)" scritto dal cliente.

    Nel canale del coach un link mascherato mostra un testo e porta altrove,
    dentro un messaggio che sembra del sistema: il modulo di consulenza non
    chiede il login, e chiunque poteva scrivere
    "[Conferma la sessione](https://sito-falso)" (pezzo 9.4, voce 49). Vale
    anche per la richiesta di pacchetto, che dalla voce 82a chiede il login:
    un cliente con l'account resta un estraneo che scrive testo libero.
    Per Discord un backslash davanti a un simbolo vuol dire "mostralo così
    com'è": con "\[" il testo resta identico e il link non nasce. Un "["
    alla volta, non un blocco "[...](...)": così anche due link sulla stessa
    riga, o uno spezzato su due righe. Prima si raddoppiano i backslash del
    cliente, altrimenti un "\[" scritto da lui riaccenderebbe il link.
    Il resto del Markdown (grassetto, titoli) cambia solo l'aspetto, e un
    indirizzo scritto per intero mostra dove porta: restano come sono.
    """
    return testo.replace("\\", "\\\\").replace("[", "\\[")


def _anteprima(testo: str) -> str:
    """Il testo così com'è se entra in un campo Discord, altrimenti tagliato con la coda."""
    if len(testo) <= LIMITE_CAMPO_DISCORD:
        return testo
    return testo[:LIMITE_CAMPO_DISCORD - len(CODA_ANTEPRIMA)] + CODA_ANTEPRIMA


def _invia_embed(embed: dict, msg_ok: str, msg_errore: str):
    """Invia un embed al webhook. Punto unico di uscita verso Discord.

    Le funzioni pubbliche costruiscono solo il proprio embed: modifiche al
    trasporto (timeout, retry, formato) si fanno qui una volta sola.
    """
    if not DISCORD_WEBHOOK_URL:
        logger.warning(f"DISCORD_WEBHOOK_URL non configurato — salto: {msg_ok}")
        return

    try:
        # Qui e non nelle funzioni che costruiscono gli embed: un campo
        # aggiunto domani non può restare scoperto. Prima i link, poi il
        # taglio, perché neutralizzare allunga il testo. I valori scritti dal
        # server (servizio, date, "nessuna") non contengono mai "[" né
        # backslash e non cambiano; titolo e descrizione degli avvisi di
        # sistema non sono campi e restano come sono. Dentro il try: come il
        # resto del modulo, un problema qui non deve far fallire chi notifica.
        for campo in embed.get("fields", []):
            campo["value"] = _anteprima(_neutralizza_link(campo["value"]))

        # Il timeout è obbligatorio: questa chiamata avviene dentro la
        # richiesta di prenotazione, e senza limite un Discord lento la
        # terrebbe appesa a tempo indeterminato.
        response = requests.post(DISCORD_WEBHOOK_URL, json={"embeds": [embed]}, timeout=5)
        response.raise_for_status()
        logger.info(msg_ok)
    except Exception:
        logger.exception(msg_errore)


def invia_notifica_discord(
    nome_cliente: str,
    discord_tag: str,
    service_type: str,
    data_slot: str,
    ora_slot: str,
    durata_ore: int,
    note_cliente: str = None
):
    """Notifica il coach di una nuova prenotazione."""
    servizio_label = SERVICE_LABELS.get(service_type, service_type)

    # "embed" è il formato dei messaggi formattati di Discord; il colore è
    # un intero esadecimale, come i codici colore CSS.
    embed = {
        "title": "📅 Nuova prenotazione",
        "color": 0xE74C3C,
        "fields": [
            {"name": "Cliente", "value": nome_cliente, "inline": True},
            {"name": "Discord", "value": discord_tag or "non specificato", "inline": True},
            {"name": "Servizio", "value": servizio_label, "inline": True},
            {"name": "Data", "value": data_slot, "inline": True},
            {"name": "Orario", "value": ora_slot, "inline": True},
            {"name": "Durata", "value": f"{durata_ore} ora{'e' if durata_ore > 1 else ''}", "inline": True},
            {"name": "Note", "value": note_cliente or "nessuna", "inline": False},
        ]
    }
    _invia_embed(embed, "Notifica Discord inviata", "Errore invio notifica Discord")


def invia_promemoria_discord(
    nome_cliente: str,
    discord_tag: str,
    service_type: str,
    data_slot: str,
    ora_slot: str,
    note_cliente: str
):
    """Notifica il coach che una sessione prenotata si avvicina.

    È il messaggio con cui il coach si prepara alla sessione: porta anche
    servizio e note, che l'evento sul calendario non contiene più (voce
    39). Le note non hanno un valore di default, a differenza degli altri
    messaggi: un chiamante che se ne dimenticasse mostrerebbe "nessuna"
    proprio dove il coach le cerca.
    """
    servizio_label = SERVICE_LABELS.get(service_type, service_type)

    embed = {
        "title": "⏰ Promemoria sessione in arrivo",
        "color": 0xF39C12,
        "fields": [
            {"name": "Cliente", "value": nome_cliente, "inline": True},
            {"name": "Discord", "value": discord_tag or "non specificato", "inline": True},
            {"name": "Servizio", "value": servizio_label, "inline": True},
            {"name": "Data", "value": data_slot, "inline": True},
            {"name": "Orario", "value": ora_slot, "inline": True},
            {"name": "Note", "value": note_cliente or "nessuna", "inline": False},
        ]
    }
    _invia_embed(embed, "Promemoria Discord inviato", "Errore invio promemoria Discord")


def invia_richiesta_consulenza_discord(
    nome_cliente: str,
    email_cliente: str,
    discord_tag: str,
    messaggio: str = None
):
    """Notifica il coach di una richiesta di call conoscitiva gratuita.

    Non esiste né slot né data: l'orario viene concordato privatamente
    dopo questo avviso.
    """
    embed = {
        "title": "🎁 Richiesta call gratuita (20 min)",
        "color": 0xF5C518,
        "fields": [
            {"name": "Cliente", "value": nome_cliente, "inline": True},
            {"name": "Email", "value": email_cliente, "inline": True},
            {"name": "Discord", "value": discord_tag or "non specificato", "inline": True},
            {"name": "Messaggio", "value": messaggio or "nessuno", "inline": False},
        ]
    }
    _invia_embed(embed, "Notifica Discord richiesta consulenza inviata", "Errore invio notifica Discord richiesta consulenza")


def invia_alert_sistema(titolo: str, descrizione: str):
    """Avviso tecnico al coach su un problema che richiede un intervento.

    Usato per credenziali scadute o migrazioni fallite. Condivide il canale
    delle notifiche ordinarie, ma colore e icona lo rendono distinguibile.
    """
    embed = {
        "title": f"🚨 {titolo}",
        "description": descrizione,
        "color": 0xFF0000
    }
    _invia_embed(embed, f"Alert di sistema Discord inviato: {titolo}", "Errore invio alert di sistema Discord")


def invia_richiesta_pacchetto_discord(
    nome_cliente: str,
    email_cliente: str,
    discord_tag: str,
    nome_pacchetto: str,
    messaggio: str = None
):
    """Notifica il coach di una richiesta di attivazione pacchetto.

    Nessun pagamento passa dall'applicazione: dall'82b-4 la richiesta è già
    salvata, e il coach la attiva dalla sezione Richieste del pannello dopo
    aver incassato, o la rifiuta. Il campo "Prossimo passo" è testo fisso del
    server, uguale all'ultima riga dell'email al coach.
    """
    embed = {
        "title": f"📦 Richiesta pacchetto — {nome_pacchetto}",
        "color": 0xF5C518,
        "fields": [
            {"name": "Cliente", "value": nome_cliente, "inline": True},
            {"name": "Email", "value": email_cliente, "inline": True},
            {"name": "Discord", "value": discord_tag or "non specificato", "inline": True},
            {"name": "Messaggio", "value": messaggio or "nessuno", "inline": False},
            {"name": "Prossimo passo", "value": PROSSIMO_PASSO_RICHIESTA, "inline": False},
        ]
    }
    _invia_embed(embed, "Notifica Discord richiesta pacchetto inviata", "Errore invio notifica Discord richiesta pacchetto")
