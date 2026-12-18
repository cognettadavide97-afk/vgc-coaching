"""Richiesta di attivazione di un pacchetto dal sito pubblico.

Non crea alcun pacchetto: i pagamenti non passano dall'applicazione,
quindi l'endpoint si limita a inoltrare la richiesta di contatto. Il
pacchetto viene assegnato dal pannello di amministrazione una volta
incassato.

Dalla voce 82a serve il login Discord, come per prenotare. Prima era un
modulo pubblico con nome ed email scritti a mano: la richiesta creava una
riga cliente con quell'email, il login Discord ne creava un'altra se
l'email di Discord era diversa, e il coach assegnava il pacchetto alla
riga che il login non avrebbe mai ritrovato.
"""

from fastapi import APIRouter, Depends, Request
from backend.models.users import User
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
    studente: User = Depends(get_studente)
):
    # Senza cookie, 401 login_richiesto (voce 82a). Il cliente è quello del
    # token, mai quello del corpo: è la stessa riga con cui poi prenoterà,
    # quindi il pacchetto che il coach le assegna compare al login. Il tag
    # c'è sempre, perché il login lo riscrive a ogni accesso.
    nome_pacchetto = CATALOGO_PACCHETTI[richiesta.tipo]["nome"]

    invia_conferma_richiesta_pacchetto(
        email_cliente=studente.email,
        nome_cliente=studente.nome,
        nome_pacchetto=nome_pacchetto,
        riferimento=f"cliente {studente.id}"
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
