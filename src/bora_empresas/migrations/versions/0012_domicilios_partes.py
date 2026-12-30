"""domicilios de personas y empresas

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-30

Paso 5b del núcleo (docs/plan_nucleo.md). Solo agrega.

`domicilios.domicilios_partes`: qué domicilio tenía una parte (persona o empresa, vía `partes`) en un período, de qué tipo (sede, legal, fiscal,
real, especial) y qué fuente lo certifica. Una sola tabla para personas y empresas.

`empresa_id` es la empresa en cuyo contexto rige el domicilio: el domicilio especial de un gerente es de esa empresa (la misma persona puede tener
otro en otra empresa); para sede, legal, fiscal y real queda vacío. Para una misma parte, tipo y empresa los períodos no se superponen.
"""
from alembic import context, op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    app = op.get_context().version_table_schema
    sch = context.config.attributes["schemas"]
    dom, par = sch["domicilios"], sch["partes"]

    op.create_table(
        "domicilios_partes",
        sa.Column("domicilio_parte_id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("domicilio_id", sa.BigInteger, nullable=False),
        sa.Column("parte_id", sa.BigInteger, nullable=False),
        sa.Column("tipo_domicilio", sa.Text, nullable=False),
        sa.Column("empresa_id", sa.BigInteger, nullable=True),
        sa.Column("tipo_fuente", sa.Text, nullable=False),
        sa.Column("fuente_ref", sa.Text, nullable=False),
        sa.Column("desde", sa.Date, nullable=False),
        sa.Column("hasta", sa.Date, nullable=True),
        sa.ForeignKeyConstraint(["domicilio_id"], [f"{dom}.domicilios.domicilio_id"], name="fk_domicilios_partes_domicilio"),
        sa.ForeignKeyConstraint(["parte_id"], [f"{par}.partes.parte_id"], name="fk_domicilios_partes_parte", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["empresa_id"], [f"{app}.empresas.empresa_id"], name="fk_domicilios_partes_empresa", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tipo_fuente"], [f"{app}.tipos_fuente.tipo_fuente"], name="fk_domicilios_partes_tipo_fuente"),
        sa.CheckConstraint("tipo_domicilio in ('sede', 'legal', 'fiscal', 'real', 'especial')", name="ck_domicilios_partes_tipo"),
        sa.CheckConstraint("hasta is null or hasta > desde", name="ck_domicilios_partes_periodo"),
        postgresql.ExcludeConstraint(("parte_id", "="), ("tipo_domicilio", "="), (sa.text("coalesce(empresa_id, 0)"), "="),
                                     (sa.text("daterange(desde, hasta, '[)')"), "&&"), name="ex_domicilios_partes_sin_superposicion", using="gist"),
        schema=dom,
    )
    op.create_index("ix_domicilios_partes_parte", "domicilios_partes", ["parte_id"], schema=dom)
    op.create_index("ix_domicilios_partes_domicilio", "domicilios_partes", ["domicilio_id"], schema=dom)


def downgrade() -> None:
    dom = context.config.attributes["schemas"]["domicilios"]
    op.drop_table("domicilios_partes", schema=dom)
