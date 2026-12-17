"""attiva con default 1 e regole spente eliminate, telefono svuotato

Revision ID: a4c8e2f6b913
Revises: e3b5a9c1d7f2
Create Date: 2026-12-17 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a4c8e2f6b913'
down_revision: Union[str, Sequence[str], None] = 'e3b5a9c1d7f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Pezzo 36a, decisioni P6a e P6b = A: il codice smette di nominare
    # `telefono` e `attiva`, e le colonne spariscono nel 36b (expand/contract:
    # prima il codice, poi le colonne, perché durante il deploy la versione
    # vecchia serve ancora le richieste e le legge). Tre passi, tutti innocui
    # per quella versione.
    #
    # Le righe toccate qui stanno nel backup che run_migrations fa prima di
    # migrare, se riesce: se fallisce (o Drive non è configurato) si procede
    # comunque, e restano solo nell'ultimo backup settimanale.
    ispettore = sa.inspect(op.get_bind())

    # 1. Il telefono. Nessun modulo lo chiedeva, ma fino al pezzo 8.3 il
    #    POST /users/ pubblico lo salvava se qualcuno lo mandava chiamando il
    #    server a mano. Il codice nuovo non lo azzera più nell'anonimizzazione
    #    e l'informativa non lo nomina: svuotato qui, l'informativa è vera dal
    #    deploy, qualunque cosa ci fosse. La versione vecchia non lo scrive più
    #    (nessun chiamante di get_or_create_user lo passa), quindi non rientra.
    if "telefono" in {c["name"] for c in ispettore.get_columns("users")}:
        op.execute(sa.text("UPDATE users SET telefono = NULL WHERE telefono IS NOT NULL"))

    colonne = {c["name"] for c in ispettore.get_columns("availability_rules")}
    if "attiva" not in colonne:
        return

    # 2. Le regole spente non producevano ore. Il codice nuovo non filtra più
    #    su `attiva`: lasciate lì, tornerebbero in vendita. Eliminate, il sito
    #    vende esattamente le ore di prima. Nessun endpoint scriveva False,
    #    quindi di solito non ce ne sono.
    op.execute(sa.text("DELETE FROM availability_rules WHERE attiva = 0"))

    # 3. La colonna è NOT NULL e il suo True lo metteva Python (default=True
    #    nel model), non il database. Il codice nuovo non la nomina più
    #    nell'INSERT: senza un default del database MySQL in modalità strict
    #    rifiuterebbe ogni regola nuova (1364, "doesn't have a default value").
    #
    #    Rieseguita non fa danni: UPDATE e DELETE non trovano più niente, e
    #    rimettere lo stesso default non cambia nulla.
    op.alter_column(
        "availability_rules", "attiva",
        existing_type=sa.Boolean(),
        existing_nullable=False,
        server_default=sa.text("1"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Toglie il default del database: il codice di prima mette True da sé.
    # I telefoni svuotati e le regole spente eliminate non tornano: stanno
    # solo nei backup (vedi sopra).
    op.alter_column(
        "availability_rules", "attiva",
        existing_type=sa.Boolean(),
        existing_nullable=False,
        server_default=None,
    )
