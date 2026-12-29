"""Domicilios (paso 2). Tabla: domicilios.domicilios (migración 0008).

Hecho: `obtener_o_crear`, `guardar_geocoding`, `obtener_geocoding`. STUB: `normalizar` (se decide desde dónde tomar el código),
y `asignar` / `domicilios_a_fecha`, que dependen de `partes` (paso 5).
"""
import json

from sqlalchemy import Connection, text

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


def asignar(conn: Connection, parte_id: int, domicilio_id: int, tipo_domicilio: str, tipo_fuente: str, fuente_ref: str,
            desde, hasta=None) -> int:
    """STUB (paso 5). Pone un domicilio a una parte (persona o empresa) en un período; respeta la no superposición por tipo."""
    raise NotImplementedError


def domicilios_a_fecha(conn: Connection, parte_id: int, fecha) -> list[dict]:
    """STUB (paso 5). Los domicilios que tenía la parte en esa fecha (`desde <= fecha and (hasta is null or hasta > fecha)`)."""
    raise NotImplementedError
