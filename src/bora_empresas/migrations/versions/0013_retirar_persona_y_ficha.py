"""vistas de conveniencia y retiro de persona (STUB)

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-29

STUB: la cadena de migraciones existe pero `upgrade` y `downgrade` todavía no hacen nada. Lo que va a crear está descripto abajo
(plan completo en docs/plan_nucleo.md y diagrama en docs/modelo_de_datos.html).

Se conserva `empresas.ficha_vigente`: la ficha, el estado y el estado a una fecha siguen saliendo de bora_consolidacion (no se toca).
vistas SQL de conveniencia sobre las tablas con vigencia: v_empresa_vigente (nombre actual), v_vinculos_vigentes
    -- el estado de las tablas a una fecha es `desde <= f and (hasta is null or hasta > f)`
se retira empresas.persona (evento.datos pasa a referenciar personas.personas_fisicas).
"""
from alembic import context, op  # noqa: F401  (context.config.attributes["schemas"] va a traer los schemas del núcleo)
import sqlalchemy as sa  # noqa: F401

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # TODO(0013): implementar lo descripto en el docstring.
    pass


def downgrade() -> None:
    # TODO(0013): deshacer upgrade.
    pass
