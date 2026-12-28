"""Lecturas para las pantallas (solo SELECT). Nombres de tabla sin calificar: el schema lo fija el engine."""
from sqlalchemy import Connection, text


def listar_empresas(conn: Connection, buscar: str | None = None) -> list[dict]:
    filtro, params = "", {}
    if buscar:
        filtro = "where e.razon_social ilike :q or e.cuit like :c"
        params = {"q": f"%{buscar}%", "c": f"{''.join(ch for ch in buscar if ch.isdigit())}%" if any(ch.isdigit() for ch in buscar) else "sin-digitos"}
    filas = conn.execute(
        text(
            f"""
            select e.empresa_id, e.cuit, e.razon_social, e.tipo_sociedad, e.origen, e.alta_en,
                   (select count(*) from empresa_aviso a where a.empresa_id = e.empresa_id) as avisos,
                   f.avisos_usados, f.avisos_total, f.calculada_en
            from empresa e left join ficha_vigente f using (empresa_id)
            {filtro}
            order by e.empresa_id desc limit 200
            """
        ),
        params,
    ).mappings()
    return [dict(f) for f in filas]


def obtener_empresa(conn: Connection, empresa_id: int) -> dict | None:
    fila = conn.execute(text("select * from empresa where empresa_id = :e"), {"e": empresa_id}).mappings().first()
    if fila is None:
        return None
    ficha = conn.execute(text("select * from ficha_vigente where empresa_id = :e"), {"e": empresa_id}).mappings().first()
    avisos = conn.execute(
        text("select * from empresa_aviso where empresa_id = :e order by fecha_publicado, aviso_id_bora"), {"e": empresa_id}
    ).mappings()
    personas = conn.execute(text("select * from persona where empresa_id = :e order by persona_id"), {"e": empresa_id}).mappings()
    eventos = conn.execute(
        text(
            "select evento_id, aviso_id_bora, ordinal, orden, clase, fecha_efectiva, datos, corregido_por, descartado "
            "from evento where empresa_id = :e order by orden"
        ),
        {"e": empresa_id},
    ).mappings()
    return {
        "empresa": dict(fila),
        "ficha": dict(ficha) if ficha else None,
        "avisos": [dict(a) for a in avisos],
        "personas": [dict(p) for p in personas],
        "eventos": [dict(e) for e in eventos],
    }
