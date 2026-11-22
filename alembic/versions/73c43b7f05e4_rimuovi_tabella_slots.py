"""rimuovi la tabella slots e i collegamenti da bookings

Revision ID: 73c43b7f05e4
Revises: b7e1c9d24a60
Create Date: 2026-11-22 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '73c43b7f05e4'
down_revision: Union[str, Sequence[str], None] = 'b7e1c9d24a60'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Ultimo passo della rimozione degli slot (decisione P9, pezzo 4.6c). Dal
    # 4.6b il codice non li nomina più: tabella e colonne spariscono senza
    # che nessuna versione in esecuzione se ne accorga, nemmeno quella
    # vecchia che durante il deploy serve ancora le richieste
    # (expand/contract: prima il codice, poi i dati).
    #
    # Rieseguibile, e non per scrupolo. Su MySQL ogni DROP si salva subito:
    # non c'è una transazione che annulli i passi già fatti se uno successivo
    # fallisce. Fallita a metà, la migrazione non risulterebbe applicata e al
    # riavvio ripartirebbe da capo, provando a togliere quello che non c'è
    # più: un errore a ogni avvio. Per questo ogni passo guarda prima lo
    # stato reale del database.
    ispettore = sa.inspect(op.get_bind())

    # Prima le chiavi esterne: MySQL non toglie una colonna che una chiave
    # usa. I nomi si leggono qui, non si scrivono a mano: quella di slot_id è
    # nata senza nome (crea_tabelle_iniziali) e MySQL l'ha battezzata da sé,
    # bookings_ibfk_1 sul database locale, non è detto in produzione.
    for chiave in ispettore.get_foreign_keys("bookings"):
        if chiave["referred_table"] == "slots":
            op.drop_constraint(chiave["name"], "bookings", type_="foreignkey")

    # Con la colonna MySQL toglie anche l'indice che aveva creato per la chiave.
    colonne = {c["name"] for c in ispettore.get_columns("bookings")}
    for colonna in ("slot_id", "slot_id_secondario"):
        if colonna in colonne:
            op.drop_column("bookings", colonna)

    # ix_slots_id e ix_slots_start_time spariscono con la tabella.
    if ispettore.has_table("slots"):
        op.drop_table("slots")


def downgrade() -> None:
    """Downgrade schema."""
    # Ricrea la struttura, non i dati: tabella vuota, colonne a NULL. Basta a
    # far ripartire il codice del 4.6b, che non li legge; gli slot e i
    # collegamenti di prima stanno solo nel backup.
    op.create_table(
        "slots",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("start_time", sa.DateTime(), nullable=False),
        sa.Column("duration_hours", sa.Integer(), nullable=False),
        sa.Column("is_available", sa.Boolean(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("blocked_external", sa.Boolean(), nullable=False),
        sa.Column("blocked_admin", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_slots_id", "slots", ["id"], unique=False)
    op.create_index("ix_slots_start_time", "slots", ["start_time"], unique=False)
    op.add_column("bookings", sa.Column("slot_id", sa.Integer(), nullable=True))
    op.add_column("bookings", sa.Column("slot_id_secondario", sa.Integer(), nullable=True))
    # Senza nome, come in origine: MySQL la battezza da sé, e l'upgrade la
    # ritrova leggendo il database.
    op.create_foreign_key(None, "bookings", "slots", ["slot_id"], ["id"])
    op.create_foreign_key("fk_bookings_slot_id_secondario", "bookings", "slots", ["slot_id_secondario"], ["id"])
