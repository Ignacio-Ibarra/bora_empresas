"""Infraestructura del núcleo: schemas, search_path y la migración 0007."""
import pytest
from sqlalchemy import inspect, text

from bora_empresas.config import get_settings
from bora_empresas.db import NUCLEO, crear_engine, schemas_nucleo


def test_en_produccion_los_schemas_son_los_de_la_configuracion():
    cfg = get_settings()
    assert schemas_nucleo(cfg.schema_name) == {"personas": "personas", "domicilios": "domicilios", "partes": "partes"}


def test_en_un_schema_de_prueba_van_prefijados():
    assert schemas_nucleo("test_ab12") == {n: f"test_ab12_{n}" for n in NUCLEO}


pytestmark_pg = pytest.mark.pg


@pytestmark_pg
def test_se_crean_los_tres_schemas_del_nucleo(pg_engine, pg_schema):
    with pg_engine.connect() as c:
        existentes = set(c.execute(text("select schema_name from information_schema.schemata")).scalars())
    assert set(schemas_nucleo(pg_schema).values()) <= existentes


@pytestmark_pg
def test_el_search_path_del_engine_incluye_el_nucleo(pg_dsn, pg_schema, pg_auth_schema):
    engine = crear_engine(pg_dsn, pg_schema, pg_auth_schema)
    with engine.connect() as c:
        ruta = c.execute(text("show search_path")).scalar_one()
    engine.dispose()
    for nombre in (pg_schema, pg_auth_schema, *schemas_nucleo(pg_schema).values()):
        assert nombre in ruta


@pytestmark_pg
def test_btree_gist_esta_disponible_para_las_restricciones_de_periodos(conn):
    conn.execute(text("create temp table _p (k int, d daterange, exclude using gist (k with =, d with &&))"))
    conn.execute(text("insert into _p values (1, '[2020-01-01,2021-01-01)')"))
    from sqlalchemy.exc import IntegrityError
    with pytest.raises(IntegrityError):
        with conn.begin_nested():
            conn.execute(text("insert into _p values (1, '[2020-06-01,)')"))
    conn.execute(text("insert into _p values (2, '[2020-06-01,)')"))                # otra clave: no choca


@pytestmark_pg
def test_tipos_de_fuente_sembrados_y_con_su_descripcion(conn):
    filas = dict(conn.execute(text("select tipo_fuente, descripcion from tipos_fuente")).all())
    assert {"bora", "rns", "padron", "manual"} <= set(filas) and all(filas.values())


@pytestmark_pg
def test_tipos_de_fuente_vive_en_el_schema_de_la_app(pg_engine, pg_schema):
    assert "tipos_fuente" in inspect(pg_engine).get_table_names(schema=pg_schema)
