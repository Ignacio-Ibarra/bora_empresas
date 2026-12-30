"""Consolida los avisos de una empresa y guarda eventos, personas y ficha en una sola transacción.

Entrada: los avisos de la empresa ya parseados (`AvisoParseado`). Los avisos tienen que existir en `empresa_aviso` y
pertenecer a la empresa (lo asegura quien arma el pedido). La consolidación en sí la hace `bora_consolidacion`
(paquete puro, sin base de datos); acá solo se traducen sus operaciones a filas.

Tablas (nombres sin calificar: el `search_path` lo fija quien abre la conexión):
- `persona`: una por persona de la empresa, con id propio de la base.
- `evento`: una fila por operación del registro, con el aviso de origen, su hash y los datos.
- `ficha_vigente`: la ficha calculada, una por empresa.

Correcciones manuales (ver `correcciones.py`): al regenerar se conservan. Un evento corregido se identifica por
(aviso, ordinal, clase) y se vuelve a aplicar sobre el evento nuevo; si el origen cambió queda una advertencia «revisar»,
y si el evento ya no existe la corrección se guarda descartada (no se pierde) con una advertencia. Las personas
conservan su id (se reconocen por DNI, o por nombre si no tienen) para que las correcciones sigan apuntando bien.
"""
import copy
import hashlib
import json
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from consolidacion.reductor import ficha, reproducir
from consolidacion.traductor import consolidar, elegir_constitucion
from sqlalchemy import Connection, bindparam, text

from bora_empresas import estado as estado_mod

TIPOS_CON_MODELO = {"constitucion", "modificacion", "rectificacion", "complementario"}
TIPOS_IGNORADOS = {"sin_modelo"}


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
    if conn.execute(text("select 1 from empresas where empresa_id = :e"), {"e": empresa_id}).first() is None:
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


def _guardar_personas(conn: Connection, empresa_id: int, personas: dict) -> tuple[dict, list[str]]:
    """Deja en la base las personas del registro. Devuelve ({id del registro: id de la base}, advertencias).

    Reusa el id de la persona que ya existía: se la reconoce por lo que salió del parseo (`dni_original` / `nombre_original`), no por
    lo vigente, así una persona corregida a mano (por ejemplo, a la que se le cargó un DNI) sigue siendo la misma. Primero se busca por DNI;
    si el parseo no trae DNI (o no hubo coincidencia) se busca por nombre entre las que tampoco tenían DNI de origen.
    Una persona corregida conserva sus datos corregidos y solo se actualiza su original. Una persona corregida que ya no figura en los
    avisos NO se borra: queda con una advertencia."""
    viejas = [dict(r) for r in conn.execute(
        text("select persona_id, nombre, dni, cuit, nombre_original, dni_original, corregido_por from persona where empresa_id = :e order by persona_id"),
        {"e": empresa_id}).mappings()]
    usadas: set[int] = set()
    ids: dict = {}
    for local_id, p in personas.items():
        dni, nombre, cuit = _entero(p.get("dni")), p.get("name"), _entero(p.get("cuit"))
        libres = [v for v in viejas if v["persona_id"] not in usadas]
        previa = next((v for v in libres if dni is not None and v["dni_original"] == dni), None) \
            or next((v for v in libres if v["dni_original"] is None and v["nombre_original"] == nombre), None)
        params = {"e": empresa_id, "n": nombre, "d": dni, "c": cuit, "a": bool(p.get("ambigua", False))}
        if previa:
            params["i"] = previa["persona_id"]
            if previa["corregido_por"]:                      # lo vigente es la corrección; solo se renueva el original
                conn.execute(text("update persona set nombre_original = :n, dni_original = :d, cuit_original = :c, ambigua = :a where persona_id = :i"), params)
            else:
                conn.execute(text("update persona set nombre = :n, dni = :d, cuit = :c, nombre_original = :n, dni_original = :d, cuit_original = :c, "
                                  "ambigua = :a where persona_id = :i"), params)
            ids[local_id] = previa["persona_id"]
            usadas.add(previa["persona_id"])
        else:
            ids[local_id] = conn.execute(
                text("insert into persona (empresa_id, nombre, dni, cuit, nombre_original, dni_original, cuit_original, ambigua) "
                     "values (:e, :n, :d, :c, :n, :d, :c, :a) returning persona_id"), params
            ).scalar_one()
    advertencias: list[str] = []
    for v in viejas:
        if v["persona_id"] in usadas:
            continue
        if v["corregido_por"]:
            advertencias.append(f"revisar: {v['nombre']}, corregida por {v['corregido_por']}, ya no figura en los avisos; se conservó")
        else:
            conn.execute(text("delete from persona where persona_id = :i"), {"i": v["persona_id"]})
    return ids, advertencias


def _guardar_eventos(conn: Connection, empresa_id: int, registro: Any, hashes: dict[str, str]) -> tuple[int, list[str]]:
    """Reemplaza los eventos de la empresa conservando las correcciones. Devuelve (cantidad de eventos, advertencias)."""
    previos_corregidos = [dict(r) for r in conn.execute(
        text("select aviso_id_bora, ordinal, clase, datos, datos_original, corregido_por, corregido_en, descartado "
             "from evento where empresa_id = :e and corregido_por is not null"), {"e": empresa_id}).mappings()]
    conn.execute(text("delete from evento where empresa_id = :e"), {"e": empresa_id})
    ids, advertencias_personas = _guardar_personas(conn, empresa_id, registro.personas)
    ops = [remapear_op(o, ids) for o in sorted(registro.ops, key=lambda o: o["orden"])]
    ordinal: dict[str, int] = {}
    nuevos: dict[tuple[str, int], dict] = {}
    for op in ops:
        aviso = op["aviso"]
        ordinal[aviso] = ordinal.get(aviso, 0) + 1
        o = ordinal[aviso] - 1
        nuevos[(aviso, o)] = op
        conn.execute(
            text(
                """
                insert into evento (empresa_id, aviso_id_bora, ordinal, orden, clase, fecha_efectiva, hash_origen, datos_original, datos)
                values (:e, :a, :o, :ord, :c, :f, :h, cast(:d as jsonb), cast(:d as jsonb))
                """
            ),
            {"e": empresa_id, "a": aviso, "o": o, "ord": op["orden"], "c": op["op"], "f": _fecha(op.get("fecha_efectiva")),
             "h": hashes[aviso], "d": _json(op)},
        )
    advertencias: list[str] = list(advertencias_personas)
    siguiente: dict[str, int] = {}                       # próximo ordinal libre por aviso, para las correcciones huérfanas
    for c in previos_corregidos:
        nuevo = nuevos.get((c["aviso_id_bora"], c["ordinal"]))
        if nuevo is not None and nuevo["op"] == c["clase"]:
            conn.execute(
                text("update evento set datos = cast(:d as jsonb), corregido_por = :p, corregido_en = :t, descartado = :x "
                     "where empresa_id = :e and aviso_id_bora = :a and ordinal = :o"),
                {"d": _json(c["datos"]), "p": c["corregido_por"], "t": c["corregido_en"], "x": c["descartado"],
                 "e": empresa_id, "a": c["aviso_id_bora"], "o": c["ordinal"]},
            )
            if json.loads(_json(nuevo)) != c["datos_original"]:
                advertencias.append(
                    f"revisar: el aviso {c['aviso_id_bora']} cambió y su evento «{c['clase']}» (n.º {c['ordinal'] + 1}) tiene una corrección manual de {c['corregido_por']}"
                )
        else:
            aviso = c["aviso_id_bora"]
            siguiente[aviso] = siguiente.get(aviso, ordinal.get(aviso, 0))
            huerfano = siguiente[aviso]
            siguiente[aviso] += 1
            conn.execute(
                text(
                    """
                    insert into evento (empresa_id, aviso_id_bora, ordinal, orden, clase, fecha_efectiva, hash_origen, datos_original, datos,
                                        corregido_por, corregido_en, descartado)
                    values (:e, :a, :o, :ord, :c, :f, :h, cast(:do as jsonb), cast(:d as jsonb), :p, :t, true)
                    """
                ),
                {"e": empresa_id, "a": aviso, "o": huerfano, "ord": 1_000_000 + len(advertencias),
                 "c": c["clase"], "f": _fecha(c["datos"].get("fecha_efectiva")),
                 "h": hashes.get(c["aviso_id_bora"], ""), "do": _json(c["datos_original"]), "d": _json(c["datos"]),
                 "p": c["corregido_por"], "t": c["corregido_en"]},
            )
            advertencias.append(
                f"revisar: la corrección de {c['corregido_por']} sobre «{c['clase']}» del aviso {c['aviso_id_bora']} ya no corresponde a ningún evento; "
                "se guardó descartada"
            )
    return len(ops), advertencias


def consolidar_y_guardar(conn: Connection, empresa_id: int, avisos: list[AvisoParseado]) -> ResultadoConsolidacion:
    """Consolida y guarda eventos, personas y ficha. Todo o nada: si algo falla, queda lo que había.

    La escritura va en un SAVEPOINT: quien llama decide cuándo confirmar la transacción de afuera."""
    from bora_empresas.nucleo.proyeccion import proyectar_empresa     # acá y no arriba: nucleo.personas importa correcciones, que importa este módulo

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
        n_eventos, de_correcciones = _guardar_eventos(conn, empresa_id, registro, hashes)
        todas = list(registro.advertencias) + de_correcciones
        desde_base = estado_mod.registro_desde_base(conn, empresa_id)
        desde_base.advertencias = list(registro.advertencias)
        estado = reproducir(desde_base)
        denominacion = estado.datos.get("denominacion", {}).get("valor")
        if denominacion:                                    # el nombre de la empresa sigue a su denominación vigente
            conn.execute(text("update empresas set razon_social = :r where empresa_id = :e"), {"r": denominacion, "e": empresa_id})
        todas += proyectar_empresa(conn, empresa_id)        # nombres, vínculos y atributos con vigencia (tablas derivadas del núcleo)
        guardar_ficha(conn, empresa_id, estado, len(usados), total, huella_de_entrada(avisos), todas)
    return ResultadoConsolidacion(
        avisos_usados=len(usados), avisos_total=total, eventos=n_eventos, personas=len(desde_base.personas),
        advertencias=todas, estado=estado,
    )
