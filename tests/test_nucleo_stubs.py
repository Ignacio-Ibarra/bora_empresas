"""Especificación del núcleo (STUB): cada test describe un comportamiento a implementar; hoy se saltean.

Cuando se implemente un módulo se reemplazan sus `pytest.skip` por el test real (datos sintéticos, contra Postgres).
"""
import inspect

import pytest

from bora_empresas.nucleo import domicilios, empresas, partes, personas, proyeccion

STUB = "stub: sin implementar (docs/plan_nucleo.md)"


def test_los_stubs_se_importan_y_todavia_no_hacen_nada():
    for funcion in (domicilios.normalizar, domicilios.asignar, personas.corregir, empresas.poner_nombre, partes.abrir_vinculo, proyeccion.proyectar_empresa):
        parametros = [p for p in inspect.signature(funcion).parameters.values() if p.default is p.empty]
        posicionales = [None] * len([p for p in parametros if p.kind == p.POSITIONAL_OR_KEYWORD])
        con_nombre = {p.name: None for p in parametros if p.kind == p.KEYWORD_ONLY}
        with pytest.raises(NotImplementedError):
            funcion(*posicionales, **con_nombre)


@pytest.mark.skip(STUB)
@pytest.mark.parametrize("caso", [
    "normalizar (reutiliza código existente, a definir desde dónde)",
    "asignar un domicilio a una parte en un período y no superponer el mismo tipo (paso 5)",
    "domicilios_a_fecha responde qué domicilios tenía una parte en una fecha (paso 5)",
])
def test_domicilios(caso):
    ...


@pytest.mark.skip(STUB)
@pytest.mark.parametrize("caso", [
    "corregir una persona global: el DNI cargado afecta a todas sus empresas (decisión abierta, paso 6)",
    "una persona local a la que se le carga un DNI pasa a ser global",
])
def test_personas(caso):
    ...


@pytest.mark.skip(STUB)
@pytest.mark.parametrize("caso", [
    "un solo nombre vigente por empresa; volver a un nombre anterior (A, B, A) es válido",
    "dos nombres superpuestos de la misma empresa se rechazan (EXCLUDE)",
    "razon_social_a_fecha da el nombre de esa época",
])
def test_nombres_y_atributos(caso):
    ...


@pytest.mark.skip(STUB)
@pytest.mark.parametrize("caso", [
    "una parte es exactamente una persona o una empresa (CHECK) y aparece una sola vez",
    "una persona puede ser socia y gerente a la vez; dos períodos del mismo rol no se superponen",
    "una persona puede volver a ser socia: dos períodos separados",
    "vinculos_a_fecha responde quién era socio en una fecha (hasta vacío = sigue vigente)",
])
def test_partes_y_vinculos(caso):
    ...


@pytest.mark.skip(STUB)
@pytest.mark.parametrize("caso", [
    "periodos_desde_estados abre y cierra períodos al comparar estados consecutivos",
    "la composición declarada (foto) cierra a los titulares que dejaron de figurar",
    "regenerar reemplaza solo las filas de fuente 'bora' y no toca las de rns o padrón",
    "la ficha a una fecha, armada desde las tablas, coincide con la de bora_consolidacion",
])
def test_proyeccion(caso):
    ...
