"""partes y vínculos

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-30

Paso 5a del núcleo (docs/plan_nucleo.md). Solo agrega.

- `partes.partes`: supertipo de «quien puede tener un vínculo o un domicilio»: una persona física o una empresa (una empresa socia de otra). Tiene
  claves foráneas reales a cada una, un CHECK de que es exactamente una según el `tipo`, y cada persona y cada empresa aparece una sola vez. La
  fila se crea la primera vez que hace falta (`nucleo.partes.parte_de_persona` / `parte_de_empresa`).
- `partes.vinculos`: la relación de una parte con una empresa en un período: socio, gerente, director, presidente… (`rol`, texto: los cargos de
  bora_consolidacion no son un conjunto cerrado). `hasta` vacío = vigente. Para una misma parte, empresa y rol los períodos no se superponen
  (`EXCLUDE USING gist`, btree_gist de la 0007), así que «volver a ser socio» son dos períodos. La tenencia (`cuotas`, `porcentaje`) es dato del rol
  socio: cuando cambia por una cesión se cierra el período y se abre otro. `fuente_ref` es lo que abre el período y `fuente_cierre_ref` lo que lo cierra.
"""
from alembic import context, op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    app = op.get_context().version_table_schema
    sch = context.config.attributes["schemas"]
    pers, par = sch["personas"], sch["partes"]

    op.create_table(
        "partes",
        sa.Column("parte_id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("tipo", sa.Text, nullable=False),
        sa.Column("persona_id", sa.BigInteger, nullable=True),
        sa.Column("empresa_id", sa.BigInteger, nullable=True),
        sa.Column("creado_en", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["persona_id"], [f"{pers}.personas_fisicas.persona_id"], name="fk_partes_persona", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["empresa_id"], [f"{app}.empresas.empresa_id"], name="fk_partes_empresa", ondelete="CASCADE"),
        sa.UniqueConstraint("persona_id", name="uq_partes_persona"),
        sa.UniqueConstraint("empresa_id", name="uq_partes_empresa"),
        sa.CheckConstraint("tipo in ('fisica', 'juridica')", name="ck_partes_tipo"),
        sa.CheckConstraint(
            "(tipo = 'fisica' and persona_id is not null and empresa_id is null) or (tipo = 'juridica' and empresa_id is not null and persona_id is null)",
            name="ck_partes_exactamente_una",
        ),
        schema=par,
    )

    op.create_table(
        "vinculos",
        sa.Column("vinculo_id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("parte_id", sa.BigInteger, nullable=False),
        sa.Column("empresa_id", sa.BigInteger, nullable=False),
        sa.Column("rol", sa.Text, nullable=False),
        sa.Column("cuotas", sa.Numeric, nullable=True),
        sa.Column("porcentaje", sa.Numeric(7, 4), nullable=True),
        sa.Column("detalle", postgresql.JSONB, nullable=True),
        sa.Column("tipo_fuente", sa.Text, nullable=False),
        sa.Column("fuente_ref", sa.Text, nullable=False),
        sa.Column("fuente_cierre_ref", sa.Text, nullable=True),
        sa.Column("desde", sa.Date, nullable=False),
        sa.Column("hasta", sa.Date, nullable=True),
        sa.ForeignKeyConstraint(["parte_id"], [f"{par}.partes.parte_id"], name="fk_vinculos_parte", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["empresa_id"], [f"{app}.empresas.empresa_id"], name="fk_vinculos_empresa", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tipo_fuente"], [f"{app}.tipos_fuente.tipo_fuente"], name="fk_vinculos_tipo_fuente"),
        sa.CheckConstraint("rol <> ''", name="ck_vinculos_rol"),
        sa.CheckConstraint("hasta is null or hasta > desde", name="ck_vinculos_periodo"),
        sa.CheckConstraint("fuente_cierre_ref is null or hasta is not null", name="ck_vinculos_cierre_con_hasta"),
        sa.CheckConstraint("cuotas is null or cuotas >= 0", name="ck_vinculos_cuotas"),
        sa.CheckConstraint("porcentaje is null or porcentaje between 0 and 100", name="ck_vinculos_porcentaje"),
        postgresql.ExcludeConstraint(("parte_id", "="), ("empresa_id", "="), ("rol", "="), (sa.text("daterange(desde, hasta, '[)')"), "&&"),
                                     name="ex_vinculos_sin_superposicion", using="gist"),
        schema=par,
    )
    op.create_index("ix_vinculos_empresa_rol", "vinculos", ["empresa_id", "rol"], schema=par)
    op.create_index("ix_vinculos_vigentes", "vinculos", ["empresa_id"], postgresql_where=sa.text("hasta is null"), schema=par)


def downgrade() -> None:
    par = context.config.attributes["schemas"]["partes"]
    op.drop_table("vinculos", schema=par)
    op.drop_table("partes", schema=par)
