"""schemas del núcleo y tipos de fuente

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-29

Paso 1 del núcleo del modelo (docs/plan_nucleo.md). Solo agrega: no toca nada existente.

- Los schemas `personas`, `domicilios` y `partes` los crea `env.py` junto con los demás (en tests, `<schema>_personas`, etc.;
  ver `db.schemas_nucleo`).
- La extensión `btree_gist` permite las restricciones de no superposición de períodos (`EXCLUDE USING gist`) de los pasos 0010 y 0011.
  Es una extensión «trusted»: la puede crear el dueño de la base. Vive en el schema `public` y no se borra al bajar la migración,
  porque puede estar en uso por otras cosas de la base.
- `tipos_fuente` (schema de la app): de dónde sale un dato (`bora`, `rns`, `padron`, `manual`). Las tablas con vigencia lo referencian
  con una clave foránea: sumar una fuente es insertar una fila, no una migración.
"""
from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

FUENTES = [
    ("bora", "aviso del Boletín Oficial (fuente_ref = id del aviso)"),
    ("rns", "Registro Nacional de Sociedades"),
    ("padron", "padrón de ARCA"),
    ("manual", "cargado o corregido a mano (fuente_ref = login)"),
]


def upgrade() -> None:
    schema = op.get_context().version_table_schema
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    tipos = op.create_table(
        "tipos_fuente",
        sa.Column("tipo_fuente", sa.Text, primary_key=True),
        sa.Column("descripcion", sa.Text, nullable=False),
        schema=schema,
    )
    op.bulk_insert(tipos, [{"tipo_fuente": t, "descripcion": d} for t, d in FUENTES])


def downgrade() -> None:
    schema = op.get_context().version_table_schema
    op.drop_table("tipos_fuente", schema=schema)
