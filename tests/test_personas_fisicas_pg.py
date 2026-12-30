"""Personas físicas (migración 0009 y nucleo.personas). Datos sintéticos."""
import uuid

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from bora_empresas.db import NUCLEO, alembic_config, crear_engine
from bora_empresas.nucleo import personas as p
from bora_empresas.nucleo.personas import IdentidadContradictoria

pytestmark = pytest.mark.pg

CUIT_ANA = "20111111112"        # DNI 11111111
CUIT_LUIS = "20222222223"       # DNI 22222222 (verificador válido)


def _empresa(conn, cuit="30999999980"):
    return conn.execute(text("insert into empresas (cuit, razon_social, origen) values (:c, 'X SA', 'alta_manual') returning empresa_id"), {"c": cuit}).scalar_one()


# ------------------------------------------------------------------ obtener_o_crear
def test_con_dni_la_persona_es_global_y_se_reconoce_desde_otra_empresa(conn):
    a = p.obtener_o_crear(conn, "Ana Sintetica", dni=11111111)
    b = p.obtener_o_crear(conn, "ANA SINTETICA PEREZ", dni="11.111.111")
    assert a == b
    fila = conn.execute(text("select identidad, empresa_local_id, nombre, dni_original from personas_fisicas where persona_id = :i"), {"i": a}).one()
    assert fila == ("documento", None, "Ana Sintetica", 11111111)             # manda el primer nombre


def test_el_cuit_trae_el_dni_y_ambos_apuntan_a_la_misma_persona(conn):
    por_cuit = p.obtener_o_crear(conn, "Ana", cuit=CUIT_ANA)
    por_dni = p.obtener_o_crear(conn, "Ana", dni=11111111)
    assert por_cuit == por_dni
    assert conn.execute(text("select dni, cuit from personas_fisicas where persona_id = :i"), {"i": por_cuit}).one() == (11111111, CUIT_ANA)


def test_se_completa_el_cuit_a_una_persona_que_solo_tenia_dni(conn):
    a = p.obtener_o_crear(conn, "Ana", dni=11111111)
    assert conn.execute(text("select cuit from personas_fisicas where persona_id = :i"), {"i": a}).scalar_one() is None
    assert p.obtener_o_crear(conn, "Ana", cuit=CUIT_ANA) == a
    assert conn.execute(text("select cuit, cuit_original from personas_fisicas where persona_id = :i"), {"i": a}).one() == (CUIT_ANA, CUIT_ANA)


def test_dni_y_cuit_de_personas_distintas_es_una_contradiccion(conn):
    p.obtener_o_crear(conn, "Ana", dni=11111111)
    p.obtener_o_crear(conn, "Sociedad", cuit="30999999987")                      # CUIT jurídico: no trae DNI
    with pytest.raises(IdentidadContradictoria):
        p.obtener_o_crear(conn, "Ana", dni=11111111, cuit="30999999987")


def test_sin_documento_es_local_a_la_empresa_y_no_se_une_entre_empresas(conn):
    e1, e2 = _empresa(conn), _empresa(conn, "30777777770")
    a1 = p.obtener_o_crear(conn, "Juan Pérez", empresa_id=e1)
    assert p.obtener_o_crear(conn, "Juan Pérez", empresa_id=e1) == a1
    a2 = p.obtener_o_crear(conn, "Juan Pérez", empresa_id=e2)
    assert a2 != a1
    assert conn.execute(text("select identidad, empresa_local_id from personas_fisicas where persona_id = :i"), {"i": a1}).one() == ("local", e1)


def test_sin_documento_y_sin_empresa_se_rechaza(conn):
    with pytest.raises(ValueError, match="empresa"):
        p.obtener_o_crear(conn, "Juan Pérez")


@pytest.mark.parametrize("kw,msg", [({"dni": 12}, "DNI"), ({"cuit": "20111111115"}, "CUIT"), ({"dni": 22222222, "cuit": CUIT_ANA}, "coincide")])
def test_datos_invalidos_se_rechazan_como_al_corregir(conn, kw, msg):
    from bora_empresas.correcciones import CorreccionInvalida
    with pytest.raises(CorreccionInvalida, match=msg):
        p.obtener_o_crear(conn, "Ana", **kw)


# ------------------------------------------------------------------ restricciones de la tabla
def _insertar(conn, **v):
    cols = {"nombre": "X", "nombre_original": "X", "identidad": "documento", **v}
    with conn.begin_nested():
        conn.execute(text(f"insert into personas_fisicas ({', '.join(cols)}) values ({', '.join(':' + k for k in cols)})"), cols)


def test_dni_y_cuit_son_unicos_cuando_existen(conn):
    _insertar(conn, dni=11111111)
    _insertar(conn, dni=22222222)
    with pytest.raises(IntegrityError):
        _insertar(conn, dni=11111111)
    _insertar(conn, cuit=CUIT_ANA)
    with pytest.raises(IntegrityError):
        _insertar(conn, cuit=CUIT_ANA)


@pytest.mark.parametrize("v", [
    {"identidad": "documento"},                                    # documento sin DNI ni CUIT
    {"identidad": "local"},                                        # local sin empresa
    {"identidad": "otra", "dni": 11111111},
    {"dni": 0}, {"cuit": "123"},
    {"corregido_por": "ana"},                                      # corregida sin fecha
])
def test_restricciones_de_la_tabla(conn, v):
    with pytest.raises(IntegrityError):
        _insertar(conn, **v)


def test_local_con_documento_se_rechaza_y_borrar_la_empresa_borra_sus_locales(conn):
    e = _empresa(conn)
    with pytest.raises(IntegrityError):
        _insertar(conn, identidad="local", empresa_local_id=e, dni=11111111)
    p.obtener_o_crear(conn, "Juan Pérez", empresa_id=e)
    conn.execute(text("delete from empresas where empresa_id = :e"), {"e": e})
    assert conn.execute(text("select count(*) from personas_fisicas")).scalar_one() == 0


# ------------------------------------------------------------------ backfill desde `persona`
def test_el_backfill_une_por_documento_deja_locales_y_mapea_persona(pg_dsn):
    """Migra a 0008, carga `persona` con datos sintéticos y sube a 0009."""
    schema = f"test_{uuid.uuid4().hex[:10]}"
    auth = f"{schema}_auth"
    engine = crear_engine(pg_dsn)
    cfg = alembic_config(pg_dsn, schema, auth)
    try:
        command.upgrade(cfg, "0008")
        with engine.begin() as c:
            c.execute(text(f'set local search_path to "{schema}"'))
            e1 = c.execute(text("insert into empresa (cuit, razon_social, origen) values ('30999999980', 'A SA', 'alta_manual') returning empresa_id")).scalar_one()
            e2 = c.execute(text("insert into empresa (cuit, razon_social, origen) values ('30777777770', 'B SA', 'alta_manual') returning empresa_id")).scalar_one()
            filas = [
                # (empresa, nombre, dni, cuit, corregido_por)
                (e1, "Ana Sintetica", 11111111, None, None),
                (e2, "Ana S. Sintetica", None, 20111111112, None),            # mismo DNI vía CUIT: se une con la anterior
                (e1, "Luis Sintetico", 22222222, 20222222223, None),
                (e2, "Luis S.", 22222222, None, "ana.prueba"),                 # corregida: manda esta
                (e1, "Juan Pérez", None, None, None),                          # sin documento: local a e1
                (e2, "Juan Pérez", None, None, None),                          # sin documento: local a e2 (otra persona)
                (e1, "Sociedad Cargada Como Persona", None, 30999999980, None),  # CUIT jurídico sin DNI: global por CUIT
                (e2, "Cuit Roto", 33333333, 123, None),                        # CUIT que no tiene 11 dígitos: se descarta
            ]
            for emp, nom, dni, cuit, corr in filas:
                c.execute(text("insert into persona (empresa_id, nombre, dni, cuit, nombre_original, dni_original, cuit_original, corregido_por, corregido_en) "
                               "values (:e, :n, :d, :c, :n, :d, :c, :u, case when cast(:u as text) is null then null else now() end)"),
                          {"e": emp, "n": nom, "d": dni, "c": cuit, "u": corr})
        command.upgrade(cfg, "0009")
        pers = f"{schema}_personas"
        with engine.connect() as c:
            c.execute(text(f'set search_path to "{schema}", "{pers}"'))
            pf = {r.nombre: r for r in c.execute(text("select * from personas_fisicas order by persona_id")).mappings()}
            assert c.execute(text("select count(*) from personas_fisicas")).scalar_one() == 6 and c.execute(text("select count(*) from personas_fisicas where identidad = 'local'")).scalar_one() == 2
            assert pf["Ana Sintetica"]["dni"] == 11111111 and pf["Ana Sintetica"]["cuit"] == "20111111112" and "Ana S. Sintetica" not in pf
            luis = pf["Luis S."]
            assert luis["dni"] == 22222222 and luis["corregido_por"] == "ana.prueba" and "Luis Sintetico" not in pf     # manda la corregida
            assert pf["Sociedad Cargada Como Persona"]["dni"] is None and pf["Sociedad Cargada Como Persona"]["cuit"] == "30999999980"
            roto = pf["Cuit Roto"]
            assert roto["dni"] == 33333333 and roto["cuit"] is None
            # todas las filas de `persona` quedan mapeadas, y las que se unieron apuntan a la misma persona física
            mapa = c.execute(text("select nombre, persona_fisica_id from persona")).all()
            assert all(m[1] is not None for m in mapa) and len({m[1] for m in mapa}) == 6
            ids = {n: i for n, i in mapa}
            assert ids["Ana Sintetica"] == ids["Ana S. Sintetica"] and ids["Luis Sintetico"] == ids["Luis S."]
            locales = [r for r in c.execute(text("select empresa_local_id from personas_fisicas where identidad = 'local'")).scalars()]
            assert sorted(locales) == sorted([e1, e2])
        command.downgrade(cfg, "0008")
        with engine.connect() as c:
            assert "personas_fisicas" not in [r[0] for r in c.execute(text(f"select table_name from information_schema.tables where table_schema = '{schema}_personas'"))]
            assert "persona_fisica_id" not in [r[0] for r in c.execute(text(f"select column_name from information_schema.columns where table_schema = '{schema}' and table_name = 'persona'"))]
    finally:
        with engine.begin() as c:
            for extra in ("", "_auth", *(f"_{n}" for n in NUCLEO)):
                c.execute(text(f'DROP SCHEMA IF EXISTS "{schema}{extra}" CASCADE'))
        engine.dispose()
