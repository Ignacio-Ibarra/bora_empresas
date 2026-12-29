"""personas físicas (global)

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-29

Paso 3 del núcleo (docs/plan_nucleo.md). Agrega `personas.personas_fisicas` y la llena desde `empresas.persona`. No retira nada: `persona`
sigue siendo la que usa el código hasta el paso 7, y recibe una columna nueva, `persona_fisica_id`, que dice a qué persona física
corresponde cada fila (la usa el paso 7 para repuntar el JSON de los eventos antes de retirar `persona`).

Identidad:
- Con DNI o CUIT la persona es GLOBAL (`identidad = 'documento'`): una sola fila para todas las empresas. El DNI se deduce del CUIT de una
  persona física (prefijos 20, 23, 24 y 27: son los dígitos 3 a 10), igual que al corregir.
- Sin documento es LOCAL (`identidad = 'local'`) y queda atada a la empresa donde apareció (`empresa_local_id`): no se puede saber si «Juan
  Pérez» de una empresa es el de otra, así que solo se reconoce por nombre dentro de la misma.

Backfill (de `persona`): las filas con el mismo documento se unen en una; de las que se unen manda la corregida y, si no, la más vieja.
El CUIT es único: si dos personas globales terminaran con el mismo CUIT, lo conserva la que solo tiene CUIT. Un CUIT que no tiene 11 dígitos se
descarta (la fila queda con su DNI o, si no tiene, como local).
"""
from alembic import context, op
import sqlalchemy as sa

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    app = op.get_context().version_table_schema
    pers = context.config.attributes["schemas"]["personas"]

    op.create_table(
        "personas_fisicas",
        sa.Column("persona_id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("cuit", sa.String(11), nullable=True),
        sa.Column("dni", sa.BigInteger, nullable=True),
        sa.Column("nombre", sa.Text, nullable=False),
        sa.Column("fecha_nacimiento", sa.Date, nullable=True),
        sa.Column("identidad", sa.Text, nullable=False),
        sa.Column("empresa_local_id", sa.BigInteger, nullable=True),
        sa.Column("ambigua", sa.Boolean, nullable=False, server_default=sa.false()),
        # Lo que salió del parseo, para reconocer a la persona aunque se la corrija a mano (como en `persona`, migración 0006).
        sa.Column("nombre_original", sa.Text, nullable=False),
        sa.Column("dni_original", sa.BigInteger, nullable=True),
        sa.Column("cuit_original", sa.String(11), nullable=True),
        sa.Column("corregido_por", sa.Text, nullable=True),
        sa.Column("corregido_en", sa.DateTime(timezone=True), nullable=True),
        sa.Column("creado_en", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["empresa_local_id"], [f"{app}.empresa.empresa_id"], name="fk_personas_fisicas_empresa_local", ondelete="CASCADE"),
        sa.CheckConstraint("identidad in ('documento', 'local')", name="ck_personas_fisicas_identidad"),
        sa.CheckConstraint("(identidad = 'documento') = (dni is not null or cuit is not null)", name="ck_personas_fisicas_documento"),
        sa.CheckConstraint("(identidad = 'local') = (empresa_local_id is not null)", name="ck_personas_fisicas_local_con_empresa"),
        sa.CheckConstraint("cuit ~ '^[0-9]{11}$'", name="ck_personas_fisicas_cuit_formato"),
        sa.CheckConstraint("dni > 0", name="ck_personas_fisicas_dni_positivo"),
        sa.CheckConstraint("(corregido_por is null) = (corregido_en is null)", name="ck_personas_fisicas_correccion"),
        schema=pers,
    )
    op.create_index("uq_personas_fisicas_dni", "personas_fisicas", ["dni"], unique=True, postgresql_where=sa.text("dni is not null"), schema=pers)
    op.create_index("uq_personas_fisicas_cuit", "personas_fisicas", ["cuit"], unique=True, postgresql_where=sa.text("cuit is not null"), schema=pers)
    op.create_index("ix_personas_fisicas_local", "personas_fisicas", ["empresa_local_id", "nombre_original"],
                    postgresql_where=sa.text("identidad = 'local'"), schema=pers)

    op.add_column("persona", sa.Column("persona_fisica_id", sa.BigInteger, nullable=True), schema=app)
    op.create_foreign_key("fk_persona_persona_fisica", "persona", "personas_fisicas", ["persona_fisica_id"], ["persona_id"],
                          source_schema=app, referent_schema=pers)
    op.create_index("ix_persona_persona_fisica", "persona", ["persona_fisica_id"], schema=app)

    seq = f"pg_get_serial_sequence('{pers}.personas_fisicas', 'persona_id')"
    op.execute(f"""
        create temp table _p9 on commit drop as
        select persona_id, empresa_id, nombre, ambigua, nombre_original, dni_original, cuit_original, corregido_por, corregido_en, cuit_txt,
               coalesce(case when dni > 0 then dni end,
                        case when cuit_txt ~ '^(20|23|24|27)' then substr(cuit_txt, 3, 8)::bigint end) as dni_n
        from (select *, case when cuit::text ~ '^[0-9]{{11}}$' then cuit::text end as cuit_txt from "{app}".persona) x
    """)
    op.execute("alter table _p9 add column clave text")
    op.execute("update _p9 set clave = case when dni_n is not null then 'd' || dni_n when cuit_txt is not null then 'c' || cuit_txt end")

    # Una persona global por clave (documento); manda la corregida y, si no, la más vieja. El CUIT es el que traiga cualquiera de las filas unidas.
    op.execute(f"""
        create temp table _rep on commit drop as
        select distinct on (clave) clave, persona_id as origen, nombre, ambigua, nombre_original, dni_n,
               max(cuit_txt) over (partition by clave) as cuit_txt, dni_original, cuit_original,
               corregido_por, corregido_en, nextval({seq}) as nuevo
        from _p9 where clave is not null
        order by clave, (corregido_por is not null) desc, persona_id
    """)
    op.execute(f"""
        insert into "{pers}".personas_fisicas (persona_id, cuit, dni, nombre, identidad, ambigua, nombre_original, dni_original, cuit_original,
                                               corregido_por, corregido_en)
        select nuevo,
               case when row_number() over (partition by cuit_txt order by (clave like 'c%') desc, origen) = 1 then cuit_txt end,
               dni_n, nombre, 'documento', ambigua, nombre_original,
               case when dni_original > 0 then dni_original end,
               case when cuit_original::text ~ '^[0-9]{{11}}$' then cuit_original::text end,
               corregido_por, corregido_en
        from _rep
    """)
    op.execute(f'update "{app}".persona p set persona_fisica_id = r.nuevo from _p9 n join _rep r on r.clave = n.clave where p.persona_id = n.persona_id')

    # Las sin documento: una persona local por fila de `persona` (ya eran por empresa).
    op.execute(f"""
        create temp table _loc on commit drop as
        select persona_id as origen, nextval({seq}) as nuevo from _p9 where clave is null
    """)
    op.execute(f"""
        insert into "{pers}".personas_fisicas (persona_id, nombre, identidad, empresa_local_id, ambigua, nombre_original, corregido_por, corregido_en)
        select l.nuevo, n.nombre, 'local', n.empresa_id, n.ambigua, n.nombre_original, n.corregido_por, n.corregido_en
        from _loc l join _p9 n on n.persona_id = l.origen
    """)
    op.execute(f'update "{app}".persona p set persona_fisica_id = l.nuevo from _loc l where p.persona_id = l.origen')


def downgrade() -> None:
    app = op.get_context().version_table_schema
    pers = context.config.attributes["schemas"]["personas"]
    op.drop_index("ix_persona_persona_fisica", table_name="persona", schema=app)
    op.drop_constraint("fk_persona_persona_fisica", "persona", schema=app, type_="foreignkey")
    op.drop_column("persona", "persona_fisica_id", schema=app)
    op.drop_table("personas_fisicas", schema=pers)
