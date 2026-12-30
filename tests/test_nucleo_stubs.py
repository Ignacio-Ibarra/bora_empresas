"""Especificación del núcleo (STUB): cada test describe un comportamiento a implementar; hoy se saltean.

Cuando se implemente un módulo se reemplazan sus `pytest.skip` por el test real (datos sintéticos, contra Postgres).
"""
import inspect

import pytest

from bora_empresas.nucleo import domicilios, personas

STUB = "stub: sin implementar (docs/plan_nucleo.md)"


def test_los_stubs_se_importan_y_todavia_no_hacen_nada():
    for funcion in (domicilios.normalizar, personas.corregir):
        parametros = [p for p in inspect.signature(funcion).parameters.values() if p.default is p.empty]
        posicionales = [None] * len([p for p in parametros if p.kind == p.POSITIONAL_OR_KEYWORD])
        con_nombre = {p.name: None for p in parametros if p.kind == p.KEYWORD_ONLY}
        with pytest.raises(NotImplementedError):
            funcion(*posicionales, **con_nombre)


@pytest.mark.skip(STUB)
@pytest.mark.parametrize("caso", [
    "normalizar (reutiliza código existente, a definir desde dónde)",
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
