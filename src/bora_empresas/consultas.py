"""Lecturas para las pantallas (solo SELECT). Nombres de tabla sin calificar: el schema lo fija el engine."""
from sqlalchemy import Connection, text

from bora_empresas.permisos import enmascarar_numero, enmascarar_texto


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
            from empresas e left join ficha_vigente f using (empresa_id)
            {filtro}
            order by e.empresa_id desc limit 200
            """
        ),
        params,
    ).mappings()
    return [dict(f) for f in filas]


def obtener_empresa(conn: Connection, empresa_id: int, ver_documentos: bool = False) -> dict | None:
    """Todo lo de la empresa para la ficha. Sin `ver_documentos` los DNI y CUIT salen enmascarados desde acá (no solo en el HTML)."""
    fila = conn.execute(text("select * from empresas where empresa_id = :e"), {"e": empresa_id}).mappings().first()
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
    personas = [dict(p) for p in personas]
    ficha = dict(ficha) if ficha else None
    if not ver_documentos:
        numeros = [n for p in personas for n in (p["dni"], p["cuit"])]
        if ficha:
            ficha["texto"] = enmascarar_texto(ficha["texto"], numeros)
            ficha["ficha"] = None            # el JSON completo trae los documentos; la pantalla no lo usa
        for p in personas:
            p["dni"] = enmascarar_numero(p["dni"]) if p["dni"] else None
            p["cuit"] = enmascarar_numero(p["cuit"]) if p["cuit"] else None
    return {
        "empresa": dict(fila),
        "ficha": ficha,
        "avisos": [dict(a) for a in avisos],
        "personas": personas,
        "eventos": [dict(e) for e in eventos],
    }


def ficha_a_fecha(conn: Connection, empresa_id: int, hasta: str, ver_documentos: bool = False) -> str:
    """Texto de la ficha al día `hasta`, con los DNI y CUIT enmascarados si el usuario no puede verlos."""
    from bora_empresas import estado

    texto = estado.ficha_a_fecha(conn, empresa_id, hasta)
    if ver_documentos:
        return texto
    filas = conn.execute(text("select dni, cuit from persona where empresa_id = :e"), {"e": empresa_id})
    return enmascarar_texto(texto, [n for f in filas for n in f])


def razon_social_a_fecha(conn: Connection, empresa_id: int, hasta: str) -> str | None:
    """Nombre de la empresa al día `hasta`, según los cambios de denominación: el último anterior a esa fecha; si no hubo
    ninguno todavía, el nombre anterior del primer cambio. None si la empresa nunca cambió de nombre (vale la razón social actual)."""
    filas = conn.execute(
        text("select datos from evento where empresa_id = :e and clase = 'cambiar_denominacion' and not descartado "
             "order by fecha_efectiva nulls first, orden"), {"e": empresa_id}).scalars().all()
    if not filas:
        return None
    vigentes = [d for d in filas if d.get("fecha_efectiva") and d["fecha_efectiva"] <= hasta]
    if vigentes:
        return vigentes[-1].get("denominacion")
    return filas[0].get("denominacion_anterior")
