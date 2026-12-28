"""Comandos: `check-db`, `migrar`, `cargar-ejemplo` y `web`, `usuarios` y `asignar-rol` (se corren con `uv run python -m bora_empresas <comando>`)."""

import argparse
import sys
import uuid

from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from bora_empresas import permisos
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


def _usuarios(settings, args) -> int:
    engine = crear_engine(settings.dsn, settings.schema_name, settings.auth_schema_name)
    try:
        with engine.begin() as conn:
            if args.comando == "asignar-rol":
                if args.quitar:
                    permisos.quitar_rol(conn, args.login, args.rol)
                else:
                    permisos.asignar_rol(conn, args.login, args.rol)
                print(f"Listo: {args.login} {'ya no tiene' if args.quitar else 'tiene'} el rol {args.rol!r}.")
                return 0
            filas = conn.execute(text(
                "select u.login, u.activo, coalesce(string_agg(r.nombre, ', ' order by r.nombre), '(sin roles)') as roles, u.ultimo_ingreso "
                "from usuario u left join usuario_rol ur using (usuario_id) left join rol r using (rol_id) group by u.usuario_id order by u.login"))
            for f in filas:
                print(f"{f.login:30} {'activo' if f.activo else 'INACTIVO':9} {f.roles:20} último ingreso: {f.ultimo_ingreso:%d/%m/%Y %H:%M}" if f.ultimo_ingreso else f"{f.login:30} {f.roles}")
        return 0
    except ValueError as exc:
        print(f"Error: {exc}")
        return 1
    except ProgrammingError as exc:
        if "does not exist" in str(exc.orig):
            print("Faltan las tablas de usuarios: corré primero `uv run python -m bora_empresas migrar`.")
            return 1
        raise
    finally:
        engine.dispose()


def _cargar_ejemplo(dsn: str, schema: str, quitar: bool, simular_cambio: bool = False) -> int:
    from bora_empresas.ejemplo import avisos_parseados, cargar_ejemplo, quitar_ejemplo

    engine = crear_engine(dsn, schema)
    with engine.begin() as conn:
        if quitar:
            quitar_ejemplo(conn)
            print("Empresa de ejemplo borrada.")
            return 0
        empresa_id, r = cargar_ejemplo(conn)
        if simular_cambio:
            from bora_empresas import sincronizacion

            sincronizacion.registrar(conn, empresa_id, avisos_parseados(cambiar="EJ-0002"))
            print("Simulado: cambió el parseo de EJ-0002 (la ficha figura desactualizada).")
    print(f"Empresa de ejemplo cargada (id {empresa_id}): {r.personas} personas, {r.eventos} eventos, {r.avisos_usados} de {r.avisos_total} avisos usados.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bora_empresas")
    sub = parser.add_subparsers(dest="comando", required=True)
    sub.add_parser("check-db", help="verifica la conexión y los permisos sobre la base (BORA_EMPRESAS_DSN)")
    sub.add_parser("migrar", help="aplica las migraciones de Alembic al schema configurado")
    ejemplo = sub.add_parser("cargar-ejemplo", help="carga (o con --quitar, borra) una empresa SINTÉTICA para ver la web app")
    ejemplo.add_argument("--quitar", action="store_true")
    ejemplo.add_argument("--simular-cambio", action="store_true", help="además, simula que cambió el parseo de un aviso (ficha desactualizada)")
    sub.add_parser("usuarios", help="lista los usuarios con sus roles")
    rol = sub.add_parser("asignar-rol", help="asigna (o con --quitar, saca) un rol a un usuario que ya ingresó alguna vez")
    rol.add_argument("login")
    rol.add_argument("rol")
    rol.add_argument("--quitar", action="store_true")
    web = sub.add_parser("web", help="levanta la web app (BORA_EMPRESAS_DSN)")
    web.add_argument("--host", default="127.0.0.1")
    web.add_argument("--port", type=int, default=8001)
    args = parser.parse_args(argv)

    settings = get_settings()
    if not settings.dsn:
        print("Falta BORA_EMPRESAS_DSN (ver .env.example).")
        return 2
    if args.comando == "check-db":
        return _check_db(settings.dsn)
    if args.comando == "cargar-ejemplo":
        return _cargar_ejemplo(settings.dsn, settings.schema_name, args.quitar, args.simular_cambio)
    if args.comando == "web":
        import uvicorn

        uvicorn.run("bora_empresas.web.app:app_desde_entorno", factory=True, host=args.host, port=args.port)
        return 0
    if args.comando in ("usuarios", "asignar-rol"):
        return _usuarios(settings, args)
    migrar(settings.dsn, settings.schema_name, auth_schema=settings.auth_schema_name)
    engine = crear_engine(settings.dsn, settings.schema_name, settings.auth_schema_name)
    with engine.begin() as conn:
        permisos.sincronizar_catalogo(conn)
    engine.dispose()
    print(f"Migraciones aplicadas en los schemas {settings.schema_name!r} y {settings.auth_schema_name!r}; catálogo de permisos al día.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
