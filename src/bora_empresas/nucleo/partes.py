"""Partes (persona física o empresa) y sus vínculos con una empresa (STUB). Tablas: partes.partes y partes.vinculos (0011)."""
from sqlalchemy import Connection

ROLES = ("socio", "gerente", "director", "presidente", "sindico")


def parte_de_persona(conn: Connection, persona_id: int) -> int:
    """parte_id de la persona; crea la fila la primera vez."""
    raise NotImplementedError


def parte_de_empresa(conn: Connection, empresa_id: int) -> int:
    """parte_id de la empresa que es socia de otra; crea la fila la primera vez."""
    raise NotImplementedError


def abrir_vinculo(conn: Connection, parte_id: int, empresa_id: int, rol: str, tipo_fuente: str, fuente_ref: str, desde,
                  *, cuotas=None, porcentaje=None) -> int:
    """Abre un período. Si ya hay uno abierto del mismo rol, la restricción de no superposición lo rechaza."""
    raise NotImplementedError


def cerrar_vinculo(conn: Connection, vinculo_id: int, hasta, fuente_cierre_ref: str) -> None:
    raise NotImplementedError


def vinculos_a_fecha(conn: Connection, empresa_id: int, fecha, rol: str | None = None) -> list[dict]:
    """Quiénes eran socios (o gerentes…) de la empresa en esa fecha."""
    raise NotImplementedError
