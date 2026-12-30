"""Empresa de ejemplo con datos SINTÉTICOS, para tener algo que ver en la web app mientras no hay datos reales.

`cargar_ejemplo` es idempotente (la reemplaza si ya está) y `quitar_ejemplo` la borra. Se reconoce por su CUIT.
"""
from sqlalchemy import Connection, text

from bora_empresas.consolidar_empresa import AvisoParseado, ResultadoConsolidacion, consolidar_y_guardar

CUIT_EJEMPLO = "30999999990"
RAZON_SOCIAL = "EJEMPLO SINTETICA SRL"

CONSTITUCION = {
    "nro_aviso_interno": "1000/20", "incorporation_date": "01/03/2020", "company_address": "Calle Uno 100, CABA",
    "corporate_purpose": "Venta de zapatos.", "duration_years": 99, "fiscal_year_close": "31/12",
    "partners": [
        {"type": "individual", "name": "Ana Pérez", "dni": 11111111, "personal_address": "Calle Vieja 1, CABA", "cuotas": 60},
        {"type": "individual", "name": "Luis Gómez", "dni": 22222222, "personal_address": "Calle Dos 2, CABA", "cuotas": 40},
    ],
    "gerentes": [{"name": "Ana Pérez", "dni": 11111111, "role": "titular"}],
}
CESION_Y_SEDE = {"nro_aviso_interno": "3000/21", "actos": [{
    "fecha": "2021-05-05",
    "cesiones": [{"cedentes": [{"persona": {"name": "Luis Gómez", "dni": 22222222}, "cantidad": 100}],
                  "cesionarios": [{"persona": {"name": "Pedro Sosa Díaz", "dni": 33333333}}]}],
    "sede": {"sede_nueva": "Calle Tres 3, CABA"}}]}
RECTIFICACION = {"nro_aviso_interno": "4000/21", "rectifica_nro_aviso_interno": "1000/20", "descripcion_cambio": "se amplía el objeto social",
                 "cambios": {"partners": [], "gerentes": [], "corporate_purpose": "Venta de zapatos y carteras."}}

AVISOS = [  # (aviso, fecha de publicación, tipo, parseo)
    ("EJ-0001", "2020-03-02", "constitucion", CONSTITUCION),
    ("EJ-0002", "2021-05-10", "modificacion", CESION_Y_SEDE),
    ("EJ-0003", "2021-05-20", "rectificacion", RECTIFICACION),
]


def avisos_parseados(cambiar: str | None = None) -> list[AvisoParseado]:
    """Los avisos de ejemplo tal como llegarían del parseo; con `cambiar`, ese aviso llega con otro hash."""
    return [AvisoParseado(a, f, t, p, "otro-hash" if a == cambiar else f"ejemplo-{a}") for a, f, t, p in AVISOS]


def quitar_ejemplo(conn: Connection) -> None:
    fila = conn.execute(text("select empresa_id from empresas where cuit = :c"), {"c": CUIT_EJEMPLO}).first()
    if fila is None:
        return
    e = {"e": fila[0]}
    for tabla in ("ficha_vigente", "evento", "persona", "empresa_aviso"):
        conn.execute(text(f"delete from {tabla} where empresa_id = :e"), e)
    conn.execute(text("delete from empresas where empresa_id = :e"), e)


def cargar_ejemplo(conn: Connection) -> tuple[int, ResultadoConsolidacion]:
    """Crea la empresa de ejemplo con sus avisos y la consolida. Devuelve (empresa_id, resultado)."""
    quitar_ejemplo(conn)
    empresa_id = conn.execute(
        text("insert into empresas (cuit, razon_social, tipo_sociedad, origen) values (:c, :r, 'SRL', 'alta_manual') returning empresa_id"),
        {"c": CUIT_EJEMPLO, "r": RAZON_SOCIAL},
    ).scalar_one()
    for aviso, fecha, tipo, _ in AVISOS:
        conn.execute(
            text("insert into empresa_aviso (aviso_id_bora, empresa_id, fecha_publicado, tipo, estado) values (:a, :e, :f, :t, 'ok')"),
            {"a": aviso, "e": empresa_id, "f": fecha, "t": tipo},
        )
    return empresa_id, consolidar_y_guardar(conn, empresa_id, avisos_parseados())
