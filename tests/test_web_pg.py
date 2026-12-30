"""Web app de solo lectura contra la base de pruebas, con la empresa de ejemplo (sintética)."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from bora_empresas.config import get_settings

from bora_empresas.db import crear_engine
from bora_empresas.ejemplo import RAZON_SOCIAL, cargar_ejemplo, quitar_ejemplo
from bora_empresas.web.app import crear_app

pytestmark = pytest.mark.pg


OWNER = "owner.prueba"
LECTOR = "lector.prueba"
SIN_PERMISOS = "sinpermisos.prueba"


def _entrar(c, login):
    r = c.get("/login", params={"user": login})          # redirige a "/": 200 si ve algo, 403 si todavía no tiene permisos
    assert r.status_code in (200, 403)


@pytest.fixture
def cliente(pg_dsn, pg_schema, pg_auth_schema, monkeypatch):
    """Cliente ya logueado como owner (login `fake`, como en desarrollo)."""
    monkeypatch.setattr(get_settings(), "owners", OWNER)
    engine = crear_engine(pg_dsn, pg_schema, pg_auth_schema)
    with engine.begin() as conn:
        empresa_id, _ = cargar_ejemplo(conn)
    with TestClient(crear_app(pg_dsn, pg_schema, pg_auth_schema)) as c:
        _entrar(c, OWNER)
        yield c, empresa_id
    with engine.begin() as conn:
        quitar_ejemplo(conn)
        conn.execute(text("delete from auditoria"))
        conn.execute(text("delete from usuario where login like '%.prueba'"))
        conn.execute(text("delete from rol where nombre = 'lector'"))
    engine.dispose()


@pytest.fixture
def otro_cliente(pg_dsn, pg_schema, pg_auth_schema, cliente):
    """Segundo navegador (otra sesión) sobre la misma app y base."""
    with TestClient(crear_app(pg_dsn, pg_schema, pg_auth_schema)) as c2:
        yield c2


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
            assert conn.exec_driver_sql("select count(*) from empresas where cuit = '30999999990'").scalar_one() == 1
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


# --- login y permisos -----------------------------------------------------------------------------------------

def test_sin_login_redirige_al_login(pg_dsn, pg_schema, pg_auth_schema):
    with TestClient(crear_app(pg_dsn, pg_schema, pg_auth_schema)) as c:
        r = c.get("/", follow_redirects=False)
        assert r.status_code in (302, 307) and r.headers["location"] == "/login"
        assert c.get("/empresa/1", follow_redirects=False).status_code in (302, 307)


def _dar_lector(pg_dsn, pg_schema, pg_auth_schema, login, permisos_rol):
    from bora_empresas import permisos
    engine = crear_engine(pg_dsn, pg_schema, pg_auth_schema)
    with engine.begin() as conn:
        permisos.registrar_ingreso(conn, login)
        rol = conn.execute(text("insert into rol (nombre) values ('lector') on conflict (nombre) do update set nombre = 'lector' returning rol_id")).scalar_one()
        conn.execute(text("delete from rol_permiso where rol_id = :r"), {"r": rol})
        for p in permisos_rol:
            conn.execute(text("insert into rol_permiso (rol_id, permiso) values (:r, :p)"), {"r": rol, "p": p})
        permisos.asignar_rol(conn, login, "lector")
    engine.dispose()


def test_un_usuario_nuevo_entra_pero_no_ve_nada_hasta_que_le_dan_un_rol(cliente, otro_cliente):
    _entrar(otro_cliente, SIN_PERMISOS)
    r = otro_cliente.get("/")
    assert r.status_code == 403 and "Sin permiso" in r.text and SIN_PERMISOS in r.text
    assert otro_cliente.get(f"/empresa/{cliente[1]}").status_code == 403


def test_el_lector_ve_la_ficha_con_documentos_enmascarados_y_sin_el_boton_corregir(cliente, otro_cliente, pg_dsn, pg_schema, pg_auth_schema):
    c, empresa_id = cliente
    _dar_lector(pg_dsn, pg_schema, pg_auth_schema, LECTOR, ["empresa.ver"])
    _entrar(otro_cliente, LECTOR)
    pagina = otro_cliente.get(f"/empresa/{empresa_id}").text
    assert "Pedro Sosa" in pagina and "Corregir" not in pagina
    assert "11111111" not in pagina and "22222222" not in pagina and "33333333" not in pagina and "*****111" in pagina
    assert "11111111" not in otro_cliente.get(f"/empresa/{empresa_id}", params={"hasta": "2021-01-01"}).text
    assert "11111111" in c.get(f"/empresa/{empresa_id}").text            # el owner sí los ve


def test_con_permiso_de_documentos_los_ve(cliente, otro_cliente, pg_dsn, pg_schema, pg_auth_schema):
    _dar_lector(pg_dsn, pg_schema, pg_auth_schema, LECTOR, ["empresa.ver", "persona.ver_documento"])
    _entrar(otro_cliente, LECTOR)
    assert "11111111" in otro_cliente.get(f"/empresa/{cliente[1]}").text


def test_sin_el_permiso_el_backend_rechaza_corregir_aunque_se_arme_el_pedido_a_mano(cliente, otro_cliente, pg_dsn, pg_schema, pg_auth_schema):
    import json
    c, empresa_id = cliente
    ev_id, datos = _evento_sede(pg_dsn, pg_schema, empresa_id)
    _dar_lector(pg_dsn, pg_schema, pg_auth_schema, LECTOR, ["empresa.ver"])
    _entrar(otro_cliente, LECTOR)
    assert otro_cliente.get(f"/evento/{ev_id}").status_code == 403
    r = otro_cliente.post(f"/evento/{ev_id}", data={"datos": json.dumps({**datos, "sede": "Hackeada 1"})})
    assert r.status_code == 403
    assert otro_cliente.post(f"/evento/{ev_id}/restaurar").status_code == 403
    assert "Hackeada" not in c.get(f"/empresa/{empresa_id}").text


def test_la_correccion_queda_a_nombre_del_usuario_logueado_y_se_audita(cliente, pg_dsn, pg_schema, pg_auth_schema):
    import json
    c, empresa_id = cliente
    ev_id, datos = _evento_sede(pg_dsn, pg_schema, empresa_id)
    c.post(f"/evento/{ev_id}", data={"datos": json.dumps({**datos, "sede": "Calle Web 9, CABA"})}, follow_redirects=False)
    engine = crear_engine(pg_dsn, pg_schema, pg_auth_schema)
    with engine.connect() as conn:
        assert conn.execute(text("select corregido_por from evento where evento_id = :i"), {"i": ev_id}).scalar_one() == OWNER
        fila = conn.execute(text("select login, accion, empresa_id, detalle from auditoria order by auditoria_id desc limit 1")).one()
    engine.dispose()
    assert fila[0] == OWNER and fila[1] == "evento.corregir" and fila[2] == empresa_id and fila[3]["evento_id"] == ev_id


def test_el_owner_ve_su_usuario_y_el_boton_corregir(cliente):
    c, empresa_id = cliente
    pagina = c.get(f"/empresa/{empresa_id}").text
    assert OWNER in pagina and "Cerrar sesión" in pagina and "/evento/" in pagina and "Corregir" in pagina


# ------------------------------------------------------------------ personas
def _pedro(pg_dsn, pg_schema, pg_auth_schema, empresa_id):
    engine = crear_engine(pg_dsn, pg_schema, pg_auth_schema)
    with engine.connect() as conn:
        fila = conn.execute(text("select persona_id, dni, cuit, corregido_por from persona where empresa_id = :e and nombre = 'Pedro Sosa Díaz'"),
                            {"e": empresa_id}).one()
    engine.dispose()
    return fila


def test_corregir_una_persona_desde_la_web_y_restaurarla(cliente, pg_dsn, pg_schema, pg_auth_schema):
    c, empresa_id = cliente
    pid = _pedro(pg_dsn, pg_schema, pg_auth_schema, empresa_id).persona_id
    assert "/persona/" in c.get(f"/empresa/{empresa_id}").text and "33333333" in c.get(f"/persona/{pid}").text
    r = c.post(f"/persona/{pid}", data={"nombre": "Pedro Sosa Díaz", "dni": "", "cuit": "20444444445"}, follow_redirects=False)
    assert r.status_code == 303
    fila = _pedro(pg_dsn, pg_schema, pg_auth_schema, empresa_id)
    assert fila.dni == 44444444 and fila.cuit == 20444444445 and fila.corregido_por == OWNER
    assert "(corregida)" in c.get(f"/empresa/{empresa_id}").text
    c.post(f"/persona/{pid}/restaurar", follow_redirects=False)
    fila = _pedro(pg_dsn, pg_schema, pg_auth_schema, empresa_id)
    assert fila.dni == 33333333 and fila.cuit is None and fila.corregido_por is None


def test_un_documento_de_otra_persona_pide_confirmar_la_union(cliente, pg_dsn, pg_schema, pg_auth_schema):
    c, empresa_id = cliente
    pid = _pedro(pg_dsn, pg_schema, pg_auth_schema, empresa_id).persona_id
    r = c.post(f"/persona/{pid}", data={"nombre": "Pedro Sosa Díaz", "dni": "11111111", "cuit": ""}, follow_redirects=False)
    assert r.status_code == 200 and "se <b>unen</b>" in r.text and 'name="unir"' in r.text           # avisa y no cambia nada
    assert _pedro(pg_dsn, pg_schema, pg_auth_schema, empresa_id).corregido_por is None
    r = c.post(f"/persona/{pid}", data={"nombre": "Pedro Sosa Díaz", "dni": "11111111", "cuit": "", "confirmar": "1", "unir": "1"}, follow_redirects=False)
    assert r.status_code == 303
    engine = crear_engine(pg_dsn, pg_schema, pg_auth_schema)
    with engine.connect() as conn:
        assert conn.execute(text("select count(*) from personas_fisicas where dni = 11111111")).scalar_one() == 1
        assert conn.execute(text("select count(distinct persona_fisica_id) from persona where empresa_id = :e and dni = 11111111"), {"e": empresa_id}).scalar_one() == 1
    engine.dispose()


def test_persona_con_datos_invalidos_da_400_y_no_cambia_nada(cliente, pg_dsn, pg_schema, pg_auth_schema):
    c, empresa_id = cliente
    pid = _pedro(pg_dsn, pg_schema, pg_auth_schema, empresa_id).persona_id
    r = c.post(f"/persona/{pid}", data={"nombre": "Pedro", "dni": "", "cuit": "20111111115"})
    assert r.status_code == 400 and "CUIT no es válido" in r.text and "20111111115" in r.text
    assert _pedro(pg_dsn, pg_schema, pg_auth_schema, empresa_id).corregido_por is None
    assert c.get("/persona/99999999").status_code == 404


def test_editar_personas_pide_corregir_y_ver_documentos(cliente, otro_cliente, pg_dsn, pg_schema, pg_auth_schema):
    c, empresa_id = cliente
    pid = _pedro(pg_dsn, pg_schema, pg_auth_schema, empresa_id).persona_id
    for permisos_rol in (["empresa.ver"], ["empresa.ver", "persona.corregir"], ["empresa.ver", "persona.ver_documento"]):
        _dar_lector(pg_dsn, pg_schema, pg_auth_schema, LECTOR, permisos_rol)
        otro_cliente.cookies.clear()
        _entrar(otro_cliente, LECTOR)
        assert otro_cliente.get(f"/persona/{pid}").status_code == 403
        assert otro_cliente.post(f"/persona/{pid}", data={"nombre": "Hackeada", "dni": "", "cuit": ""}).status_code == 403
        assert otro_cliente.post(f"/persona/{pid}/restaurar").status_code == 403
        assert "/persona/" not in otro_cliente.get(f"/empresa/{empresa_id}").text
    assert _pedro(pg_dsn, pg_schema, pg_auth_schema, empresa_id).corregido_por is None


def test_la_correccion_de_persona_se_audita_con_numeros_enmascarados(cliente, pg_dsn, pg_schema, pg_auth_schema):
    c, empresa_id = cliente
    pid = _pedro(pg_dsn, pg_schema, pg_auth_schema, empresa_id).persona_id
    c.post(f"/persona/{pid}", data={"nombre": "Pedro Sosa Díaz", "dni": "44444444", "cuit": ""}, follow_redirects=False)
    engine = crear_engine(pg_dsn, pg_schema, pg_auth_schema)
    with engine.connect() as conn:
        fila = conn.execute(text("select login, accion, empresa_id, detalle from auditoria order by auditoria_id desc limit 1")).one()
    engine.dispose()
    assert fila[:3] == (OWNER, "persona.corregir", empresa_id) and fila[3]["persona_id"] == pid
    assert "44444444" not in str(fila[3]) and "33333333" not in str(fila[3]) and "*****444" in str(fila[3])


# ------------------------------------------------------------------ pedidos de alta
CUIT_PEDIDO = "30777777770"


def _cuit_ok(base10):
    pesos = (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)
    r = 11 - sum(int(d) * w for d, w in zip(base10, pesos)) % 11
    return base10 + str({11: 0, 10: 9}.get(r, r))


def test_pedir_alta_encola_audita_y_se_ve_en_la_lista(cliente, pg_dsn, pg_schema, pg_auth_schema):
    c, _ = cliente
    cuit = _cuit_ok("3077777777")
    r = c.post("/pedidos", data={"cuits": f"{cuit[:2]}-{cuit[2:10]}-{cuit[10]}\n"}, follow_redirects=False)
    assert r.status_code == 303
    pagina = c.get("/pedidos").text
    assert "en cola" in pagina and OWNER in pagina and "no procesa pedidos" in pagina     # en tests el worker está apagado
    engine = crear_engine(pg_dsn, pg_schema, pg_auth_schema)
    with engine.begin() as conn:
        assert conn.execute(text("select estado, pedido_por from pedido where cuit = :c"), {"c": cuit}).one() == ("queued", OWNER)
        assert conn.execute(text("select accion from auditoria order by auditoria_id desc limit 1")).scalar_one() == "pedido.crear"
        conn.execute(text("delete from pedido"))
    engine.dispose()


def test_pedir_alta_con_cuit_invalido_da_400_y_no_encola(cliente, pg_dsn, pg_schema, pg_auth_schema):
    c, _ = cliente
    r = c.post("/pedidos", data={"cuits": "30777777771"})
    assert r.status_code == 400 and "no es un CUIT válido" in r.text and "30777777771" in r.text
    assert c.post("/pedidos", data={"cuits": "  "}).status_code == 400
    engine = crear_engine(pg_dsn, pg_schema, pg_auth_schema)
    with engine.connect() as conn:
        assert conn.execute(text("select count(*) from pedido")).scalar_one() == 0
    engine.dispose()


def test_pedir_alta_exige_el_permiso_pero_ver_pedidos_solo_empresa_ver(cliente, otro_cliente, pg_dsn, pg_schema, pg_auth_schema):
    _dar_lector(pg_dsn, pg_schema, pg_auth_schema, LECTOR, ["empresa.ver"])
    _entrar(otro_cliente, LECTOR)
    pagina = otro_cliente.get("/pedidos")
    assert pagina.status_code == 200 and "Pedir alta" not in pagina.text
    assert otro_cliente.post("/pedidos", data={"cuits": _cuit_ok("3077777777")}).status_code == 403
    engine = crear_engine(pg_dsn, pg_schema, pg_auth_schema)
    with engine.connect() as conn:
        assert conn.execute(text("select count(*) from pedido")).scalar_one() == 0
    engine.dispose()
