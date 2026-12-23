r"""Backup settimanale del database su Google Drive.

Il piano di hosting in uso non include backup né point-in-time recovery
per il database: senza questo modulo un guasto al volume significherebbe
perdita totale dei dati. La destinazione è deliberatamente esterna
all'hosting — un backup sullo stesso sistema che può rompersi non protegge.

Due scelte non ovvie, entrambe imposte dall'ambiente:

- **Non usa il service account** configurato per Google Calendar. Un
  service account non ha quota di archiviazione propria su Drive: i file
  che crea vengono rifiutati con `storageQuotaExceeded` anche dentro una
  cartella condivisa in scrittura. Serve OAuth con un account reale, il
  cui refresh token si ottiene con `scripts/reauth_drive.py`.
- **Il dump è scritto in Python** anziché delegato a `mysqldump`, che non
  è presente nell'immagine di produzione. Usare solo PyMySQL, già
  dipendenza del progetto, evita di introdurre una dipendenza di sistema
  verificabile solo dopo un deploy.

Ripristino di un backup (voce 74)
---------------------------------

Il piano è Hobby: questi file sono l'unica copia. Il ripristino completo
serve se il database è perso o danneggiato; per poche righe sbagliate
conviene importare il file in un database locale e ricopiare a mano solo
quelle. Provato sul MySQL locale il 17/12, comandi compresi, da PowerShell
5.1, tranne i passi su Railway: Remove e Redeploy (4, 10) e il TCP Proxy
(5) vengono dalla sua documentazione; come si toglie il proxy (12) e il
formato di MYSQL_PUBLIC_URL vanno verificati a vista la prima volta.

1. Scaricare il file vgc-coaching-backup-*.sql dal Drive (l'altro account
   Google) e tenerlo sul PC, fuori dal repository: il riavvio del passo 10
   può cancellare da Drive i file con più di 30 giorni.
2. Controllarlo prima di usarlo:
     Get-Content file.sql -Tail 1
     Select-String -Path file.sql -Pattern 'Generato il','alembic_version','DROP TABLE'
   L'ultima riga deve essere SET FOREIGN_KEY_CHECKS=1;: un file tagliato
   alla fine di un'istruzione si importa senza errori, ma senza le tabelle
   che mancano. "Generato il" dice da quando i dati vanno persi; la
   revisione di alembic_version e i nomi delle tabelle servono ai passi 7 e 10.
3. Orario: mai la domenica fra le 03:00 e le 04:30 UTC (sonda e backup).
   Nessun push su master fino al passo 10: un deploy riaccenderebbe l'app a
   import in corso.
4. Spegnere l'app, solo il servizio dell'app e mai MySQL: Deployments,
   deployment attivo, menu ⋮, Remove (finisce nella cronologia). L'import
   ricrea una tabella alla volta: con l'app accesa, richieste e promemoria
   (ogni 5 minuti) trovano tabelle mancanti o a metà, e una scrittura può
   bloccare l'import.
5. Aprire l'accesso: servizio MySQL (controllare che sia lui), Settings,
   Networking, TCP Proxy sulla porta 3306. Host, porta, utente, password e
   nome del database sono in MYSQL_PUBLIC_URL
   (mysql://UTENTE:PASSWORD@HOST:PORTA/NOMEDB). Nessuna variabile va toccata.
   Se la connessione va in timeout, Restart del deployment di MySQL (forum
   di Railway, non documentato), mai Remove. Le istruzioni SQL dei passi
   seguenti si scrivono nel client:
     mysql --default-character-set=utf8mb4 -h HOST -P PORTA -u UTENTE -p NOMEDB
6. Se il database di oggi si legge ancora, salvarne lo stato: è l'unica
   fonte dei dati arrivati dopo il backup, e la via per tornare indietro.
   La copia, da PowerShell, dalla radice del repository (mysql+pymysql://
   al posto di mysql://):
     $env:DATABASE_URL = "mysql+pymysql://UTENTE:PASSWORD@HOST:PORTA/NOMEDB"
     ./venv/Scripts/python.exe -c "import os; from sqlalchemy import create_engine; from backend.services.backup_service import crea_dump_sql; open(os.path.expanduser('~/Documents/vgc-prima-del-ripristino.sql'), 'w', encoding='utf-8', newline='\n').write(crea_dump_sql(create_engine(os.environ['DATABASE_URL'])))"
   Poi nel client, annotando i risultati:
     SET SESSION information_schema_stats_expiry = 0;
     SELECT table_name, auto_increment FROM information_schema.tables WHERE table_schema = DATABASE() AND auto_increment IS NOT NULL;
     SET SESSION group_concat_max_len = 1000000;
     SELECT GROUP_CONCAT(id) FROM bookings WHERE status = 'confirmed' AND reminder_sent = 0;
     SELECT GROUP_CONCAT(id) FROM bookings WHERE status = 'confirmed' AND review_email_sent = 0;
     SELECT * FROM availability_rules; SELECT * FROM availability_exceptions;
     SELECT id, start_time, package_id FROM bookings WHERE status = 'confirmed' AND start_time > 'AAAA-MM-GG HH:MM:SS';
     SELECT id, sessioni_usate, annullato_at, storno_cents FROM packages;
   I contatori, non MAX(id): se le righe più nuove sono state cancellate,
   MAX(id) sta sotto gli id già usati. La prima riga toglie la cache di
   MySQL, che li darebbe vecchi. Nella penultima SELECT va l'ora di
   "Generato il" (passo 2, in UTC): una sessione spostata o convertita dopo
   il backup cominciava dopo quel momento, prima e dopo l'operazione, e
   compare anche se intanto è già iniziata.
7. SHOW TABLES, e cancellare le tabelle che il file non contiene
   (SET FOREIGN_KEY_CHECKS=0; DROP TABLE nome;). Oggi capita con
   ore_prenotate e un file anteriore al 21/11: lasciata lì, la migrazione
   che la crea fallisce a ogni riavvio (1050) e le prenotazioni non vanno.
8. Importare, sempre con cmd /c: PowerShell 5.1 rifiuta <, e
   Get-Content file.sql | mysql cambia accenti ed emoji in ? senza errori.
     cmd /c "mysql --default-character-set=utf8mb4 -h HOST -P PORTA -u UTENTE -p NOMEDB < C:\percorso\file.sql"
   Il nome del database va sempre scritto: il file non lo contiene e
   sovrascrive quello che trova. Un "ERROR ... at line N" vuol dire import a
   metà: si rilancia il file intero, che ricomincia da capo.
9. Prima di riaccendere, nel client, con i risultati del passo 6:
   - ALTER TABLE t AUTO_INCREMENT = N, per ogni tabella: il file riporta i
     contatori al giorno del backup, e gli id usati dopo verrebbero
     riassegnati (il cookie di un cliente, gli eventi Calendar
     "prenotazione N");
   - UPDATE bookings SET reminder_sent = 1 WHERE id NOT IN (primo elenco);
     UPDATE bookings SET review_email_sent = 1 WHERE id NOT IN (secondo elenco);
     con un elenco vuoto, senza WHERE: NOT IN (NULL) non aggiorna niente.
     Il file rimette a 0 le email partite dopo il backup e riporta
     confermate le prenotazioni annullate o cancellate su richiesta: i job,
     5 e 60 minuti dopo il passo 10, le manderebbero di nuovo, anche a chi
     ha chiesto di essere cancellato.
   - le prenotazioni spostate dopo il backup: la penultima SELECT del passo
     6, rifatta qui, le mostra con start_time diverso da quello annotato. Si
     rimettono all'orario annotato, prima togliendo le righe di tutte (così
     una non trova l'ora di un'altra ancora occupata), poi una per una:
       DELETE FROM ore_prenotate WHERE booking_id IN (elenco delle spostate);
       UPDATE bookings SET start_time = 'orario annotato' WHERE id = N;
       INSERT INTO ore_prenotate (inizio, booking_id) VALUES ('orario annotato', N);
     con una riga di ore_prenotate per ora della sessione (una sessione da 2
     ore ne ha due, la seconda un'ora dopo). Il loro evento Calendar è già
     all'ora nuova e il cliente ha già l'email; il promemoria segue gli
     elenchi qui sopra. Qui e non dal pannello: Sposta rifiuta le sessioni
     già iniziate e manderebbe di nuovo email e promemoria. Un 1062
     sull'INSERT (qui o al passo 11) vuol dire che l'ora era di una
     prenotazione cancellata dopo il backup, qui ancora confermata: si tolgono
     prima le sue righe (DELETE FROM ore_prenotate WHERE booking_id = M) e al
     passo 11 la si cancella dal pannello come le altre.
10. Riaccendere: Redeploy del deployment rimosso. Prima di servire
    richieste l'app applica le migrazioni mancanti; fino ad allora il codice
    di oggi girerebbe sullo schema del backup (con un file anteriore al 36a
    creare una regola dà 1364), per questo si riaccende solo a import
    finito. Nei Deploy Logs "Migrazioni eseguite con successo" e nessun
    avviso Discord; poi /health. Subito dopo, dal pannello, regole e blocchi
    come al passo 6: il sito vende ore da quel momento.
11. Rimettere a posto, il proxy ancora aperto: clienti, pacchetti,
    richieste di pacchetto, prenotazioni, recensioni e note nati dopo il
    backup si reinseriscono con il loro id, in quest'ordine (una richiesta
    attivata referenzia il suo pacchetto), dalla copia del passo 6 (il pannello
    non li crea); ogni prenotazione con le sue righe in ore_prenotate, una
    per ora, che sono la difesa contro la doppia vendita, e solo dopo si
    toglie il suo evento Calendar, che fino ad allora tiene l'ora bloccata.
    Le prenotazioni annullate dopo il backup si annullano dal pannello, le
    cancellazioni su richiesta si rifanno. Solo dopo questi annullamenti,
    che restituiscono crediti ai pacchetti: le prenotazioni convertite dopo
    il backup (package_id diverso nella penultima SELECT del passo 6)
    riprendono il pacchetto annotato con
      UPDATE bookings SET package_id = P, price_cents = 0 WHERE id = N;
    e i pacchetti che il file contiene riprendono dall'ultima SELECT del
    passo 6 sessioni_usate, annullato_at e storno_cents, dove sono diversi:
    così contano anche conversioni, prenotazioni, cancellazioni e Annulla
    arrivati dopo il backup. Non con Converti dal pannello: scalerebbe una
    seconda volta il credito di un pacchetto reinserito qui sopra, che conta
    già la conversione, e rifiuta le sessioni già iniziate.
12. Togliere il TCP Proxy dal servizio MySQL e chiudere la finestra di
    PowerShell, che contiene DATABASE_URL. Cancellare dal PC il file e la
    copia: contengono dati personali.
"""

import os
import io
import logging
from datetime import datetime, timedelta, timezone
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseUpload
from dotenv import load_dotenv
from backend.services.google_oauth_service import credenziali_oauth_google, verifica_credenziali_google

load_dotenv()

# Riusa il client OAuth di Gmail (stessa app registrata, con in più lo
# scope Drive), ma un refresh token distinto: se uno dei due viene revocato
# o scade, l'altra integrazione continua a funzionare.
GMAIL_CLIENT_ID = os.getenv("GMAIL_CLIENT_ID")
GMAIL_CLIENT_SECRET = os.getenv("GMAIL_CLIENT_SECRET")
DRIVE_REFRESH_TOKEN = os.getenv("DRIVE_REFRESH_TOKEN")
DRIVE_FOLDER_ID = os.getenv("GOOGLE_DRIVE_BACKUP_FOLDER_ID")

BACKUP_RETENTION_DAYS = int(os.getenv("BACKUP_RETENTION_DAYS", "30"))

# Dettaglio implementativo del dump, non una scelta operativa: per questo
# non è configurabile da variabile d'ambiente.
RIGHE_PER_INSERT = 500

logger = logging.getLogger(__name__)


def verifica_credenziali_drive() -> bool:
    """Verifica che il refresh token Drive sia ancora spendibile.

    Prima che questa sonda esistesse, un token Drive morto si scopriva solo
    dal fallimento del backup: a copia di sicurezza già saltata. Il
    meccanismo è in `verifica_credenziali_google`, identico a quello di
    Gmail e Calendar.

    Un token assente conta come guasto, coerentemente con
    `esegui_backup_database`, che già oggi restituisce False quando
    l'integrazione non è configurata: in entrambi i casi il database resta
    senza copia, ed è quello che va segnalato.
    """
    return verifica_credenziali_google(
        "Drive",
        lambda: credenziali_oauth_google(DRIVE_REFRESH_TOKEN, GMAIL_CLIENT_ID, GMAIL_CLIENT_SECRET)
    )


def _get_drive_service():
    credenziali = credenziali_oauth_google(DRIVE_REFRESH_TOKEN, GMAIL_CLIENT_ID, GMAIL_CLIENT_SECRET)
    return build("drive", "v3", credentials=credenziali)


def crea_dump_sql(engine) -> str:
    """Genera un dump SQL completo (schema e dati) del database.

    Il risultato è un file .sql standard, che dichiara da sé la propria
    codifica. Come ripristinarlo: in cima a questo modulo. `engine` è un
    parametro esplicito e non un import diretto per poter passare un motore
    diverso nei test.
    """
    connessione = engine.raw_connection()
    try:
        cursore = connessione.cursor()
        cursore.execute("SHOW TABLES")
        tabelle = [riga[0] for riga in cursore.fetchall()]

        righe_dump = [
            "-- Backup automatico VGC Coaching",
            f"-- Generato il {datetime.now(timezone.utc).isoformat()} UTC",
            "SET FOREIGN_KEY_CHECKS=0;",
            # Il file è UTF-8 (vedi _carica_su_drive), ma senza questa riga
            # il server lo legge nella codifica scelta dal client `mysql`:
            # su Windows quella della console (cp850), e accenti, apostrofi
            # ed emoji tornano corrotti ("è" diventa "├¿") senza alcun
            # errore. utf8mb4 e non utf8: le emoji occupano 4 byte.
            "SET NAMES utf8mb4;",
            ""
        ]

        # I nomi delle tabelle provengono da SHOW TABLES sullo schema
        # stesso, mai da input esterno: l'interpolazione è sicura.
        for tabella in tabelle:
            cursore.execute(f"SHOW CREATE TABLE `{tabella}`")
            _, create_stmt = cursore.fetchone()
            righe_dump.append(f"DROP TABLE IF EXISTS `{tabella}`;")
            righe_dump.append(create_stmt + ";")
            righe_dump.append("")

            cursore.execute(f"SELECT * FROM `{tabella}`")
            colonne = [descrizione[0] for descrizione in cursore.description]
            righe = cursore.fetchall()

            if righe:
                colonne_sql = ", ".join(f"`{c}`" for c in colonne)
                # INSERT multi-riga: con uno statement per riga il
                # ripristino richiederebbe un round-trip per ogni record.
                for inizio in range(0, len(righe), RIGHE_PER_INSERT):
                    blocco = righe[inizio:inizio + RIGHE_PER_INSERT]
                    # connessione.escape() converte ogni valore Python nel
                    # letterale SQL corretto (quoting, NULL, date).
                    valori_blocco = ", ".join(
                        "(" + ", ".join(connessione.escape(v) for v in riga) + ")"
                        for riga in blocco
                    )
                    righe_dump.append(f"INSERT INTO `{tabella}` ({colonne_sql}) VALUES {valori_blocco};")
                righe_dump.append("")

        righe_dump.append("SET FOREIGN_KEY_CHECKS=1;")
        return "\n".join(righe_dump)
    finally:
        connessione.close()


def _carica_su_drive(servizio, contenuto: str, nome_file: str):
    media = MediaIoBaseUpload(
        io.BytesIO(contenuto.encode("utf-8")),
        mimetype="application/sql"
    )
    servizio.files().create(
        body={"name": nome_file, "parents": [DRIVE_FOLDER_ID]},
        media_body=media,
        fields="id"
    ).execute()


def _elimina_backup_scaduti(servizio):
    """Elimina dalla cartella Drive i backup oltre la retention configurata.

    Senza, i file si accumulerebbero indefinitamente al ritmo di uno al
    giorno.
    """
    soglia = (datetime.now(timezone.utc) - timedelta(days=BACKUP_RETENTION_DAYS)).strftime("%Y-%m-%dT%H:%M:%S")
    risultato = servizio.files().list(
        q=f"'{DRIVE_FOLDER_ID}' in parents and createdTime < '{soglia}'",
        fields="files(id, name)"
    ).execute()

    for file in risultato.get("files", []):
        servizio.files().delete(fileId=file["id"]).execute()
        logger.info(f"Backup scaduto eliminato da Drive: {file['name']}")


def esegui_backup_database(engine) -> bool:
    """Esegue dump, upload e pulizia dei backup scaduti.

    Restituisce l'esito invece di propagare l'eccezione: è il chiamante a
    decidere come segnalare un fallimento. Restituisce False anche quando
    l'integrazione non è configurata.
    """
    if not DRIVE_FOLDER_ID or not DRIVE_REFRESH_TOKEN:
        logger.warning("GOOGLE_DRIVE_BACKUP_FOLDER_ID o DRIVE_REFRESH_TOKEN non configurati — salto il backup")
        return False

    try:
        dump = crea_dump_sql(engine)
        nome_file = f"vgc-coaching-backup-{datetime.now(timezone.utc).strftime('%Y-%m-%d_%H%M')}.sql"

        servizio = _get_drive_service()
        _carica_su_drive(servizio, dump, nome_file)
        _elimina_backup_scaduti(servizio)

        logger.info(f"Backup database completato: {nome_file}")
        return True
    except Exception:
        logger.exception("Backup database fallito")
        return False
