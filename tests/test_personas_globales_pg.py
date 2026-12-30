"""Corrección de personas globales: corregir y restaurar afectan a todas las empresas donde figura la persona. Datos sintéticos."""
import pytest
from sqlalchemy import text

from bora_empresas.consolidar_empresa import AvisoParseado, consolidar_y_guardar
from bora_empresas.correcciones import CorreccionInvalida
from bora_empresas.nucleo import partes, personas


def _constitucion(socios, fecha="01/03/2020"):
    return {"nro_aviso_interno": "1000/20", "incorporation_date": fecha, "company_address": "Calle Uno 100, CABA",
            "corporate_purpose": "Venta de zapatos.", "duration_years": 99, "fiscal_year_close": "31/12",
            "partners": [{"type": "individual", **s} for s in socios], "gerentes": []}


def _empresa(conn, cuit, aviso, socios):
    e = conn.execute(text("insert into empresas (cuit, razon_social, origen) values (:c, 'EMPRESA SINTETICA', 'alta_manual') returning empresa_id"), {"c": cuit}).scalar_one()
    conn.execute(text("insert into empresa_aviso (aviso_id_bora, empresa_id, tipo, estado) values (:a, :e, 'constitucion', 'ok')"), {"a": aviso, "e": e})
    consolidar_y_guardar(conn, e, [AvisoParseado(aviso, "2020-03-02", "constitucion", _constitucion(socios), f"h-{aviso}")])
    return e


@pytest.fixture
def dos_empresas(conn):
    """Ana (DNI 11111111) está en las dos; Luis solo en la primera; Sin Doc es local de la segunda."""
    a = _empresa(conn, "30700000018", "P1", [{"name": "Ana Pérez", "dni": 11111111, "cuotas": 60}, {"name": "Luis Gómez", "dni": 22222222, "cuotas": 40}])
    b = _empresa(conn, "30700000026", "P2", [{"name": "Ana Pérez", "dni": 11111111, "cuotas": 50}, {"name": "Sin Doc", "cuotas": 50}])
    return a, b


def _global(conn, dni=None, nombre=None):
    if dni:
        return conn.execute(text("select persona_id from personas_fisicas where dni = :d"), {"d": dni}).scalar_one()
    return conn.execute(text("select persona_id from personas_fisicas where nombre = :n"), {"n": nombre}).scalar_one()


def test_el_mapeo_de_las_dos_empresas_apunta_a_la_misma_persona(conn, dos_empresas):
    a, b = dos_empresas
    ana = _global(conn, 11111111)
    assert sorted(e["empresa_id"] for e in personas.empresas_de(conn, ana)) == sorted([a, b])
    assert [e["empresa_id"] for e in personas.empresas_de(conn, _global(conn, 22222222))] == [a]


def test_corregir_el_dni_vale_para_todas_sus_empresas(conn, dos_empresas):
    a, b = dos_empresas
    ana = _global(conn, 11111111)
    r = personas.corregir(conn, ana, "tester", nombre="Ana Pérez Corregida", dni=55555555)
    assert sorted(r.empresas) == sorted([a, b]) and r.unida_con is None
    assert r.cambios["dni"] == (11111111, 55555555) and r.cambios["nombre"][1] == "Ana Pérez Corregida"
    filas = conn.execute(text("select dni, nombre, corregido_por from persona where persona_fisica_id = :p"), {"p": ana}).all()
    assert len(filas) == 2 and all(f.dni == 55555555 and f.nombre == "Ana Pérez Corregida" and f.corregido_por == "tester" for f in filas)
    pf = conn.execute(text("select dni, dni_original, corregido_por from personas_fisicas where persona_id = :p"), {"p": ana}).one()
    assert (pf.dni, pf.dni_original, pf.corregido_por) == (55555555, 11111111, "tester")
    for e in (a, b):                                                   # la ficha de cada empresa y los vínculos siguen a la corrección
        assert "Ana Pérez Corregida" in conn.execute(text("select texto from ficha_vigente where empresa_id = :e"), {"e": e}).scalar_one()
        assert "Ana Pérez Corregida" in {v["nombre"] for v in partes.vinculos_a_fecha(conn, e, "2021-01-01", "socio")}


def test_un_documento_que_ya_es_de_otra_persona_avisa_y_no_cambia_nada(conn, dos_empresas):
    a, b = dos_empresas
    ana, luis = _global(conn, 11111111), _global(conn, 22222222)
    with pytest.raises(personas.PersonaExistente) as e:
        personas.corregir(conn, ana, "tester", nombre="Ana Pérez", dni=22222222)
    assert e.value.otra_id == luis and [x["empresa_id"] for x in e.value.empresas] == [a]
    assert conn.execute(text("select dni from personas_fisicas where persona_id = :p"), {"p": ana}).scalar_one() == 11111111


def test_unir_deja_una_sola_persona_en_todas_las_empresas(conn, dos_empresas):
    a, b = dos_empresas
    ana, luis = _global(conn, 11111111), _global(conn, 22222222)
    r = personas.corregir(conn, ana, "tester", nombre="Luis Gómez", dni=22222222, unir=True)
    assert r.unida_con == luis and sorted(r.empresas) == sorted([a, b])
    assert conn.execute(text("select count(*) from personas_fisicas where dni in (11111111, 22222222)")).scalar_one() == 1
    assert {p for (p,) in conn.execute(text("select distinct persona_fisica_id from persona where nombre = 'Luis Gómez'"))} == {luis}
    assert sorted(e["empresa_id"] for e in personas.empresas_de(conn, luis)) == sorted([a, b])
    assert conn.execute(text("select count(*) from vinculos v join partes p using (parte_id) where p.persona_id = :p and v.rol = 'socio'"), {"p": luis}).scalar_one() == 2


def test_una_persona_local_con_documento_pasa_a_global(conn, dos_empresas):
    a, b = dos_empresas
    sin = _global(conn, nombre="Sin Doc")
    assert conn.execute(text("select identidad from personas_fisicas where persona_id = :p"), {"p": sin}).scalar_one() == "local"
    personas.corregir(conn, sin, "tester", nombre="Sin Doc", dni=66666666)
    pf = conn.execute(text("select identidad, empresa_local_id, dni from personas_fisicas where persona_id = :p"), {"p": sin}).one()
    assert (pf.identidad, pf.empresa_local_id, pf.dni) == ("documento", None, 66666666)


def test_una_persona_global_no_puede_quedar_sin_documento_ni_sin_cambios(conn, dos_empresas):
    ana = _global(conn, 11111111)
    with pytest.raises(CorreccionInvalida):
        personas.corregir(conn, ana, "tester", nombre="Ana Pérez", dni=None, cuit=None)
    with pytest.raises(CorreccionInvalida):
        personas.corregir(conn, ana, "tester", nombre="Ana Pérez", dni=11111111)
    with pytest.raises(CorreccionInvalida):
        personas.corregir(conn, ana, "", nombre="Ana Pérez", dni=55555555)


def test_restaurar_vuelve_a_lo_del_parseo_en_todas_las_empresas(conn, dos_empresas):
    a, b = dos_empresas
    ana = _global(conn, 11111111)
    personas.corregir(conn, ana, "tester", nombre="Otro Nombre", dni=55555555)
    assert sorted(personas.restaurar(conn, ana)) == sorted([a, b])
    pf = conn.execute(text("select dni, nombre, corregido_por from personas_fisicas where persona_id = :p"), {"p": ana}).one()
    assert (pf.dni, pf.nombre, pf.corregido_por) == (11111111, "Ana Pérez", None)
    assert {(f.dni, f.corregido_por) for f in conn.execute(text("select dni, corregido_por from persona where persona_fisica_id = :p"), {"p": ana})} == {(11111111, None)}


def test_restaurar_una_persona_que_era_local_la_devuelve_a_su_empresa(conn, dos_empresas):
    a, b = dos_empresas
    sin = _global(conn, nombre="Sin Doc")
    personas.corregir(conn, sin, "tester", nombre="Sin Doc", dni=66666666)
    personas.restaurar(conn, sin)
    pf = conn.execute(text("select identidad, empresa_local_id, dni from personas_fisicas where persona_id = :p"), {"p": sin}).one()
    assert (pf.identidad, pf.empresa_local_id, pf.dni) == ("local", b, None)
