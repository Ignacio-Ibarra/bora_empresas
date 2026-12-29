"""Domicilios (migración 0008). `normalizar` es un stub: estos tests la reemplazan por una regla trivial. Datos sintéticos."""
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from bora_empresas.nucleo import domicilios as d

pytestmark = pytest.mark.pg


@pytest.fixture(autouse=True)
def normalizacion_trivial(monkeypatch):
    monkeypatch.setattr(d, "normalizar", lambda s: " ".join((s or "").upper().replace(",", " ").split()))


def test_el_mismo_domicilio_escrito_distinto_es_una_sola_fila(conn):
    a = d.obtener_o_crear(conn, "Calle Uno 100, CABA")
    b = d.obtener_o_crear(conn, "CALLE UNO 100 caba")
    c = d.obtener_o_crear(conn, "Calle Dos 200, CABA")
    assert a == b and a != c
    fila = conn.execute(text("select domicilio_normalizado, domicilio_original, normalizacion_version, hash from domicilios where domicilio_id = :i"), {"i": a}).one()
    assert fila[0] == "CALLE UNO 100 CABA" and fila[1] == "Calle Uno 100, CABA" and fila[2] == 1 and len(fila[3]) == 32    # se conserva el primer texto


def test_un_domicilio_vacio_se_rechaza(conn):
    with pytest.raises(ValueError):
        d.obtener_o_crear(conn, " , ")


def test_el_hash_es_unico_aunque_se_inserte_a_mano(conn):
    d.obtener_o_crear(conn, "Calle Uno 100")
    with pytest.raises(IntegrityError):
        with conn.begin_nested():
            conn.execute(text("insert into domicilios (domicilio_normalizado, domicilio_original, normalizacion_version) values ('CALLE UNO 100', 'x', 1)"))


def test_sin_geocodificar_el_json_es_nulo(conn):
    i = d.obtener_o_crear(conn, "Calle Uno 100")
    assert d.obtener_geocoding(conn, i) is None
    assert conn.execute(text("select geocodificado_en from domicilios where domicilio_id = :i"), {"i": i}).scalar_one() is None


def test_se_guarda_el_json_de_la_api_tal_cual_incluso_un_error(conn):
    i = d.obtener_o_crear(conn, "Calle Uno 100")
    ok = {"result": {"lat": -34.6, "lon": -58.4}, "trace": [{"query": "calle uno 100", "score": 0.9}]}
    d.guardar_geocoding(conn, i, ok)
    assert d.obtener_geocoding(conn, i) == ok
    error = {"error": "timeout", "detail": "la API no respondió"}
    d.guardar_geocoding(conn, i, error)
    assert d.obtener_geocoding(conn, i) == error
    assert conn.execute(text("select geocodificado_en is not null from domicilios where domicilio_id = :i"), {"i": i}).scalar_one()


def test_guardar_none_deja_el_domicilio_sin_geocodificar(conn):
    i = d.obtener_o_crear(conn, "Calle Uno 100")
    d.guardar_geocoding(conn, i, {"result": None})
    d.guardar_geocoding(conn, i, None)
    assert d.obtener_geocoding(conn, i) is None
    assert conn.execute(text("select geocodificado_en from domicilios where domicilio_id = :i"), {"i": i}).scalar_one() is None


def test_no_se_puede_tener_json_sin_fecha(conn):
    i = d.obtener_o_crear(conn, "Calle Uno 100")
    with pytest.raises(IntegrityError):
        with conn.begin_nested():
            conn.execute(text("update domicilios set geocoding = '{}'::jsonb where domicilio_id = :i"), {"i": i})


def test_la_normalizacion_real_es_un_stub():
    import importlib
    importlib.reload(d)                      # deshace el monkeypatch
    with pytest.raises(NotImplementedError):
        d.normalizar("Calle Uno 100")
