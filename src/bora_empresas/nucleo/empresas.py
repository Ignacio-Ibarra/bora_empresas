"""Nombres y atributos de la empresa con vigencia (paso 4). Tablas: razones_sociales, empresas_nombres y empresas_atributos (migración 0010).

Todo es un período (`desde`, `hasta`; `hasta` vacío = vigente), con su fuente (`tipo_fuente` + `fuente_ref`). Los períodos de una empresa no se
superponen: lo garantiza la base (`EXCLUDE`) y acá se traduce a `PeriodoSuperpuesto`. Poner un valor nuevo cierra el anterior en la fecha en que empieza el nuevo.
"""
import json

from sqlalchemy import Connection, text

from bora_empresas.nucleo.periodos import PeriodoSuperpuesto, fecha as _fecha, insertar as _insertar  # noqa: F401  (PeriodoSuperpuesto se re-exporta)


def normalizar_razon_social(razon_social: str | None) -> str:
    """Mayúsculas y espacios colapsados. Es la misma regla que usa la migración 0010 al llenar `razones_sociales`; si cambia, hay que migrar."""
    return " ".join((razon_social or "").split()).upper()


def razon_social_id(conn: Connection, razon_social: str) -> int:
    """Id de la razón social (la crea si no existe; se reconoce por su forma normalizada). Vacía -> ValueError."""
    normalizada = normalizar_razon_social(razon_social)
    if not normalizada:
        raise ValueError("la razón social está vacía")
    return conn.execute(
        text("insert into razones_sociales (razon_social, razon_social_normalizada) values (:r, :n) "
             "on conflict (razon_social_normalizada) do update set razon_social = razones_sociales.razon_social returning razon_social_id"),
        {"r": " ".join(razon_social.split()), "n": normalizada},
    ).scalar_one()


def poner_nombre(conn: Connection, empresa_id: int, razon_social: str, tipo_fuente: str, fuente_ref: str, desde, hasta=None) -> int:
    """Pone el nombre de la empresa desde `desde`. Devuelve el id de `empresas_nombres`.

    Sin `hasta` (nombre vigente): si ya es el nombre vigente no hace nada; si hay otro vigente, lo cierra en `desde` (tiene que haber empezado antes).
    Con `hasta` se inserta un período cerrado (para historia). Si se superpone con otro: `PeriodoSuperpuesto`."""
    desde, hasta = _fecha(desde), _fecha(hasta) if hasta else None
    rid = razon_social_id(conn, razon_social)
    if hasta is None:
        abierto = conn.execute(
            text("select empresa_nombre_id, razon_social_id, desde from empresas_nombres where empresa_id = :e and hasta is null"), {"e": empresa_id}
        ).first()
        if abierto:
            if abierto.razon_social_id == rid:
                return abierto.empresa_nombre_id
            if desde <= abierto.desde:
                raise PeriodoSuperpuesto(f"el nombre vigente empezó el {abierto.desde}: el nuevo tiene que empezar después")
            conn.execute(text("update empresas_nombres set hasta = :h where empresa_nombre_id = :i"), {"h": desde, "i": abierto.empresa_nombre_id})
    return _insertar(
        conn,
        "insert into empresas_nombres (empresa_id, razon_social_id, tipo_fuente, fuente_ref, desde, hasta) "
        "values (:e, :r, :t, :f, :d, :h) returning empresa_nombre_id",
        {"e": empresa_id, "r": rid, "t": tipo_fuente, "f": fuente_ref, "d": desde, "h": hasta},
    )


def razon_social_a_fecha(conn: Connection, empresa_id: int, fecha) -> str | None:
    """Nombre de la empresa en esa fecha (`desde <= fecha and (hasta is null or hasta > fecha)`); None si no hay."""
    return conn.execute(
        text("select r.razon_social from empresas_nombres n join razones_sociales r using (razon_social_id) "
             "where n.empresa_id = :e and n.desde <= :f and (n.hasta is null or n.hasta > :f)"),
        {"e": empresa_id, "f": _fecha(fecha)},
    ).scalar_one_or_none()


def poner_atributo(conn: Connection, empresa_id: int, atributo: str, valor, tipo_fuente: str, fuente_ref: str, desde, hasta=None) -> int:
    """Pone un atributo (objeto, capital, plazo, cierre, jurisdicción…) con un valor JSON desde `desde`. Misma regla que `poner_nombre`:
    el valor vigente igual no se repite, y uno distinto cierra al anterior en `desde`."""
    desde, hasta = _fecha(desde), _fecha(hasta) if hasta else None
    valor_json = json.dumps(valor, ensure_ascii=False, sort_keys=True)
    if hasta is None:
        abierto = conn.execute(
            text("select empresa_atributo_id, desde, valor = cast(:v as jsonb) as igual from empresas_atributos "
                 "where empresa_id = :e and atributo = :a and hasta is null"),
            {"e": empresa_id, "a": atributo, "v": valor_json},
        ).first()
        if abierto:
            if abierto.igual:
                return abierto.empresa_atributo_id
            if desde <= abierto.desde:
                raise PeriodoSuperpuesto(f"el valor vigente de {atributo!r} empezó el {abierto.desde}: el nuevo tiene que empezar después")
            conn.execute(text("update empresas_atributos set hasta = :h where empresa_atributo_id = :i"), {"h": desde, "i": abierto.empresa_atributo_id})
    return _insertar(
        conn,
        "insert into empresas_atributos (empresa_id, atributo, valor, tipo_fuente, fuente_ref, desde, hasta) "
        "values (:e, :a, cast(:v as jsonb), :t, :f, :d, :h) returning empresa_atributo_id",
        {"e": empresa_id, "a": atributo, "v": valor_json, "t": tipo_fuente, "f": fuente_ref, "d": desde, "h": hasta},
    )


def atributos_a_fecha(conn: Connection, empresa_id: int, fecha) -> dict:
    """{atributo: valor} vigentes en esa fecha."""
    filas = conn.execute(
        text("select atributo, valor from empresas_atributos where empresa_id = :e and desde <= :f and (hasta is null or hasta > :f)"),
        {"e": empresa_id, "f": _fecha(fecha)},
    )
    return {a: v for a, v in filas}
