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


# ------------------------------------------------------------------ domicilios de partes (migración 0012)
from datetime import date  # noqa: E402

from bora_empresas.nucleo import partes as pa  # noqa: E402
from bora_empresas.nucleo import personas  # noqa: E402
from bora_empresas.nucleo.periodos import PeriodoSuperpuesto  # noqa: E402


@pytest.fixture
def empresa(conn):
    return conn.execute(text("insert into empresas (cuit, razon_social, origen) values ('30999999980', 'X SA', 'alta_manual') returning empresa_id")).scalar_one()


@pytest.fixture
def parte(conn):
    return pa.parte_de_persona(conn, personas.obtener_o_crear(conn, "Ana Sintetica", dni=11111111))


def test_un_domicilio_nuevo_cierra_el_anterior_del_mismo_tipo(conn, parte):
    uno, dos = d.obtener_o_crear(conn, "Calle Uno 100"), d.obtener_o_crear(conn, "Calle Dos 200")
    d.asignar(conn, parte, uno, "real", "bora", "A1", "2019-03-26")
    d.asignar(conn, parte, dos, "real", "bora", "A2", date(2022, 5, 5))
    assert [x["domicilio_original"] for x in d.domicilios_a_fecha(conn, parte, "2020-01-01")] == ["Calle Uno 100"]
    assert [x["domicilio_original"] for x in d.domicilios_a_fecha(conn, parte, "2022-05-05")] == ["Calle Dos 200"]
    assert d.domicilios_a_fecha(conn, parte, "2019-01-01") == []


def test_repetir_el_domicilio_vigente_no_hace_nada(conn, parte):
    uno = d.obtener_o_crear(conn, "Calle Uno 100")
    a = d.asignar(conn, parte, uno, "real", "bora", "A1", "2019-03-26")
    assert d.asignar(conn, parte, uno, "real", "rns", "x", "2022-01-01") == a
    assert conn.execute(text("select count(*) from domicilios_partes")).scalar_one() == 1


def test_una_parte_puede_tener_a_la_vez_domicilios_de_distinto_tipo(conn, parte):
    uno, dos = d.obtener_o_crear(conn, "Calle Uno 100"), d.obtener_o_crear(conn, "Calle Dos 200")
    d.asignar(conn, parte, uno, "real", "bora", "A1", "2019-01-01")
    d.asignar(conn, parte, dos, "fiscal", "rns", "x", "2019-01-01")
    assert sorted(x["tipo_domicilio"] for x in d.domicilios_a_fecha(conn, parte, "2020-01-01")) == ["fiscal", "real"]
    assert [x["tipo_domicilio"] for x in d.domicilios_a_fecha(conn, parte, "2020-01-01", "fiscal")] == ["fiscal"]


def test_el_domicilio_especial_es_por_empresa(conn, parte, empresa):
    otra = conn.execute(text("insert into empresas (cuit, razon_social, origen) values ('30777777770', 'Y SA', 'alta_manual') returning empresa_id")).scalar_one()
    uno, dos = d.obtener_o_crear(conn, "Calle Uno 100"), d.obtener_o_crear(conn, "Calle Dos 200")
    d.asignar(conn, parte, uno, "especial", "bora", "A1", "2019-01-01", empresa_id=empresa)
    d.asignar(conn, parte, dos, "especial", "bora", "A2", "2019-01-01", empresa_id=otra)       # la misma persona, otra empresa: no choca
    asignados = {x["empresa_id"]: x["domicilio_original"] for x in d.domicilios_a_fecha(conn, parte, "2020-01-01", "especial")}
    assert asignados == {empresa: "Calle Uno 100", otra: "Calle Dos 200"}
    d.asignar(conn, parte, dos, "especial", "bora", "A3", "2021-01-01", empresa_id=empresa)    # cambia solo el de esa empresa
    asignados = {x["empresa_id"]: x["domicilio_original"] for x in d.domicilios_a_fecha(conn, parte, "2021-06-01", "especial")}
    assert asignados == {empresa: "Calle Dos 200", otra: "Calle Dos 200"}


def test_un_domicilio_que_empieza_antes_que_el_vigente_o_se_superpone_se_rechaza(conn, parte):
    uno, dos = d.obtener_o_crear(conn, "Calle Uno 100"), d.obtener_o_crear(conn, "Calle Dos 200")
    d.asignar(conn, parte, uno, "real", "bora", "A1", "2020-01-01")
    with pytest.raises(PeriodoSuperpuesto):
        d.asignar(conn, parte, dos, "real", "bora", "A2", "2019-01-01")
    d.asignar(conn, parte, dos, "sede", "bora", "A2", "2018-01-01", "2019-01-01")
    with pytest.raises(PeriodoSuperpuesto):
        d.asignar(conn, parte, uno, "sede", "bora", "A3", "2018-06-01", "2018-09-01")


def test_restricciones_de_domicilios_partes(conn, parte):
    uno = d.obtener_o_crear(conn, "Calle Uno 100")
    base = {"domicilio_id": uno, "parte_id": parte, "tipo_domicilio": "real", "tipo_fuente": "bora", "fuente_ref": "A1", "desde": "2020-01-01"}
    for cambio in ({"tipo_domicilio": "casa"}, {"tipo_fuente": "inventada"}, {"hasta": "2020-01-01"}):
        cols = {**base, **cambio}
        with pytest.raises(IntegrityError):
            with conn.begin_nested():
                conn.execute(text(f"insert into domicilios_partes ({', '.join(cols)}) values ({', '.join(':' + k for k in cols)})"), cols)


def test_la_empresa_tiene_su_sede_como_parte_juridica(conn, empresa):
    p = pa.parte_de_empresa(conn, empresa)
    d.asignar(conn, p, d.obtener_o_crear(conn, "Calle Uno 100"), "sede", "bora", "A1", "2019-03-26")
    fila = d.domicilios_a_fecha(conn, p, "2020-01-01")[0]
    assert fila["tipo_domicilio"] == "sede" and fila["tipo_fuente"] == "bora" and fila["fuente_ref"] == "A1"
