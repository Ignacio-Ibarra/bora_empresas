"""Consolida los avisos de una empresa y guarda eventos, personas y ficha en una sola transacción.

Entrada: los avisos de la empresa ya parseados (`AvisoParseado`). Los avisos tienen que existir en `empresa_aviso` y
pertenecer a la empresa (lo asegura quien arma el pedido). La consolidación en sí la hace `bora_consolidacion`
(paquete puro, sin base de datos); acá solo se traducen sus operaciones a filas.

Tablas (nombres sin calificar: el `search_path` lo fija quien abre la conexión):
- `persona`: una por persona de la empresa, con id propio de la base.
- `evento`: una fila por operación del registro, con el aviso de origen, su hash y los datos.
- `ficha_vigente`: la ficha calculada, una por empresa.

La corrección manual de eventos es el paso siguiente; mientras tanto, si la empresa ya tiene un evento corregido
la regeneración se niega (`HayCorreccionesError`) para no perder una corrección.
"""
import copy
import hashlib
import json
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from consolidacion.reductor import Registro, ficha, reproducir
from consolidacion.traductor import consolidar, elegir_constitucion
from sqlalchemy import Connection, bindparam, text

TIPOS_CON_MODELO = {"constitucion", "modificacion", "rectificacion", "complementario"}
TIPOS_IGNORADOS = {"sin_modelo"}


class HayCorreccionesError(ValueError):
    """La empresa tiene eventos corregidos a mano; regenerarla los pisaría."""


@dataclass(frozen=True)
class AvisoParseado:
    aviso_id: str
    fecha_publicacion: str | date
    tipo: str
    parseo: dict
    parseo_hash: str

    @property
    def fecha_iso(self) -> str:
        f = self.fecha_publicacion
        return f.isoformat() if isinstance(f, date) else str(f)[:10]


@dataclass
class ResultadoConsolidacion:
    avisos_usados: int
    avisos_total: int
    eventos: int
    personas: int
    advertencias: list[str] = field(default_factory=list)
    estado: Any = None


def huella_de_entrada(avisos: list[AvisoParseado]) -> str:
    """Resumen de qué avisos (con qué parseo) entraron: sirve para saber si la ficha quedó vieja."""
    partes = sorted(f"{a.aviso_id}:{a.parseo_hash}" for a in avisos if a.tipo in TIPOS_CON_MODELO)
    return hashlib.sha256("\n".join(partes).encode()).hexdigest()


def _fecha(valor: Any) -> date | None:
    try:
        return date.fromisoformat(str(valor)[:10])
    except (TypeError, ValueError):
        return None


def _entero(valor: Any) -> int | None:
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None


def remapear_op(op: dict, ids: dict) -> dict:
    """Copia de la operación con los ids de persona del registro cambiados por los de la base."""
    nueva = copy.deepcopy(op)
    for clave in ("persona", "de", "a"):
        if nueva.get(clave) is not None:
            nueva[clave] = ids[nueva[clave]]
    for t in nueva.get("titulares") or []:
        t["persona"] = ids[t["persona"]]
    return nueva


def _json(valor: Any) -> str:
    return json.dumps(valor, ensure_ascii=False, default=str)


def _validar_entrada(conn: Connection, empresa_id: int, avisos: list[AvisoParseado]) -> None:
    desconocidos = [a.aviso_id for a in avisos if a.tipo not in TIPOS_CON_MODELO | TIPOS_IGNORADOS]
    if desconocidos:
        raise ValueError(f"tipo de aviso desconocido en {desconocidos}")
    if conn.execute(text("select 1 from empresa where empresa_id = :e"), {"e": empresa_id}).first() is None:
        raise ValueError(f"la empresa {empresa_id} no existe")
    if not avisos:
        return
    consulta = text("select aviso_id_bora, empresa_id from empresa_aviso where aviso_id_bora in :ids").bindparams(
        bindparam("ids", expanding=True)
    )
    dueños = {r[0]: r[1] for r in conn.execute(consulta, {"ids": [a.aviso_id for a in avisos]})}
    faltan = [a.aviso_id for a in avisos if a.aviso_id not in dueños]
    if faltan:
        raise ValueError(f"avisos que no están en empresa_aviso: {faltan}")
    ajenos = [a.aviso_id for a in avisos if dueños[a.aviso_id] != empresa_id]
    if ajenos:
        raise ValueError(f"avisos de otra empresa: {ajenos}")
    corregidos = conn.execute(
        text("select count(*) from evento where empresa_id = :e and corregido_por is not null"), {"e": empresa_id}
    ).scalar_one()
    if corregidos:
        raise HayCorreccionesError(f"la empresa {empresa_id} tiene {corregidos} evento(s) corregido(s) a mano")


def _dict_de(a: AvisoParseado, clave: str) -> dict:
    return {"aviso": a.aviso_id, "fecha": a.fecha_iso, clave: a.parseo}


def guardar_ficha(conn: Connection, empresa_id: int, estado: Any, avisos_usados: int, avisos_total: int, huella: str,
                  advertencias: list[str]) -> None:
    conn.execute(
        text(
            """
            insert into ficha_vigente (empresa_id, calculada_en, avisos_usados, avisos_total, huella_entrada, ficha, texto, advertencias)
            values (:e, now(), :u, :t, :h, cast(:f as jsonb), :x, :adv)
            on conflict (empresa_id) do update set sincronizacion = 'al_dia', sincronizacion_detalle = null, sincronizada_en = null,
                calculada_en = now(), avisos_usados = excluded.avisos_usados,
                avisos_total = excluded.avisos_total, huella_entrada = excluded.huella_entrada, ficha = excluded.ficha,
                texto = excluded.texto, advertencias = excluded.advertencias
            """
        ),
        {"e": empresa_id, "u": avisos_usados, "t": avisos_total, "h": huella, "f": _json(estado.a_dict()),
         "x": ficha(estado), "adv": advertencias},
    )


def _guardar_eventos(conn: Connection, empresa_id: int, registro: Registro, hashes: dict[str, str]) -> tuple[Registro, int]:
    """Reemplaza personas y eventos de la empresa. Devuelve el registro con ids de la base y la cantidad de eventos."""
    conn.execute(text("delete from evento where empresa_id = :e"), {"e": empresa_id})
    conn.execute(text("delete from persona where empresa_id = :e"), {"e": empresa_id})
    ids: dict = {}
    personas_db: dict = {}
    for local_id, p in registro.personas.items():
        nuevo = conn.execute(
            text(
                "insert into persona (empresa_id, nombre, dni, cuit, ambigua) values (:e, :n, :d, :c, :a) returning persona_id"
            ),
            {"e": empresa_id, "n": p.get("name"), "d": _entero(p.get("dni")), "c": _entero(p.get("cuit")),
             "a": bool(p.get("ambigua", False))},
        ).scalar_one()
        ids[local_id] = nuevo
        personas_db[nuevo] = p
    ops = [remapear_op(o, ids) for o in sorted(registro.ops, key=lambda o: o["orden"])]
    ordinal: dict[str, int] = {}
    for op in ops:
        aviso = op["aviso"]
        ordinal[aviso] = ordinal.get(aviso, 0) + 1
        datos = _json(op)
        conn.execute(
            text(
                """
                insert into evento (empresa_id, aviso_id_bora, ordinal, orden, clase, fecha_efectiva, hash_origen, datos_original, datos)
                values (:e, :a, :o, :ord, :c, :f, :h, cast(:d as jsonb), cast(:d as jsonb))
                """
            ),
            {"e": empresa_id, "a": aviso, "o": ordinal[aviso] - 1, "ord": op["orden"], "c": op["op"],
             "f": _fecha(op.get("fecha_efectiva")), "h": hashes[aviso], "d": datos},
        )
    con_ids = Registro(personas=personas_db, ops=ops, advertencias=list(registro.advertencias), _seq=registro._seq)
    return con_ids, len(ops)


def consolidar_y_guardar(conn: Connection, empresa_id: int, avisos: list[AvisoParseado]) -> ResultadoConsolidacion:
    """Consolida y guarda eventos, personas y ficha. Todo o nada: si algo falla, queda lo que había.

    La escritura va en un SAVEPOINT: quien llama decide cuándo confirmar la transacción de afuera."""
    _validar_entrada(conn, empresa_id, avisos)
    con_modelo = [a for a in avisos if a.tipo in TIPOS_CON_MODELO]
    constituciones = [_dict_de(a, "parsed") for a in con_modelo if a.tipo == "constitucion"]
    modificaciones = [_dict_de(a, "resultado") for a in con_modelo if a.tipo == "modificacion"]
    rectificaciones = [_dict_de(a, "resultado") for a in con_modelo if a.tipo in ("rectificacion", "complementario")]
    elegida, advertencias = elegir_constitucion(constituciones)
    registro, _ = consolidar(elegida, modificaciones, rectificaciones, advertencias)

    hashes = {a.aviso_id: a.parseo_hash for a in con_modelo}
    en_ops = {o["aviso"] for o in registro.ops}
    usados = {m["aviso"] for m in modificaciones} | {r["aviso"] for r in rectificaciones if r["aviso"] in en_ops}
    if elegida:
        usados.add(elegida["aviso"])
    total = conn.execute(text("select count(*) from empresa_aviso where empresa_id = :e"), {"e": empresa_id}).scalar_one()

    with conn.begin_nested():
        con_ids, n_eventos = _guardar_eventos(conn, empresa_id, registro, hashes)
        estado = reproducir(con_ids)
        guardar_ficha(conn, empresa_id, estado, len(usados), total, huella_de_entrada(avisos), list(registro.advertencias))
    return ResultadoConsolidacion(
        avisos_usados=len(usados), avisos_total=total, eventos=n_eventos, personas=len(con_ids.personas),
        advertencias=list(registro.advertencias), estado=estado,
    )
