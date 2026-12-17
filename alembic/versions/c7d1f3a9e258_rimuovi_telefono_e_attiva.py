"""rimuovi users.telefono e availability_rules.attiva

Revision ID: c7d1f3a9e258
Revises: a4c8e2f6b913
Create Date: 2026-12-17 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c7d1f3a9e258'
down_revision: Union[str, Sequence[str], None] = 'a4c8e2f6b913'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Pezzo 36b, seconda metà della voce 36 (P6a = P6b = A). Dal 36a
    # (94ff8a0) il codice non nomina più le due colonne, e la migrazione di
    # allora ha svuotato i telefoni ed eliminato le regole spente: qui
    # spariscono senza che nessuna versione in esecuzione se ne accorga,
    # nemmeno quella vecchia che durante il deploy serve ancora le richieste
    # (expand/contract: prima il codice, poi i dati).
    #
    # Rieseguibile, come la rimozione degli slot (73c43b7f05e4): su MySQL ogni
    # DROP si salva subito, e una migrazione fallita a metà ripartirebbe al
    # riavvio provando a togliere una colonna che non c'è più, con un errore a
    # ogni avvio. Per questo ogni passo guarda prima lo stato reale del
    # database. Nessuna delle due colonne ha indici o chiavi esterne.
    ispettore = sa.inspect(op.get_bind())

    if "telefono" in {c["name"] for c in ispettore.get_columns("users")}:
        op.drop_column("users", "telefono")

    if "attiva" in {c["name"] for c in ispettore.get_columns("availability_rules")}:
        op.drop_column("availability_rules", "attiva")


def downgrade() -> None:
    """Downgrade schema."""
    # Ricrea le colonne come le aveva lasciate il 36a: telefono vuoto, attiva
    # NOT NULL con default 1, quindi ogni regola rinasce accesa. I dati non
    # tornano, ma il 36a li aveva già svuotati o eliminati: stanno solo nei
    # backup.
    op.add_column("users", sa.Column("telefono", sa.String(length=20), nullable=True))
    op.add_column(
        "availability_rules",
        sa.Column("attiva", sa.Boolean(), nullable=False, server_default=sa.text("1")),
    )
