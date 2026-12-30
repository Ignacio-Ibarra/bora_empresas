"""Empresas con nombres y atributos con vigencia (migración 0010 y nucleo.empresas). Datos sintéticos."""
import json
import uuid
from datetime import date

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from bora_empresas.db import NUCLEO, alembic_config, crear_engine
from bora_empresas.nucleo import empresas as n
from bora_empresas.nucleo.empresas import PeriodoSuperpuesto

pytestmark = pytest.mark.pg


@pytest.fixture
def e(conn):
    return conn.execute(text("insert into empresas (cuit, razon_social, origen) values ('30999999980', 'X SA', 'alta_manual') returning empresa_id")).scalar_one()


def test_normalizar_razon_social():
    assert n.normalizar_razon_social("  Vision   en Red s.r.l. ") == "VISION EN RED S.R.L."
    assert n.normalizar_razon_social(None) == ""


def test_la_misma_razon_social_escrita_distinto_es_una_sola_fila(conn):
    a = n.razon_social_id(conn, "Vision en Red SRL")
    assert n.razon_social_id(conn, "  VISION EN  RED srl ") == a
    assert n.razon_social_id(conn, "Otra SA") != a
    with pytest.raises(ValueError):
        n.razon_social_id(conn, "  ")


# ------------------------------------------------------------------ nombres
def test_un_nombre_nuevo_cierra_el_anterior_y_el_nombre_a_fecha_es_el_de_esa_epoca(conn, e):
    n.poner_nombre(conn, e, "VISION EN RED S.R.L.", "bora", "A1", "2019-03-26")
    n.poner_nombre(conn, e, "TLS MANTENIMIENTO S.R.L.", "bora", "A2", date(2024, 8, 29))
    assert n.razon_social_a_fecha(conn, e, "2019-03-25") is None                      # antes de existir
    assert n.razon_social_a_fecha(conn, e, "2019-12-31") == "VISION EN RED S.R.L."
    assert n.razon_social_a_fecha(conn, e, "2024-08-28") == "VISION EN RED S.R.L."
    assert n.razon_social_a_fecha(conn, e, "2024-08-29") == "TLS MANTENIMIENTO S.R.L."  # hasta es exclusivo
    assert n.razon_social_a_fecha(conn, e, "2030-01-01") == "TLS MANTENIMIENTO S.R.L."
    assert conn.execute(text("select count(*) from empresas_nombres where empresa_id = :e and hasta is null"), {"e": e}).scalar_one() == 1


def test_repetir_el_nombre_vigente_no_hace_nada(conn, e):
    a = n.poner_nombre(conn, e, "A SA", "bora", "A1", "2020-01-01")
    assert n.poner_nombre(conn, e, "a  sa", "rns", "x", "2022-01-01") == a
    assert conn.execute(text("select count(*) from empresas_nombres")).scalar_one() == 1


def test_una_empresa_puede_volver_a_un_nombre_anterior(conn, e):
    n.poner_nombre(conn, e, "A SA", "bora", "A1", "2020-01-01")
    n.poner_nombre(conn, e, "B SA", "bora", "A2", "2021-01-01")
    n.poner_nombre(conn, e, "A SA", "bora", "A3", "2022-01-01")
    assert [n.razon_social_a_fecha(conn, e, f) for f in ("2020-06-01", "2021-06-01", "2022-06-01")] == ["A SA", "B SA", "A SA"]
    assert conn.execute(text("select count(*) from empresas_nombres")).scalar_one() == 3
    assert conn.execute(text("select count(*) from razones_sociales")).scalar_one() == 2         # el texto se comparte


def test_un_nombre_que_empieza_antes_que_el_vigente_se_rechaza(conn, e):
    n.poner_nombre(conn, e, "A SA", "bora", "A1", "2020-01-01")
    with pytest.raises(PeriodoSuperpuesto):
        n.poner_nombre(conn, e, "B SA", "bora", "A2", "2019-01-01")


def test_un_periodo_cerrado_de_historia_no_puede_superponerse(conn, e):
    n.poner_nombre(conn, e, "A SA", "bora", "A1", "2019-01-01", "2020-01-01")
    n.poner_nombre(conn, e, "B SA", "bora", "A2", "2020-01-01")
    with pytest.raises(PeriodoSuperpuesto):
        n.poner_nombre(conn, e, "C SA", "bora", "A3", "2019-06-01", "2019-09-01")


def test_la_base_rechaza_dos_nombres_vigentes_y_periodos_invalidos(conn, e):
    rid = n.razon_social_id(conn, "A SA")
    def ins(desde, hasta, fuente="bora"):
        with conn.begin_nested():
            conn.execute(text("insert into empresas_nombres (empresa_id, razon_social_id, tipo_fuente, fuente_ref, desde, hasta) values (:e, :r, :t, 'x', :d, :h)"),
                         {"e": e, "r": rid, "t": fuente, "d": desde, "h": hasta})
    ins("2020-01-01", None)
    for args in [("2021-01-01", None), ("2019-01-01", "2019-01-01"), ("2018-01-01", "2017-01-01")]:
        with pytest.raises(IntegrityError):
            ins(*args)
    with pytest.raises(IntegrityError):
        ins("2010-01-01", "2011-01-01", fuente="inventada")                                   # tipo_fuente tiene que existir


def test_borrar_la_empresa_borra_sus_nombres_y_atributos(conn, e):
    n.poner_nombre(conn, e, "A SA", "bora", "A1", "2020-01-01")
    n.poner_atributo(conn, e, "capital", {"monto": 100}, "bora", "A1", "2020-01-01")
    conn.execute(text("delete from empresas where empresa_id = :e"), {"e": e})
    assert conn.execute(text("select (select count(*) from empresas_nombres) + (select count(*) from empresas_atributos)")).scalar_one() == 0


# ------------------------------------------------------------------ atributos
def test_los_atributos_tienen_vigencia_propia_por_nombre_de_atributo(conn, e):
    n.poner_atributo(conn, e, "objeto", "Venta de zapatos.", "bora", "A1", "2020-03-01")
    n.poner_atributo(conn, e, "capital", {"monto": 100000, "moneda": "ARS"}, "bora", "A1", "2020-03-01")
    n.poner_atributo(conn, e, "objeto", "Venta de zapatos y carteras.", "bora", "A2", "2021-05-05")
    assert n.atributos_a_fecha(conn, e, "2020-12-31") == {"objeto": "Venta de zapatos.", "capital": {"monto": 100000, "moneda": "ARS"}}
    assert n.atributos_a_fecha(conn, e, "2021-05-05")["objeto"] == "Venta de zapatos y carteras."
    assert n.atributos_a_fecha(conn, e, "2021-05-05")["capital"] == {"monto": 100000, "moneda": "ARS"}   # el capital no cambió
    assert n.atributos_a_fecha(conn, e, "2019-01-01") == {}


def test_un_atributo_igual_no_se_repite_y_uno_anterior_al_vigente_se_rechaza(conn, e):
    a = n.poner_atributo(conn, e, "plazo", 99, "bora", "A1", "2020-01-01")
    assert n.poner_atributo(conn, e, "plazo", 99, "bora", "A9", "2022-01-01") == a
    with pytest.raises(PeriodoSuperpuesto):
        n.poner_atributo(conn, e, "plazo", 50, "bora", "A2", "2019-01-01")


# ------------------------------------------------------------------ migración
def test_el_backfill_renombra_la_tabla_trae_la_fecha_y_el_nombre_actual(pg_dsn):
    """Migra a 0009, carga empresas sintéticas y sube a 0010."""
    schema = f"test_{uuid.uuid4().hex[:10]}"
    engine = crear_engine(pg_dsn)
    cfg = alembic_config(pg_dsn, schema, f"{schema}_auth")
    try:
        command.upgrade(cfg, "0009")
        with engine.begin() as c:
            c.execute(text(f'set local search_path to "{schema}"'))
            ids = {}
            for cuit, razon in [("30999999980", "Vision  en Red SRL"), ("30777777770", "VISION EN RED SRL"), ("30555555550", None)]:
                ids[cuit] = c.execute(text("insert into empresa (cuit, razon_social, origen, alta_en) values (:c, :r, 'alta_manual', '2026-12-01') returning empresa_id"),
                                      {"c": cuit, "r": razon}).scalar_one()
            c.execute(text("insert into ficha_vigente (empresa_id, avisos_usados, avisos_total, ficha) values (:e, 1, 1, cast(:f as jsonb))"),
                      {"e": ids["30999999980"], "f": json.dumps({"fecha_constitucion": "2019-03-26"})})
            c.execute(text("insert into ficha_vigente (empresa_id, avisos_usados, avisos_total, ficha) values (:e, 1, 1, cast(:f as jsonb))"),
                      {"e": ids["30777777770"], "f": json.dumps({"fecha_constitucion": "no es fecha"})})
        command.upgrade(cfg, "0010")
        with engine.connect() as c:
            c.execute(text(f'set search_path to "{schema}"'))
            assert "empresa" not in [r[0] for r in c.execute(text(f"select table_name from information_schema.tables where table_schema = '{schema}'"))]
            fechas = dict(c.execute(text("select cuit, fecha_constitucion from empresas")).all())
            assert fechas == {"30999999980": date(2019, 3, 26), "30777777770": None, "30555555550": None}
            nombres = c.execute(text("select e.cuit, r.razon_social, n.desde, n.hasta, n.tipo_fuente, n.fuente_ref from empresas_nombres n "
                                     "join empresas e using (empresa_id) join razones_sociales r using (razon_social_id) order by e.cuit")).all()
            assert [(x[0], x[2]) for x in nombres] == [("30777777770", date(2026, 12, 1)), ("30999999980", date(2019, 3, 26))]  # sin nombre: sin fila
            assert all(x[3] is None and x[4] == "bora" and x[5] == "migracion 0010" for x in nombres)
            assert c.execute(text("select count(*) from razones_sociales")).scalar_one() == 1       # los dos nombres normalizan igual: una sola
        command.downgrade(cfg, "0009")
        with engine.connect() as c:
            tablas = [r[0] for r in c.execute(text(f"select table_name from information_schema.tables where table_schema = '{schema}'"))]
            assert "empresa" in tablas and "empresas" not in tablas and "empresas_nombres" not in tablas
            assert c.execute(text(f'select count(*) from "{schema}".empresa')).scalar_one() == 3
    finally:
        with engine.begin() as c:
            for extra in ("", "_auth", *(f"_{x}" for x in NUCLEO)):
                c.execute(text(f'DROP SCHEMA IF EXISTS "{schema}{extra}" CASCADE'))
        engine.dispose()
