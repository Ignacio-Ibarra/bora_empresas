"""Corrección manual de eventos y su conservación al regenerar (sintético)."""
import copy

import pytest
from sqlalchemy import text

from bora_empresas import estado as estado_mod
from bora_empresas.consolidar_empresa import AvisoParseado, consolidar_y_guardar
from bora_empresas.correcciones import CorreccionInvalida, corregir_evento, restaurar_evento
from bora_empresas.ejemplo import AVISOS, avisos_parseados, cargar_ejemplo

pytestmark = pytest.mark.pg


@pytest.fixture
def empresa(conn):
    return cargar_ejemplo(conn)[0]


def _evento(conn, e, clase, aviso=None):
    return conn.execute(
        text("select evento_id, datos, datos_original, corregido_por, descartado from evento where empresa_id = :e and clase = :c "
             "and (cast(:a as text) is null or aviso_id_bora = :a) order by orden limit 1"), {"e": e, "c": clase, "a": aviso}
    ).mappings().one()


def _sede(conn, e):
    return conn.execute(text("select ficha from ficha_vigente where empresa_id = :e"), {"e": e}).scalar_one()["datos"]["sede"]["valor"]


def _corregir_sede(conn, e, sede="Calle Corregida 7, CABA", usuario="ana.prueba"):
    ev = _evento(conn, e, "cambiar_sede")
    corregir_evento(conn, ev["evento_id"], usuario, datos={**ev["datos"], "sede": sede})
    return ev["evento_id"]


def test_corregir_cambia_los_datos_guarda_quien_y_recalcula_la_ficha(conn, empresa):
    ev_id = _corregir_sede(conn, empresa)
    ev = _evento(conn, empresa, "cambiar_sede")
    assert ev["datos"]["sede"] == "Calle Corregida 7, CABA" and ev["datos_original"]["sede"] == "Calle Tres 3, CABA"
    assert ev["corregido_por"] == "ana.prueba" and _sede(conn, empresa) == "Calle Corregida 7, CABA"
    assert conn.execute(text("select corregido_en is not null from evento where evento_id = :i"), {"i": ev_id}).scalar_one()


def test_restaurar_vuelve_al_original(conn, empresa):
    ev_id = _corregir_sede(conn, empresa)
    restaurar_evento(conn, ev_id)
    ev = _evento(conn, empresa, "cambiar_sede")
    assert ev["datos"] == ev["datos_original"] and ev["corregido_por"] is None and _sede(conn, empresa) == "Calle Tres 3, CABA"


def test_descartar_un_evento_lo_saca_del_estado(conn, empresa):
    ev = _evento(conn, empresa, "cambiar_sede")
    corregir_evento(conn, ev["evento_id"], "ana.prueba", descartado=True)
    assert _sede(conn, empresa) == "Calle Uno 100, CABA"


@pytest.mark.parametrize("cambio", [{"op": "cambiar_capital"}, {"aviso": "EJ-0001"}, {"orden": 99}])
def test_no_se_puede_cambiar_la_identidad_del_evento(conn, empresa, cambio):
    ev = _evento(conn, empresa, "cambiar_sede")
    with pytest.raises(CorreccionInvalida):
        corregir_evento(conn, ev["evento_id"], "ana.prueba", datos={**ev["datos"], **cambio})
    assert _evento(conn, empresa, "cambiar_sede")["corregido_por"] is None


def test_entradas_invalidas(conn, empresa):
    ev = _evento(conn, empresa, "cambiar_sede")
    with pytest.raises(CorreccionInvalida, match="no existe"):
        corregir_evento(conn, 9999999, "x", descartado=True)
    with pytest.raises(CorreccionInvalida, match="usuario"):
        corregir_evento(conn, ev["evento_id"], "", descartado=True)
    with pytest.raises(CorreccionInvalida, match="nada"):
        corregir_evento(conn, ev["evento_id"], "x")
    with pytest.raises(CorreccionInvalida, match="AAAA-MM-DD"):
        corregir_evento(conn, ev["evento_id"], "x", datos={**ev["datos"], "fecha_efectiva": "ayer"})


def test_al_regenerar_la_correccion_se_conserva_y_no_hay_advertencia_si_el_origen_no_cambio(conn, empresa):
    _corregir_sede(conn, empresa)
    r = consolidar_y_guardar(conn, empresa, avisos_parseados())
    assert _sede(conn, empresa) == "Calle Corregida 7, CABA" and not [a for a in r.advertencias if "revisar" in a]
    assert _evento(conn, empresa, "cambiar_sede")["corregido_por"] == "ana.prueba"


def test_las_personas_conservan_su_id_al_regenerar(conn, empresa):
    antes = {n: i for i, n in conn.execute(text("select persona_id, nombre from persona where empresa_id = :e"), {"e": empresa})}
    consolidar_y_guardar(conn, empresa, avisos_parseados())
    despues = {n: i for i, n in conn.execute(text("select persona_id, nombre from persona where empresa_id = :e"), {"e": empresa})}
    assert antes == despues and len(despues) == 3


def test_si_el_origen_cambio_la_correccion_se_conserva_con_advertencia_revisar(conn, empresa):
    _corregir_sede(conn, empresa)
    nuevas = copy.deepcopy(AVISOS)
    nuevas[1][3]["actos"][0]["sede"]["sede_nueva"] = "Calle Nueva del Parseo 5, CABA"
    entrada = [AvisoParseado(a, f, t, p, "hash-nuevo" if a == "EJ-0002" else f"ejemplo-{a}") for a, f, t, p in nuevas]
    r = consolidar_y_guardar(conn, empresa, entrada)
    assert _sede(conn, empresa) == "Calle Corregida 7, CABA"                      # la corrección manda
    assert any("revisar" in a and "EJ-0002" in a and "ana.prueba" in a for a in r.advertencias)
    ev = _evento(conn, empresa, "cambiar_sede")
    assert ev["datos_original"]["sede"] == "Calle Nueva del Parseo 5, CABA"      # el original se actualiza
    assert conn.execute(text("select advertencias from ficha_vigente where empresa_id = :e"), {"e": empresa}).scalar_one() == r.advertencias


def test_una_correccion_sin_evento_equivalente_no_se_pierde_queda_descartada(conn, empresa):
    _corregir_sede(conn, empresa)
    sin_sede = copy.deepcopy(AVISOS)
    sin_sede[1][3]["actos"][0].pop("sede")
    entrada = [AvisoParseado(a, f, t, p, f"otro-{a}") for a, f, t, p in sin_sede]
    r = consolidar_y_guardar(conn, empresa, entrada)
    fila = conn.execute(text("select descartado, corregido_por, ordinal from evento where empresa_id = :e and clase = 'cambiar_sede'"), {"e": empresa}).one()
    assert fila.descartado and fila.corregido_por == "ana.prueba"
    assert any("ya no corresponde" in a for a in r.advertencias) and _sede(conn, empresa) == "Calle Uno 100, CABA"


def test_el_estado_desde_la_base_coincide_con_la_ficha_guardada_tras_corregir(conn, empresa):
    _corregir_sede(conn, empresa)
    guardada = conn.execute(text("select texto from ficha_vigente where empresa_id = :e"), {"e": empresa}).scalar_one()
    from consolidacion.reductor import ficha, reproducir
    assert ficha(reproducir(estado_mod.registro_desde_base(conn, empresa))) == guardada
