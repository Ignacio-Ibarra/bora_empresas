"""Pedidos de alta por CUIT (docs/empresas.md 3.3).

La web solo **encola** (`crear_pedidos`): procesar una empresa tarda minutos (el pipeline parsea con LLM). Un hilo de fondo
(`Worker`) toma los pedidos de a uno, se los pide al pipeline, espera, guarda el resultado y cierra el pedido con su estado.
Estados: queued -> processing -> ok | failed | needs_action | unsupported. Si el proceso se corta en el medio, al arrancar los
`processing` vuelven a `queued` (se asume **un solo** proceso web con worker).
"""
import logging
import threading
from typing import Any

from sqlalchemy import Connection, Engine, text

from bora_empresas.correcciones import cuit_valido
from bora_empresas.orquestar import ConflictoDeEmpresa, aplicar_resultado
from bora_empresas.pipeline_client import PipelineError

log = logging.getLogger(__name__)
EN_CURSO = ("queued", "processing")


def parsear_lista(texto: str) -> tuple[list[tuple[str, str | None]], list[str]]:
    """Una empresa por línea: `CUIT` o `CUIT razón social` (la razón social solo hace falta si el timeline no conoce el CUIT).
    Acepta guiones y puntos en el CUIT. Devuelve ([(cuit, razon_social)], [errores]); un CUIT repetido cuenta una vez."""
    items: dict[str, str | None] = {}
    errores: list[str] = []
    for n, linea in enumerate(texto.splitlines(), 1):
        linea = linea.strip().strip(",;")
        if not linea:
            continue
        cuit_txt, _, resto = linea.partition(" ")
        cuit = "".join(c for c in cuit_txt if c not in ".-")
        if not cuit_valido(cuit):
            errores.append(f"línea {n}: «{cuit_txt}» no es un CUIT válido")
            continue
        items.setdefault(cuit, resto.strip() or None)
    return list(items.items()), errores


def crear_pedidos(conn: Connection, items: list[tuple[str, str | None]], usuario: str, tipo: str = "alta") -> list[dict[str, Any]]:
    """Encola un pedido por CUIT. Si ya hay uno en curso para ese CUIT no se duplica. Devuelve [{cuit, pedido_id, nuevo}]."""
    salida = []
    for cuit, razon in items:
        previo = conn.execute(text("select pedido_id from pedido where cuit = :c and estado = any(:e) order by pedido_id limit 1"),
                              {"c": cuit, "e": list(EN_CURSO)}).scalar()
        if previo:
            salida.append({"cuit": cuit, "pedido_id": previo, "nuevo": False})
            continue
        pid = conn.execute(
            text("insert into pedido (cuit, razon_social, tipo, pedido_por, empresa_id) values "
                 "(cast(:c as varchar), :r, :t, :u, (select empresa_id from empresas where cuit = cast(:c as varchar))) returning pedido_id"),
            {"c": cuit, "r": razon, "t": tipo, "u": usuario}).scalar_one()
        salida.append({"cuit": cuit, "pedido_id": pid, "nuevo": True})
    return salida


def reencolar_interrumpidos(conn: Connection) -> int:
    return conn.execute(text("update pedido set estado = 'queued' where estado = 'processing'")).rowcount


def reclamar(conn: Connection) -> dict[str, Any] | None:
    """Toma el pedido más viejo en cola y lo pasa a processing (seguro si hubiera dos workers)."""
    fila = conn.execute(text(
        "update pedido set estado = 'processing' where pedido_id = (select pedido_id from pedido where estado = 'queued' "
        "order by pedido_id for update skip locked limit 1) returning pedido_id, cuit, razon_social, pedido_por, tipo")).mappings().first()
    return dict(fila) if fila else None


def _cerrar(conn: Connection, pedido_id: int, estado: str, mensaje: str | None, empresa_id: int | None = None) -> None:
    conn.execute(text("update pedido set estado = :e, mensaje = :m, terminado_en = now(), empresa_id = coalesce(:emp, empresa_id) "
                      "where pedido_id = :i"), {"e": estado, "m": mensaje, "emp": empresa_id, "i": pedido_id})


def procesar(engine: Engine, cliente, pedido: dict[str, Any]) -> str:
    """Procesa un pedido ya reclamado y lo cierra. Devuelve el estado final. Nunca levanta por un fallo del pedido."""
    pid = pedido["pedido_id"]
    try:
        job = cliente.pedir(pedido["cuit"], razon_social=pedido["razon_social"], force=False, solicitado_por=pedido["pedido_por"])
        resultado = cliente.esperar(job["job_id"])
    except PipelineError as exc:
        estado = "unsupported" if exc.tipo == "no_soportada" else "failed"
        with engine.begin() as conn:
            _cerrar(conn, pid, estado, f"{exc.tipo}: {exc.mensaje}")
        return estado
    except Exception as exc:  # noqa: BLE001 - un pedido roto no tiene que frenar la cola
        log.exception("pedido %s", pid)
        with engine.begin() as conn:
            _cerrar(conn, pid, "failed", f"error inesperado: {type(exc).__name__}: {str(exc)[:300]}")
        return "failed"
    try:
        with engine.begin() as conn:
            r = aplicar_resultado(conn, resultado, pedido["pedido_por"])
            por_estado: dict[str, int] = {}
            for a in resultado["avisos"]:
                por_estado[a["estado"]] = por_estado.get(a["estado"], 0) + 1
            resumen = ", ".join(f"{n} {e}" for e, n in sorted(por_estado.items()))
            if r.consolidable:
                _cerrar(conn, pid, "ok", f"{len(resultado['avisos'])} avisos ({resumen})", r.empresa_id)
                return "ok"
            _cerrar(conn, pid, "needs_action", f"hay avisos sin parsear, la ficha no se calculó ({resumen})", r.empresa_id)
            return "needs_action"
    except ConflictoDeEmpresa as exc:
        estado, mensaje = "needs_action", str(exc)
    except Exception as exc:  # noqa: BLE001
        log.exception("pedido %s", pid)
        estado, mensaje = "failed", f"error al guardar: {type(exc).__name__}: {str(exc)[:300]}"
    with engine.begin() as conn:
        _cerrar(conn, pid, estado, mensaje)
    return estado


def procesar_cola(engine: Engine, cliente, limite: int | None = None) -> int:
    """Procesa pedidos en cola hasta vaciarla (o hasta `limite`). Devuelve cuántos procesó."""
    hechos = 0
    while limite is None or hechos < limite:
        with engine.begin() as conn:
            pedido = reclamar(conn)
        if pedido is None:
            break
        procesar(engine, cliente, pedido)
        hechos += 1
    return hechos


class Worker:
    """Hilo de fondo que vacía la cola de pedidos cada `intervalo` segundos."""

    def __init__(self, engine: Engine, cliente, intervalo: float = 3.0):
        self.engine, self.cliente, self.intervalo = engine, cliente, intervalo
        self._parar = threading.Event()
        self._hilo = threading.Thread(target=self._correr, name="pedidos-worker", daemon=True)

    def iniciar(self) -> None:
        with self.engine.begin() as conn:
            reencolar_interrumpidos(conn)
        self._hilo.start()

    def parar(self) -> None:
        self._parar.set()
        self._hilo.join(timeout=5)

    def _correr(self) -> None:
        while not self._parar.is_set():
            try:
                procesar_cola(self.engine, self.cliente)
            except Exception:  # noqa: BLE001
                log.exception("worker de pedidos")
            self._parar.wait(self.intervalo)
