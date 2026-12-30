"""Proyección de los eventos a nombres, vínculos y atributos con vigencia (paso 6). Datos sintéticos."""
from datetime import date

import pytest
from consolidacion.reductor import Registro
from sqlalchemy import text

from bora_empresas import estado as estado_mod
from bora_empresas.consolidar_empresa import AvisoParseado, consolidar_y_guardar
from bora_empresas.nucleo import partes, personas, proyeccion

PERSONAS = {1: {"name": "Ana Prueba"}, 2: {"name": "Beto Prueba"}, 3: {"name": "Carla Prueba"}}


def _registro(*ops):
    r = Registro(personas={k: dict(v) for k, v in PERSONAS.items()})
    for op in ops:
        r.agregar(dict(op))
    return r


def _periodos(registro):
    return proyeccion.periodos_desde_estados(proyeccion.estados_por_fecha(registro), registro.ops)


def _op(op, aviso, fecha, acto=True, **campos):
    d = {"op": op, "aviso": aviso, "fecha_efectiva": fecha, **campos}
    if acto:
        d["fecha_acto"] = fecha
    return d


def _por_clave(periodos):
    return {(p.clave, p.desde): p for p in periodos}


# --- función pura ---------------------------------------------------------------------------------------------

def test_un_socio_y_un_cargo_abren_y_el_cese_cierra_el_cargo():
    r = _registro(
        _op("constituir", "A1", "2020-03-01"),
        _op("suscribir", "A1", "2020-03-01", persona=1, cantidad=60),
        _op("designar", "A1", "2020-03-01", persona=1, cargo="gerente", caracter="titular"),
        _op("cesar", "A2", "2021-05-05", persona=1, cargo="gerente"),
    )
    p = _por_clave(_periodos(r).vinculos)
    socio, cargo = p[((1, "socio"), "2020-03-01")], p[((1, "gerente"), "2020-03-01")]
    assert socio.hasta is None and socio.valor["cuotas"] == 60
    assert cargo.hasta == "2021-05-05" and cargo.aviso == "A1" and cargo.aviso_cierre == "A2"


def test_cambiar_la_tenencia_cierra_y_abre_y_quedar_en_cero_cierra():
    r = _registro(
        _op("constituir", "A1", "2020-03-01"),
        _op("suscribir", "A1", "2020-03-01", persona=1, cantidad=60),
        _op("suscribir", "A1", "2020-03-01", persona=2, cantidad=40),
        _op("ceder", "A2", "2021-05-05", de=2, a=1, cantidad=10),
        _op("ceder", "A3", "2022-01-10", de=2, a=3, cantidad=30),
    )
    v = _periodos(r).vinculos
    por_persona = {pid: [(p.valor["cuotas"], p.desde, p.hasta) for p in v if p.clave == (pid, "socio")] for pid in (1, 2, 3)}
    assert por_persona[1] == [(60, "2020-03-01", "2021-05-05"), (70, "2021-05-05", None)]
    assert por_persona[2] == [(40, "2020-03-01", "2021-05-05"), (30, "2021-05-05", "2022-01-10")]
    assert por_persona[3] == [(30, "2022-01-10", None)]


def test_un_cargo_designado_de_nuevo_no_abre_otro_periodo():
    r = _registro(
        _op("constituir", "A1", "2020-03-01"),
        _op("designar", "A1", "2020-03-01", persona=1, cargo="gerente", caracter="titular"),
        _op("designar", "A2", "2021-05-05", persona=1, cargo="gerente", caracter="titular"),     # el mismo acto, repetido por otro aviso
    )
    gerentes = [p for p in _periodos(r).vinculos if p.clave == (1, "gerente")]
    assert len(gerentes) == 1 and gerentes[0].hasta is None and gerentes[0].aviso == "A1"


def test_cambiar_el_caracter_cierra_y_abre():
    r = _registro(
        _op("constituir", "A1", "2020-03-01"),
        _op("designar", "A1", "2020-03-01", persona=1, cargo="director", caracter="suplente"),
        _op("designar", "A2", "2022-02-02", persona=1, cargo="director", caracter="titular"),
    )
    directores = [(p.desde, p.hasta, p.valor["detalle"]["caracter"]) for p in _periodos(r).vinculos if p.clave == (1, "director")]
    assert directores == [("2020-03-01", "2022-02-02", "suplente"), ("2022-02-02", None, "titular")]


def test_el_directorio_nuevo_cierra_a_los_que_no_renueva():
    r = _registro(
        _op("constituir", "A1", "2020-03-01"),
        _op("designar", "A1", "2020-03-01", persona=1, cargo="presidente"),
        _op("designar", "A1", "2020-03-01", persona=2, cargo="director titular"),
        _op("cerrar_directorio", "A2", "2022-04-04"),
        _op("designar", "A2", "2022-04-04", persona=3, cargo="presidente"),
    )
    cierres = {p.clave: (p.hasta, p.aviso_cierre) for p in _periodos(r).vinculos if p.hasta}
    assert cierres == {(1, "presidente"): ("2022-04-04", "A2"), (2, "director titular"): ("2022-04-04", "A2")}


def test_la_composicion_declarada_cierra_a_quien_deja_de_figurar():
    r = _registro(
        _op("constituir", "A1", "2020-03-01"),
        _op("suscribir", "A1", "2020-03-01", persona=1, cantidad=50),
        _op("suscribir", "A1", "2020-03-01", persona=2, cantidad=50),
        _op("foto_titulares", "A2", "2023-06-06", titulares=[{"persona": 1, "cantidad": 100}]),
    )
    v = {(p.clave[0], p.desde): p for p in _periodos(r).vinculos}
    assert v[(2, "2020-03-01")].hasta == "2023-06-06" and v[(2, "2020-03-01")].aviso_cierre == "A2"
    assert v[(1, "2023-06-06")].valor["cuotas"] == 100 and v[(1, "2023-06-06")].valor["detalle"] == {"declarada": True}


def test_un_acto_sin_fecha_queda_marcado_como_aproximado():
    r = _registro(
        _op("constituir", "A1", "2020-03-01"),
        _op("designar", "A1", "2020-03-01", persona=1, cargo="gerente"),
        _op("designar", "A2", "2021-09-09", acto=False, persona=2, cargo="gerente"),             # sin fecha_acto: se usó la de publicación
    )
    p = {x.clave: x for x in _periodos(r).vinculos}
    assert p[(1, "gerente")].aproximada is False and p[(2, "gerente")].aproximada is True


def test_cargo_vacio_o_socio_va_como_sin_cargo_y_la_cantidad_negativa_no_se_guarda():
    r = _registro(
        _op("constituir", "A1", "2020-03-01"),
        _op("designar", "A1", "2020-03-01", persona=1, cargo="socio"),
        _op("suscribir", "A1", "2020-03-01", persona=2, cantidad=10),
        _op("ceder", "A2", "2021-01-01", de=2, a=3, cantidad=25),
    )
    p = {x.clave: x for x in _periodos(r).vinculos}
    assert (1, "sin cargo") in p and (1, "socio") not in p
    socios_2 = [x for x in _periodos(r).vinculos if x.clave == (2, "socio")]
    assert [(x.valor["cuotas"], x.hasta) for x in socios_2][0] == (10, "2021-01-01")
    abierto = [x for x in socios_2 if x.hasta is None]
    assert abierto and abierto[0].valor["cuotas"] is None and abierto[0].valor["detalle"]["cuotas_inconsistentes"] == -15


def test_nombres_el_anterior_cubre_desde_la_constitucion():
    r = _registro(
        _op("constituir", "A1", "2020-03-01"),
        _op("cambiar_denominacion", "A2", "2022-02-02", denominacion="NUEVA SA", denominacion_anterior="VIEJA SA"),
        _op("cambiar_denominacion", "A3", "2024-04-04", denominacion="NUEVISIMA SA"),
    )
    nombres = [(p.valor, p.desde, p.hasta) for p in _periodos(r).nombres]
    assert nombres == [("VIEJA SA", "2020-03-01", "2022-02-02"), ("NUEVA SA", "2022-02-02", "2024-04-04"), ("NUEVISIMA SA", "2024-04-04", None)]


def test_atributos_un_periodo_por_valor_y_la_sede_no_se_proyecta():
    r = _registro(
        _op("constituir", "A1", "2020-03-01", capital={"monto": 100}, objeto="Venta", sede="Calle Uno 1"),
        _op("cambiar_capital", "A2", "2021-01-01", capital={"monto": 200}),
        _op("cambiar_sede", "A3", "2022-01-01", sede="Calle Dos 2"),
    )
    a = [(p.clave[0], p.valor, p.desde, p.hasta) for p in _periodos(r).atributos]
    assert ("capital", {"monto": 100}, "2020-03-01", "2021-01-01") in a and ("capital", {"monto": 200}, "2021-01-01", None) in a
    assert ("objeto", "Venta", "2020-03-01", None) in a
    assert not [x for x in a if x[0] == "sede"]


# --- contra Postgres ------------------------------------------------------------------------------------------

CONST = {
    "nro_aviso_interno": "1000/20", "incorporation_date": "01/03/2020", "company_address": "Calle Uno 100, CABA",
    "corporate_purpose": "Venta de zapatos.", "duration_years": 99, "fiscal_year_close": "31/12",
    "partners": [
        {"type": "individual", "name": "Ana Pérez", "dni": 11111111, "cuotas": 60},
        {"type": "individual", "name": "Luis Gómez", "dni": 22222222, "cuotas": 40},
    ],
    "gerentes": [{"name": "Ana Pérez", "dni": 11111111, "role": "titular"}],
}
MOD = {"nro_aviso_interno": "3000/21", "actos": [{
    "fecha": "2021-05-05",
    "cesiones": [{"cedentes": [{"persona": {"name": "Luis Gómez", "dni": 22222222}, "cantidad": 40}],
                  "cesionarios": [{"persona": {"name": "Pedro Sosa Díaz", "dni": 33333333}}]}]}]}


@pytest.fixture
def empresa(conn):
    return conn.execute(
        text("insert into empresas (cuit, razon_social, origen) values ('30700000018', 'EMPRESA SINTETICA SA', 'alta_manual') returning empresa_id")
    ).scalar_one()


def _avisos(conn, empresa_id):
    for a in ("A1", "A3"):
        conn.execute(text("insert into empresa_aviso (aviso_id_bora, empresa_id, tipo, estado) values (:a, :e, 'constitucion', 'ok')"), {"a": a, "e": empresa_id})
    return [AvisoParseado("A1", "2020-03-02", "constitucion", CONST, "h1"), AvisoParseado("A3", "2021-05-10", "modificacion", MOD, "h3")]


def _vinculos(conn, empresa_id):
    return conn.execute(
        text("select pf.nombre, v.rol, v.cuotas, v.desde, v.hasta, v.fuente_ref, v.fuente_cierre_ref from vinculos v join partes p using (parte_id) "
             "join personas_fisicas pf on pf.persona_id = p.persona_id where v.empresa_id = :e order by pf.nombre, v.rol, v.desde"), {"e": empresa_id}
    ).all()


@pytest.mark.pg
def test_consolidar_llena_vinculos_nombres_y_atributos(conn, empresa):
    r = consolidar_y_guardar(conn, empresa, _avisos(conn, empresa))
    filas = {(f.nombre, f.rol): f for f in _vinculos(conn, empresa)}
    assert filas[("Ana Pérez", "socio")].cuotas == 60 and filas[("Ana Pérez", "socio")].hasta is None
    assert filas[("Ana Pérez", "gerente")].desde == date(2020, 3, 1)
    luis = filas[("Luis Gómez", "socio")]
    assert (luis.cuotas, luis.desde, luis.hasta, luis.fuente_ref, luis.fuente_cierre_ref) == (40, date(2020, 3, 1), date(2021, 5, 5), "A1", "A3")
    assert filas[("Pedro Sosa Díaz", "socio")].cuotas == 40 and filas[("Pedro Sosa Díaz", "socio")].desde == date(2021, 5, 5)
    assert conn.execute(text("select count(*) from empresas_nombres where empresa_id = :e and hasta is null"), {"e": empresa}).scalar_one() == 1
    atributos = {a for (a,) in conn.execute(text("select atributo from empresas_atributos where empresa_id = :e"), {"e": empresa})}
    assert {"objeto", "plazo_anios", "cierre"} <= atributos and "sede" not in atributos
    assert not [w for w in r.advertencias if "persona global" in w]


@pytest.mark.pg
def test_las_personas_nuevas_quedan_atadas_a_su_persona_global(conn, empresa):
    consolidar_y_guardar(conn, empresa, _avisos(conn, empresa))
    sin = conn.execute(text("select count(*) from persona where empresa_id = :e and persona_fisica_id is null"), {"e": empresa}).scalar_one()
    assert sin == 0
    assert conn.execute(text("select count(*) from personas_fisicas where dni in (11111111, 22222222, 33333333)")).scalar_one() == 3


@pytest.mark.pg
def test_correr_dos_veces_da_lo_mismo(conn, empresa):
    avisos = _avisos(conn, empresa)
    consolidar_y_guardar(conn, empresa, avisos)
    antes = _vinculos(conn, empresa)
    cuenta = [conn.execute(text(f"select count(*) from {t} where empresa_id = :e"), {"e": empresa}).scalar_one()
              for t in ("empresas_nombres", "empresas_atributos")]
    consolidar_y_guardar(conn, empresa, avisos)
    assert _vinculos(conn, empresa) == antes
    assert [conn.execute(text(f"select count(*) from {t} where empresa_id = :e"), {"e": empresa}).scalar_one()
            for t in ("empresas_nombres", "empresas_atributos")] == cuenta


@pytest.mark.pg
def test_regenerar_no_toca_las_filas_de_otras_fuentes(conn, empresa):
    avisos = _avisos(conn, empresa)
    consolidar_y_guardar(conn, empresa, avisos)
    otra = personas.obtener_o_crear(conn, "Otra Persona", dni=44444444)
    parte = partes.parte_de_persona(conn, otra)
    partes.abrir_vinculo(conn, parte, empresa, "socio", "rns", "rns-1", "2019-01-01", cuotas=5)
    conn.execute(text("insert into empresas_atributos (empresa_id, atributo, valor, tipo_fuente, fuente_ref, desde) "
                      "values (:e, 'jurisdiccion', '\"CABA\"', 'rns', 'rns-1', '2019-01-01')"), {"e": empresa})
    consolidar_y_guardar(conn, empresa, avisos)
    assert conn.execute(text("select count(*) from vinculos where empresa_id = :e and tipo_fuente = 'rns'"), {"e": empresa}).scalar_one() == 1
    assert conn.execute(text("select count(*) from empresas_atributos where empresa_id = :e and tipo_fuente = 'rns'"), {"e": empresa}).scalar_one() == 1


@pytest.mark.pg
def test_los_socios_a_una_fecha_coinciden_con_los_de_bora_consolidacion(conn, empresa):
    consolidar_y_guardar(conn, empresa, _avisos(conn, empresa))
    for f in ("2020-03-01", "2020-12-31", "2021-05-04", "2021-05-05", "2025-01-01"):
        est = estado_mod.estado_a_fecha(conn, empresa, f)
        esperado = {(est.personas[pid]["name"], s["cantidad"]) for pid, s in est.socios.items()}
        real = {(v["nombre"], int(v["cuotas"])) for v in partes.vinculos_a_fecha(conn, empresa, f, "socio")}
        assert real == esperado, f


@pytest.mark.pg
def test_una_persona_que_no_se_puede_identificar_queda_afuera_con_una_advertencia(conn, empresa):
    personas.obtener_o_crear(conn, "Primera Persona", dni=11111111)
    conn.execute(text("insert into persona (empresa_id, nombre, dni, cuit, nombre_original, ambigua) values (:e, 'Dato Roto', 22222222, 20111111112, 'Dato Roto', false)"),
                 {"e": empresa})                                       # el DNI no es el del CUIT
    conn.execute(text("insert into persona (empresa_id, nombre, dni, nombre_original, ambigua) values (:e, 'Dato Bueno', 33333333, 'Dato Bueno', false)"),
                 {"e": empresa})
    mapa, advertencias = proyeccion._personas_fisicas(conn, empresa)
    assert len(mapa) == 1 and len(advertencias) == 1 and "Dato Roto" in advertencias[0]
    assert conn.execute(text("select count(*) from persona where empresa_id = :e and persona_fisica_id is not null"), {"e": empresa}).scalar_one() == 1
