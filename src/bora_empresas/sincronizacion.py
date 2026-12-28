"""Chequeo de sincronización: ¿la ficha guardada sigue reflejando el parseo actual de los avisos?

Se comparan los hashes del parseo que llegan ahora contra los guardados:
- la huella de entrada de la ficha (todos los avisos con modelo) dice si algo cambió en conjunto;
- el `hash_origen` de cada evento dice qué aviso cambió.

Resultado: `al_dia` o `desactualizada`. Si cambió un aviso cuyos eventos tienen una corrección manual, además se pide
revisión: la corrección se conserva, pero puede que ya no tenga sentido sobre el parseo nuevo.
"""
import json
from dataclasses import asdict, dataclass, field

from sqlalchemy import Connection, text

from bora_empresas.consolidar_empresa import TIPOS_CON_MODELO, AvisoParseado, huella_de_entrada


@dataclass
class Sincronizacion:
    estado: str                                                   # sin_ficha | al_dia | desactualizada
    cambiados: list[str] = field(default_factory=list)            # avisos con eventos cuyo parseo ya no es el de origen
    sin_eventos: list[str] = field(default_factory=list)          # avisos con modelo que no generaron eventos (informativo)
    ausentes: list[str] = field(default_factory=list)             # avisos citados por eventos que ya no llegan como entrada
    a_revisar: list[str] = field(default_factory=list)            # avisos cambiados o ausentes con eventos corregidos a mano

    @property
    def requiere_revision(self) -> bool:
        return bool(self.a_revisar)


def chequear(conn: Connection, empresa_id: int, avisos: list[AvisoParseado]) -> Sincronizacion:
    ficha = conn.execute(text("select huella_entrada from ficha_vigente where empresa_id = :e"), {"e": empresa_id}).first()
    if ficha is None:
        return Sincronizacion("sin_ficha")
    actuales = {a.aviso_id: a.parseo_hash for a in avisos if a.tipo in TIPOS_CON_MODELO}
    de_eventos: dict[str, tuple[set[str], bool]] = {}              # aviso -> (hashes de origen, tiene corregidos)
    for r in conn.execute(
        text("select aviso_id_bora, hash_origen, corregido_por is not null as corregido from evento where empresa_id = :e"), {"e": empresa_id}
    ):
        hashes, corregido = de_eventos.get(r[0], (set(), False))
        hashes.add(r[1])
        de_eventos[r[0]] = (hashes, corregido or r[2])
    cambiados = sorted(a for a, (hs, _) in de_eventos.items() if a in actuales and hs != {actuales[a]})
    ausentes = sorted(a for a in de_eventos if a not in actuales)
    sin_eventos = sorted(a for a in actuales if a not in de_eventos)
    a_revisar = sorted(a for a in cambiados + ausentes if de_eventos[a][1])
    desactualizada = huella_de_entrada(avisos) != ficha[0] or bool(cambiados or ausentes)
    return Sincronizacion("desactualizada" if desactualizada else "al_dia", cambiados, sin_eventos, ausentes, a_revisar)


def registrar(conn: Connection, empresa_id: int, avisos: list[AvisoParseado]) -> Sincronizacion:
    """Chequea y deja el resultado en `ficha_vigente` (para mostrarlo en la web sin volver a pedir los parseos)."""
    r = chequear(conn, empresa_id, avisos)
    if r.estado != "sin_ficha":
        conn.execute(
            text(
                "update ficha_vigente set sincronizacion = :s, sincronizacion_detalle = cast(:d as jsonb), sincronizada_en = now() "
                "where empresa_id = :e"
            ),
            {"s": r.estado, "d": json.dumps(asdict(r)), "e": empresa_id},
        )
    return r
