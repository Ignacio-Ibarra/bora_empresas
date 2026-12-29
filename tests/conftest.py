import uuid

import pytest
from sqlalchemy import text

from bora_empresas.config import get_settings
from bora_empresas.db import NUCLEO, crear_engine, exigir_base_de_prueba, migrar


@pytest.fixture(scope="session")
def pg_dsn() -> str:
    """DSN de la base de pruebas; si no está configurada se saltean los tests que la necesitan."""
    dsn = get_settings().test_dsn
    if not dsn:
        pytest.skip("BORA_EMPRESAS_TEST_DSN no está configurada (ver .env.example)")
    exigir_base_de_prueba(dsn)
    return dsn


@pytest.fixture(scope="session")
def pg_engine(pg_dsn):
    engine = crear_engine(pg_dsn)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def pg_schema(pg_dsn, pg_engine):
    """Un schema propio por corrida de tests, con las migraciones aplicadas; se borra al terminar."""
    schema = f"test_{uuid.uuid4().hex[:10]}"
    migrar(pg_dsn, schema, auth_schema=f"{schema}_auth")
    yield schema
    with pg_engine.begin() as conn:
        conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        for extra in ("auth", *NUCLEO):
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}_{extra}" CASCADE'))


@pytest.fixture(scope="session")
def pg_auth_schema(pg_schema) -> str:
    return f"{pg_schema}_auth"


@pytest.fixture
def conn(pg_engine, pg_schema, pg_auth_schema):
    """Conexión con una transacción que se deshace al terminar el test: los tests no se pisan entre sí."""
    with pg_engine.connect() as connection:
        transaccion = connection.begin()
        connection.execute(text(f'SET LOCAL search_path TO "{pg_schema}", "{pg_auth_schema}", "{pg_schema}_personas", "{pg_schema}_domicilios", "{pg_schema}_partes"'))
        yield connection
        transaccion.rollback()


@pytest.fixture(autouse=True)
def sin_worker_de_pedidos(monkeypatch):
    """Los tests de la web no levantan el hilo de pedidos aunque el .env tenga el pipeline configurado."""
    monkeypatch.setattr(get_settings(), "pedidos_worker", False)
