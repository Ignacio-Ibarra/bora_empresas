"""sincronización de la ficha con el parseo actual de los avisos

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-28

Si el parseo de un aviso cambia (se reparsea con otro modelo o se corrige), la ficha guardada queda vieja. El chequeo compara
los hashes y deja acá el resultado, para mostrarlo sin volver a pedir los parseos.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    schema = op.get_context().version_table_schema
    op.add_column(
        "ficha_vigente",
        sa.Column("sincronizacion", sa.Text, nullable=False, server_default="al_dia"),
        schema=schema,
    )
    op.add_column("ficha_vigente", sa.Column("sincronizacion_detalle", postgresql.JSONB, nullable=True), schema=schema)
    op.add_column("ficha_vigente", sa.Column("sincronizada_en", sa.DateTime(timezone=True), nullable=True), schema=schema)
    op.create_check_constraint(
        "ck_ficha_sincronizacion", "ficha_vigente", "sincronizacion in ('al_dia', 'desactualizada')", schema=schema
    )


def downgrade() -> None:
    schema = op.get_context().version_table_schema
    op.drop_constraint("ck_ficha_sincronizacion", "ficha_vigente", schema=schema)
    op.drop_column("ficha_vigente", "sincronizada_en", schema=schema)
    op.drop_column("ficha_vigente", "sincronizacion_detalle", schema=schema)
    op.drop_column("ficha_vigente", "sincronizacion", schema=schema)
