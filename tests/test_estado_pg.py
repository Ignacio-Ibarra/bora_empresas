"""Estado reconstruido desde la base (sintético): igual a la ficha guardada y a cualquier fecha."""
import pytest
from sqlalchemy import text

from bora_empresas.ejemplo import cargar_ejemplo
from bora_empresas.estado import estado_a_fecha, ficha_a_fecha

pytestmark = pytest.mark.pg


@pytest.fixture
def empresa(conn):
    return cargar_ejemplo(conn)[0]


def test_el_estado_actual_desde_la_base_coincide_con_la_ficha_guardada(conn, empresa):
    guardada = conn.execute(text("select texto from ficha_vigente where empresa_id = :e"), {"e": empresa}).scalar_one()
    assert ficha_a_fecha(conn, empresa) == guardada


def test_a_una_fecha_anterior_no_estan_los_cambios_posteriores(conn, empresa):
    antes = estado_a_fecha(conn, empresa, "2021-01-01")
    ahora = estado_a_fecha(conn, empresa)
    assert antes.datos["sede"]["valor"] == "Calle Uno 100, CABA" and ahora.datos["sede"]["valor"] == "Calle Tres 3, CABA"
    assert {p["name"] for i, p in antes.personas.items() if i in antes.socios} == {"Ana Pérez", "Luis Gómez"}
    assert "Pedro Sosa Díaz" in {ahora.personas[i]["name"] for i in ahora.socios}


def test_un_evento_descartado_no_entra(conn, empresa):
    conn.execute(text("update evento set descartado = true where empresa_id = :e and clase = 'cambiar_sede'"), {"e": empresa})
    assert estado_a_fecha(conn, empresa).datos["sede"]["valor"] == "Calle Uno 100, CABA"


def test_el_dato_corregido_manda_sobre_el_original(conn, empresa):
    conn.execute(
        text("update evento set datos = jsonb_set(datos, '{sede}', '\"Calle Corregida 7, CABA\"') where empresa_id = :e and clase = 'cambiar_sede'"),
        {"e": empresa},
    )
    assert estado_a_fecha(conn, empresa).datos["sede"]["valor"] == "Calle Corregida 7, CABA"
