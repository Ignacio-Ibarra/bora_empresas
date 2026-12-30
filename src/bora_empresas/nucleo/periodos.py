"""Piezas comunes de las tablas con vigencia (nombres, atributos, vínculos y domicilios): fechas y la traducción del error de superposición."""
from datetime import date

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

SQLSTATE_EXCLUSION = "23P01"


class PeriodoSuperpuesto(ValueError):
    """El período pedido se superpone con otro de la misma clave (empresa, parte, rol, tipo…)."""


def fecha(valor) -> date:
    return valor if isinstance(valor, date) else date.fromisoformat(str(valor))


def insertar(conn: Connection, sql: str, params: dict) -> int:
    """Ejecuta un INSERT … RETURNING id dentro de un savepoint; la restricción de no superposición pasa a `PeriodoSuperpuesto`."""
    try:
        with conn.begin_nested():
            return conn.execute(text(sql), params).scalar_one()
    except IntegrityError as exc:
        if getattr(exc.orig, "sqlstate", None) == SQLSTATE_EXCLUSION:
            raise PeriodoSuperpuesto("el período se superpone con otro de la misma clave") from exc
        raise
