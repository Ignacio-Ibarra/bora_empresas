"""partes y vínculos (STUB)

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-29

STUB: la cadena de migraciones existe pero `upgrade` y `downgrade` todavía no hacen nada. Lo que va a crear está descripto abajo
(plan completo en docs/plan_nucleo.md y diagrama en docs/modelo_de_datos.html).

partes.partes                                     -- supertipo: una persona física o una empresa
    parte_id bigint identity PK, tipo text check (fisica | juridica),
    persona_id bigint null FK personas.personas_fisicas UNIQUE, empresa_id bigint null FK empresas.empresas UNIQUE
    CHECK exactamente una de las dos, según tipo
partes.vinculos                                   -- socio, gerente, director, presidente, síndico... en un período
    vinculo_id PK, parte_id FK, empresa_id FK, rol text check (...), cuotas numeric null, porcentaje numeric null,
    tipo_fuente FK, fuente_ref (de quien lo abre), fuente_cierre_ref null, desde date not null, hasta date null
    EXCLUDE USING gist (parte_id WITH =, empresa_id WITH =, rol WITH =, daterange(desde, hasta, '[)') WITH &&)
(la tenencia es dato del rol 'socio': cuando cambia por una cesión se cierra el período y se abre otro)
"""
from alembic import context, op  # noqa: F401  (context.config.attributes["schemas"] va a traer los schemas del núcleo)
import sqlalchemy as sa  # noqa: F401

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # TODO(0011): implementar lo descripto en el docstring.
    pass


def downgrade() -> None:
    # TODO(0011): deshacer upgrade.
    pass
