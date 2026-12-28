from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


class BaseNoEsDePruebas(RuntimeError):
    """Se intentó correr algo destructivo contra una base cuyo nombre no termina en _test."""


def crear_engine(dsn: str, schema: str | None = None, auth_schema: str | None = None) -> Engine:
    """Engine de SQLAlchemy; con `schema` (y `auth_schema`), las tablas sin calificar se buscan en esos schemas (search_path)."""
    ruta = ",".join(x for x in (schema, auth_schema) if x)
    opciones = {"connect_args": {"options": f"-csearch_path={ruta}"}} if ruta else {}
    return create_engine(dsn, pool_pre_ping=True, **opciones)


def exigir_base_de_prueba(dsn: str) -> None:
    """Salvaguarda: los tests crean y borran schemas, así que solo corren contra una base cuyo nombre termina en _test."""
    base = make_url(dsn).database or ""
    if not base.endswith("_test"):
        raise BaseNoEsDePruebas(
            f"La base {base!r} no termina en _test: los tests se niegan a correr contra ella. "
            "Revisá BORA_EMPRESAS_TEST_DSN."
        )


def describir_conexion(engine: Engine) -> dict[str, str]:
    """Datos de la conexión para diagnosticar (nunca incluye la clave)."""
    with engine.connect() as conn:
        fila = conn.execute(
            text("select current_database(), current_user, version(), inet_server_port()")
        ).one()
    return {
        "base": fila[0],
        "usuario": fila[1],
        "version": fila[2],
        "puerto_servidor": str(fila[3]),
    }


def alembic_config(dsn: str, schema: str, auth_schema: str | None = None) -> Config:
    """Configuración de Alembic sin alembic.ini: la base y el schema llegan por parámetro."""
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    cfg.attributes["dsn"] = dsn
    cfg.attributes["schema"] = schema
    if auth_schema:
        cfg.attributes["auth_schema"] = auth_schema
    return cfg


def migrar(dsn: str, schema: str, revision: str = "head", auth_schema: str | None = None) -> None:
    """Crea los schemas si faltan y lleva las tablas a la revisión pedida."""
    command.upgrade(alembic_config(dsn, schema, auth_schema), revision)


def schema_existe(engine: Engine, schema: str) -> bool:
    with engine.connect() as conn:
        return (
            conn.execute(
                text("select 1 from information_schema.schemata where schema_name = :s"), {"s": schema}
            ).first()
            is not None
        )
