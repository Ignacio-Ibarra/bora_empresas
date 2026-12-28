"""persona, evento y ficha_vigente

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-28

Un evento es una operación del traductor de bora_consolidacion (constituir, designar, cesar, ceder, cambiar_sede…), ya con las
personas resueltas y las rectificaciones aplicadas. Se guarda para poder recalcular la ficha sin volver a traducir ni a parsear.
La persona es por empresa: sin documento no hay identidad confiable entre empresas (docs/empresas.md, sección 4).
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    schema = op.get_context().version_table_schema

    op.create_table(
        "persona",
        sa.Column("persona_id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("empresa_id", sa.BigInteger, nullable=False),
        sa.Column("nombre", sa.Text, nullable=False),
        sa.Column("dni", sa.BigInteger, nullable=True),
        sa.Column("cuit", sa.BigInteger, nullable=True),
        # El traductor no pudo decidir quién es (nombre compatible con más de una persona): se la trata como nueva.
        sa.Column("ambigua", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.ForeignKeyConstraint(["empresa_id"], [f"{schema}.empresa.empresa_id"], name="fk_persona_empresa"),
        schema=schema,
    )
    op.create_index("ix_persona_empresa", "persona", ["empresa_id"], schema=schema)
    # Para cruzar personas entre empresas por documento (consulta, no identidad).
    op.create_index("ix_persona_dni", "persona", ["dni"], schema=schema)
    op.create_index("ix_persona_cuit", "persona", ["cuit"], schema=schema)

    op.create_table(
        "evento",
        sa.Column("evento_id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("empresa_id", sa.BigInteger, nullable=False),
        sa.Column("aviso_id_bora", sa.Text, nullable=False),          # la cita: de qué aviso salió
        sa.Column("ordinal", sa.Integer, nullable=False),            # posición dentro de ese aviso: identifica al evento entre regeneraciones
        sa.Column("orden", sa.Integer, nullable=False),              # posición en el registro de la empresa (desempata actos de la misma fecha)
        sa.Column("clase", sa.Text, nullable=False),                 # constituir | designar | cesar | ceder | cambiar_sede | …
        sa.Column("fecha_efectiva", sa.Date, nullable=True),         # NULL si la fecha no es ISO; la verdad está en `datos`
        sa.Column("hash_origen", sa.Text, nullable=False),           # hash del parseo vigente del aviso del que salió
        sa.Column("datos_original", postgresql.JSONB, nullable=False),
        sa.Column("datos", postgresql.JSONB, nullable=False),        # el valor vigente: igual al original, o la corrección
        sa.Column("corregido_por", sa.Text, nullable=True),
        sa.Column("corregido_en", sa.DateTime(timezone=True), nullable=True),
        sa.Column("descartado", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.UniqueConstraint("empresa_id", "aviso_id_bora", "ordinal", name="uq_evento_aviso_ordinal"),
        sa.CheckConstraint("(corregido_por is null) = (corregido_en is null)", name="ck_evento_correccion_completa"),
        sa.ForeignKeyConstraint(["empresa_id"], [f"{schema}.empresa.empresa_id"], name="fk_evento_empresa"),
        sa.ForeignKeyConstraint(["aviso_id_bora"], [f"{schema}.empresa_aviso.aviso_id_bora"], name="fk_evento_aviso"),
        schema=schema,
    )
    op.create_index("ix_evento_empresa_orden", "evento", ["empresa_id", "orden"], schema=schema)

    # Derivada y reconstruible: se recalcula desde los eventos.
    op.create_table(
        "ficha_vigente",
        sa.Column("empresa_id", sa.BigInteger, primary_key=True),
        sa.Column("calculada_en", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("avisos_usados", sa.Integer, nullable=False),
        sa.Column("avisos_total", sa.Integer, nullable=False),
        sa.Column("huella_entrada", sa.Text, nullable=True),         # hash de los parseos usados: dice si hay que recalcular
        sa.Column("ficha", postgresql.JSONB, nullable=False),        # el estado: titulares, directivos, sede, objeto…
        sa.Column("texto", sa.Text, nullable=True),                  # la ficha legible
        sa.Column("advertencias", postgresql.ARRAY(sa.Text), nullable=False, server_default="{}"),
        sa.CheckConstraint("avisos_usados <= avisos_total", name="ck_ficha_avisos"),
        sa.ForeignKeyConstraint(["empresa_id"], [f"{schema}.empresa.empresa_id"], name="fk_ficha_empresa"),
        schema=schema,
    )


def downgrade() -> None:
    schema = op.get_context().version_table_schema
    op.drop_table("ficha_vigente", schema=schema)
    op.drop_table("evento", schema=schema)
    op.drop_table("persona", schema=schema)
