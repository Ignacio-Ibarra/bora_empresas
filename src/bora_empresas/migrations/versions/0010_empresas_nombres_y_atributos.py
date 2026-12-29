"""empresas: nombres, atributos y renombre (STUB)

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-29

STUB: la cadena de migraciones existe pero `upgrade` y `downgrade` todavía no hacen nada. Lo que va a crear está descripto abajo
(plan completo en docs/plan_nucleo.md y diagrama en docs/modelo_de_datos.html).

ALTER TABLE empresas.empresa RENAME TO empresas     (y sus FKs/índices); agrega fecha_constitucion date null
empresas.razones_sociales (razon_social_id PK, razon_social text not null, razon_social_normalizada text not null UNIQUE)
empresas.empresas_nombres                         -- el nombre de la empresa en un momento dado
    empresa_nombre_id PK, empresa_id FK, razon_social_id FK, tipo_fuente FK tipos_fuente, fuente_ref text not null,
    desde date not null, hasta date null
    EXCLUDE USING gist (empresa_id WITH =, daterange(desde, hasta, '[)') WITH &&)      -- no se superponen
    UNIQUE parcial (empresa_id) where hasta is null                                     -- un solo nombre vigente
empresas.empresas_atributos                       -- objeto, capital, plazo, cierre de ejercicio, jurisdicción
    empresa_atributo_id PK, empresa_id FK, atributo text, valor jsonb, tipo_fuente FK, fuente_ref, desde, hasta
    EXCLUDE (empresa_id, atributo, daterange)
backfill: empresa.razon_social -> razones_sociales + empresas_nombres (desde = fecha_constitucion o alta); la columna
empresa.razon_social pasa a ser una vista en 0013.
"""
from alembic import context, op  # noqa: F401  (context.config.attributes["schemas"] va a traer los schemas del núcleo)
import sqlalchemy as sa  # noqa: F401

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # TODO(0010): implementar lo descripto en el docstring.
    pass


def downgrade() -> None:
    # TODO(0010): deshacer upgrade.
    pass
