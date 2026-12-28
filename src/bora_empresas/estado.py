"""Estado de una empresa reconstruido desde los eventos guardados (sin volver a parsear ni consolidar).

Los eventos guardados (`datos`, con la corrección manual si la hay) y las personas de la base alcanzan para rehacer el
`Registro` y reproducirlo con `bora_consolidacion`: el estado a hoy o a cualquier fecha.
"""
from consolidacion.reductor import Estado, Registro, ficha, reproducir
from sqlalchemy import Connection, text


def registro_desde_base(conn: Connection, empresa_id: int) -> Registro:
    """Registro con las personas y los eventos no descartados de la empresa, tal como están en la base."""
    personas = {
        r["persona_id"]: {"name": r["nombre"], "dni": r["dni"], "cuit": r["cuit"], **({"ambigua": True} if r["ambigua"] else {})}
        for r in conn.execute(text("select persona_id, nombre, dni, cuit, ambigua from persona where empresa_id = :e"), {"e": empresa_id}).mappings()
    }
    registro = Registro(personas=personas)
    filas = conn.execute(
        text("select orden, fecha_efectiva, datos from evento where empresa_id = :e and not descartado order by orden"), {"e": empresa_id}
    ).mappings()
    for f in filas:
        op = dict(f["datos"])
        op["orden"] = f["orden"]
        if not op.get("fecha_efectiva") and f["fecha_efectiva"]:
            op["fecha_efectiva"] = f["fecha_efectiva"].isoformat()
        registro.ops.append(op)
    registro._seq = max((o["orden"] for o in registro.ops), default=-1) + 1
    return registro


def estado_a_fecha(conn: Connection, empresa_id: int, hasta: str | None = None) -> Estado:
    """El estado de la empresa con los actos hasta `hasta` (YYYY-MM-DD) inclusive; sin fecha, el estado actual."""
    return reproducir(registro_desde_base(conn, empresa_id), hasta)


def ficha_a_fecha(conn: Connection, empresa_id: int, hasta: str | None = None) -> str:
    return ficha(estado_a_fecha(conn, empresa_id, hasta))
