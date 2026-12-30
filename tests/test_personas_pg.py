"""Corrección manual de personas, conservada al regenerar, y razón social que sigue a la denominación (sintético)."""
import copy

import pytest
from sqlalchemy import text

from bora_empresas import estado as estado_mod
from bora_empresas.consolidar_empresa import AvisoParseado, consolidar_y_guardar
from bora_empresas.correcciones import CorreccionInvalida, corregir_persona, cuit_valido, restaurar_persona, validar_persona
from bora_empresas.ejemplo import AVISOS, RAZON_SOCIAL, avisos_parseados, cargar_ejemplo

pytestmark = pytest.mark.pg

CUIT_OK = "20111111112"          # sintético, verificador válido


@pytest.fixture
def empresa(conn):
    return cargar_ejemplo(conn)[0]


def _persona(conn, e, nombre):
    return conn.execute(text("select * from persona where empresa_id = :e and nombre_original = :n"), {"e": e, "n": nombre}).mappings().one()


def _texto(conn, e):
    return conn.execute(text("select texto from ficha_vigente where empresa_id = :e"), {"e": e}).scalar_one()


# ------------------------------------------------------------------ validación
def test_cuit_valido():
    assert cuit_valido(CUIT_OK) and not cuit_valido("20111111115") and not cuit_valido("123") and not cuit_valido("99111111113")


def test_validar_deduce_el_dni_del_cuit_de_una_persona_fisica():
    assert validar_persona("  Ana   Sintetica ", "", CUIT_OK) == ("Ana Sintetica", 11111111, int(CUIT_OK))
    assert validar_persona("Ana", "11.111.111", "20-11111111-2")[1:] == (11111111, int(CUIT_OK))


@pytest.mark.parametrize("nombre,dni,cuit,msg", [
    ("", None, None, "nombre"), ("Ana", "12", None, "DNI"), ("Ana", "abc", None, "números"),
    ("Ana", None, "20111111115", "CUIT"), ("Ana", "22222222", CUIT_OK, "coincide"),
])
def test_validar_rechaza(nombre, dni, cuit, msg):
    with pytest.raises(CorreccionInvalida, match=msg):
        validar_persona(nombre, dni, cuit)


# ------------------------------------------------------------------ corregir / restaurar
def test_corregir_guarda_quien_cuando_y_recalcula_la_ficha(conn, empresa):
    p = _persona(conn, empresa, "Pedro Sosa Díaz")
    cambios = corregir_persona(conn, p["persona_id"], "ana.prueba", nombre="Pedro Sosa Díaz", dni="", cuit=CUIT_OK)
    n = _persona(conn, empresa, "Pedro Sosa Díaz")
    assert n["dni"] == 11111111 and n["cuit"] == int(CUIT_OK) and n["corregido_por"] == "ana.prueba" and n["corregido_en"]
    assert n["dni_original"] == 33333333 and set(cambios) == {"dni", "cuit"}
    assert CUIT_OK in _texto(conn, empresa) or "11111111" in _texto(conn, empresa)


def test_sin_cambios_o_sin_usuario_o_inexistente(conn, empresa):
    p = _persona(conn, empresa, "Pedro Sosa Díaz")
    with pytest.raises(CorreccionInvalida, match="cambios"):
        corregir_persona(conn, p["persona_id"], "x", nombre=p["nombre"], dni=p["dni"], cuit=p["cuit"])
    with pytest.raises(CorreccionInvalida, match="usuario"):
        corregir_persona(conn, p["persona_id"], "", nombre="Otro", dni=p["dni"])
    with pytest.raises(CorreccionInvalida, match="no existe"):
        corregir_persona(conn, 9999999, "x", nombre="Otro")


def test_restaurar_vuelve_al_original(conn, empresa):
    p = _persona(conn, empresa, "Pedro Sosa Díaz")
    corregir_persona(conn, p["persona_id"], "ana.prueba", nombre="Pedro S. Díaz", dni="44444444")
    restaurar_persona(conn, p["persona_id"])
    n = _persona(conn, empresa, "Pedro Sosa Díaz")
    assert (n["nombre"], n["dni"], n["corregido_por"], n["corregido_en"]) == ("Pedro Sosa Díaz", 33333333, None, None)
    assert "Pedro Sosa Díaz" in _texto(conn, empresa)


# ------------------------------------------------------------------ al regenerar
def test_la_correccion_de_una_persona_sobrevive_a_regenerar_y_conserva_el_id(conn, empresa):
    p = _persona(conn, empresa, "Pedro Sosa Díaz")
    corregir_persona(conn, p["persona_id"], "ana.prueba", nombre="Pedro Sosa", dni="44444444")
    consolidar_y_guardar(conn, empresa, avisos_parseados())
    n = _persona(conn, empresa, "Pedro Sosa Díaz")
    assert n["persona_id"] == p["persona_id"] and n["nombre"] == "Pedro Sosa" and n["dni"] == 44444444 and n["corregido_por"] == "ana.prueba"
    assert conn.execute(text("select count(*) from persona where empresa_id = :e"), {"e": empresa}).scalar_one() == 3
    assert conn.execute(text("select count(*) from evento where empresa_id = :e and datos::text like :p"),
                        {"e": empresa, "p": f'%"a": {p["persona_id"]}%'}).scalar_one() >= 1


def test_si_el_parseo_cambia_el_original_se_actualiza_pero_lo_corregido_no(conn, empresa):
    p = _persona(conn, empresa, "Pedro Sosa Díaz")
    corregir_persona(conn, p["persona_id"], "ana.prueba", nombre="Pedro Sosa", dni="44444444")
    nuevas = copy.deepcopy(AVISOS)
    for _, _, _, parseo in nuevas:
        for acto in parseo.get("actos", []):
            for c in acto.get("cesiones", []):
                for r in c["cesionarios"]:
                    r["persona"]["name"] = "Pedro Sosa Diaz"                        # mismo DNI de origen, nombre distinto
    consolidar_y_guardar(conn, empresa, [AvisoParseado(a, f, t, pa, f"otro-{a}") for a, f, t, pa in nuevas])
    n = conn.execute(text("select * from persona where persona_id = :i"), {"i": p["persona_id"]}).mappings().one()
    assert n["nombre"] == "Pedro Sosa" and n["nombre_original"] == "Pedro Sosa Diaz" and n["dni"] == 44444444


def test_una_persona_corregida_que_ya_no_figura_no_se_borra_y_avisa(conn, empresa):
    p = _persona(conn, empresa, "Pedro Sosa Díaz")
    corregir_persona(conn, p["persona_id"], "ana.prueba", nombre="Pedro Sosa", dni="44444444")
    nuevas = copy.deepcopy(AVISOS)
    for _, _, _, parseo in nuevas:
        for acto in parseo.get("actos", []):
            acto.pop("cesiones", None)
    r = consolidar_y_guardar(conn, empresa, [AvisoParseado(a, f, t, pa, f"otro-{a}") for a, f, t, pa in nuevas])
    assert conn.execute(text("select count(*) from persona where persona_id = :i"), {"i": p["persona_id"]}).scalar_one() == 1
    assert any("revisar" in a and "ana.prueba" in a for a in r.advertencias)


def test_persona_sin_dni_se_reconoce_por_nombre_y_se_le_puede_cargar_el_dni(conn, empresa):
    sin = copy.deepcopy(AVISOS)
    for _, _, _, parseo in sin:
        for acto in parseo.get("actos", []):
            for c in acto.get("cesiones", []):
                for r in c["cesionarios"]:
                    r["persona"].pop("dni", None)
    consolidar_y_guardar(conn, empresa, [AvisoParseado(a, f, t, pa, f"s-{a}") for a, f, t, pa in sin])
    p = _persona(conn, empresa, "Pedro Sosa Díaz")
    assert p["dni_original"] is None
    corregir_persona(conn, p["persona_id"], "ana.prueba", nombre=p["nombre"], dni="33333333")
    consolidar_y_guardar(conn, empresa, [AvisoParseado(a, f, t, pa, f"s-{a}") for a, f, t, pa in sin])
    n = _persona(conn, empresa, "Pedro Sosa Díaz")
    assert n["persona_id"] == p["persona_id"] and n["dni"] == 33333333
    # y si después el parseo trae el DNI, es la misma persona
    consolidar_y_guardar(conn, empresa, avisos_parseados())
    assert conn.execute(text("select count(*) from persona where empresa_id = :e"), {"e": empresa}).scalar_one() == 3


def test_ficha_desde_la_base_coincide_tras_corregir_persona(conn, empresa):
    p = _persona(conn, empresa, "Pedro Sosa Díaz")
    corregir_persona(conn, p["persona_id"], "ana.prueba", nombre="Pedro Sosa", dni="44444444")
    from consolidacion.reductor import ficha, reproducir
    assert ficha(reproducir(estado_mod.registro_desde_base(conn, empresa))) == _texto(conn, empresa)


# ------------------------------------------------------------------ denominación
def test_la_razon_social_sigue_a_la_denominacion_vigente(conn, empresa):
    nuevas = copy.deepcopy(AVISOS)
    nuevas[1][3]["actos"][0]["denominacion_cambio"] = {"denominacion_anterior": RAZON_SOCIAL, "denominacion_nueva": "NOMBRE NUEVO SRL"}
    consolidar_y_guardar(conn, empresa, [AvisoParseado(a, f, t, p, f"d-{a}") for a, f, t, p in nuevas])
    assert conn.execute(text("select razon_social from empresas where empresa_id = :e"), {"e": empresa}).scalar_one() == "NOMBRE NUEVO SRL"
    assert f"Denominación: NOMBRE NUEVO SRL (antes: {RAZON_SOCIAL})" in _texto(conn, empresa)


def test_el_nombre_a_una_fecha_anterior_es_el_de_esa_epoca(conn, empresa):
    from bora_empresas.consultas import razon_social_a_fecha
    assert razon_social_a_fecha(conn, empresa, "2030-01-01") is None                # nunca cambió de nombre
    nuevas = copy.deepcopy(AVISOS)
    nuevas[1][3]["actos"][0]["denominacion_cambio"] = {"denominacion_anterior": RAZON_SOCIAL, "denominacion_nueva": "NOMBRE NUEVO SRL"}
    consolidar_y_guardar(conn, empresa, [AvisoParseado(a, f, t, p, f"d-{a}") for a, f, t, p in nuevas])
    assert razon_social_a_fecha(conn, empresa, "2021-01-01") == RAZON_SOCIAL
    assert razon_social_a_fecha(conn, empresa, "2021-06-01") == "NOMBRE NUEVO SRL"
