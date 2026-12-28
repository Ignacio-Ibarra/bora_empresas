"""Comandos de línea: `python -m bora_empresas check-db` y `python -m bora_empresas migrar`."""

import argparse
import sys
import uuid

from sqlalchemy import text

from bora_empresas.config import get_settings
from bora_empresas.db import crear_engine, describir_conexion, migrar


def _check_db(dsn: str) -> int:
    """Diagnóstico de la base: conecta, muestra versión y verifica que se puede crear y borrar un schema."""
    engine = crear_engine(dsn)
    try:
        info = describir_conexion(engine)
    except Exception as exc:  # noqa: BLE001 - es un diagnóstico: se muestra el motivo, sin la clave
        print(f"NO CONECTA: {type(exc).__name__}: {str(exc).splitlines()[0]}")
        return 1
    print(f"Conecta. Base: {info['base']}  Usuario: {info['usuario']}  Puerto del servidor: {info['puerto_servidor']}")
    print(f"Versión: {info['version']}")
    prueba = f"chequeo_{uuid.uuid4().hex[:8]}"
    try:
        with engine.begin() as conn:
            conn.execute(text(f'create schema "{prueba}"'))
            conn.execute(text(f'create table "{prueba}".t (x int)'))
            conn.execute(text(f'drop schema "{prueba}" cascade'))
    except Exception as exc:  # noqa: BLE001
        print(f"Conecta pero NO puede crear y borrar un schema: {type(exc).__name__}: {str(exc).splitlines()[0]}")
        return 1
    print("Puede crear y borrar schemas y tablas: OK")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bora_empresas")
    sub = parser.add_subparsers(dest="comando", required=True)
    sub.add_parser("check-db", help="verifica la conexión y los permisos sobre la base (BORA_EMPRESAS_DSN)")
    sub.add_parser("migrar", help="aplica las migraciones de Alembic al schema configurado")
    args = parser.parse_args(argv)

    settings = get_settings()
    if not settings.dsn:
        print("Falta BORA_EMPRESAS_DSN (ver .env.example).")
        return 2
    if args.comando == "check-db":
        return _check_db(settings.dsn)
    migrar(settings.dsn, settings.schema_name)
    print(f"Migraciones aplicadas en el schema {settings.schema_name!r}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
