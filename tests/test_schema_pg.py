"""Las tablas de la migración inicial contra la base PostgreSQL de pruebas (BORA_EMPRESAS_TEST_DSN).

Datos sintéticos: ningún CUIT, nombre ni aviso es real.
"""

import datetime as dt

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import DataError, IntegrityError

pytestmark = pytest.mark.pg


def _empresa(conn, cuit="30700000018", origen="alta_manual"):
    return conn.execute(
        text("insert into empresas (cuit, razon_social, origen) values (:c, 'EMPRESA SINTETICA SA', :o) returning empresa_id"),
        {"c": cuit, "o": origen},
    ).scalar_one()


def test_las_tablas_existen_en_el_schema_de_la_corrida(pg_engine, pg_schema):
    assert {"empresas", "empresa_aviso", "pedido", "alembic_version"} <= set(inspect(pg_engine).get_table_names(schema=pg_schema))


def test_alta_de_empresa_con_valores_por_defecto(conn):
    empresa_id = _empresa(conn)
    alta_en = conn.execute(text("select alta_en from empresas where empresa_id = :i"), {"i": empresa_id}).scalar_one()
    assert alta_en is not None


def test_el_cuit_es_unico(conn):
    _empresa(conn)
    with pytest.raises(IntegrityError):
        _empresa(conn)


def test_varias_empresas_pueden_no_tener_cuit(conn):
    conn.execute(text("insert into empresas (origen) values ('constitucion_reciente')"))
    conn.execute(text("insert into empresas (origen) values ('constitucion_reciente')"))


@pytest.mark.parametrize("cuit", ["123", "3070000001A", "307000000180"])
def test_rechaza_un_cuit_mal_formado(conn, cuit):
    # Corto o con letras: lo frena el CHECK (IntegrityError). De 12 dígitos: lo frena antes el largo de la columna
    # (DataError). En los dos casos la base no lo guarda.
    with pytest.raises((IntegrityError, DataError)):
        _empresa(conn, cuit=cuit)


def test_rechaza_un_origen_desconocido(conn):
    with pytest.raises(IntegrityError):
        _empresa(conn, origen="otro")


def test_un_aviso_pertenece_a_una_sola_empresa(conn):
    a = _empresa(conn, cuit="30700000018")
    b = _empresa(conn, cuit="30700000026")
    insertar = text(
        "insert into empresa_aviso (aviso_id_bora, empresa_id, fecha_publicado, rubro, asuntos, tipo, estado) "
        "values ('A1', :e, :f, 'CONTRATO SRL', :as_, 'constitucion', 'ok')"
    )
    conn.execute(insertar, {"e": a, "f": dt.date(2026, 1, 5), "as_": ["CONTRATO"]})
    with pytest.raises(IntegrityError):
        conn.execute(insertar, {"e": b, "f": dt.date(2026, 1, 5), "as_": ["CONTRATO"]})


def test_los_asuntos_se_guardan_como_lista(conn):
    e = _empresa(conn)
    conn.execute(
        text("insert into empresa_aviso (aviso_id_bora, empresa_id, asuntos, estado) values ('A2', :e, :a, 'pending')"),
        {"e": e, "a": ["SEDE", "DIRECTORIO/ Designan y/o renuncian"]},
    )
    asuntos = conn.execute(text("select asuntos from empresa_aviso where aviso_id_bora = 'A2'")).scalar_one()
    assert asuntos == ["SEDE", "DIRECTORIO/ Designan y/o renuncian"]


def test_rechaza_un_estado_de_aviso_desconocido(conn):
    e = _empresa(conn)
    with pytest.raises(IntegrityError):
        conn.execute(
            text("insert into empresa_aviso (aviso_id_bora, empresa_id, estado) values ('A3', :e, 'raro')"), {"e": e}
        )


def test_un_aviso_necesita_una_empresa_existente(conn):
    with pytest.raises(IntegrityError):
        conn.execute(text("insert into empresa_aviso (aviso_id_bora, empresa_id, estado) values ('A4', 999999, 'ok')"))


def test_el_pedido_nace_en_cola(conn):
    conn.execute(
        text("insert into pedido (cuit, tipo, pedido_por) values ('30700000018', 'alta', 'usuario.prueba')")
    )
    estado = conn.execute(text("select estado from pedido")).scalar_one()
    assert estado == "queued"


@pytest.mark.parametrize("estado", ["queued", "processing", "ok", "failed", "needs_action", "unsupported"])
def test_estados_validos_de_pedido(conn, estado):
    conn.execute(
        text("insert into pedido (cuit, tipo, estado, pedido_por) values ('30700000018', 'alta', :e, 'u')"), {"e": estado}
    )


def test_rechaza_un_estado_de_pedido_desconocido(conn):
    with pytest.raises(IntegrityError):
        conn.execute(
            text("insert into pedido (cuit, tipo, estado, pedido_por) values ('30700000018', 'alta', 'raro', 'u')")
        )


def test_las_migraciones_se_pueden_deshacer(pg_dsn):
    """Con un schema aparte: sube, baja y vuelve a subir sin errores."""
    import uuid

    from sqlalchemy import text as t

    from bora_empresas.db import alembic_config, crear_engine, migrar
    from alembic import command

    schema = f"test_{uuid.uuid4().hex[:10]}"
    engine = crear_engine(pg_dsn)
    try:
        auth = f"{schema}_auth"
        migrar(pg_dsn, schema, auth_schema=auth)
        command.downgrade(alembic_config(pg_dsn, schema, auth), "base")
        assert inspect(engine).get_table_names(schema=schema) == ["alembic_version"]
        assert inspect(engine).get_table_names(schema=auth) == []
        for extra in ("personas", "domicilios", "partes"):
            assert inspect(engine).get_table_names(schema=f"{schema}_{extra}") == []
        migrar(pg_dsn, schema, auth_schema=auth)
    finally:
        with engine.begin() as c:
            c.execute(t(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
            for extra in ("auth", "personas", "domicilios", "partes"):
                c.execute(t(f'DROP SCHEMA IF EXISTS "{schema}_{extra}" CASCADE'))
        engine.dispose()
