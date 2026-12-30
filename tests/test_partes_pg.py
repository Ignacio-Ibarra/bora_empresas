"""Partes y vínculos (migración 0011 y nucleo.partes). Datos sintéticos."""
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from bora_empresas.nucleo import partes as pa
from bora_empresas.nucleo import personas
from bora_empresas.nucleo.periodos import PeriodoSuperpuesto

pytestmark = pytest.mark.pg


def _empresa(conn, cuit="30999999980"):
    return conn.execute(text("insert into empresas (cuit, razon_social, origen) values (:c, :r, 'alta_manual') returning empresa_id"), {"c": cuit, "r": f"EMPRESA {cuit}"}).scalar_one()


@pytest.fixture
def e(conn):
    return _empresa(conn)


@pytest.fixture
def ana(conn):
    return personas.obtener_o_crear(conn, "Ana Sintetica", dni=11111111)


# ------------------------------------------------------------------ partes
def test_la_parte_de_una_persona_o_empresa_se_crea_una_sola_vez(conn, e, ana):
    p1 = pa.parte_de_persona(conn, ana)
    assert pa.parte_de_persona(conn, ana) == p1
    e2 = pa.parte_de_empresa(conn, e)
    assert pa.parte_de_empresa(conn, e) == e2 and e2 != p1
    assert conn.execute(text("select tipo, persona_id, empresa_id from partes where parte_id = :i"), {"i": p1}).one() == ("fisica", ana, None)
    assert conn.execute(text("select tipo, persona_id, empresa_id from partes where parte_id = :i"), {"i": e2}).one() == ("juridica", None, e)


@pytest.mark.parametrize("valores", [
    "'fisica', null, null", "'juridica', null, null", "'fisica', 1, 1", "'otra', 1, null",
])
def test_una_parte_es_exactamente_una_persona_o_una_empresa(conn, e, ana, valores):
    valores = valores.replace(", 1, 1", f", {ana}, {e}").replace(", 1, null", f", {ana}, null")
    with pytest.raises(IntegrityError):
        with conn.begin_nested():
            conn.execute(text(f"insert into partes (tipo, persona_id, empresa_id) values ({valores})"))


def test_el_tipo_tiene_que_coincidir_con_a_quien_apunta(conn, e, ana):
    with pytest.raises(IntegrityError):
        with conn.begin_nested():
            conn.execute(text("insert into partes (tipo, persona_id) values ('juridica', :p)"), {"p": ana})


def test_borrar_la_empresa_borra_su_parte_y_sus_vinculos(conn, e):
    otra = _empresa(conn, "30777777770")
    socia = pa.parte_de_empresa(conn, otra)
    pa.abrir_vinculo(conn, socia, e, "socio", "bora", "A1", "2020-01-01")
    conn.execute(text("delete from empresas where empresa_id = :e"), {"e": otra})
    assert conn.execute(text("select count(*) from partes")).scalar_one() == 0 and conn.execute(text("select count(*) from vinculos")).scalar_one() == 0


# ------------------------------------------------------------------ vínculos
def test_una_persona_puede_ser_socia_y_gerente_a_la_vez(conn, e, ana):
    p = pa.parte_de_persona(conn, ana)
    pa.abrir_vinculo(conn, p, e, "socio", "bora", "A1", "2019-03-26", cuotas=60, porcentaje=60)
    pa.abrir_vinculo(conn, p, e, "gerente", "bora", "A1", "2019-03-26", detalle={"caracter": "titular"})
    roles = sorted(v["rol"] for v in pa.vinculos_a_fecha(conn, e, "2020-01-01"))
    assert roles == ["gerente", "socio"]


def test_dos_periodos_del_mismo_rol_no_se_superponen_pero_se_puede_volver_a_ser_socio(conn, e, ana):
    p = pa.parte_de_persona(conn, ana)
    v1 = pa.abrir_vinculo(conn, p, e, "socio", "bora", "A1", "2019-01-01")
    with pytest.raises(PeriodoSuperpuesto):
        pa.abrir_vinculo(conn, p, e, "socio", "bora", "A2", "2020-01-01")               # el primero sigue vigente
    pa.cerrar_vinculo(conn, v1, "2021-01-01", "A3")
    pa.abrir_vinculo(conn, p, e, "socio", "bora", "A4", "2022-01-01")                    # volvió a ser socia
    fechas = {f: [v["desde"].isoformat() for v in pa.vinculos_a_fecha(conn, e, f, "socio")] for f in ("2020-06-01", "2021-06-01", "2022-06-01")}
    assert fechas == {"2020-06-01": ["2019-01-01"], "2021-06-01": [], "2022-06-01": ["2022-01-01"]}


def test_un_cierre_cierra_en_la_fecha_exclusiva_y_guarda_la_fuente(conn, e, ana):
    p = pa.parte_de_persona(conn, ana)
    v = pa.abrir_vinculo(conn, p, e, "socio", "bora", "A1", "2019-01-01")
    pa.cerrar_vinculo(conn, v, "2024-05-05", "A9")
    assert [x["nombre"] for x in pa.vinculos_a_fecha(conn, e, "2024-05-04")] == ["Ana Sintetica"]
    assert pa.vinculos_a_fecha(conn, e, "2024-05-05") == []
    fila = conn.execute(text("select fuente_cierre_ref, hasta from vinculos where vinculo_id = :i"), {"i": v}).one()
    assert fila[0] == "A9" and fila[1].isoformat() == "2024-05-05"


def test_cerrar_con_datos_invalidos(conn, e, ana):
    p = pa.parte_de_persona(conn, ana)
    v = pa.abrir_vinculo(conn, p, e, "socio", "bora", "A1", "2019-01-01")
    with pytest.raises(ValueError, match="posterior"):
        pa.cerrar_vinculo(conn, v, "2019-01-01")
    pa.cerrar_vinculo(conn, v, "2020-01-01")
    with pytest.raises(ValueError, match="cerrado"):
        pa.cerrar_vinculo(conn, v, "2021-01-01")
    with pytest.raises(ValueError, match="no existe"):
        pa.cerrar_vinculo(conn, 9999999, "2021-01-01")


def test_el_cambio_de_tenencia_son_dos_periodos(conn, e, ana):
    p = pa.parte_de_persona(conn, ana)
    v = pa.abrir_vinculo(conn, p, e, "socio", "bora", "A1", "2019-01-01", cuotas=60)
    pa.cerrar_vinculo(conn, v, "2021-05-05", "A2")
    pa.abrir_vinculo(conn, p, e, "socio", "bora", "A2", "2021-05-05", cuotas=40)
    antes, despues = (pa.vinculos_a_fecha(conn, e, f)[0]["cuotas"] for f in ("2021-05-04", "2021-05-05"))
    assert (float(antes), float(despues)) == (60, 40)


def test_una_empresa_puede_ser_socia_de_otra_y_aparece_con_su_razon_social(conn, e, ana):
    socia = _empresa(conn, "30777777770")
    pa.abrir_vinculo(conn, pa.parte_de_empresa(conn, socia), e, "socio", "bora", "A1", "2019-01-01", porcentaje=40)
    pa.abrir_vinculo(conn, pa.parte_de_persona(conn, ana), e, "socio", "bora", "A1", "2019-01-01", porcentaje=60)
    v = pa.vinculos_a_fecha(conn, e, "2020-01-01", "socio")
    assert sorted((x["tipo"], x["nombre"]) for x in v) == [("fisica", "Ana Sintetica"), ("juridica", "EMPRESA 30777777770")]


def test_vinculos_a_fecha_antes_de_empezar_no_trae_nada_y_el_rol_filtra(conn, e, ana):
    p = pa.parte_de_persona(conn, ana)
    pa.abrir_vinculo(conn, p, e, "socio", "bora", "A1", "2020-01-01")
    pa.abrir_vinculo(conn, p, e, "gerente", "bora", "A1", "2020-01-01")
    assert pa.vinculos_a_fecha(conn, e, "2019-12-31") == []
    assert [v["rol"] for v in pa.vinculos_a_fecha(conn, e, "2020-01-01", "gerente")] == ["gerente"]


@pytest.mark.parametrize("v", [
    {"desde": "2020-01-01", "hasta": "2020-01-01"}, {"desde": "2020-01-01", "hasta": "2019-01-01"},
    {"rol": ""}, {"cuotas": -1}, {"porcentaje": 101}, {"tipo_fuente": "inventada"},
    {"fuente_cierre_ref": "A2"},                                                        # fuente de cierre sin cierre
])
def test_restricciones_de_vinculos(conn, e, ana, v):
    cols = {"parte_id": pa.parte_de_persona(conn, ana), "empresa_id": e, "rol": "socio", "tipo_fuente": "bora", "fuente_ref": "A1", "desde": "2020-01-01", **v}
    with pytest.raises(IntegrityError):
        with conn.begin_nested():
            conn.execute(text(f"insert into vinculos ({', '.join(cols)}) values ({', '.join(':' + k for k in cols)})"), cols)
