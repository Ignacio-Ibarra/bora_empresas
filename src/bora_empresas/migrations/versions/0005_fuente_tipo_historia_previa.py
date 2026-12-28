"""fuente_tipo: se agrega 'historia_previa'

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-28

bora_historia (`Fuente`) tiene tres valores: asuntos, historia_previa y regex. El check de `empresa_aviso.fuente_tipo` no incluía
`historia_previa`, así que un aviso clasificado por esa regla de respaldo no se habría podido guardar.
"""
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

NUEVO = "fuente_tipo in ('asuntos', 'rubro', 'regex', 'domicilio_llm', 'historia_previa')"
VIEJO = "fuente_tipo in ('asuntos', 'rubro', 'regex', 'domicilio_llm')"


def upgrade() -> None:
    schema = op.get_context().version_table_schema
    op.drop_constraint("ck_empresa_aviso_fuente_tipo", "empresa_aviso", schema=schema)
    op.create_check_constraint("ck_empresa_aviso_fuente_tipo", "empresa_aviso", NUEVO, schema=schema)


def downgrade() -> None:
    schema = op.get_context().version_table_schema
    op.drop_constraint("ck_empresa_aviso_fuente_tipo", "empresa_aviso", schema=schema)
    op.create_check_constraint("ck_empresa_aviso_fuente_tipo", "empresa_aviso", VIEJO, schema=schema)
