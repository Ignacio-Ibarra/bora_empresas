"""persona: corrección manual (DNI, CUIT, nombre) con el original del parseo

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-29

Una persona puede corregirse a mano (por ejemplo, alguien encuentra el DNI de un titular que el aviso no traía). Para que la corrección
sobreviva al regenerar la empresa, la persona guarda lo que salió del parseo (`*_original`): con eso se la reconoce aunque ya no
coincida con su DNI o nombre corregidos, igual que el evento guarda `datos_original`.
"""
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    schema = op.get_context().version_table_schema
    op.add_column("persona", sa.Column("nombre_original", sa.Text, nullable=True), schema=schema)
    op.add_column("persona", sa.Column("dni_original", sa.BigInteger, nullable=True), schema=schema)
    op.add_column("persona", sa.Column("cuit_original", sa.BigInteger, nullable=True), schema=schema)
    op.add_column("persona", sa.Column("corregido_por", sa.Text, nullable=True), schema=schema)
    op.add_column("persona", sa.Column("corregido_en", sa.DateTime(timezone=True), nullable=True), schema=schema)
    # Lo que ya hay vino del parseo: es su original.
    op.execute(f'UPDATE "{schema}".persona SET nombre_original = nombre, dni_original = dni, cuit_original = cuit')
    op.alter_column("persona", "nombre_original", nullable=False, schema=schema)
    op.create_check_constraint(
        "ck_persona_correccion", "persona", "(corregido_por is null) = (corregido_en is null)", schema=schema
    )


def downgrade() -> None:
    schema = op.get_context().version_table_schema
    op.drop_constraint("ck_persona_correccion", "persona", schema=schema)
    for columna in ("corregido_en", "corregido_por", "cuit_original", "dni_original", "nombre_original"):
        op.drop_column("persona", columna, schema=schema)
