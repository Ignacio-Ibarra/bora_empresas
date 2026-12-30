"""Personas físicas globales (paso 3). Tabla: personas.personas_fisicas (migración 0009).

Hecho: `obtener_o_crear`, `empresas_de`, `corregir` y `restaurar`.

Corregir es GLOBAL con aviso (decisión del 30/12): el nombre, DNI y CUIT corregidos valen para todas las empresas donde figura la persona. Quien llama
puede mostrar antes `empresas_de(persona_id)`. Si el documento nuevo ya es de otra persona global, `corregir` avisa (`PersonaExistente`) y solo las une
con `unir=True`; unir no se deshace.
"""
from dataclasses import dataclass, field

from sqlalchemy import Connection, text

from bora_empresas.correcciones import CorreccionInvalida, validar_persona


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


@dataclass
class Resultado:
    cambios: dict = field(default_factory=dict)          # {campo: (antes, después)}, para auditar
    empresas: list[int] = field(default_factory=list)    # empresas recalculadas
    unida_con: int | None = None                         # persona que quedó (si se unieron dos)


class PersonaExistente(IdentidadContradictoria):
    """El DNI o CUIT nuevo ya es de otra persona global: con `unir=True` se unen. Lleva sus datos para mostrarlos."""

    def __init__(self, otra_id: int, empresas: list[dict]):
        super().__init__("ya existe otra persona con ese documento")
        self.otra_id, self.empresas = otra_id, empresas


def empresas_de(conn: Connection, persona_id: int) -> list[dict]:
    """Empresas donde figura la persona global ([{empresa_id, razon_social}]); es lo que hay que mostrar antes de corregirla."""
    filas = conn.execute(
        text("select distinct e.empresa_id, e.razon_social from persona p join empresas e using (empresa_id) "
             "where p.persona_fisica_id = :p order by e.empresa_id"), {"p": persona_id}).mappings()
    return [dict(f) for f in filas]


def _persona(conn: Connection, persona_id: int) -> dict:
    fila = conn.execute(text("select * from personas_fisicas where persona_id = :i for update"), {"i": persona_id}).mappings().first()
    if fila is None:
        raise CorreccionInvalida(f"la persona {persona_id} no existe")
    return dict(fila)


def _reflejar_en_empresas(conn: Connection, persona_id: int, usuario: str | None) -> None:
    """Copia nombre, DNI y CUIT de la persona global a sus filas de `persona` (de donde sale la ficha) y marca la corrección."""
    conn.execute(
        text("update persona p set nombre = f.nombre, dni = f.dni, cuit = cast(f.cuit as bigint), "
             "corregido_por = cast(:u as text), corregido_en = case when cast(:u as text) is null then null else now() end "
             "from personas_fisicas f where f.persona_id = :i and p.persona_fisica_id = f.persona_id"),
        {"i": persona_id, "u": usuario},
    )


def _unir_partes(conn: Connection, absorbida: int, queda: int) -> None:
    """Pasa lo que la persona absorbida tenía como parte a la que queda. Las filas de fuente 'bora' se borran (la proyección las rehace); las de otras
    fuentes se mueven."""
    pa = conn.execute(text("select parte_id from partes where persona_id = :p"), {"p": absorbida}).scalar_one_or_none()
    if pa is None:
        return
    for tabla in ("vinculos", "domicilios_partes"):
        conn.execute(text(f"delete from {tabla} where parte_id = :a and tipo_fuente = 'bora'"), {"a": pa})
    pq = conn.execute(text("select parte_id from partes where persona_id = :p"), {"p": queda}).scalar_one_or_none()
    if pq is None:
        conn.execute(text("update partes set persona_id = :q where parte_id = :a"), {"q": queda, "a": pa})
        return
    for tabla in ("vinculos", "domicilios_partes"):
        conn.execute(text(f"update {tabla} set parte_id = :q where parte_id = :a"), {"q": pq, "a": pa})
    conn.execute(text("delete from partes where parte_id = :a"), {"a": pa})


def _recalcular(conn: Connection, empresas: list[int]) -> None:
    from bora_empresas.correcciones import recalcular_ficha       # acá: correcciones importa consolidar_empresa, que importa este paquete
    for e in empresas:
        recalcular_ficha(conn, e)


def corregir(conn: Connection, persona_id: int, usuario: str, *, nombre: str, dni=None, cuit=None, unir: bool = False) -> Resultado:
    """Corrige el nombre, DNI y CUIT de la persona global (vacío = sin dato) y recalcula la ficha de cada empresa donde figura.

    - Una persona local a la que se le carga un documento pasa a ser global.
    - Una persona global no puede quedar sin documento (sería otra persona local: se separa por empresa, todavía no está).
    - Si el documento nuevo es de otra persona: `PersonaExistente`, salvo `unir=True`, que deja a la otra persona y absorbe a esta.
    Devuelve los cambios {campo: (antes, después)} para auditar."""
    if not usuario:
        raise CorreccionInvalida("falta el usuario que corrige")
    pf = _persona(conn, persona_id)
    nombre, dni_n, cuit_n = validar_persona(nombre, dni, cuit)
    cuit_txt = str(cuit_n) if cuit_n is not None else None
    if dni_n is None and cuit_txt is None:
        raise CorreccionInvalida("una persona con documento no puede quedar sin DNI ni CUIT")
    nuevos = {"nombre": nombre, "dni": dni_n, "cuit": cuit_txt}
    cambios = {k: (pf[k], v) for k, v in nuevos.items() if pf[k] != v}
    if not cambios:
        raise CorreccionInvalida("no hay cambios respecto de lo vigente")

    otras = {o["persona_id"]: o for o in (
        (_por(conn, "dni", dni_n) if dni_n is not None else None), (_por(conn, "cuit", cuit_txt) if cuit_txt is not None else None)) if o}
    otras.pop(persona_id, None)
    if len(otras) > 1:
        raise IdentidadContradictoria("el DNI y el CUIT corresponden a dos personas distintas")
    empresas = [e["empresa_id"] for e in empresas_de(conn, persona_id)]
    unida_con = None
    with conn.begin_nested():
        if otras:
            otra = next(iter(otras.values()))
            if not unir:
                raise PersonaExistente(otra["persona_id"], empresas_de(conn, otra["persona_id"]))
            if cuit_txt and otra["cuit"] and otra["cuit"] != cuit_txt:
                raise IdentidadContradictoria("la persona que ya tiene ese documento tiene otro CUIT")
            empresas = sorted(set(empresas) | {e["empresa_id"] for e in empresas_de(conn, otra["persona_id"])})
            conn.execute(text("update persona set persona_fisica_id = :o where persona_fisica_id = :p"), {"o": otra["persona_id"], "p": persona_id})
            _unir_partes(conn, persona_id, otra["persona_id"])
            conn.execute(text("delete from personas_fisicas where persona_id = :p"), {"p": persona_id})
            persona_id, unida_con = otra["persona_id"], otra["persona_id"]
        conn.execute(
            text("update personas_fisicas set nombre = :n, dni = :d, cuit = :c, identidad = 'documento', empresa_local_id = null, "
                 "corregido_por = :u, corregido_en = now() where persona_id = :i"),
            {"n": nombre, "d": dni_n, "c": cuit_txt, "u": usuario, "i": persona_id},
        )
        _reflejar_en_empresas(conn, persona_id, usuario)
        _recalcular(conn, empresas)
    return Resultado(cambios=cambios, empresas=empresas, unida_con=unida_con)


def restaurar(conn: Connection, persona_id: int) -> list[int]:
    """Vuelve la persona global a lo que salió del parseo (nombre, DNI y CUIT originales) y recalcula sus empresas. Devuelve las empresas.
    No deshace una unión. Si no tenía documento al principio vuelve a ser local de la empresa donde figura (tiene que ser una sola)."""
    pf = _persona(conn, persona_id)
    empresas = [e["empresa_id"] for e in empresas_de(conn, persona_id)]
    with conn.begin_nested():
        if pf["dni_original"] is None and pf["cuit_original"] is None:
            if len(empresas) != 1:
                raise CorreccionInvalida("la persona no tenía documento y figura en más de una empresa: no se puede volver a local")
            identidad, local = "local", empresas[0]
        else:
            identidad, local = "documento", None
        conn.execute(
            text("update personas_fisicas set nombre = nombre_original, dni = dni_original, cuit = cuit_original, identidad = :i, empresa_local_id = :l, "
                 "corregido_por = null, corregido_en = null where persona_id = :p"),
            {"i": identidad, "l": local, "p": persona_id},
        )
        _reflejar_en_empresas(conn, persona_id, None)
        _recalcular(conn, empresas)
    return empresas
