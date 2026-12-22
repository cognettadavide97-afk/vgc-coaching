"""crea tabella package_requests

Revision ID: e9a3c6b1d752
Revises: c7d1f3a9e258
Create Date: 2026-12-22 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e9a3c6b1d752'
down_revision: Union[str, Sequence[str], None] = 'c7d1f3a9e258'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Voce 82b-1: le richieste di pacchetto salvate, con il loro stato. Il
    # perché delle colonne sta in backend/models/package_request.py. Nessuno
    # scrive ancora in questa tabella: il sito comincia a salvarci le
    # richieste solo nell'82b-4, quando il pannello sa già mostrarle.
    #
    # Rieseguibile, come c7d1f3a9e258: su MySQL ogni DDL si salva subito, e una
    # migrazione fallita a metà (tabella creata, indice no) ripartirebbe al
    # riavvio provando a creare una tabella che c'è già, con un errore a ogni
    # avvio. Per questo ogni passo guarda prima lo stato reale del database.
    #
    # Nessun indice a mano su user_id e package_id: MySQL ne crea uno da sé
    # per ogni chiave esterna che non ne trova già uno (vedi 8d2f4b6a1e93).
    # Le chiavi esterne hanno un nome, così un downgrade o un errore le
    # nomina in modo leggibile.
    ispettore = sa.inspect(op.get_bind())

    if "package_requests" not in ispettore.get_table_names():
        op.create_table(
            'package_requests',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('user_id', sa.Integer(), nullable=False),
            sa.Column('tipo', sa.String(length=20), nullable=False),
            sa.Column('messaggio', sa.Text(), nullable=True),
            sa.Column('stato', sa.String(length=20), nullable=False),
            sa.Column('motivo', sa.String(length=500), nullable=True),
            sa.Column('package_id', sa.Integer(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.Column('chiusa_at', sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint('id'),
            sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_package_requests_user_id'),
            sa.ForeignKeyConstraint(['package_id'], ['packages.id'], name='fk_package_requests_package_id'),
        )

    indici = {i["name"] for i in sa.inspect(op.get_bind()).get_indexes("package_requests")}
    if op.f('ix_package_requests_id') not in indici:
        op.create_index(op.f('ix_package_requests_id'), 'package_requests', ['id'], unique=False)
    if op.f('ix_package_requests_stato') not in indici:
        op.create_index(op.f('ix_package_requests_stato'), 'package_requests', ['stato'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    # Le richieste salvate si perdono: restano solo nei backup.
    op.drop_table('package_requests')
