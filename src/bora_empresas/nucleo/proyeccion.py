"""Proyección de los eventos a las tablas con vigencia (paso 6).

Los eventos (con sus correcciones) siguen siendo la fuente de verdad; las tablas de nombres, vínculos y atributos son DERIVADAS y se reemplazan
al consolidar, solo las filas de fuente 'bora' de esa empresa (las de RNS o padrón no se tocan).

Cómo se arma: `bora_consolidacion` (que no se toca) da el estado a una fecha con `reproducir(registro, hasta=f)`. Se pide el estado en cada fecha
efectiva distinta y se comparan los estados consecutivos: lo que aparece abre un período en esa fecha y lo que desaparece (o cambia de valor) lo cierra.
`hasta` es exclusivo: el día del acto que lo cierra ya no rige.

Qué se proyecta: socios y cargos (vínculos), denominación (nombres) y capital, plazo, cierre, sindicatura y objeto (atributos).
Todavía NO: domicilios (la sede incluida), porque la normalización de domicilios sigue en stub. El porcentaje del socio tampoco se guarda (se
puede derivar de las cuotas y el capital; guardarlo abriría períodos nuevos cada vez que cambia el capital).
"""
import json
from dataclasses import dataclass
from typing import Any, Callable

from consolidacion.reductor import Estado, Registro, reproducir
from sqlalchemy import Connection, text

from bora_empresas import estado as estado_mod
from bora_empresas.consolidar_empresa import remapear_op
from bora_empresas.nucleo import empresas as empresas_n
from bora_empresas.nucleo import partes as partes_n
from bora_empresas.nucleo import personas as personas_n

TIPO_FUENTE = "bora"
ATRIBUTOS = ("capital", "plazo_anios", "cierre", "sindicatura", "objeto")     # claves de Estado.datos que son atributos (denominacion va a nombres)
SIN_CARGO = "sin cargo"


@dataclass
class Periodo:
    clave: tuple
    valor: Any                       # lo que se guarda (según el tipo de período)
    desde: str
    aviso: str | None                # aviso del acto que lo abre
    hasta: str | None = None
    aviso_cierre: str | None = None
    aproximada: bool = False         # el acto que lo abre no traía fecha: se usó la de publicación del aviso


@dataclass
class Periodos:
    vinculos: list[Periodo]
    nombres: list[Periodo]
    atributos: list[Periodo]


# --- qué mira cada tabla de un estado: {clave: (valor para comparar, valor a guardar, aviso)} ---

Foto = dict[tuple, tuple[Any, Any, str | None]]


def _foto_vinculos(est: Estado) -> Foto:
    out: Foto = {}
    for pid, s in est.socios.items():
        cantidad = s.get("cantidad")
        detalle = {"declarada": True} if s.get("declarada") else {}
        if cantidad is not None and cantidad < 0:         # una cesión por más de lo que tenía (el reductor lo advierte): no cabe en la columna
            detalle["cuotas_inconsistentes"] = cantidad
        out[(pid, "socio")] = (cantidad, {"cuotas": cantidad if cantidad is None or cantidad >= 0 else None, "detalle": detalle}, s.get("aviso"))
    for c in est.cargos:
        rol = (c.get("cargo") or "").strip().lower()
        if not rol or rol == "socio":
            rol = SIN_CARGO                       # "socio" es el rol de la tenencia, no de un cargo
        detalle = {k: v for k, v in (("caracter", c.get("caracter")), ("domicilio_especial", c.get("domicilio_especial"))) if v}
        out[(c["persona"], rol)] = (c.get("caracter"), {"cuotas": None, "detalle": detalle}, c.get("aviso"))
    return out


def _foto_nombres(est: Estado) -> Foto:
    d = est.datos.get("denominacion")
    return {("nombre",): (d["valor"], d["valor"], d.get("aviso"))} if d and d.get("valor") else {}


def _foto_atributos(est: Estado) -> Foto:
    out: Foto = {}
    for campo in ATRIBUTOS:
        d = est.datos.get(campo)
        if d is not None and d.get("valor") is not None:
            out[(campo,)] = (json.dumps(d["valor"], sort_keys=True, ensure_ascii=False), d["valor"], d.get("aviso"))
    return out


# --- ops: de dónde salen la aproximación y el aviso de cierre ---

def _menciona(op: dict, persona) -> bool:
    if persona is None:
        return False
    return persona in (op.get("persona"), op.get("de"), op.get("a")) or any(x.get("persona") == persona for x in op.get("titulares") or [])


def _es_aproximada(ops: list[dict], aviso: str | None, desde: str, persona) -> bool:
    """El acto que abre el período no traía fecha: el traductor puso la de publicación. Se busca el op del mismo aviso y fecha (del mismo
    sujeto, si se conoce); si no hay ninguno que lo diga, no se marca."""
    delaviso = [o for o in ops if o.get("aviso") == aviso and o.get("fecha_efectiva") == desde]
    propios = [o for o in delaviso if _menciona(o, persona)] or (delaviso if persona is None else [])
    return bool(propios) and all(not o.get("fecha_acto") for o in propios)


def _aviso_de_cierre(ops: list[dict], fecha: str, persona) -> str | None:
    """Aviso del acto que cierra un período en `fecha`: el primero de ese día que menciona al sujeto; si no, uno que cierra el directorio o declara
    la composición; si no, cualquiera de ese día."""
    del_dia = sorted((o for o in ops if o.get("fecha_efectiva") == fecha), key=lambda o: o.get("orden", 0))
    for candidatos in ([o for o in del_dia if _menciona(o, persona)],
                       [o for o in del_dia if o.get("op") in ("cerrar_directorio", "foto_titulares", "cambiar_denominacion")],
                       del_dia):
        if candidatos:
            return candidatos[0].get("aviso")
    return None


def _recorrer(estados: list[tuple[str, Estado]], foto: Callable[[Estado], Foto], ops: list[dict], con_persona: bool) -> list[Periodo]:
    abiertos: dict[tuple, tuple[Periodo, Any]] = {}
    hechos: list[Periodo] = []
    for fecha, est in estados:
        actual = foto(est)
        for clave in list(abiertos):
            periodo, comparable = abiertos[clave]
            if clave not in actual or actual[clave][0] != comparable:
                periodo.hasta = fecha
                periodo.aviso_cierre = _aviso_de_cierre(ops, fecha, clave[0] if con_persona else None)
                hechos.append(periodo)
                del abiertos[clave]
        for clave, (comparable, valor, aviso) in actual.items():
            if clave not in abiertos:
                persona = clave[0] if con_persona else None
                abiertos[clave] = (Periodo(clave, valor, fecha, aviso, aproximada=_es_aproximada(ops, aviso, fecha, persona)), comparable)
    hechos.extend(p for p, _ in abiertos.values())
    return sorted(hechos, key=lambda p: (p.desde, str(p.clave)))


def estados_por_fecha(registro: Registro) -> list[tuple[str, Estado]]:
    """[(fecha efectiva, estado a esa fecha)] para cada fecha efectiva distinta de los actos, en orden. Es el bucle sobre `reproducir`."""
    fechas = sorted({o["fecha_efectiva"] for o in registro.ops if o.get("fecha_efectiva")})
    return [(f, reproducir(registro, f)) for f in fechas]


def periodos_desde_estados(estados_por_fecha_: list[tuple[str, Estado]], ops: list[dict] | None = None) -> Periodos:
    """Función pura. Recibe [(fecha_efectiva, Estado)] ordenado (lo que devuelve `estados_por_fecha`) y las operaciones del registro (para marcar fechas
    aproximadas y buscar el aviso de cierre) y devuelve los períodos de vínculos, nombres y atributos.

    La identidad de cada período: socio por persona (si cambia la cantidad, cierra y abre), cargo por persona y cargo (si cambia el carácter, cierra y
    abre), denominación, y cada atributo por nombre. Un cargo que el acto vuelve a designar no abre otro período; uno que desaparece del estado (cese, o
    directorio nuevo que no lo renueva) se cierra; la composición declarada (foto) cierra a quien deja de figurar.
    El nombre anterior al primer cambio de denominación (si el aviso lo declara) cubre desde la constitución hasta ese cambio."""
    ops = ops or []
    vinculos = _recorrer(estados_por_fecha_, _foto_vinculos, ops, True)
    nombres = _recorrer(estados_por_fecha_, _foto_nombres, ops, False)
    atributos = _recorrer(estados_por_fecha_, _foto_atributos, ops, False)
    if nombres:
        primero = next((est for _, est in estados_por_fecha_ if est.datos.get("denominacion")), None)
        anterior = (primero.datos["denominacion"].get("anterior") if primero else None)
        constitucion = estados_por_fecha_[-1][1].fecha_constitucion
        if anterior and constitucion and constitucion < nombres[0].desde and anterior != nombres[0].valor:
            nombres.insert(0, Periodo(("nombre",), anterior, constitucion, None, hasta=nombres[0].desde, aviso_cierre=nombres[0].aviso))
    return Periodos(vinculos, nombres, atributos)


# --- escritura ---

def _personas_fisicas(conn: Connection, empresa_id: int) -> tuple[dict[int, int], list[str]]:
    """{persona_id de la empresa -> persona_id global}. Crea (o reconoce por DNI o CUIT) la persona física de las que todavía no tienen y
    anota el mapa en `persona.persona_fisica_id`. Una que no se puede resolver queda afuera, con una advertencia."""
    mapa: dict[int, int] = {}
    advertencias: list[str] = []
    filas = conn.execute(
        text("select persona_id, persona_fisica_id, nombre, dni, cuit, ambigua from persona where empresa_id = :e order by persona_id"), {"e": empresa_id}
    ).mappings().all()
    for f in filas:
        if f["persona_fisica_id"] is not None:
            mapa[f["persona_id"]] = f["persona_fisica_id"]
            continue
        try:
            with conn.begin_nested():
                global_id = personas_n.obtener_o_crear(conn, f["nombre"], dni=f["dni"], cuit=f["cuit"], empresa_id=empresa_id, ambigua=bool(f["ambigua"]))
        except ValueError as exc:                    # IdentidadContradictoria o datos inválidos: no se pierde la consolidación
            advertencias.append(f"revisar: no se pudo identificar a {f['nombre']!r} como persona global ({exc}); sus vínculos no se proyectaron")
            continue
        conn.execute(text("update persona set persona_fisica_id = :g where persona_id = :p"), {"g": global_id, "p": f["persona_id"]})
        mapa[f["persona_id"]] = global_id
    return mapa, advertencias


def _una_por_persona_global(registro: Registro, mapa: dict[int, int]) -> Registro:
    """Si dos personas de la empresa son la misma persona global (se unieron al corregir), se proyectan como una: la primera. Si no, el mismo
    socio tendría dos períodos superpuestos."""
    canonica: dict[int, int] = {}
    reemplazo = {pid: canonica.setdefault(g, pid) for pid, g in sorted(mapa.items())}
    if all(k == v for k, v in reemplazo.items()):
        return registro
    nuevo = Registro(personas={k: v for k, v in registro.personas.items() if reemplazo.get(k, k) == k}, advertencias=list(registro.advertencias))
    nuevo.ops = [remapear_op(o, reemplazo) for o in registro.ops]
    nuevo._seq = registro._seq
    return nuevo


def _borrar_de_fuente(conn: Connection, empresa_id: int) -> None:
    for tabla in ("vinculos", "empresas_nombres", "empresas_atributos"):
        conn.execute(text(f"delete from {tabla} where empresa_id = :e and tipo_fuente = :t"), {"e": empresa_id, "t": TIPO_FUENTE})


def proyectar_empresa(conn: Connection, empresa_id: int) -> list[str]:
    """Rehace, en la transacción de quien llama, nombres, vínculos y atributos de fuente 'bora' de la empresa a partir de sus eventos. Devuelve advertencias.

    Una empresa sin eventos no se toca (queda lo que había, por ejemplo lo que migró la 0010)."""
    registro = estado_mod.registro_desde_base(conn, empresa_id)
    if not registro.ops:
        return []
    mapa, advertencias = _personas_fisicas(conn, empresa_id)
    registro = _una_por_persona_global(registro, mapa)
    periodos = periodos_desde_estados(estados_por_fecha(registro), registro.ops)
    _borrar_de_fuente(conn, empresa_id)

    for p in periodos.vinculos:
        persona_id, rol = p.clave
        if persona_id not in mapa:
            continue
        detalle = dict(p.valor["detalle"])
        if p.aproximada:
            detalle["fecha_aproximada"] = True
        parte_id = partes_n.parte_de_persona(conn, mapa[persona_id])
        v = partes_n.abrir_vinculo(conn, parte_id, empresa_id, rol, TIPO_FUENTE, p.aviso or "", p.desde, hasta=p.hasta,
                                   cuotas=p.valor["cuotas"], detalle=detalle or None)
        if p.aviso_cierre:
            conn.execute(text("update vinculos set fuente_cierre_ref = :f where vinculo_id = :v"), {"f": p.aviso_cierre, "v": v})

    nombres = periodos.nombres
    if not nombres:                                  # nadie cambió la denominación: el nombre actual rige desde la constitución
        fila = conn.execute(text("select razon_social, fecha_constitucion, alta_en::date as alta from empresas where empresa_id = :e"), {"e": empresa_id}).first()
        if fila and fila.razon_social:
            nombres = [Periodo(("nombre",), fila.razon_social, (fila.fecha_constitucion or fila.alta).isoformat(), None)]
    for p in nombres:
        empresas_n.poner_nombre(conn, empresa_id, p.valor, TIPO_FUENTE, p.aviso or "", p.desde, p.hasta)
    for p in periodos.atributos:
        empresas_n.poner_atributo(conn, empresa_id, p.clave[0], p.valor, TIPO_FUENTE, p.aviso or "", p.desde, p.hasta)
    return advertencias
