"""Consolidación y guardado de eventos y ficha. Datos sintéticos (empresa y personas inventadas)."""

import pytest
from sqlalchemy import text

from bora_empresas import consolidar_empresa as ce
from bora_empresas.consolidar_empresa import AvisoParseado, HayCorreccionesError, consolidar_y_guardar

CONST = {
    "nro_aviso_interno": "1000/20", "incorporation_date": "01/03/2020", "company_address": "Calle Uno 100, CABA",
    "corporate_purpose": "Venta de zapatos.", "duration_years": 99, "fiscal_year_close": "31/12",
    "partners": [
        {"type": "individual", "name": "Ana Pérez", "dni": 11111111, "personal_address": "Calle Vieja 1, CABA", "cuotas": 60},
        {"type": "individual", "name": "Luis Gómez", "dni": 22222222, "personal_address": "Calle Dos 2, CABA", "cuotas": 40},
    ],
    "gerentes": [{"name": "Ana Pérez", "dni": 11111111, "role": "titular"}],
}
MOD = {"nro_aviso_interno": "3000/21", "actos": [{
    "fecha": "2021-05-05",
    "cesiones": [{"cedentes": [{"persona": {"name": "Luis Gómez", "dni": 22222222}, "cantidad": 100}],
                  "cesionarios": [{"persona": {"name": "Pedro Sosa Díaz", "dni": 33333333}}]}],
    "sede": {"sede_nueva": "Calle Tres 3, CABA"}}]}


def _rect(cita, cambios, desc="se rectifica"):
    return {"nro_aviso_interno": "4000/21", "rectifica_nro_aviso_interno": cita, "descripcion_cambio": desc, "cambios": cambios}


def _const_republicada(objeto):
    return {**CONST, "nro_aviso_interno": "1500/20", "corporate_purpose": objeto}


def av(aviso, fecha, tipo, parseo, hash_="h"):
    return AvisoParseado(aviso, fecha, tipo, parseo, f"{hash_}-{aviso}")


@pytest.fixture
def empresa(conn):
    return conn.execute(
        text("insert into empresa (cuit, razon_social, origen) values ('30700000018', 'EMPRESA SINTETICA SA', 'alta_manual') returning empresa_id")
    ).scalar_one()


def _registrar(conn, empresa_id, *ids, estado="ok"):
    for a in ids:
        conn.execute(
            text("insert into empresa_aviso (aviso_id_bora, empresa_id, tipo, estado) values (:a, :e, 'constitucion', :s)"),
            {"a": a, "e": empresa_id, "s": estado},
        )


def _base(conn, empresa_id):
    _registrar(conn, empresa_id, "A1", "A3")
    return [av("A1", "2020-03-02", "constitucion", CONST), av("A3", "2021-05-10", "modificacion", MOD)]


def _cuenta(conn, tabla, empresa_id):
    return conn.execute(text(f"select count(*) from {tabla} where empresa_id = :e"), {"e": empresa_id}).scalar_one()


# --- ayudantes puros (no necesitan la base) -------------------------------------------------------------------

@pytest.mark.parametrize("valor, esperado", [("2021-05-05", "2021-05-05"), ("2021-05-05T10:00", "2021-05-05"), ("sin fecha", None), (None, None)])
def test_fecha(valor, esperado):
    r = ce._fecha(valor)
    assert (r.isoformat() if r else None) == esperado


def test_remapear_op_cambia_solo_los_ids_de_persona():
    op = {"op": "ceder", "de": "p1", "a": "p2", "cantidad": 5, "aviso": "A1"}
    assert ce.remapear_op(op, {"p1": 10, "p2": 11}) == {"op": "ceder", "de": 10, "a": 11, "cantidad": 5, "aviso": "A1"}
    foto = {"op": "foto_titulares", "titulares": [{"persona": "p1", "cantidad": 1}]}
    assert ce.remapear_op(foto, {"p1": 7})["titulares"] == [{"persona": 7, "cantidad": 1}]
    assert foto["titulares"][0]["persona"] == "p1"          # no modifica la entrada
    assert ce.remapear_op({"op": "ceder", "de": None, "a": "p1"}, {"p1": 3})["de"] is None


def test_huella_depende_del_hash_y_no_del_orden_ni_de_los_sin_modelo():
    a, b = av("A1", "2020-01-01", "constitucion", {}), av("A2", "2020-01-02", "modificacion", {})
    sin = av("A9", "2020-01-03", "sin_modelo", {})
    assert ce.huella_de_entrada([a, b]) == ce.huella_de_entrada([b, a, sin])
    otro = AvisoParseado("A2", "2020-01-02", "modificacion", {}, "otro-hash")
    assert ce.huella_de_entrada([a, b]) != ce.huella_de_entrada([a, otro])


# --- contra Postgres ------------------------------------------------------------------------------------------

@pytest.mark.pg
def test_consolida_y_guarda_personas_eventos_y_ficha(conn, empresa):
    r = consolidar_y_guardar(conn, empresa, _base(conn, empresa))
    assert r.personas == 3 and r.eventos == _cuenta(conn, "evento", empresa) and r.eventos > 0
    assert (r.avisos_usados, r.avisos_total) == (2, 2)
    nombres = {n for (n,) in conn.execute(text("select nombre from persona where empresa_id = :e"), {"e": empresa})}
    assert nombres == {"Ana Pérez", "Luis Gómez", "Pedro Sosa Díaz"}
    f = conn.execute(text("select ficha, texto, avisos_usados, avisos_total from ficha_vigente where empresa_id = :e"), {"e": empresa}).one()
    assert f.ficha["datos"]["sede"]["valor"] == "Calle Tres 3, CABA" and "Calle Tres 3" in f.texto
    assert (f.avisos_usados, f.avisos_total) == (2, 2)


@pytest.mark.pg
def test_cada_evento_cita_su_aviso_con_el_hash_y_las_personas_existen(conn, empresa):
    consolidar_y_guardar(conn, empresa, _base(conn, empresa))
    filas = conn.execute(text("select aviso_id_bora, ordinal, orden, hash_origen, datos, datos_original from evento where empresa_id = :e order by orden"),
                         {"e": empresa}).all()
    assert {f.aviso_id_bora for f in filas} == {"A1", "A3"}
    assert all(f.hash_origen == f"h-{f.aviso_id_bora}" for f in filas)
    assert all(f.datos == f.datos_original for f in filas)
    assert [f.orden for f in filas] == sorted(f.orden for f in filas)
    for aviso in ("A1", "A3"):
        assert [f.ordinal for f in filas if f.aviso_id_bora == aviso] == list(range(len([f for f in filas if f.aviso_id_bora == aviso])))
    ids = {i for (i,) in conn.execute(text("select persona_id from persona where empresa_id = :e"), {"e": empresa})}
    citados = {f.datos["persona"] for f in filas if f.datos.get("persona") is not None}
    assert citados and citados <= ids


@pytest.mark.pg
def test_correr_dos_veces_no_duplica(conn, empresa):
    avisos = _base(conn, empresa)
    consolidar_y_guardar(conn, empresa, avisos)
    antes = (_cuenta(conn, "evento", empresa), _cuenta(conn, "persona", empresa))
    consolidar_y_guardar(conn, empresa, avisos)
    assert (_cuenta(conn, "evento", empresa), _cuenta(conn, "persona", empresa)) == antes
    assert _cuenta(conn, "ficha_vigente", empresa) == 1


@pytest.mark.pg
def test_constitucion_republicada_usa_la_ultima_y_no_cuenta_la_descartada(conn, empresa):
    _registrar(conn, empresa, "A1", "A2")
    avisos = [av("A1", "2020-03-02", "constitucion", CONST), av("A2", "2020-04-02", "constitucion", _const_republicada("Objeto corregido."))]
    r = consolidar_y_guardar(conn, empresa, avisos)
    assert (r.avisos_usados, r.avisos_total) == (1, 2)
    assert any("constitución republicada" in a for a in r.advertencias)
    f = conn.execute(text("select ficha, advertencias from ficha_vigente where empresa_id = :e"), {"e": empresa}).one()
    assert f.ficha["datos"]["objeto"]["valor"] == "Objeto corregido." and f.advertencias == r.advertencias
    assert {a for (a,) in conn.execute(text("select distinct aviso_id_bora from evento where empresa_id = :e"), {"e": empresa})} == {"A2"}


@pytest.mark.pg
def test_rectificacion_que_se_aplica_cuenta_y_la_que_no_se_descarta(conn, empresa):
    _registrar(conn, empresa, "A1", "A4", "A5")
    avisos = [
        av("A1", "2020-03-02", "constitucion", CONST),
        av("A4", "2020-03-20", "rectificacion", _rect("1000/20", {"partners": [], "gerentes": [], "corporate_purpose": "Zapatos y carteras."})),
        av("A5", "2020-03-25", "complementario", _rect("999/20", {"company_address": "Otra 5, CABA"})),
    ]
    r = consolidar_y_guardar(conn, empresa, avisos)
    assert r.avisos_usados == 2 and r.avisos_total == 3
    assert any("no se aplicó" in a for a in r.advertencias)
    sede_objeto = conn.execute(text("select ficha from ficha_vigente where empresa_id = :e"), {"e": empresa}).scalar_one()["datos"]
    assert sede_objeto["objeto"]["valor"] == "Zapatos y carteras." and sede_objeto["sede"]["valor"] == "Calle Uno 100, CABA"
    assert conn.execute(text("select count(*) from evento where empresa_id = :e and aviso_id_bora = 'A4' and clase = 'nota'"), {"e": empresa}).scalar_one() == 1


@pytest.mark.pg
def test_sin_modelo_se_ignora_pero_cuenta_en_el_total(conn, empresa):
    _registrar(conn, empresa, "A1", "A8", estado="skipped")
    conn.execute(text("update empresa_aviso set estado = 'ok' where aviso_id_bora = 'A1'"))
    avisos = [av("A1", "2020-03-02", "constitucion", CONST), av("A8", "2020-03-03", "sin_modelo", {})]
    r = consolidar_y_guardar(conn, empresa, avisos)
    assert (r.avisos_usados, r.avisos_total) == (1, 2)
    assert _cuenta(conn, "evento", empresa) > 0


@pytest.mark.pg
def test_la_huella_cambia_si_cambia_el_parseo(conn, empresa):
    avisos = _base(conn, empresa)
    consolidar_y_guardar(conn, empresa, avisos)
    h1 = conn.execute(text("select huella_entrada from ficha_vigente where empresa_id = :e"), {"e": empresa}).scalar_one()
    cambiado = [avisos[0], AvisoParseado("A3", "2021-05-10", "modificacion", MOD, "otro")]
    consolidar_y_guardar(conn, empresa, cambiado)
    h2 = conn.execute(text("select huella_entrada from ficha_vigente where empresa_id = :e"), {"e": empresa}).scalar_one()
    assert h1 != h2


@pytest.mark.pg
def test_entradas_invalidas_no_escriben_nada(conn, empresa):
    avisos = _base(conn, empresa)
    otra = conn.execute(text("insert into empresa (razon_social, origen) values ('OTRA SA', 'alta_manual') returning empresa_id")).scalar_one()
    _registrar(conn, otra, "A7")
    with pytest.raises(ValueError, match="no existe"):
        consolidar_y_guardar(conn, 999999, avisos)
    with pytest.raises(ValueError, match="no están en empresa_aviso"):
        consolidar_y_guardar(conn, empresa, avisos + [av("A99", "2021-01-01", "modificacion", MOD)])
    with pytest.raises(ValueError, match="otra empresa"):
        consolidar_y_guardar(conn, empresa, avisos + [av("A7", "2021-01-01", "modificacion", MOD)])
    with pytest.raises(ValueError, match="desconocido"):
        consolidar_y_guardar(conn, empresa, [av("A1", "2020-03-02", "raro", {})])
    assert _cuenta(conn, "evento", empresa) == _cuenta(conn, "persona", empresa) == _cuenta(conn, "ficha_vigente", empresa) == 0


@pytest.mark.pg
def test_si_hay_un_evento_corregido_se_niega_y_no_cambia_nada(conn, empresa):
    avisos = _base(conn, empresa)
    consolidar_y_guardar(conn, empresa, avisos)
    conn.execute(text("update evento set corregido_por = 'alguien', corregido_en = now() where evento_id = (select min(evento_id) from evento where empresa_id = :e)"),
                 {"e": empresa})
    antes = _cuenta(conn, "evento", empresa)
    with pytest.raises(HayCorreccionesError):
        consolidar_y_guardar(conn, empresa, avisos)
    assert _cuenta(conn, "evento", empresa) == antes


@pytest.mark.pg
def test_si_falla_al_guardar_queda_lo_de_antes(conn, empresa, monkeypatch):
    avisos = _base(conn, empresa)
    consolidar_y_guardar(conn, empresa, avisos)
    antes = _cuenta(conn, "evento", empresa)

    def falla(*a, **k):
        raise RuntimeError("se cayó")

    monkeypatch.setattr(ce, "guardar_ficha", falla)
    with pytest.raises(RuntimeError):
        consolidar_y_guardar(conn, empresa, avisos)
    assert _cuenta(conn, "evento", empresa) == antes and _cuenta(conn, "persona", empresa) == 3
