"""Usuarios, roles y permisos (RBAC mínimo, docs/empresas.md 3.7).

El código pregunta por el permiso, nunca por el rol: `puede(conn, login, "evento.corregir")`. Los roles son filas.
Hoy hay un solo rol, `owner`, con todos los permisos. Un usuario nuevo entra sin permisos; los owners salen de la configuración.
`puede` recibe `empresa` para dejar el hueco del permiso por empresa, pero todavía no lo usa.
"""
import json
from typing import Any

from sqlalchemy import Connection, text

PERMISOS: dict[str, str] = {
    "empresa.ver": "ver la lista y la ficha de las empresas",
    "empresa.pedir_alta": "pedir el alta de una empresa o de una lista de CUIT",
    "empresa.actualizar": "pedir la actualización de una empresa",
    "evento.corregir": "corregir, descartar o restaurar un evento",
    "persona.corregir": "corregir el nombre, el DNI o el CUIT de una persona",
    "validacion.rapida": "validación rápida de matches con RNS o padrón",
    "validacion.manual": "validación manual de un match con RNS o padrón",
    "persona.ver_documento": "ver el DNI y el CUIT de las personas",
    "fuente.recalcular": "recalcular o actualizar una fuente (padrón, dominios, INPI…)",
    "usuarios.administrar": "asignar roles a los usuarios",
}
ROL_OWNER = "owner"


def sincronizar_catalogo(conn: Connection) -> None:
    """Deja en la base el catálogo de permisos del código y el rol owner con todos. Idempotente; corre en `migrar` y al arrancar la web."""
    for permiso, descripcion in PERMISOS.items():
        conn.execute(
            text("insert into permiso (permiso, descripcion) values (:p, :d) on conflict (permiso) do update set descripcion = excluded.descripcion"),
            {"p": permiso, "d": descripcion},
        )
    conn.execute(text("delete from permiso where permiso <> all(:p)"), {"p": list(PERMISOS)})
    rol_id = conn.execute(
        text("insert into rol (nombre) values (:n) on conflict (nombre) do update set nombre = excluded.nombre returning rol_id"), {"n": ROL_OWNER}
    ).scalar_one()
    conn.execute(
        text("insert into rol_permiso (rol_id, permiso) select :r, permiso from permiso on conflict do nothing"), {"r": rol_id}
    )


def registrar_ingreso(conn: Connection, login: str, owners: set[str] | frozenset[str] = frozenset()) -> dict[str, Any]:
    """Crea el usuario en su primer login (sin permisos) y anota el ingreso. Si está en `owners`, se asegura el rol owner."""
    login = login.strip()
    if not login:
        raise ValueError("login vacío")
    fila = conn.execute(
        text(
            "insert into usuario (login, ultimo_ingreso) values (:l, now()) "
            "on conflict (login) do update set ultimo_ingreso = now() returning usuario_id, login, nombre, activo"
        ),
        {"l": login},
    ).mappings().one()
    if login in owners and fila["activo"]:
        asignar_rol(conn, login, ROL_OWNER)
    return dict(fila)


def asignar_rol(conn: Connection, login: str, rol: str) -> None:
    hecho = conn.execute(
        text(
            "insert into usuario_rol (usuario_id, rol_id) select u.usuario_id, r.rol_id from usuario u, rol r "
            "where u.login = :l and r.nombre = :r on conflict do nothing"
        ),
        {"l": login, "r": rol},
    )
    if hecho.rowcount == 0 and not conn.execute(
        text("select 1 from usuario_rol ur join usuario u using (usuario_id) join rol r using (rol_id) where u.login = :l and r.nombre = :r"),
        {"l": login, "r": rol},
    ).first():
        raise ValueError(f"no existe el usuario {login!r} o el rol {rol!r}")


def quitar_rol(conn: Connection, login: str, rol: str) -> None:
    conn.execute(
        text("delete from usuario_rol where usuario_id = (select usuario_id from usuario where login = :l) "
             "and rol_id = (select rol_id from rol where nombre = :r)"),
        {"l": login, "r": rol},
    )


def permisos_de(conn: Connection, login: str) -> set[str]:
    """Los permisos del usuario por sus roles; un usuario inactivo o inexistente no tiene ninguno."""
    filas = conn.execute(
        text(
            "select rp.permiso from usuario u join usuario_rol ur using (usuario_id) join rol_permiso rp using (rol_id) "
            "where u.login = :l and u.activo"
        ),
        {"l": login},
    )
    return {r[0] for r in filas}


def puede(conn: Connection, login: str | None, permiso: str, empresa: int | None = None) -> bool:
    """¿El usuario tiene el permiso? `empresa` queda para el permiso por empresa (hoy no se usa). Un permiso inexistente es un error de código."""
    if permiso not in PERMISOS:
        raise ValueError(f"permiso desconocido: {permiso!r}")
    return bool(login) and permiso in permisos_de(conn, login)


def auditar(conn: Connection, login: str, accion: str, empresa_id: int | None = None, detalle: dict | None = None) -> None:
    conn.execute(
        text("insert into auditoria (login, accion, empresa_id, detalle) values (:l, :a, :e, cast(:d as jsonb))"),
        {"l": login, "a": accion, "e": empresa_id, "d": json.dumps(detalle, ensure_ascii=False, default=str) if detalle is not None else None},
    )


def enmascarar_numero(valor: Any) -> str:
    """`11111111` -> `*****111`: se ve el final para reconocerlo sin entregar el número."""
    s = str(valor)
    return "*" * max(len(s) - 3, 3) + s[-3:] if s else s


def enmascarar_texto(texto: str | None, numeros: list[Any]) -> str | None:
    """Reemplaza en el texto de la ficha los DNI y CUIT conocidos (los más largos primero, para no pisarse)."""
    if not texto:
        return texto
    for n in sorted({str(n) for n in numeros if n}, key=len, reverse=True):
        texto = texto.replace(n, enmascarar_numero(n))
    return texto
