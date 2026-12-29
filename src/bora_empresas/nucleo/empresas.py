"""Nombres y atributos de la empresa con vigencia (STUB). Tablas: razones_sociales, empresas_nombres, empresas_atributos (0010)."""
from sqlalchemy import Connection


def razon_social_a_fecha(conn: Connection, empresa_id: int, fecha) -> str | None:
    """Nombre de la empresa en esa fecha (hoy: consultas.razon_social_a_fecha, que lee los eventos)."""
    raise NotImplementedError


def poner_nombre(conn: Connection, empresa_id: int, razon_social: str, tipo_fuente: str, fuente_ref: str, desde, hasta=None) -> int:
    """Abre un nombre y cierra el anterior. Crea la razón social si no existe (por razon_social_normalizada)."""
    raise NotImplementedError


def poner_atributo(conn: Connection, empresa_id: int, atributo: str, valor, tipo_fuente: str, fuente_ref: str, desde, hasta=None) -> int:
    """objeto, capital, plazo, cierre de ejercicio, jurisdicción: un valor jsonb con vigencia."""
    raise NotImplementedError


def atributos_a_fecha(conn: Connection, empresa_id: int, fecha) -> dict:
    raise NotImplementedError
