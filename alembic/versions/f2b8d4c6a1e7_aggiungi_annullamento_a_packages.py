"""aggiungi annullamento a packages

Revision ID: f2b8d4c6a1e7
Revises: e9a3c6b1d752
Create Date: 2026-12-22 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f2b8d4c6a1e7'
down_revision: Union[str, Sequence[str], None] = 'e9a3c6b1d752'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Voce 82c-1: lo spazio per l'annullamento di un pacchetto (data e
    # rimborso). Il perché delle colonne sta in backend/models/package.py.
    # Nessuno le legge né le scrive ancora: le userà l'82c-2 in poi.
    #
    # Facoltative e senza default: i pacchetti già venduti restano validi
    # così come sono (vuoto = non annullato), senza riempire nulla.
    #
    # Rieseguibile, come e9a3c6b1d752: su MySQL ogni ALTER TABLE si salva
    # subito, e una migrazione fallita fra la prima colonna e la seconda
    # ripartirebbe al riavvio provando ad aggiungere una colonna che c'è già.
    colonne = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("packages")}
    if "annullato_at" not in colonne:
        op.add_column('packages', sa.Column('annullato_at', sa.DateTime(), nullable=True))
    if "storno_cents" not in colonne:
        op.add_column('packages', sa.Column('storno_cents', sa.Integer(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    # Gli annullamenti registrati si perdono: restano solo nei backup.
    op.drop_column('packages', 'storno_cents')
    op.drop_column('packages', 'annullato_at')
