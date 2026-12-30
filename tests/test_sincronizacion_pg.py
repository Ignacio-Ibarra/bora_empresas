"""Chequeo de sincronización por hash (sintético)."""
import pytest
from sqlalchemy import text

from bora_empresas import sincronizacion
from bora_empresas.consolidar_empresa import AvisoParseado, consolidar_y_guardar
from bora_empresas.ejemplo import AVISOS, cargar_ejemplo

pytestmark = pytest.mark.pg


def _entrada(cambiar: str | None = None, sacar: str | None = None):
    return [AvisoParseado(a, f, t, p, "otro-hash" if a == cambiar else f"ejemplo-{a}") for a, f, t, p in AVISOS if a != sacar]


@pytest.fixture
def empresa(conn):
    return cargar_ejemplo(conn)[0]


def _ficha(conn, e):
    return conn.execute(text("select sincronizacion, sincronizacion_detalle, sincronizada_en from ficha_vigente where empresa_id = :e"), {"e": e}).one()


def test_sin_cambios_esta_al_dia(conn, empresa):
    r = sincronizacion.chequear(conn, empresa, _entrada())
    assert r.estado == "al_dia" and not r.cambiados and not r.ausentes and not r.requiere_revision


def test_un_parseo_distinto_deja_la_ficha_desactualizada_e_indica_el_aviso(conn, empresa):
    r = sincronizacion.chequear(conn, empresa, _entrada(cambiar="EJ-0002"))
    assert r.estado == "desactualizada" and r.cambiados == ["EJ-0002"] and not r.requiere_revision


def test_un_aviso_que_ya_no_llega_figura_como_ausente(conn, empresa):
    r = sincronizacion.chequear(conn, empresa, _entrada(sacar="EJ-0002"))
    assert r.estado == "desactualizada" and r.ausentes == ["EJ-0002"]


def test_si_el_aviso_cambiado_tiene_una_correccion_pide_revision(conn, empresa):
    conn.execute(text("update evento set corregido_por = 'alguien', corregido_en = now() where empresa_id = :e and clase = 'cambiar_sede'"), {"e": empresa})
    r = sincronizacion.chequear(conn, empresa, _entrada(cambiar="EJ-0002"))
    assert r.a_revisar == ["EJ-0002"] and r.requiere_revision
    assert sincronizacion.chequear(conn, empresa, _entrada()).a_revisar == []


def test_un_aviso_nuevo_sin_eventos_desactualiza_por_la_huella(conn, empresa):
    extra = AvisoParseado("EJ-0009", "2022-01-01", "modificacion", {"nro_aviso_interno": "9/22", "actos": []}, "nuevo")
    r = sincronizacion.chequear(conn, empresa, _entrada() + [extra])
    assert r.estado == "desactualizada" and r.sin_eventos == ["EJ-0009"]


def test_sin_ficha_no_hay_nada_que_comparar(conn):
    e = conn.execute(text("insert into empresas (razon_social, origen) values ('X SA', 'alta_manual') returning empresa_id")).scalar_one()
    assert sincronizacion.chequear(conn, e, []).estado == "sin_ficha"
    assert sincronizacion.registrar(conn, e, []).estado == "sin_ficha"


def test_registrar_guarda_el_resultado_y_recalcular_lo_limpia(conn, empresa):
    sincronizacion.registrar(conn, empresa, _entrada(cambiar="EJ-0002"))
    estado, detalle, cuando = _ficha(conn, empresa)
    assert estado == "desactualizada" and detalle["cambiados"] == ["EJ-0002"] and cuando is not None
    consolidar_y_guardar(conn, empresa, _entrada(cambiar="EJ-0002"))
    estado, detalle, cuando = _ficha(conn, empresa)
    assert estado == "al_dia" and detalle is None and cuando is None
    assert sincronizacion.chequear(conn, empresa, _entrada(cambiar="EJ-0002")).estado == "al_dia"
