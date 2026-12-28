"""Corrección manual de eventos.

Un evento tiene `datos_original` (lo que salió del parseo) y `datos` (lo vigente). Corregir cambia `datos` y deja quién y cuándo;
el original no se toca, así que siempre se puede restaurar. La corrección manda sobre el parseo y no hace falta que coincida con
él. No se pueden cambiar la clase de operación, el aviso ni el orden: eso es identidad del evento, no un dato.
Al regenerar la empresa las correcciones se conservan (ver `consolidar_empresa`).
"""
import json
from typing import Any

from sqlalchemy import Connection, text

from bora_empresas import estado as estado_mod
from bora_empresas.consolidar_empresa import _fecha, _json, guardar_ficha  # noqa: F401  (guardar_ficha: mismo formato de ficha)
from consolidacion.reductor import ficha, reproducir

INMUTABLES = ("op", "aviso", "orden")


class CorreccionInvalida(ValueError):
    pass


def _evento(conn: Connection, evento_id: int) -> dict:
    fila = conn.execute(text("select * from evento where evento_id = :i"), {"i": evento_id}).mappings().first()
    if fila is None:
        raise CorreccionInvalida(f"el evento {evento_id} no existe")
    return dict(fila)


def recalcular_ficha(conn: Connection, empresa_id: int) -> None:
    """Rehace la ficha desde los eventos de la base, sin tocar avisos usados, huella ni advertencias del cálculo."""
    existente = conn.execute(text("select 1 from ficha_vigente where empresa_id = :e"), {"e": empresa_id}).first()
    if existente is None:
        return
    estado = reproducir(estado_mod.registro_desde_base(conn, empresa_id))
    conn.execute(
        text("update ficha_vigente set ficha = cast(:f as jsonb), texto = :x, calculada_en = now() where empresa_id = :e"),
        {"f": _json(estado.a_dict()), "x": ficha(estado), "e": empresa_id},
    )


def corregir_evento(conn: Connection, evento_id: int, usuario: str, datos: dict[str, Any] | None = None,
                    descartado: bool | None = None) -> None:
    """Guarda una corrección: nuevos `datos` y/o descartar el evento. Recalcula la ficha en la misma transacción."""
    if not usuario:
        raise CorreccionInvalida("falta el usuario que corrige")
    if datos is None and descartado is None:
        raise CorreccionInvalida("no hay nada que corregir")
    ev = _evento(conn, evento_id)
    nuevos = ev["datos"] if datos is None else datos
    if not isinstance(nuevos, dict):
        raise CorreccionInvalida("los datos tienen que ser un objeto JSON")
    cambiados = [k for k in INMUTABLES if nuevos.get(k) != ev["datos_original"].get(k)]
    if cambiados:
        raise CorreccionInvalida(f"no se pueden cambiar {', '.join(cambiados)}")
    fecha = _fecha(nuevos.get("fecha_efectiva"))
    if nuevos.get("fecha_efectiva") and fecha is None:
        raise CorreccionInvalida("fecha_efectiva tiene que ser AAAA-MM-DD")
    with conn.begin_nested():
        conn.execute(
            text(
                "update evento set datos = cast(:d as jsonb), fecha_efectiva = :f, corregido_por = :u, corregido_en = now(), "
                "descartado = :x where evento_id = :i"
            ),
            {"d": _json(nuevos), "f": fecha, "u": usuario, "x": ev["descartado"] if descartado is None else descartado, "i": evento_id},
        )
        recalcular_ficha(conn, ev["empresa_id"])


def restaurar_evento(conn: Connection, evento_id: int) -> None:
    """Deshace la corrección: vuelve al dato del parseo y recalcula la ficha."""
    ev = _evento(conn, evento_id)
    with conn.begin_nested():
        conn.execute(
            text(
                "update evento set datos = datos_original, fecha_efectiva = :f, corregido_por = null, corregido_en = null, descartado = false "
                "where evento_id = :i"
            ),
            {"f": _fecha(ev["datos_original"].get("fecha_efectiva")), "i": evento_id},
        )
        recalcular_ficha(conn, ev["empresa_id"])


def datos_a_texto(datos: dict) -> str:
    return json.dumps(datos, ensure_ascii=False, indent=2, sort_keys=True)
