"""Personas físicas globales (paso 3). Tabla: personas.personas_fisicas (migración 0009).

Hecho: `obtener_o_crear`. STUB: `corregir` (corregir un DNI global afecta a todas las empresas de la persona: decisión abierta, paso 6).
"""
from sqlalchemy import Connection, text

from bora_empresas.correcciones import validar_persona


class IdentidadContradictoria(ValueError):
    """El DNI y el CUIT dados apuntan a dos personas distintas, o a una persona que ya tiene otro CUIT."""


def _por(conn: Connection, columna: str, valor) -> dict | None:
    fila = conn.execute(text(f"select * from personas_fisicas where {columna} = :v"), {"v": valor}).mappings().first()
    return dict(fila) if fila else None


def obtener_o_crear(conn: Connection, nombre: str, *, dni: int | str | None = None, cuit: int | str | None = None,
                    empresa_id: int | None = None, ambigua: bool = False) -> int:
    """Id de la persona física, creándola si no existe.

    - Con DNI o CUIT es global: se busca por DNI (el DNI se deduce del CUIT de una persona física) y, si no, por CUIT. Si ya existe y le faltaba
      el CUIT, se completa. Si el DNI y el CUIT apuntan a personas distintas, o la persona ya tiene otro CUIT: `IdentidadContradictoria`.
    - Sin documento es local a `empresa_id` (obligatorio) y se reconoce por el nombre original dentro de esa empresa.
    Valida como `correcciones.validar_persona` (largo del DNI, dígito verificador del CUIT, DNI coherente con el CUIT).
    """
    nombre, dni_n, cuit_n = validar_persona(nombre, dni, cuit)
    cuit_txt = str(cuit_n) if cuit_n is not None else None

    if dni_n is None and cuit_txt is None:
        if empresa_id is None:
            raise ValueError("una persona sin documento necesita la empresa en la que aparece")
        fila = conn.execute(
            text("select persona_id from personas_fisicas where identidad = 'local' and empresa_local_id = :e and nombre_original = :n"),
            {"e": empresa_id, "n": nombre},
        ).first()
        if fila:
            return fila[0]
        return conn.execute(
            text("insert into personas_fisicas (nombre, identidad, empresa_local_id, ambigua, nombre_original) "
                 "values (:n, 'local', :e, :a, :n) returning persona_id"),
            {"n": nombre, "e": empresa_id, "a": ambigua},
        ).scalar_one()

    por_dni = _por(conn, "dni", dni_n) if dni_n is not None else None
    por_cuit = _por(conn, "cuit", cuit_txt) if cuit_txt is not None else None
    if por_dni and por_cuit and por_dni["persona_id"] != por_cuit["persona_id"]:
        raise IdentidadContradictoria("el DNI y el CUIT corresponden a personas distintas")
    existente = por_dni or por_cuit
    if existente:
        if cuit_txt and existente["cuit"] and existente["cuit"] != cuit_txt:
            raise IdentidadContradictoria("la persona ya tiene otro CUIT")
        if cuit_txt and not existente["cuit"]:
            conn.execute(text("update personas_fisicas set cuit = :c, cuit_original = coalesce(cuit_original, :c) where persona_id = :i"),
                         {"c": cuit_txt, "i": existente["persona_id"]})
        if dni_n is not None and existente["dni"] is None:
            conn.execute(text("update personas_fisicas set dni = :d, dni_original = coalesce(dni_original, :d) where persona_id = :i"),
                         {"d": dni_n, "i": existente["persona_id"]})
        return existente["persona_id"]
    return conn.execute(
        text("insert into personas_fisicas (cuit, dni, nombre, identidad, ambigua, nombre_original, dni_original, cuit_original) "
             "values (:c, :d, :n, 'documento', :a, :n, :d, :c) returning persona_id"),
        {"c": cuit_txt, "d": dni_n, "n": nombre, "a": ambigua},
    ).scalar_one()


def corregir(conn: Connection, persona_id: int, usuario: str, *, nombre: str, dni=None, cuit=None) -> dict:
    """STUB. Hoy es `correcciones.corregir_persona` sobre `persona`; pasa a operar sobre la persona global (decisión abierta, paso 6)."""
    raise NotImplementedError
