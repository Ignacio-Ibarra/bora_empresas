"""Proyección de los eventos a las tablas con vigencia (STUB).

Los eventos (con sus correcciones) siguen siendo la fuente de verdad; las tablas de nombres, vínculos, domicilios y atributos son
DERIVADAS y se reemplazan al consolidar, solo las filas de fuente 'bora' de esa empresa (las de RNS o padrón no se tocan).
"""
from sqlalchemy import Connection


def periodos_desde_estados(estados_por_fecha: list[tuple]) -> dict:
    """Función pura. Recibe [(fecha_efectiva, Estado)] ordenado (el resultado de `reproducir(registro, hasta=f)` en cada fecha) y
    devuelve los períodos: lo que aparece entre dos estados consecutivos abre un período y lo que desaparece lo cierra.
    Hay que cubrir la composición declarada (foto) y los cargos cerrados por directorio_completo."""
    raise NotImplementedError


def proyectar_empresa(conn: Connection, empresa_id: int) -> None:
    """Rehace, en la transacción de quien llama, nombres, vínculos, domicilios y atributos de fuente 'bora' de la empresa."""
    raise NotImplementedError
