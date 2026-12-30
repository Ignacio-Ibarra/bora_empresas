"""Corrección manual de eventos.

Un evento tiene `datos_original` (lo que salió del parseo) y `datos` (lo vigente). Corregir cambia `datos` y deja quién y cuándo;
el original no se toca, así que siempre se puede restaurar. La corrección manda sobre el parseo y no hace falta que coincida con
él. No se pueden cambiar la clase de operación, el aviso ni el orden: eso es identidad del evento, no un dato.
Al regenerar la empresa las correcciones se conservan (ver `consolidar_empresa`).
"""
import json
from typing import Any

from sqlalchemy import Connection, text

from bora_empresas import estado as estado_mod
from bora_empresas.consolidar_empresa import _fecha, _json, guardar_ficha  # noqa: F401  (guardar_ficha: mismo formato de ficha)
from consolidacion.reductor import ficha, reproducir

INMUTABLES = ("op", "aviso", "orden")


class CorreccionInvalida(ValueError):
    pass


def _evento(conn: Connection, evento_id: int) -> dict:
    fila = conn.execute(text("select * from evento where evento_id = :i"), {"i": evento_id}).mappings().first()
    if fila is None:
        raise CorreccionInvalida(f"el evento {evento_id} no existe")
    return dict(fila)


def recalcular_ficha(conn: Connection, empresa_id: int) -> None:
    """Rehace la ficha desde los eventos de la base, sin tocar avisos usados, huella ni advertencias del cálculo."""
    from bora_empresas.nucleo.proyeccion import proyectar_empresa       # acá: nucleo.personas importa este módulo

    existente = conn.execute(text("select 1 from ficha_vigente where empresa_id = :e"), {"e": empresa_id}).first()
    if existente is None:
        return
    estado = reproducir(estado_mod.registro_desde_base(conn, empresa_id))
    conn.execute(
        text("update ficha_vigente set ficha = cast(:f as jsonb), texto = :x, calculada_en = now() where empresa_id = :e"),
        {"f": _json(estado.a_dict()), "x": ficha(estado), "e": empresa_id},
    )
    proyectar_empresa(conn, empresa_id)               # los vínculos, nombres y atributos siguen a la corrección


def corregir_evento(conn: Connection, evento_id: int, usuario: str, datos: dict[str, Any] | None = None,
                    descartado: bool | None = None) -> None:
    """Guarda una corrección: nuevos `datos` y/o descartar el evento. Recalcula la ficha en la misma transacción."""
    if not usuario:
        raise CorreccionInvalida("falta el usuario que corrige")
    if datos is None and descartado is None:
        raise CorreccionInvalida("no hay nada que corregir")
    ev = _evento(conn, evento_id)
    nuevos = ev["datos"] if datos is None else datos
    if not isinstance(nuevos, dict):
        raise CorreccionInvalida("los datos tienen que ser un objeto JSON")
    cambiados = [k for k in INMUTABLES if nuevos.get(k) != ev["datos_original"].get(k)]
    if cambiados:
        raise CorreccionInvalida(f"no se pueden cambiar {', '.join(cambiados)}")
    fecha = _fecha(nuevos.get("fecha_efectiva"))
    if nuevos.get("fecha_efectiva") and fecha is None:
        raise CorreccionInvalida("fecha_efectiva tiene que ser AAAA-MM-DD")
    with conn.begin_nested():
        conn.execute(
            text(
                "update evento set datos = cast(:d as jsonb), fecha_efectiva = :f, corregido_por = :u, corregido_en = now(), "
                "descartado = :x where evento_id = :i"
            ),
            {"d": _json(nuevos), "f": fecha, "u": usuario, "x": ev["descartado"] if descartado is None else descartado, "i": evento_id},
        )
        recalcular_ficha(conn, ev["empresa_id"])


def restaurar_evento(conn: Connection, evento_id: int) -> None:
    """Deshace la corrección: vuelve al dato del parseo y recalcula la ficha."""
    ev = _evento(conn, evento_id)
    with conn.begin_nested():
        conn.execute(
            text(
                "update evento set datos = datos_original, fecha_efectiva = :f, corregido_por = null, corregido_en = null, descartado = false "
                "where evento_id = :i"
            ),
            {"f": _fecha(ev["datos_original"].get("fecha_efectiva")), "i": evento_id},
        )
        recalcular_ficha(conn, ev["empresa_id"])


def datos_a_texto(datos: dict) -> str:
    return json.dumps(datos, ensure_ascii=False, indent=2, sort_keys=True)


# ------------------------------------------------------------------ personas
_PREFIJOS_FISICAS = ("20", "23", "24", "27")
_PREFIJOS_JURIDICAS = ("30", "33", "34")


def cuit_valido(cuit: str) -> bool:
    """11 dígitos, prefijo conocido y dígito verificador (módulo 11)."""
    if len(cuit) != 11 or not cuit.isdigit() or cuit[:2] not in _PREFIJOS_FISICAS + _PREFIJOS_JURIDICAS:
        return False
    pesos = (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)
    resto = 11 - sum(int(d) * w for d, w in zip(cuit[:10], pesos)) % 11
    return int(cuit[10]) == {11: 0, 10: 9}.get(resto, resto)


def _numero(valor: str | int | None, que: str) -> int | None:
    """Vacío = sin dato. Acepta puntos y guiones (20-11111111-3, 11.111.111)."""
    if valor is None:
        return None
    limpio = "".join(c for c in str(valor) if c not in ".- \t")
    if not limpio:
        return None
    if not limpio.isdigit():
        raise CorreccionInvalida(f"{que} tiene que tener solo números")
    return int(limpio)


def validar_persona(nombre: str | None, dni, cuit) -> tuple[str, int | None, int | None]:
    """Normaliza y valida lo que se carga a mano. Devuelve (nombre, dni, cuit); el DNI se deduce del CUIT de una persona física."""
    nombre = " ".join((nombre or "").split())
    if not nombre:
        raise CorreccionInvalida("el nombre no puede quedar vacío")
    dni, cuit = _numero(dni, "el DNI"), _numero(cuit, "el CUIT")
    if dni is not None and not 100_000 <= dni <= 99_999_999:
        raise CorreccionInvalida("el DNI tiene que tener entre 6 y 8 dígitos")
    if cuit is not None:
        c = str(cuit)
        if not cuit_valido(c):
            raise CorreccionInvalida("el CUIT no es válido (largo, prefijo o dígito verificador)")
        if c[:2] in _PREFIJOS_FISICAS:
            deducido = int(c[2:10])
            if dni is None:
                dni = deducido
            elif dni != deducido:
                raise CorreccionInvalida("el DNI no coincide con el que lleva el CUIT")
    return nombre, dni, cuit


def _persona(conn: Connection, persona_id: int) -> dict:
    fila = conn.execute(text("select * from persona where persona_id = :i"), {"i": persona_id}).mappings().first()
    if fila is None:
        raise CorreccionInvalida(f"la persona {persona_id} no existe")
    return dict(fila)


def corregir_persona(conn: Connection, persona_id: int, usuario: str, *, nombre: str | None, dni=None, cuit=None) -> dict:
    """Guarda nombre, DNI y CUIT vigentes de la persona (vacío = sin dato). El original del parseo no se toca.
    Devuelve {campo: (antes, después)} de lo que cambió, para auditar."""
    if not usuario:
        raise CorreccionInvalida("falta el usuario que corrige")
    pr = _persona(conn, persona_id)
    nombre, dni, cuit = validar_persona(nombre, dni, cuit)
    nuevos = {"nombre": nombre, "dni": dni, "cuit": cuit}
    cambios = {k: (pr[k], v) for k, v in nuevos.items() if pr[k] != v}
    if not cambios:
        raise CorreccionInvalida("no hay cambios respecto de lo vigente")
    with conn.begin_nested():
        conn.execute(
            text("update persona set nombre = :n, dni = :d, cuit = :c, corregido_por = :u, corregido_en = now() where persona_id = :i"),
            {"n": nombre, "d": dni, "c": cuit, "u": usuario, "i": persona_id},
        )
        recalcular_ficha(conn, pr["empresa_id"])
    return cambios


def restaurar_persona(conn: Connection, persona_id: int) -> None:
    """Vuelve la persona a lo que salió del parseo y recalcula la ficha."""
    pr = _persona(conn, persona_id)
    with conn.begin_nested():
        conn.execute(
            text("update persona set nombre = nombre_original, dni = dni_original, cuit = cuit_original, "
                 "corregido_por = null, corregido_en = null where persona_id = :i"),
            {"i": persona_id},
        )
        recalcular_ficha(conn, pr["empresa_id"])
