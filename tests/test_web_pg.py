"""Web app de solo lectura contra la base de pruebas, con la empresa de ejemplo (sintética)."""
import pytest
from fastapi.testclient import TestClient

from bora_empresas.db import crear_engine
from bora_empresas.ejemplo import RAZON_SOCIAL, cargar_ejemplo, quitar_ejemplo
from bora_empresas.web.app import crear_app

pytestmark = pytest.mark.pg


@pytest.fixture
def cliente(pg_dsn, pg_schema):
    engine = crear_engine(pg_dsn, pg_schema)
    with engine.begin() as conn:
        empresa_id, _ = cargar_ejemplo(conn)
    with TestClient(crear_app(pg_dsn, pg_schema)) as c:
        yield c, empresa_id
    with engine.begin() as conn:
        quitar_ejemplo(conn)
    engine.dispose()


def test_la_lista_muestra_la_empresa_y_busca(cliente):
    c, _ = cliente
    r = c.get("/")
    assert r.status_code == 200 and RAZON_SOCIAL in r.text
    assert RAZON_SOCIAL in c.get("/", params={"q": "ejemplo"}).text
    assert RAZON_SOCIAL not in c.get("/", params={"q": "inexistente"}).text


def test_la_ficha_muestra_personas_eventos_y_avisos(cliente):
    c, empresa_id = cliente
    r = c.get(f"/empresa/{empresa_id}")
    assert r.status_code == 200
    assert "Calle Tres 3" in r.text and "Pedro Sosa" in r.text and "EJ-0002" in r.text and "30-99999999-0" in r.text


def test_empresa_inexistente_da_404(cliente):
    c, _ = cliente
    assert c.get("/empresa/99999999").status_code == 404


def test_cargar_ejemplo_dos_veces_no_duplica(pg_dsn, pg_schema):
    engine = crear_engine(pg_dsn, pg_schema)
    try:
        with engine.begin() as conn:
            cargar_ejemplo(conn)
            cargar_ejemplo(conn)
            assert conn.exec_driver_sql("select count(*) from empresa where cuit = '30999999990'").scalar_one() == 1
            quitar_ejemplo(conn)
    finally:
        engine.dispose()


def test_la_ficha_a_una_fecha_anterior_no_muestra_los_cambios_posteriores(cliente):
    c, empresa_id = cliente
    antes = c.get(f"/empresa/{empresa_id}", params={"hasta": "2021-01-01"})
    assert antes.status_code == 200 and "Ficha al 2021-01-01" in antes.text
    assert "Calle Uno 100" in antes.text and "Calle Tres 3, CABA" not in antes.text.split("Personas")[0]


def test_fecha_mal_escrita_da_400(cliente):
    c, empresa_id = cliente
    assert c.get(f"/empresa/{empresa_id}", params={"hasta": "ayer"}).status_code == 400


def test_la_web_avisa_si_la_ficha_esta_desactualizada(cliente, pg_dsn, pg_schema):
    from bora_empresas import sincronizacion
    from bora_empresas.ejemplo import avisos_parseados

    c, empresa_id = cliente
    assert "Ficha desactualizada" not in c.get(f"/empresa/{empresa_id}").text
    engine = crear_engine(pg_dsn, pg_schema)
    with engine.begin() as conn:
        sincronizacion.registrar(conn, empresa_id, avisos_parseados(cambiar="EJ-0002"))
    engine.dispose()
    assert "Ficha desactualizada" in c.get(f"/empresa/{empresa_id}").text and "EJ-0002" in c.get(f"/empresa/{empresa_id}").text


def _evento_sede(pg_dsn, pg_schema, empresa_id):
    engine = crear_engine(pg_dsn, pg_schema)
    with engine.connect() as conn:
        r = conn.exec_driver_sql(f"select evento_id, datos from evento where empresa_id = {empresa_id} and clase = 'cambiar_sede'").one()
    engine.dispose()
    return r


def test_corregir_un_evento_desde_la_web_y_restaurarlo(cliente, pg_dsn, pg_schema):
    import json
    c, empresa_id = cliente
    ev_id, datos = _evento_sede(pg_dsn, pg_schema, empresa_id)
    assert "Calle Tres 3" in c.get(f"/evento/{ev_id}").text
    r = c.post(f"/evento/{ev_id}", data={"datos": json.dumps({**datos, "sede": "Calle Web 9, CABA"})}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/empresa/{empresa_id}"
    pagina = c.get(f"/empresa/{empresa_id}").text
    assert "Calle Web 9" in pagina and "corregido por" in pagina
    c.post(f"/evento/{ev_id}/restaurar", follow_redirects=False)
    assert "Calle Web 9" not in c.get(f"/empresa/{empresa_id}").text


def test_la_web_rechaza_json_roto_y_cambios_de_identidad(cliente, pg_dsn, pg_schema):
    import json
    c, empresa_id = cliente
    ev_id, datos = _evento_sede(pg_dsn, pg_schema, empresa_id)
    assert c.post(f"/evento/{ev_id}", data={"datos": "{no es json"}).status_code == 400
    r = c.post(f"/evento/{ev_id}", data={"datos": json.dumps({**datos, "op": "cambiar_capital"})})
    assert r.status_code == 400 and "no se pueden cambiar" in r.text
    assert c.get("/evento/99999999").status_code == 404
