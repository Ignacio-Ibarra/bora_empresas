"""Domicilios (paso 2). Tabla: domicilios.domicilios (migración 0008).

Hecho: `obtener_o_crear`, `guardar_geocoding`, `obtener_geocoding`, y (paso 5, migración 0012) `asignar` / `domicilios_a_fecha`. STUB: `normalizar`
(se decide desde dónde tomar el código).
"""
import json

from sqlalchemy import Connection, text

from bora_empresas.nucleo.periodos import PeriodoSuperpuesto, fecha as _fecha, insertar as _insertar

VERSION_NORMALIZACION = 1


def normalizar(domicilio: str | None) -> str:
    """STUB. Texto normalizado, que es la identidad del domicilio.

    No se escribe de cero: falta decidir desde dónde tomar el código (candidato: `clean_address_for_geocoding` del explorer /
    corporate-geocoding-sdk, más mayúsculas, sin tildes y espacios colapsados). Si cambia la regla, subir VERSION_NORMALIZACION."""
    raise NotImplementedError


def obtener_o_crear(conn: Connection, domicilio: str) -> int:
    """Id del domicilio con ese texto normalizado; lo crea si no existe (`INSERT … ON CONFLICT (hash)`). Si normaliza a vacío -> ValueError."""
    normalizado = normalizar(domicilio)
    if not normalizado:
        raise ValueError("el domicilio está vacío")
    return conn.execute(
        text(
            "insert into domicilios (domicilio_normalizado, domicilio_original, normalizacion_version) values (:n, :o, :v) "
            "on conflict (hash) do update set domicilio_original = domicilios.domicilio_original returning domicilio_id"
        ),
        {"n": normalizado, "o": domicilio.strip(), "v": VERSION_NORMALIZACION},
    ).scalar_one()


def guardar_geocoding(conn: Connection, domicilio_id: int, respuesta: dict | None) -> None:
    """Guarda el JSON que devolvió la API de geocoding, tal cual (también si es un error). None lo deja sin geocodificar (NULL).
    Cómo se usa ese JSON (coordenadas, provincia, localidad…) se escribe más adelante."""
    conn.execute(
        text("update domicilios set geocoding = cast(:g as jsonb), geocodificado_en = case when :g is null then null else now() end "
             "where domicilio_id = :i"),
        {"g": json.dumps(respuesta, ensure_ascii=False) if respuesta is not None else None, "i": domicilio_id},
    )


def obtener_geocoding(conn: Connection, domicilio_id: int) -> dict | None:
    return conn.execute(text("select geocoding from domicilios where domicilio_id = :i"), {"i": domicilio_id}).scalar_one_or_none()


TIPOS_DOMICILIO = ("sede", "legal", "fiscal", "real", "especial")


def asignar(conn: Connection, parte_id: int, domicilio_id: int, tipo_domicilio: str, tipo_fuente: str, fuente_ref: str,
            desde, hasta=None, *, empresa_id: int | None = None) -> int:
    """Pone un domicilio a una parte (persona o empresa) desde `desde`. `empresa_id` es la empresa en cuyo contexto rige (el domicilio especial de un
    gerente es de esa empresa); vacío para sede, legal, fiscal y real.

    Sin `hasta` (domicilio vigente): si ya es el vigente de ese tipo no hace nada; si hay otro vigente lo cierra en `desde` (tiene que haber empezado
    antes). Con `hasta` se inserta un período cerrado. Si se superpone con otro del mismo tipo y empresa: `PeriodoSuperpuesto`."""
    desde, hasta = _fecha(desde), _fecha(hasta) if hasta else None
    if hasta is None:
        abierto = conn.execute(
            text("select domicilio_parte_id, domicilio_id, desde from domicilios_partes "
                 "where parte_id = :p and tipo_domicilio = :t and empresa_id is not distinct from :e and hasta is null"),
            {"p": parte_id, "t": tipo_domicilio, "e": empresa_id},
        ).first()
        if abierto:
            if abierto.domicilio_id == domicilio_id:
                return abierto.domicilio_parte_id
            if desde <= abierto.desde:
                raise PeriodoSuperpuesto(f"el domicilio {tipo_domicilio} vigente empezó el {abierto.desde}: el nuevo tiene que empezar después")
            conn.execute(text("update domicilios_partes set hasta = :h where domicilio_parte_id = :i"), {"h": desde, "i": abierto.domicilio_parte_id})
    return _insertar(
        conn,
        "insert into domicilios_partes (domicilio_id, parte_id, tipo_domicilio, empresa_id, tipo_fuente, fuente_ref, desde, hasta) "
        "values (:d, :p, :t, :e, :tf, :f, :desde, :hasta) returning domicilio_parte_id",
        {"d": domicilio_id, "p": parte_id, "t": tipo_domicilio, "e": empresa_id, "tf": tipo_fuente, "f": fuente_ref, "desde": desde, "hasta": hasta},
    )


def domicilios_a_fecha(conn: Connection, parte_id: int, fecha_consulta, tipo_domicilio: str | None = None) -> list[dict]:
    """Los domicilios que tenía la parte en esa fecha (`desde <= fecha and (hasta is null or hasta > fecha)`), con el texto del domicilio, su tipo,
    la empresa en cuyo contexto rige y la fuente. Con `tipo_domicilio` se filtra."""
    filas = conn.execute(
        text(
            "select dp.domicilio_parte_id, dp.domicilio_id, d.domicilio_original, d.domicilio_normalizado, dp.tipo_domicilio, dp.empresa_id, "
            "dp.tipo_fuente, dp.fuente_ref, dp.desde, dp.hasta from domicilios_partes dp join domicilios d using (domicilio_id) "
            "where dp.parte_id = :p and dp.desde <= :f and (dp.hasta is null or dp.hasta > :f) and (cast(:t as text) is null or dp.tipo_domicilio = :t) "
            "order by dp.tipo_domicilio, dp.desde, dp.domicilio_parte_id"
        ),
        {"p": parte_id, "f": _fecha(fecha_consulta), "t": tipo_domicilio},
    ).mappings()
    return [dict(f) for f in filas]
