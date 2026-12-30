"""Une el resultado del pipeline con la base de bora_empresas: avisos de la empresa, eventos y ficha.

`aplicar_resultado` recibe lo que devuelve la API del pipeline para una empresa y, en una sola transacción de quien llama:
crea o actualiza la empresa y sus `empresa_aviso`, y si todos los avisos están parseados consolida y guarda eventos y ficha.
Si algún aviso falló o está pendiente la empresa **no es consolidable** (docs/empresas.md, sección 7): se guarda el estado de
cada aviso, no se toca la ficha y, si ya había una, se marca desactualizada.
"""
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, text

from bora_empresas import sincronizacion
from bora_empresas.consolidar_empresa import AvisoParseado, ResultadoConsolidacion, _fecha, consolidar_y_guardar


class ConflictoDeEmpresa(ValueError):
    """Un aviso del resultado ya pertenece a otra empresa: requiere acción de una persona (docs/empresas.md 3.5)."""


@dataclass
class Aplicado:
    empresa_id: int
    consolidable: bool
    consolidacion: ResultadoConsolidacion | None
    sincronizacion: str | None = None            # al_dia | desactualizada | sin_ficha, cuando no se consolidó


def _empresa(conn: Connection, resultado: dict[str, Any], usuario: str | None) -> int:
    fila = conn.execute(text("select empresa_id from empresas where cuit = :c"), {"c": resultado["cuit"]}).first()
    if fila:
        conn.execute(
            text("update empresas set razon_social = coalesce(razon_social, :r) where empresa_id = :e"),
            {"r": resultado.get("razon_social") or None, "e": fila[0]},
        )
        return fila[0]
    return conn.execute(
        text("insert into empresas (cuit, razon_social, origen, alta_por) values (:c, :r, 'alta_manual', :u) returning empresa_id"),
        {"c": resultado["cuit"], "r": resultado.get("razon_social") or None, "u": usuario},
    ).scalar_one()


def _guardar_avisos(conn: Connection, empresa_id: int, avisos: list[dict[str, Any]]) -> None:
    ids = [a["aviso_id"] for a in avisos]
    if ids:
        ajenos = conn.execute(
            text("select aviso_id_bora from empresa_aviso where aviso_id_bora = any(:i) and empresa_id <> :e"), {"i": ids, "e": empresa_id}
        ).scalars().all()
        if ajenos:
            raise ConflictoDeEmpresa(f"avisos que ya pertenecen a otra empresa: {sorted(ajenos)}")
    for a in avisos:
        conn.execute(
            text(
                """
                insert into empresa_aviso (aviso_id_bora, empresa_id, fecha_publicado, rubro, asuntos, tipo, fuente_tipo, estado, rectifica, parseo_hash)
                values (:id, :e, :f, :r, :as, :t, :ft, :est, :rec, :h)
                on conflict (aviso_id_bora) do update set fecha_publicado = excluded.fecha_publicado, rubro = excluded.rubro,
                    asuntos = excluded.asuntos, tipo = excluded.tipo, fuente_tipo = excluded.fuente_tipo, estado = excluded.estado,
                    rectifica = excluded.rectifica, parseo_hash = excluded.parseo_hash
                """
            ),
            {"id": a["aviso_id"], "e": empresa_id, "f": _fecha(a.get("fecha_publicado")), "r": a.get("rubro"), "as": a.get("asuntos") or [],
             "t": a.get("tipo"), "ft": a.get("fuente_tipo"), "est": a["estado"], "rec": a.get("rectifica"), "h": a.get("parseo_hash")},
        )


def a_avisos_parseados(avisos: list[dict[str, Any]]) -> list[AvisoParseado]:
    """Los avisos con parseo, como los pide `consolidar_y_guardar`. Los 'skipped' no entran: no tienen modelo."""
    return [
        AvisoParseado(a["aviso_id"], a["fecha_publicado"], a["tipo"], a["parseo"], a["parseo_hash"])
        for a in avisos if a["estado"] == "ok" and a.get("parseo") is not None
    ]


def aplicar_resultado(conn: Connection, resultado: dict[str, Any], usuario: str | None = None) -> Aplicado:
    """Guarda el resultado del pipeline para una empresa. Todo dentro de la transacción de `conn` (quien llama la confirma)."""
    avisos = resultado["avisos"]
    if not avisos:
        raise ValueError("el pipeline no devolvió avisos para esa empresa")
    with conn.begin_nested():
        empresa_id = _empresa(conn, resultado, usuario)
        _guardar_avisos(conn, empresa_id, avisos)
        consolidable = bool(resultado.get("consolidable"))
        if not consolidable:
            entrada = a_avisos_parseados(avisos)
            return Aplicado(empresa_id, False, None, sincronizacion.registrar(conn, empresa_id, entrada).estado)
        return Aplicado(empresa_id, True, consolidar_y_guardar(conn, empresa_id, a_avisos_parseados(avisos)))
