"""domicilios

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-29

Paso 2 del núcleo (docs/plan_nucleo.md). Solo agrega: no toca nada existente.

`domicilios.domicilios`: un domicilio es un texto normalizado único.
- `hash` es md5 del texto normalizado (columna generada, única): sirve para comparar antes de crear una fila (`INSERT … ON CONFLICT (hash)`).
- `domicilio_original` guarda el primer texto con que se vio y `normalizacion_version` con qué versión de la regla se normalizó: normalizar
  pierde información y la regla va a cambiar.
- `geocoding` es el JSON que devuelve la API de geocoding, tal cual (incluidos los errores). Puede ser NULL: todavía no se geocodificó o no
  hay respuesta. La lógica que interpreta ese JSON (coordenadas, provincia, localidad…) se escribe más adelante y no cambia esta tabla.
"""
from alembic import context, op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    schema = context.config.attributes["schemas"]["domicilios"]
    op.create_table(
        "domicilios",
        sa.Column("domicilio_id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("domicilio_normalizado", sa.Text, nullable=False),
        sa.Column("domicilio_original", sa.Text, nullable=False),
        sa.Column("normalizacion_version", sa.SmallInteger, nullable=False),
        sa.Column("hash", sa.Text, sa.Computed("md5(domicilio_normalizado)", persisted=True), nullable=False),
        sa.Column("geocoding", postgresql.JSONB, nullable=True),
        sa.Column("geocodificado_en", sa.DateTime(timezone=True), nullable=True),
        sa.Column("creado_en", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("hash", name="uq_domicilios_hash"),
        sa.CheckConstraint("domicilio_normalizado <> ''", name="ck_domicilios_normalizado_no_vacio"),
        sa.CheckConstraint("(geocoding is null) = (geocodificado_en is null)", name="ck_domicilios_geocoding_con_fecha"),
        schema=schema,
    )


def downgrade() -> None:
    schema = context.config.attributes["schemas"]["domicilios"]
    op.drop_table("domicilios", schema=schema)
