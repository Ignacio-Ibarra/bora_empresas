"""persona, evento y ficha_vigente contra la base PostgreSQL de pruebas. Datos sintéticos."""

import json

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

pytestmark = pytest.mark.pg


def _empresa(conn, cuit="30700000018"):
    return conn.execute(
        text("insert into empresas (cuit, razon_social, origen) values (:c, 'EMPRESA SINTETICA SA', 'alta_manual') returning empresa_id"),
        {"c": cuit},
    ).scalar_one()


def _aviso(conn, empresa_id, aviso="A1"):
    conn.execute(
        text("insert into empresa_aviso (aviso_id_bora, empresa_id, tipo, estado) values (:a, :e, 'constitucion', 'ok')"),
        {"a": aviso, "e": empresa_id},
    )
    return aviso


def _evento(conn, empresa_id, aviso, ordinal=0, **extra):
    datos = json.dumps({"op": "designar", "persona": 1, "cargo": "gerente"})
    campos = {"e": empresa_id, "a": aviso, "o": ordinal, "d": datos, **extra}
    return conn.execute(
        text(
            "insert into evento (empresa_id, aviso_id_bora, ordinal, orden, clase, hash_origen, datos_original, datos) "
            "values (:e, :a, :o, :o, 'designar', 'abc123', cast(:d as jsonb), cast(:d as jsonb)) returning evento_id"
        ),
        campos,
    ).scalar_one()


def test_las_tablas_existen(pg_engine, pg_schema):
    assert {"persona", "evento", "ficha_vigente"} <= set(inspect(pg_engine).get_table_names(schema=pg_schema))


# ------------------------------------------------------------------ persona
def test_persona_con_valores_por_defecto(conn):
    e = _empresa(conn)
    conn.execute(text("insert into persona (empresa_id, nombre, dni, nombre_original) values (:e, 'Ana Sintetica', 11111111, 'Ana Sintetica')"), {"e": e})
    fila = conn.execute(text("select nombre, dni, cuit, ambigua from persona")).one()
    assert tuple(fila) == ("Ana Sintetica", 11111111, None, False)


def test_persona_guarda_un_cuit_de_11_digitos(conn):
    e = _empresa(conn)
    conn.execute(text("insert into persona (empresa_id, nombre, cuit, nombre_original) values (:e, 'Ana Sintetica', 27111111116, 'Ana Sintetica')"), {"e": e})
    assert conn.execute(text("select cuit from persona")).scalar_one() == 27111111116


def test_persona_necesita_una_empresa_existente(conn):
    with pytest.raises(IntegrityError):
        conn.execute(text("insert into persona (empresa_id, nombre, nombre_original) values (999999, 'Nadie', 'Nadie')"))


# ------------------------------------------------------------------ evento
def test_evento_guarda_jsonb_y_nace_sin_correccion(conn):
    e = _empresa(conn)
    a = _aviso(conn, e)
    _evento(conn, e, a)
    fila = conn.execute(text("select datos, datos_original, corregido_por, descartado from evento")).one()
    assert fila.datos == {"op": "designar", "persona": 1, "cargo": "gerente"}
    assert fila.datos == fila.datos_original
    assert fila.corregido_por is None
    assert fila.descartado is False


def test_el_mismo_ordinal_de_un_aviso_no_se_repite(conn):
    e = _empresa(conn)
    a = _aviso(conn, e)
    _evento(conn, e, a, ordinal=0)
    with pytest.raises(IntegrityError):
        _evento(conn, e, a, ordinal=0)


def test_un_aviso_puede_tener_varios_eventos(conn):
    e = _empresa(conn)
    a = _aviso(conn, e)
    for i in range(3):
        _evento(conn, e, a, ordinal=i)
    assert conn.execute(text("select count(*) from evento")).scalar_one() == 3


def test_el_evento_cita_un_aviso_existente(conn):
    e = _empresa(conn)
    with pytest.raises(IntegrityError):
        _evento(conn, e, "A_QUE_NO_EXISTE")


def test_una_correccion_lleva_usuario_y_fecha_juntos(conn):
    e = _empresa(conn)
    a = _aviso(conn, e)
    ev = _evento(conn, e, a)
    with pytest.raises(IntegrityError):
        conn.execute(text("update evento set corregido_por = 'usuario.prueba' where evento_id = :i"), {"i": ev})


def test_una_correccion_completa_se_guarda(conn):
    e = _empresa(conn)
    a = _aviso(conn, e)
    ev = _evento(conn, e, a)
    conn.execute(
        text(
            "update evento set datos = cast(:d as jsonb), corregido_por = 'usuario.prueba', corregido_en = now() "
            "where evento_id = :i"
        ),
        {"d": json.dumps({"op": "designar", "persona": 1, "cargo": "presidente"}), "i": ev},
    )
    fila = conn.execute(text("select datos, datos_original, corregido_por from evento")).one()
    assert fila.datos["cargo"] == "presidente"
    assert fila.datos_original["cargo"] == "gerente"          # el original no se pierde
    assert fila.corregido_por == "usuario.prueba"


def test_la_fecha_efectiva_es_opcional(conn):
    e = _empresa(conn)
    a = _aviso(conn, e)
    ev = _evento(conn, e, a)
    assert conn.execute(text("select fecha_efectiva from evento where evento_id = :i"), {"i": ev}).scalar_one() is None


# ------------------------------------------------------------------ ficha_vigente
def _ficha(conn, empresa_id, usados=2, total=3):
    conn.execute(
        text(
            "insert into ficha_vigente (empresa_id, avisos_usados, avisos_total, ficha) "
            "values (:e, :u, :t, cast(:f as jsonb))"
        ),
        {"e": empresa_id, "u": usados, "t": total, "f": json.dumps({"datos": {"sede": {"valor": "Calle Falsa 123"}}})},
    )


def test_ficha_vigente_se_guarda_con_valores_por_defecto(conn):
    e = _empresa(conn)
    _ficha(conn, e)
    fila = conn.execute(text("select avisos_usados, avisos_total, advertencias, calculada_en, ficha from ficha_vigente")).one()
    assert (fila.avisos_usados, fila.avisos_total) == (2, 3)
    assert fila.advertencias == []
    assert fila.calculada_en is not None
    assert fila.ficha["datos"]["sede"]["valor"] == "Calle Falsa 123"


def test_ficha_no_usa_mas_avisos_de_los_que_hay(conn):
    e = _empresa(conn)
    with pytest.raises(IntegrityError):
        _ficha(conn, e, usados=4, total=3)


def test_una_sola_ficha_por_empresa(conn):
    e = _empresa(conn)
    _ficha(conn, e)
    with pytest.raises(IntegrityError):
        _ficha(conn, e)


def test_las_advertencias_se_guardan_como_lista(conn):
    e = _empresa(conn)
    conn.execute(
        text(
            "insert into ficha_vigente (empresa_id, avisos_usados, avisos_total, ficha, advertencias) "
            "values (:e, 1, 1, '{}'::jsonb, :adv)"
        ),
        {"e": e, "adv": ["A1: constitución republicada", "A2: cesión sin cantidad"]},
    )
    adv = conn.execute(text("select advertencias from ficha_vigente")).scalar_one()
    assert adv == ["A1: constitución republicada", "A2: cesión sin cantidad"]
