"""Usuarios, roles y permisos (RBAC) contra Postgres. Logins sintéticos."""
import pytest
from sqlalchemy import inspect, text

from bora_empresas import permisos
from bora_empresas.permisos import PERMISOS, enmascarar_numero, enmascarar_texto

pytestmark = pytest.mark.pg


@pytest.fixture
def catalogo(conn):
    permisos.sincronizar_catalogo(conn)


def test_las_tablas_de_rbac_estan_en_su_propio_schema(pg_engine, pg_schema, pg_auth_schema):
    en_auth = set(inspect(pg_engine).get_table_names(schema=pg_auth_schema))
    assert {"usuario", "rol", "permiso", "rol_permiso", "usuario_rol", "auditoria"} <= en_auth
    assert not {"usuario", "rol", "permiso"} & set(inspect(pg_engine).get_table_names(schema=pg_schema))


def test_el_catalogo_sale_del_codigo_y_owner_tiene_todos(conn, catalogo):
    assert {r[0] for r in conn.execute(text("select permiso from permiso"))} == set(PERMISOS)
    permisos.registrar_ingreso(conn, "owner.prueba", {"owner.prueba"})
    assert permisos.permisos_de(conn, "owner.prueba") == set(PERMISOS)


def test_sincronizar_es_idempotente_y_saca_permisos_que_ya_no_existen(conn, catalogo):
    conn.execute(text("insert into permiso (permiso, descripcion) values ('viejo.permiso', 'x')"))
    permisos.sincronizar_catalogo(conn)
    permisos.sincronizar_catalogo(conn)
    assert {r[0] for r in conn.execute(text("select permiso from permiso"))} == set(PERMISOS)
    assert conn.execute(text("select count(*) from rol where nombre = 'owner'")).scalar_one() == 1


def test_un_usuario_nuevo_entra_sin_permisos(conn, catalogo):
    u = permisos.registrar_ingreso(conn, "nuevo.prueba", {"otro"})
    assert u["login"] == "nuevo.prueba" and permisos.permisos_de(conn, "nuevo.prueba") == set()
    assert not permisos.puede(conn, "nuevo.prueba", "empresa.ver")


def test_el_ingreso_repetido_no_duplica_y_actualiza_el_ultimo_ingreso(conn, catalogo):
    a = permisos.registrar_ingreso(conn, "ana.prueba")
    permisos.registrar_ingreso(conn, "ana.prueba")
    assert conn.execute(text("select count(*) from usuario where login = 'ana.prueba'")).scalar_one() == 1
    assert conn.execute(text("select ultimo_ingreso is not null from usuario where usuario_id = :i"), {"i": a["usuario_id"]}).scalar_one()


def test_un_rol_es_un_conjunto_de_filas_otro_rol_no_requiere_codigo(conn, catalogo):
    rol = conn.execute(text("insert into rol (nombre) values ('lector') returning rol_id")).scalar_one()
    conn.execute(text("insert into rol_permiso (rol_id, permiso) values (:r, 'empresa.ver')"), {"r": rol})
    permisos.registrar_ingreso(conn, "lee.prueba")
    permisos.asignar_rol(conn, "lee.prueba", "lector")
    assert permisos.puede(conn, "lee.prueba", "empresa.ver") and not permisos.puede(conn, "lee.prueba", "evento.corregir")
    permisos.quitar_rol(conn, "lee.prueba", "lector")
    assert not permisos.puede(conn, "lee.prueba", "empresa.ver")


def test_usuario_inactivo_o_desconocido_no_tiene_permisos(conn, catalogo):
    permisos.registrar_ingreso(conn, "baja.prueba", {"baja.prueba"})
    conn.execute(text("update usuario set activo = false where login = 'baja.prueba'"))
    assert permisos.permisos_de(conn, "baja.prueba") == set()
    assert not permisos.puede(conn, "nadie.prueba", "empresa.ver") and not permisos.puede(conn, None, "empresa.ver")


def test_un_permiso_inexistente_es_un_error_de_codigo(conn, catalogo):
    with pytest.raises(ValueError, match="desconocido"):
        permisos.puede(conn, "x", "empresa.volar")


def test_asignar_un_rol_inexistente_falla(conn, catalogo):
    permisos.registrar_ingreso(conn, "ana.prueba")
    with pytest.raises(ValueError):
        permisos.asignar_rol(conn, "ana.prueba", "no_existe")
    with pytest.raises(ValueError):
        permisos.asignar_rol(conn, "fantasma", "owner")


def test_la_auditoria_guarda_quien_hizo_que(conn, catalogo):
    permisos.auditar(conn, "ana.prueba", "evento.corregir", None, {"evento_id": 5})
    fila = conn.execute(text("select login, accion, detalle, en is not null from auditoria")).one()
    assert fila[0] == "ana.prueba" and fila[1] == "evento.corregir" and fila[2] == {"evento_id": 5} and fila[3]


def test_enmascarado():
    assert enmascarar_numero(11111111) == "*****111" and enmascarar_numero("20111111113") == "********113"
    txt = "Ana · DNI 11111111 · CUIT 20111111113 · capital 100000"
    sal = enmascarar_texto(txt, [11111111, 20111111113, None])
    assert "11111111" not in sal and "20111111113" not in sal and "capital 100000" in sal
