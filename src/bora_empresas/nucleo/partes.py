"""Partes (persona física o empresa) y sus vínculos con una empresa (paso 5). Tablas: partes.partes y partes.vinculos (migración 0011).

Un vínculo es un período: `hasta` vacío = vigente. Los períodos de la misma parte, empresa y rol no se superponen (lo garantiza la base y acá se traduce
a `PeriodoSuperpuesto`); «volver a ser socio» son dos períodos. El rol es texto: `ROLES` lista los habituales, pero los cargos de bora_consolidacion
(«director suplente», «administrador»…) no son un conjunto cerrado.
"""
import json

from sqlalchemy import Connection, text

from bora_empresas.nucleo.periodos import PeriodoSuperpuesto, fecha, insertar  # noqa: F401

ROLES = ("socio", "gerente", "director", "presidente", "sindico")


def parte_de_persona(conn: Connection, persona_id: int) -> int:
    """parte_id de la persona física; crea la fila la primera vez."""
    return conn.execute(
        text("insert into partes (tipo, persona_id) values ('fisica', :p) on conflict (persona_id) do update set persona_id = excluded.persona_id returning parte_id"),
        {"p": persona_id},
    ).scalar_one()


def parte_de_empresa(conn: Connection, empresa_id: int) -> int:
    """parte_id de la empresa que es socia (o tiene domicilio) como parte; crea la fila la primera vez."""
    return conn.execute(
        text("insert into partes (tipo, empresa_id) values ('juridica', :e) on conflict (empresa_id) do update set empresa_id = excluded.empresa_id returning parte_id"),
        {"e": empresa_id},
    ).scalar_one()


def abrir_vinculo(conn: Connection, parte_id: int, empresa_id: int, rol: str, tipo_fuente: str, fuente_ref: str, desde,
                  *, hasta=None, cuotas=None, porcentaje=None, detalle: dict | None = None) -> int:
    """Abre un período (o lo inserta cerrado, si se da `hasta`, para cargar historia). Si se superpone con otro de la misma parte, empresa y rol:
    `PeriodoSuperpuesto`. Para cambiar una tenencia hay que cerrar el período vigente (`cerrar_vinculo`) y abrir otro."""
    return insertar(
        conn,
        "insert into vinculos (parte_id, empresa_id, rol, cuotas, porcentaje, detalle, tipo_fuente, fuente_ref, desde, hasta) "
        "values (:p, :e, :r, :c, :pc, cast(:d as jsonb), :t, :f, :desde, :hasta) returning vinculo_id",
        {"p": parte_id, "e": empresa_id, "r": rol, "c": cuotas, "pc": porcentaje,
         "d": json.dumps(detalle, ensure_ascii=False) if detalle is not None else None, "t": tipo_fuente, "f": fuente_ref,
         "desde": fecha(desde), "hasta": fecha(hasta) if hasta else None},
    )


def cerrar_vinculo(conn: Connection, vinculo_id: int, hasta, fuente_cierre_ref: str | None = None) -> None:
    """Cierra el vínculo vigente en `hasta` (exclusivo: ese día ya no figura). ValueError si no existe, ya estaba cerrado o `hasta` no es posterior al inicio."""
    v = conn.execute(text("select desde, hasta from vinculos where vinculo_id = :i"), {"i": vinculo_id}).first()
    if v is None:
        raise ValueError(f"el vínculo {vinculo_id} no existe")
    if v.hasta is not None:
        raise ValueError(f"el vínculo {vinculo_id} ya estaba cerrado")
    if fecha(hasta) <= v.desde:
        raise ValueError(f"el vínculo empezó el {v.desde}: el cierre tiene que ser posterior")
    conn.execute(text("update vinculos set hasta = :h, fuente_cierre_ref = :f where vinculo_id = :i"),
                 {"h": fecha(hasta), "f": fuente_cierre_ref, "i": vinculo_id})


def vinculos_a_fecha(conn: Connection, empresa_id: int, fecha_consulta, rol: str | None = None) -> list[dict]:
    """Quiénes tenían un vínculo con la empresa en esa fecha (`desde <= fecha and (hasta is null or hasta > fecha)`), con el nombre de la parte.
    Con `rol` se filtra (por ejemplo «socio»). Ordenados por inicio y rol."""
    filas = conn.execute(
        text(
            "select v.vinculo_id, v.parte_id, p.tipo, p.persona_id, p.empresa_id as parte_empresa_id, coalesce(pf.nombre, e.razon_social) as nombre, "
            "v.rol, v.cuotas, v.porcentaje, v.detalle, v.tipo_fuente, v.fuente_ref, v.fuente_cierre_ref, v.desde, v.hasta "
            "from vinculos v join partes p using (parte_id) "
            "left join personas_fisicas pf on pf.persona_id = p.persona_id left join empresas e on e.empresa_id = p.empresa_id "
            "where v.empresa_id = :e and v.desde <= :f and (v.hasta is null or v.hasta > :f) and (cast(:r as text) is null or v.rol = :r) "
            "order by v.desde, v.rol, v.vinculo_id"
        ),
        {"e": empresa_id, "f": fecha(fecha_consulta), "r": rol},
    ).mappings()
    return [dict(f) for f in filas]
