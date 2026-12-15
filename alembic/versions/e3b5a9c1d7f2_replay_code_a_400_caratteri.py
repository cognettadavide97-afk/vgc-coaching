"""replay_code di bookings da 200 a 400 caratteri

Revision ID: e3b5a9c1d7f2
Revises: 73c43b7f05e4
Create Date: 2026-12-15 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e3b5a9c1d7f2'
down_revision: Union[str, Sequence[str], None] = '73c43b7f05e4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Pezzo 9.3a, voce 49. Un link completo di un replay Showdown è di circa
    # 111 caratteri, e per un best of 3 i clienti ne incollano tre: oltre i
    # 200 della colonna MySQL rifiutava la scrittura (1406) e la prenotazione
    # dava un 500.
    #
    # Allargare è il cambio di struttura più sicuro: tutto quello che ci
    # stava prima ci sta ancora, e la versione vecchia che durante il deploy
    # serve ancora le richieste funziona con la colonna più larga. Rieseguita
    # non fa danni: portare a 400 una colonna già da 400 non cambia nulla.
    op.alter_column(
        "bookings", "replay_code",
        existing_type=sa.String(length=200),
        type_=sa.String(length=400),
        existing_nullable=True,
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Riporta la colonna a 200. Fallisce, su MySQL in modalità strict, se nel
    # frattempo è stato salvato un replay più lungo: va accorciato o tolto a
    # mano prima, decidendo cosa perdere.
    op.alter_column(
        "bookings", "replay_code",
        existing_type=sa.String(length=400),
        type_=sa.String(length=200),
        existing_nullable=True,
    )
