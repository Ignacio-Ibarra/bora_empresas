"""Cliente del pipeline (transporte falso) y aplicación del resultado a la base. Datos sintéticos."""
import copy
import json

import httpx
import pytest
from sqlalchemy import text

from bora_empresas import orquestar
from bora_empresas.consolidar_empresa import AvisoParseado
from bora_empresas.ejemplo import AVISOS, CUIT_EJEMPLO
from bora_empresas.orquestar import ConflictoDeEmpresa, aplicar_resultado
from bora_empresas.pipeline_client import PipelineClient, PipelineError

CUIT = "30999999980"        # sintético, distinto del de ejemplo


def _aviso(i, fecha, tipo, parseo, estado="ok", rectifica=None, fuente="asuntos"):
    return {"aviso_id": i, "fecha_publicado": fecha, "rubro": "AVISOS COMERCIALES", "asuntos": ["X"], "tipo": tipo, "fuente_tipo": fuente,
            "estado": estado, "detalle": "", "rectifica": rectifica, "alertas": [],
            "parseo": parseo if estado == "ok" else None, "parseo_hash": f"h-{i}" if estado == "ok" else None}


def resultado(cuit=CUIT, **cambios):
    """Lo que devolvería la API del pipeline para la empresa de ejemplo (mismos parseos sintéticos)."""
    avisos = [_aviso(f"PI-{n}", f, t, copy.deepcopy(p), rectifica="constitucion" if t == "rectificacion" else None) for n, (_, f, t, p) in enumerate(AVISOS, 1)]
    r = {"cuit": cuit, "razon_social": "EMPRESA SINTETICA SA", "consolidable": True, "status": "ok", "run_id": 7, "resumen": {}, "avisos": avisos}
    r.update(cambios)
    return r


# --- cliente -----------------------------------------------------------------------------------------------------

def _cliente(manejador):
    return PipelineClient("http://pipeline.test", "tok", transport=httpx.MockTransport(manejador))


def test_el_cliente_manda_el_token_pide_y_espera_hasta_que_termina():
    vistos = {"get": 0}

    def manejador(req: httpx.Request):
        assert req.headers["authorization"] == "Bearer tok"
        if req.method == "POST":
            cuerpo = json.loads(req.content)
            assert cuerpo["cuit"] == CUIT and cuerpo["force"] is True and cuerpo["solicitado_por"] == "ana"
            return httpx.Response(202, json={"job_id": 5, "estado": "queued", "reutilizado": False})
        vistos["get"] += 1
        if vistos["get"] < 3:
            return httpx.Response(200, json={"job_id": 5, "estado": "running"})
        return httpx.Response(200, json={"job_id": 5, "estado": "done", "resultado": {"cuit": CUIT, "avisos": []}})

    pausas = []
    with _cliente(manejador) as c:
        r = c.procesar(CUIT, force=True, solicitado_por="ana", dormir=pausas.append, intervalo=0.01)
    assert r["cuit"] == CUIT and vistos["get"] == 3 and len(pausas) == 2


@pytest.mark.parametrize("tipo", ["no_encontrada", "no_soportada", "error"])
def test_si_el_pipeline_falla_el_cliente_levanta_con_el_motivo(tipo):
    def manejador(req):
        return httpx.Response(200, json={"job_id": 1, "estado": "failed", "error_tipo": tipo, "error": "motivo del pipeline"})

    with _cliente(manejador) as c, pytest.raises(PipelineError) as e:
        c.esperar(1)
    assert e.value.tipo == tipo and "motivo del pipeline" in str(e.value)


def test_errores_http_y_timeout():
    with _cliente(lambda r: httpx.Response(401, json={"detail": "Token inválido"})) as c, pytest.raises(PipelineError, match="401"):
        c.pedir(CUIT)
    with _cliente(lambda r: httpx.Response(200, json={"job_id": 1, "estado": "running"})) as c, pytest.raises(PipelineError) as e:
        c.esperar(1, timeout=0.0)
    assert e.value.tipo == "timeout"


# --- aplicar el resultado ----------------------------------------------------------------------------------------

@pytest.mark.pg
def test_crea_la_empresa_guarda_los_avisos_y_consolida(conn):
    r = aplicar_resultado(conn, resultado(), "ana.prueba")
    assert r.consolidable and r.consolidacion.avisos_usados == 3 and r.consolidacion.eventos > 0
    e = conn.execute(text("select cuit, razon_social, origen, alta_por from empresas where empresa_id = :e"), {"e": r.empresa_id}).one()
    assert (e.cuit, e.razon_social, e.origen, e.alta_por) == (CUIT, "EMPRESA SINTETICA SA", "alta_manual", "ana.prueba")
    filas = conn.execute(text("select aviso_id_bora, tipo, fuente_tipo, estado, rectifica, parseo_hash, fecha_publicado from empresa_aviso where empresa_id = :e order by 1"),
                         {"e": r.empresa_id}).all()
    assert [(f.aviso_id_bora, f.tipo, f.estado, f.parseo_hash) for f in filas] == [
        ("PI-1", "constitucion", "ok", "h-PI-1"), ("PI-2", "modificacion", "ok", "h-PI-2"), ("PI-3", "rectificacion", "ok", "h-PI-3")]
    assert filas[2].rectifica == "constitucion" and filas[0].fecha_publicado.isoformat() == "2020-03-02"
    assert "Calle Tres 3" in conn.execute(text("select texto from ficha_vigente where empresa_id = :e"), {"e": r.empresa_id}).scalar_one()


@pytest.mark.pg
def test_aplicar_dos_veces_no_duplica_y_la_ficha_queda_al_dia(conn):
    a = aplicar_resultado(conn, resultado())
    b = aplicar_resultado(conn, resultado())
    assert a.empresa_id == b.empresa_id
    assert conn.execute(text("select count(*) from empresas where cuit = :c"), {"c": CUIT}).scalar_one() == 1
    assert conn.execute(text("select count(*) from empresa_aviso where empresa_id = :e"), {"e": a.empresa_id}).scalar_one() == 3
    assert conn.execute(text("select sincronizacion from ficha_vigente where empresa_id = :e"), {"e": a.empresa_id}).scalar_one() == "al_dia"


@pytest.mark.pg
def test_un_aviso_que_no_se_parsea_cuenta_en_el_total_pero_no_bloquea(conn):
    r = resultado()
    r["avisos"].append(_aviso("PI-9", "2022-02-01", "sin_modelo", None, estado="skipped"))
    a = aplicar_resultado(conn, r)
    assert a.consolidable and (a.consolidacion.avisos_usados, a.consolidacion.avisos_total) == (3, 4)


@pytest.mark.pg
def test_si_algun_aviso_fallo_no_se_consolida_y_no_se_toca_la_ficha(conn):
    r = resultado(consolidable=False)
    r["avisos"][1] = _aviso("PI-2", "2021-05-10", "modificacion", None, estado="failed")
    a = aplicar_resultado(conn, r)
    assert not a.consolidable and a.consolidacion is None and a.sincronizacion == "sin_ficha"
    assert conn.execute(text("select estado from empresa_aviso where aviso_id_bora = 'PI-2'")).scalar_one() == "failed"
    assert conn.execute(text("select count(*) from evento where empresa_id = :e"), {"e": a.empresa_id}).scalar_one() == 0


@pytest.mark.pg
def test_una_empresa_ya_consolidada_cuyo_reproceso_fallo_queda_marcada_desactualizada(conn):
    primera = aplicar_resultado(conn, resultado())
    r = resultado(consolidable=False)
    r["avisos"][1] = _aviso("PI-2", "2021-05-10", "modificacion", None, estado="failed")
    segunda = aplicar_resultado(conn, r)
    assert segunda.empresa_id == primera.empresa_id and segunda.sincronizacion == "desactualizada"
    assert conn.execute(text("select count(*) from evento where empresa_id = :e"), {"e": primera.empresa_id}).scalar_one() > 0     # la ficha anterior sigue


@pytest.mark.pg
def test_si_cambia_el_parseo_de_un_aviso_se_regenera_y_se_conserva_la_correccion(conn):
    from bora_empresas.correcciones import corregir_evento

    a = aplicar_resultado(conn, resultado())
    ev = conn.execute(text("select evento_id, datos from evento where empresa_id = :e and clase = 'cambiar_sede'"), {"e": a.empresa_id}).one()
    corregir_evento(conn, ev.evento_id, "ana.prueba", datos={**ev.datos, "sede": "Calle Corregida 7, CABA"})
    nuevo = resultado()
    nuevo["avisos"][1]["parseo"]["actos"][0]["sede"]["sede_nueva"] = "Calle Nueva 5, CABA"
    nuevo["avisos"][1]["parseo_hash"] = "h-cambiado"
    b = aplicar_resultado(conn, nuevo)
    assert any("revisar" in x for x in b.consolidacion.advertencias)
    assert "Calle Corregida 7" in conn.execute(text("select texto from ficha_vigente where empresa_id = :e"), {"e": a.empresa_id}).scalar_one()
    assert conn.execute(text("select parseo_hash from empresa_aviso where aviso_id_bora = 'PI-2'")).scalar_one() == "h-cambiado"


@pytest.mark.pg
def test_un_aviso_de_otra_empresa_es_un_conflicto_y_no_escribe_nada(conn):
    aplicar_resultado(conn, resultado())
    con_conflicto = resultado(cuit="30999999971")
    with pytest.raises(ConflictoDeEmpresa, match="otra empresa"):
        aplicar_resultado(conn, con_conflicto)
    assert conn.execute(text("select count(*) from empresas where cuit = '30999999971'")).scalar_one() == 0


@pytest.mark.pg
def test_la_fuente_historia_previa_se_puede_guardar(conn):
    r = resultado()
    r["avisos"][1]["fuente_tipo"] = "historia_previa"
    a = aplicar_resultado(conn, r)
    assert conn.execute(text("select fuente_tipo from empresa_aviso where aviso_id_bora = 'PI-2'")).scalar_one() == "historia_previa" and a.consolidable


def test_sin_avisos_es_un_error():
    with pytest.raises(ValueError, match="no devolvió avisos"):
        aplicar_resultado(None, resultado(avisos=[]))


def test_los_avisos_skipped_o_sin_parseo_no_entran_a_la_consolidacion():
    r = resultado()
    r["avisos"].append(_aviso("PI-9", "2022-02-01", "sin_modelo", None, estado="skipped"))
    assert [a.aviso_id for a in orquestar.a_avisos_parseados(r["avisos"])] == ["PI-1", "PI-2", "PI-3"]


def test_el_cliente_ignora_el_proxy_del_entorno(monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.invalido:3128")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalido:3128")
    cliente = PipelineClient("http://127.0.0.1:8000", "tok")
    try:
        assert cliente._http._trust_env is False
    finally:
        cliente.close()
