"""domicilios de personas y empresas (STUB)

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-29

STUB: la cadena de migraciones existe pero `upgrade` y `downgrade` todavía no hacen nada. Lo que va a crear está descripto abajo
(plan completo en docs/plan_nucleo.md y diagrama en docs/modelo_de_datos.html).

domicilios.domicilios_partes                      -- una sola tabla para personas y empresas (via partes)
    domicilio_parte_id PK, domicilio_id FK, parte_id FK partes.partes,
    tipo_domicilio text check (sede | legal | fiscal | real | especial), tipo_fuente FK, fuente_ref, desde, hasta
    EXCLUDE (parte_id, tipo_domicilio, daterange) -- un domicilio de cada tipo a la vez
"""
from alembic import context, op  # noqa: F401  (context.config.attributes["schemas"] va a traer los schemas del núcleo)
import sqlalchemy as sa  # noqa: F401

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # TODO(0012): implementar lo descripto en el docstring.
    pass


def downgrade() -> None:
    # TODO(0012): deshacer upgrade.
    pass
