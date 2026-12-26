"""Richiesta di attivazione di un pacchetto dal sito pubblico.

Non crea alcun pacchetto: i pagamenti non passano dall'applicazione. Dalla
voce 82b-4 salva la richiesta in package_requests, "in_attesa", e avvisa
cliente e coach; il coach la attiva dalla sezione Richieste del pannello una
volta incassato il pagamento (routers/admin/packages.py), o la rifiuta.
Prima la richiesta esisteva solo come email e messaggio Discord, e il coach
ritrovava il cliente a mano nella lista Clienti.

Dalla voce 82a serve il login Discord, come per prenotare. Prima era un
modulo pubblico con nome ed email scritti a mano: la richiesta creava una
riga cliente con quell'email, il login Discord ne creava un'altra se
l'email di Discord era diversa, e il coach assegnava il pacchetto alla
riga che il login non avrebbe mai ritrovato.
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from backend.database import get_db
from backend.models.users import User
from backend.models.package_request import PackageRequest
from backend.schemas.pacchetto_richiesta import PacchettoRichiestaCreate
from backend.routers.users import get_studente
from backend.services.listino_service import CATALOGO_PACCHETTI
from backend.services.email_service import (
    invia_conferma_richiesta_pacchetto,
    invia_notifica_richiesta_pacchetto_admin
)
from backend.services.discord_service import invia_richiesta_pacchetto_discord
from backend.rate_limit import limiter

router = APIRouter(prefix="/pacchetti-richieste", tags=["Pacchetti"])


@router.post("/")
@limiter.limit("5/minute")
def richiedi_pacchetto(
    request: Request,
    richiesta: PacchettoRichiestaCreate,
    studente: User = Depends(get_studente),
    db: Session = Depends(get_db)
):
    # Senza cookie, 401 login_richiesto (voce 82a). Il cliente è quello del
    # token, mai quello del corpo: è la stessa riga con cui poi prenoterà,
    # quindi il pacchetto che il coach le assegna compare al login. Il tag
    # c'è sempre, perché il login lo riscrive a ogni accesso.
    # db è la stessa sessione che get_studente ha usato per leggere il
    # cliente: FastAPI risolve get_db una volta sola per richiesta.
    nome_pacchetto = CATALOGO_PACCHETTI[richiesta.tipo]["nome"]

    # Una seconda richiesta dello stesso pacchetto mentre la prima aspetta
    # non aggiunge niente: 409, e nessuna notifica (decisione D3 del 22/12).
    # Un pacchetto diverso, o una nuova richiesta dopo che la precedente è
    # stata attivata o rifiutata, passano. È una lettura e poi una
    # scrittura: due invii davvero simultanei possono creare due righe, e
    # il coach ne rifiuta una (rischio accettato, D3b). L'Attiva resta
    # protetta riga per riga (_chiudi_richiesta).
    gia_in_attesa = db.query(PackageRequest.id).filter(
        PackageRequest.user_id == studente.id,
        PackageRequest.tipo == richiesta.tipo,
        PackageRequest.stato == "in_attesa"
    ).first()
    if gia_in_attesa:
        raise HTTPException(status_code=409, detail="richiesta_pacchetto_in_attesa")

    # Prima il salvataggio, poi le notifiche, come in create_booking: il
    # coach non deve ricevere l'avviso di una richiesta che il pannello non
    # mostra. Se il commit fallisce non parte niente; le notifiche invece
    # non sollevano eccezioni, e la richiesta salvata resta.
    riga = PackageRequest(user_id=studente.id, tipo=richiesta.tipo, messaggio=richiesta.messaggio)
    db.add(riga)
    db.commit()
    # refresh rilegge i campi valorizzati all'inserimento (id, created_at):
    # l'id serve subito, nel riferimento dei log.
    db.refresh(riga)

    invia_conferma_richiesta_pacchetto(
        email_cliente=studente.email,
        nome_cliente=studente.nome,
        nome_pacchetto=nome_pacchetto,
        # Il numero della riga che il coach vede nel pannello.
        riferimento=f"richiesta {riga.id}"
    )

    invia_notifica_richiesta_pacchetto_admin(
        nome_cliente=studente.nome,
        email_cliente=studente.email,
        discord_tag=studente.discord_tag,
        nome_pacchetto=nome_pacchetto,
        messaggio=richiesta.messaggio
    )

    invia_richiesta_pacchetto_discord(
        nome_cliente=studente.nome,
        email_cliente=studente.email,
        discord_tag=studente.discord_tag,
        nome_pacchetto=nome_pacchetto,
        messaggio=richiesta.messaggio
    )

    return {"message": "Request received, we'll contact you shortly."}
