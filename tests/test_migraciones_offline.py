"""La migración inicial se renderiza como SQL sin conectarse a ninguna base (alembic ... --sql).

No prueba que el SQL ande en Postgres (eso lo hace test_schema_pg.py contra la base de pruebas); prueba que la migración
se puede leer, que respeta el schema configurado y que declara lo que dice docs/empresas.md sección 4.
"""

import io

from alembic import command

from bora_empresas.db import alembic_config

DSN = "postgresql+psycopg://u:p@h:5433/bora_test"


def _sql(schema: str) -> str:
    cfg = alembic_config(DSN, schema)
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


def test_otro_schema_no_deja_rastros_del_anterior():
    sql = _sql("otro_schema")
    assert "esquema_x" not in sql
    assert "otro_schema.empresa" in sql
