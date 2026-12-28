"""empresa, empresa_aviso y pedido

Revision ID: 0001
Revises:
Create Date: 2026-12-28

Primeras tres tablas de docs/empresas.md sección 4. Los valores permitidos de las columnas de estado
quedan escritos acá, congelados: una migración no cambia si cambia el código.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    schema = op.get_context().version_table_schema

    op.create_table(
        "empresa",
        sa.Column("empresa_id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("cuit", sa.String(11), nullable=True),
        sa.Column("razon_social", sa.Text, nullable=True),
        sa.Column("tipo_sociedad", sa.Text, nullable=True),
        sa.Column("origen", sa.Text, nullable=False),
        sa.Column("alta_en", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("alta_por", sa.Text, nullable=True),
        sa.Column("fusionada_en", sa.BigInteger, nullable=True),
        sa.UniqueConstraint("cuit", name="uq_empresa_cuit"),
        sa.CheckConstraint("cuit ~ '^[0-9]{11}$'", name="ck_empresa_cuit_formato"),
        sa.CheckConstraint("origen in ('constitucion_reciente', 'alta_manual')", name="ck_empresa_origen"),
        sa.ForeignKeyConstraint(["fusionada_en"], [f"{schema}.empresa.empresa_id"], name="fk_empresa_fusionada_en"),
        schema=schema,
    )

    # Un aviso pertenece a una sola empresa: por eso aviso_id_bora es la clave primaria.
    op.create_table(
        "empresa_aviso",
        sa.Column("aviso_id_bora", sa.Text, primary_key=True),
        sa.Column("empresa_id", sa.BigInteger, nullable=False),
        sa.Column("fecha_publicado", sa.Date, nullable=True),
        sa.Column("rubro", sa.Text, nullable=True),
        sa.Column("asuntos", postgresql.ARRAY(sa.Text), nullable=True),
        sa.Column("tipo", sa.Text, nullable=True),
        sa.Column("fuente_tipo", sa.Text, nullable=True),
        sa.Column("estado", sa.Text, nullable=False),
        sa.Column("rectifica", sa.Text, nullable=True),
        sa.Column("parseo_hash", sa.Text, nullable=True),
        sa.CheckConstraint(
            "tipo in ('constitucion', 'modificacion', 'rectificacion', 'complementario', 'sin_modelo')",
            name="ck_empresa_aviso_tipo",
        ),
        sa.CheckConstraint(
            "fuente_tipo in ('asuntos', 'rubro', 'regex', 'domicilio_llm')", name="ck_empresa_aviso_fuente_tipo"
        ),
        sa.CheckConstraint(
            "estado in ('ok', 'pending', 'failed', 'skipped', 'no_soportado')", name="ck_empresa_aviso_estado"
        ),
        sa.ForeignKeyConstraint(["empresa_id"], [f"{schema}.empresa.empresa_id"], name="fk_empresa_aviso_empresa"),
        schema=schema,
    )
    op.create_index("ix_empresa_aviso_empresa", "empresa_aviso", ["empresa_id"], schema=schema)

    op.create_table(
        "pedido",
        sa.Column("pedido_id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("empresa_id", sa.BigInteger, nullable=True),
        sa.Column("cuit", sa.String(11), nullable=False),
        sa.Column("razon_social", sa.Text, nullable=True),
        sa.Column("id_aviso", sa.Text, nullable=True),
        sa.Column("tipo", sa.Text, nullable=False),
        sa.Column("estado", sa.Text, nullable=False, server_default="queued"),
        sa.Column("pedido_por", sa.Text, nullable=False),
        sa.Column("creado_en", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("terminado_en", sa.DateTime(timezone=True), nullable=True),
        sa.Column("mensaje", sa.Text, nullable=True),
        sa.Column("costo_usd", sa.Numeric(12, 6), nullable=True),
        sa.CheckConstraint("cuit ~ '^[0-9]{11}$'", name="ck_pedido_cuit_formato"),
        sa.CheckConstraint("tipo in ('alta', 'actualizacion')", name="ck_pedido_tipo"),
        sa.CheckConstraint(
            "estado in ('queued', 'processing', 'ok', 'failed', 'needs_action', 'unsupported')",
            name="ck_pedido_estado",
        ),
        sa.ForeignKeyConstraint(["empresa_id"], [f"{schema}.empresa.empresa_id"], name="fk_pedido_empresa"),
        schema=schema,
    )
    op.create_index("ix_pedido_estado", "pedido", ["estado"], schema=schema)
    op.create_index("ix_pedido_cuit", "pedido", ["cuit"], schema=schema)


def downgrade() -> None:
    schema = op.get_context().version_table_schema
    op.drop_table("pedido", schema=schema)
    op.drop_table("empresa_aviso", schema=schema)
    op.drop_table("empresa", schema=schema)
