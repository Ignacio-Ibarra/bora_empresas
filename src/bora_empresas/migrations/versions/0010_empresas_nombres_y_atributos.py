"""empresas: renombre, nombres y atributos con vigencia

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-30

Paso 4 del núcleo (docs/plan_nucleo.md).

- `empresas.empresa` pasa a `empresas.empresas` (ALTER TABLE … RENAME; las claves foráneas y los índices siguen a la tabla) y suma
  `fecha_constitucion` (nulo: puede no conocerse).
- `razones_sociales`: cada razón social una sola vez, con su forma normalizada única (mayúsculas y espacios colapsados: la misma regla que
  `nucleo.empresas.normalizar_razon_social`).
- `empresas_nombres`: el nombre de la empresa en un momento dado. `hasta` vacío = vigente. Los períodos de una empresa no se superponen
  (`EXCLUDE USING gist`, necesita btree_gist de la 0007) y hay un solo nombre vigente (índice único parcial). Una empresa puede volver a un
  nombre anterior (A, B, A): son tres períodos.
- `empresas_atributos`: objeto, capital, plazo, cierre de ejercicio, jurisdicción, sindicatura… con vigencia, como JSON. Los períodos de un mismo
  atributo no se superponen. La lista de atributos queda abierta (agregar uno no requiere migración).
- Cada fila de nombres y atributos tiene su fuente: `tipo_fuente` (clave a `tipos_fuente`) y `fuente_ref`.

Backfill: `fecha_constitucion` de la ficha vigente (si la trae) y un nombre por empresa con la razón social actual, desde la fecha de constitución
o, si no se conoce, desde el alta. Son filas de fuente `bora` con `fuente_ref = 'migracion 0010'`: el paso 6 reemplaza las filas `bora` de la empresa
con lo que diga bora_consolidacion. `empresas.razon_social` se mantiene hasta el paso 7.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    app = op.get_context().version_table_schema

    op.rename_table("empresa", "empresas", schema=app)
    op.add_column("empresas", sa.Column("fecha_constitucion", sa.Date, nullable=True), schema=app)

    op.create_table(
        "razones_sociales",
        sa.Column("razon_social_id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("razon_social", sa.Text, nullable=False),
        sa.Column("razon_social_normalizada", sa.Text, nullable=False),
        sa.UniqueConstraint("razon_social_normalizada", name="uq_razones_sociales_normalizada"),
        sa.CheckConstraint("razon_social_normalizada <> ''", name="ck_razones_sociales_no_vacia"),
        schema=app,
    )

    op.create_table(
        "empresas_nombres",
        sa.Column("empresa_nombre_id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("empresa_id", sa.BigInteger, nullable=False),
        sa.Column("razon_social_id", sa.BigInteger, nullable=False),
        sa.Column("tipo_fuente", sa.Text, nullable=False),
        sa.Column("fuente_ref", sa.Text, nullable=False),
        sa.Column("desde", sa.Date, nullable=False),
        sa.Column("hasta", sa.Date, nullable=True),
        sa.ForeignKeyConstraint(["empresa_id"], [f"{app}.empresas.empresa_id"], name="fk_empresas_nombres_empresa", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["razon_social_id"], [f"{app}.razones_sociales.razon_social_id"], name="fk_empresas_nombres_razon_social"),
        sa.ForeignKeyConstraint(["tipo_fuente"], [f"{app}.tipos_fuente.tipo_fuente"], name="fk_empresas_nombres_tipo_fuente"),
        sa.CheckConstraint("hasta is null or hasta > desde", name="ck_empresas_nombres_periodo"),
        postgresql.ExcludeConstraint(("empresa_id", "="), (sa.text("daterange(desde, hasta, '[)')"), "&&"), name="ex_empresas_nombres_sin_superposicion", using="gist"),
        schema=app,
    )
    op.create_index("uq_empresas_nombres_vigente", "empresas_nombres", ["empresa_id"], unique=True, postgresql_where=sa.text("hasta is null"), schema=app)
    op.create_index("ix_empresas_nombres_razon_social", "empresas_nombres", ["razon_social_id"], schema=app)

    op.create_table(
        "empresas_atributos",
        sa.Column("empresa_atributo_id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("empresa_id", sa.BigInteger, nullable=False),
        sa.Column("atributo", sa.Text, nullable=False),
        sa.Column("valor", postgresql.JSONB, nullable=False),
        sa.Column("tipo_fuente", sa.Text, nullable=False),
        sa.Column("fuente_ref", sa.Text, nullable=False),
        sa.Column("desde", sa.Date, nullable=False),
        sa.Column("hasta", sa.Date, nullable=True),
        sa.ForeignKeyConstraint(["empresa_id"], [f"{app}.empresas.empresa_id"], name="fk_empresas_atributos_empresa", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tipo_fuente"], [f"{app}.tipos_fuente.tipo_fuente"], name="fk_empresas_atributos_tipo_fuente"),
        sa.CheckConstraint("hasta is null or hasta > desde", name="ck_empresas_atributos_periodo"),
        sa.CheckConstraint("atributo <> ''", name="ck_empresas_atributos_atributo"),
        postgresql.ExcludeConstraint(("empresa_id", "="), ("atributo", "="), (sa.text("daterange(desde, hasta, '[)')"), "&&"),
                                     name="ex_empresas_atributos_sin_superposicion", using="gist"),
        schema=app,
    )

    # Backfill. La fecha de constitución sale de la ficha, si la trae y es una fecha.
    op.execute(f"""
        update "{app}".empresas e set fecha_constitucion = (f.ficha ->> 'fecha_constitucion')::date
        from "{app}".ficha_vigente f
        where f.empresa_id = e.empresa_id and (f.ficha ->> 'fecha_constitucion') ~ '^[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}$'
    """)
    norm = "upper(btrim(regexp_replace({}, '\\s+', ' ', 'g')))"
    op.execute(f"""
        insert into "{app}".razones_sociales (razon_social, razon_social_normalizada)
        select distinct on ({norm.format('razon_social')}) btrim(razon_social), {norm.format('razon_social')}
        from "{app}".empresas where razon_social is not null and btrim(razon_social) <> ''
        order by {norm.format('razon_social')}, empresa_id
    """)
    op.execute(f"""
        insert into "{app}".empresas_nombres (empresa_id, razon_social_id, tipo_fuente, fuente_ref, desde)
        select e.empresa_id, r.razon_social_id, 'bora', 'migracion 0010', coalesce(e.fecha_constitucion, e.alta_en::date)
        from "{app}".empresas e
        join "{app}".razones_sociales r on r.razon_social_normalizada = {norm.format('e.razon_social')}
    """)


def downgrade() -> None:
    app = op.get_context().version_table_schema
    op.drop_table("empresas_atributos", schema=app)
    op.drop_table("empresas_nombres", schema=app)
    op.drop_table("razones_sociales", schema=app)
    op.drop_column("empresas", "fecha_constitucion", schema=app)
    op.rename_table("empresas", "empresa", schema=app)
