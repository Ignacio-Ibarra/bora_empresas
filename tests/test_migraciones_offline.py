"""La migración inicial se renderiza como SQL sin conectarse a ninguna base (alembic ... --sql).

No prueba que el SQL ande en Postgres (eso lo hace test_schema_pg.py contra la base de pruebas); prueba que la migración
se puede leer, que respeta el schema configurado y que declara lo que dice docs/empresas.md sección 4.
"""

import io

from alembic import command

from bora_empresas.db import alembic_config

DSN = "postgresql+psycopg://u:p@h:5433/bora_test"


def _sql(schema: str) -> str:
    cfg = alembic_config(DSN, schema, f"{schema}_auth")
    cfg.output_buffer = io.StringIO()
    command.upgrade(cfg, "head", sql=True)
    return cfg.output_buffer.getvalue()


def test_crea_el_schema_y_las_tres_tablas_en_el_schema_pedido():
    sql = _sql("esquema_x")
    assert "CREATE SCHEMA IF NOT EXISTS" in sql
    for tabla in ("empresa", "empresa_aviso", "pedido"):
        assert f"CREATE TABLE esquema_x.{tabla} (" in sql


def test_el_aviso_pertenece_a_una_sola_empresa():
    sql = _sql("esquema_x")
    bloque = sql.split("CREATE TABLE esquema_x.empresa_aviso (")[1].split("CREATE TABLE esquema_x.pedido")[0]
    assert "PRIMARY KEY (aviso_id_bora)" in bloque


def test_el_cuit_de_empresa_es_unico():
    assert "UNIQUE (cuit)" in _sql("esquema_x")


def test_crea_persona_evento_y_ficha_vigente():
    sql = _sql("esquema_x")
    for tabla in ("persona", "evento", "ficha_vigente"):
        assert f"CREATE TABLE esquema_x.{tabla} (" in sql


def test_el_evento_guarda_el_original_y_el_vigente_como_jsonb():
    bloque = _sql("esquema_x").split("CREATE TABLE esquema_x.evento (")[1].split("CREATE INDEX")[0]
    assert "datos_original JSONB NOT NULL" in bloque
    assert "datos JSONB NOT NULL" in bloque
    assert "UNIQUE (empresa_id, aviso_id_bora, ordinal)" in bloque


def test_las_migraciones_se_encadenan():
    sql = _sql("esquema_x")
    assert sql.index("Running upgrade  -> 0001") < sql.index("Running upgrade 0001 -> 0002")
    assert sql.index("Running upgrade 0001 -> 0002") < sql.index("Running upgrade 0002 -> 0003")
    assert "ck_ficha_sincronizacion" in sql
    assert sql.index("Running upgrade 0002 -> 0003") < sql.index("Running upgrade 0003 -> 0004")


def test_usuarios_y_permisos_van_en_su_propio_schema():
    sql = _sql("esquema_x")
    assert 'CREATE SCHEMA IF NOT EXISTS "esquema_x_auth"' in sql
    for tabla in ("usuario", "rol", "permiso", "rol_permiso", "usuario_rol", "auditoria"):
        assert f"CREATE TABLE esquema_x_auth.{tabla} " in sql
    assert "esquema_x.usuario" not in sql and "esquema_x.rol" not in sql


def test_otro_schema_no_deja_rastros_del_anterior():
    sql = _sql("otro_schema")
    assert "esquema_x" not in sql
    assert "otro_schema.empresa" in sql
