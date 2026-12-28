"""Entorno de Alembic.

La base (`dsn`) y el schema llegan por `config.attributes` (lo usa db.migrar, y los tests, que migran a un schema propio
por corrida) o, si se corre `alembic` a mano, de la configuración por variables de entorno (BORA_EMPRESAS_DSN).
Las migraciones están escritas a mano, sin autogenerate, y toman el schema de `op.get_context().version_table_schema`.
"""

from alembic import context
from sqlalchemy import create_engine, text

from bora_empresas.config import get_settings

config = context.config
dsn = config.attributes.get("dsn") or get_settings().dsn
schema = config.attributes.get("schema") or get_settings().schema_name
# Los usuarios, roles y permisos viven en su propio schema (migración 0004).
config.attributes["auth_schema"] = auth_schema = config.attributes.get("auth_schema") or get_settings().auth_schema_name

if not dsn:
    raise RuntimeError("Falta la base: definí BORA_EMPRESAS_DSN (ver .env.example).")


def run_migrations_offline() -> None:
    """Modo sin conexión: imprime el SQL (alembic upgrade head --sql)."""
    context.configure(url=dsn, literal_binds=True, dialect_opts={"paramstyle": "named"}, version_table_schema=schema)
    with context.begin_transaction():
        context.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
        context.execute(f'CREATE SCHEMA IF NOT EXISTS "{auth_schema}"')
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(dsn)
    with engine.connect() as connection:
        # El schema tiene que existir antes: Alembic crea ahí su tabla de versiones.
        connection.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))
        connection.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{auth_schema}"'))
        connection.commit()
        context.configure(connection=connection, version_table_schema=schema)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
