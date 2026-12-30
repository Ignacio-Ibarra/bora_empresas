"""Pedidos de alta: cola, worker con un pipeline simulado y pantalla. Datos sintéticos."""
import contextlib

import pytest
from sqlalchemy import text

from bora_empresas import pedidos
from bora_empresas.orquestar import ConflictoDeEmpresa  # noqa: F401
from bora_empresas.pipeline_client import PipelineError
from tests.test_orquestar_pg import CUIT, resultado

pytestmark = pytest.mark.pg

OTRO = "30999999999"        # CUIT sintético con dígito verificador válido se calcula abajo


def _cuit_valido(base10: str) -> str:
    pesos = (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)
    r = 11 - sum(int(d) * w for d, w in zip(base10, pesos)) % 11
    return base10 + str({11: 0, 10: 9}.get(r, r))


C1, C2 = _cuit_valido("3099999998"), _cuit_valido("3077777777")


class PipelineFalso:
    def __init__(self, resultados=None, error=None):
        self.resultados, self.error, self.pedidos = resultados or {}, error, []

    def pedir(self, cuit, **kw):
        self.pedidos.append((cuit, kw))
        return {"job_id": len(self.pedidos), "estado": "queued", "reutilizado": False}

    def esperar(self, job_id, **kw):
        if self.error:
            raise self.error
        return self.resultados[self.pedidos[job_id - 1][0]]


@pytest.fixture
def engine_tx(conn):
    """Un 'engine' mínimo sobre la conexión de test (transacción que se deshace): begin() anida con savepoint."""
    class E:
        @contextlib.contextmanager
        def begin(self):
            with conn.begin_nested():
                yield conn
    return E()


def test_parsear_lista_acepta_guiones_razon_social_y_marca_errores():
    items, errores = pedidos.parsear_lista(f"{C1[:2]}-{C1[2:10]}-{C1[10]}\n\n{C2} RAZON SA\n{C2}\n123\n")
    assert items == [(C1, None), (C2, "RAZON SA")] and len(errores) == 1 and "línea 5" in errores[0]


def test_crear_no_duplica_un_pedido_en_curso(conn):
    a = pedidos.crear_pedidos(conn, [(C1, None)], "ana.prueba")
    b = pedidos.crear_pedidos(conn, [(C1, None), (C2, "X SA")], "ana.prueba")
    assert a[0]["nuevo"] and not b[0]["nuevo"] and b[0]["pedido_id"] == a[0]["pedido_id"] and b[1]["nuevo"]
    assert conn.execute(text("select count(*) from pedido")).scalar_one() == 2


def test_reclamar_toma_el_mas_viejo_y_reencolar_lo_interrumpido(conn):
    pedidos.crear_pedidos(conn, [(C1, None), (C2, None)], "ana.prueba")
    p = pedidos.reclamar(conn)
    assert p["cuit"] == C1 and conn.execute(text("select estado from pedido where cuit = :c"), {"c": C1}).scalar_one() == "processing"
    assert pedidos.reencolar_interrumpidos(conn) == 1
    assert conn.execute(text("select estado from pedido where cuit = :c"), {"c": C1}).scalar_one() == "queued"


def test_procesar_ok_guarda_la_empresa_y_cierra_el_pedido(conn, engine_tx):
    pedidos.crear_pedidos(conn, [(CUIT, "EMPRESA SINTETICA SA")], "ana.prueba")
    falso = PipelineFalso({CUIT: resultado()})
    assert pedidos.procesar_cola(engine_tx, falso) == 1
    fila = conn.execute(text("select estado, mensaje, empresa_id, terminado_en from pedido")).one()
    assert fila.estado == "ok" and "3 avisos" in fila.mensaje and fila.empresa_id and fila.terminado_en
    assert falso.pedidos[0][1]["razon_social"] == "EMPRESA SINTETICA SA" and falso.pedidos[0][1]["solicitado_por"] == "ana.prueba"
    assert conn.execute(text("select origen, alta_por from empresas where cuit = :c"), {"c": CUIT}).one() == ("alta_manual", "ana.prueba")


@pytest.mark.parametrize("tipo,esperado", [("no_soportada", "unsupported"), ("no_encontrada", "failed"), ("timeout", "failed")])
def test_un_error_del_pipeline_cierra_el_pedido_con_su_motivo(conn, engine_tx, tipo, esperado):
    pedidos.crear_pedidos(conn, [(C1, None)], "ana.prueba")
    pedidos.procesar_cola(engine_tx, PipelineFalso(error=PipelineError(tipo, "motivo de prueba")))
    fila = conn.execute(text("select estado, mensaje from pedido")).one()
    assert fila.estado == esperado and "motivo de prueba" in fila.mensaje


def test_si_hay_avisos_sin_parsear_requiere_accion_y_no_se_calcula_ficha(conn, engine_tx):
    pedidos.crear_pedidos(conn, [(CUIT, None)], "ana.prueba")
    r = resultado(consolidable=False)
    r["avisos"][1].update(estado="failed", parseo=None, parseo_hash=None)
    pedidos.procesar_cola(engine_tx, PipelineFalso({CUIT: r}))
    fila = conn.execute(text("select estado, mensaje from pedido")).one()
    assert fila.estado == "needs_action" and "failed" in fila.mensaje
    assert conn.execute(text("select count(*) from ficha_vigente")).scalar_one() == 0


def test_un_aviso_de_otra_empresa_es_conflicto_y_requiere_accion(conn, engine_tx):
    pedidos.crear_pedidos(conn, [(CUIT, None)], "ana.prueba")
    pedidos.procesar_cola(engine_tx, PipelineFalso({CUIT: resultado()}))
    otro = resultado(cuit=C1)                          # mismos avisos (mismos ids) pero otro CUIT
    pedidos.crear_pedidos(conn, [(C1, None)], "ana.prueba")
    pedidos.procesar_cola(engine_tx, PipelineFalso({C1: otro}))
    fila = conn.execute(text("select estado, mensaje from pedido where cuit = :c"), {"c": C1}).one()
    assert fila.estado == "needs_action" and "otra empresa" in fila.mensaje


def test_un_fallo_inesperado_no_frena_la_cola(conn, engine_tx):
    pedidos.crear_pedidos(conn, [(C1, None), (CUIT, None)], "ana.prueba")
    falso = PipelineFalso({CUIT: resultado()})        # C1 no está: KeyError inesperado
    assert pedidos.procesar_cola(engine_tx, falso) == 2
    estados = dict(conn.execute(text("select cuit, estado from pedido")).all())
    assert estados == {C1: "failed", CUIT: "ok"}
