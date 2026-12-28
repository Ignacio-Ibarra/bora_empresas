import pytest

from bora_empresas.config import Settings
from bora_empresas.db import BaseNoEsDePruebas, exigir_base_de_prueba


def test_settings_lee_las_variables_con_prefijo(monkeypatch):
    monkeypatch.setenv("BORA_EMPRESAS_DSN", "postgresql+psycopg://u:p@h:5433/bora")
    monkeypatch.setenv("BORA_EMPRESAS_TEST_DSN", "postgresql+psycopg://u:p@h:5433/bora_test")
    monkeypatch.setenv("BORA_EMPRESAS_SCHEMA_NAME", "otro")
    s = Settings(_env_file=None)
    assert s.dsn.endswith("/bora")
    assert s.test_dsn.endswith("/bora_test")
    assert s.schema_name == "otro"


def test_schema_por_defecto_es_empresas(monkeypatch):
    monkeypatch.delenv("BORA_EMPRESAS_SCHEMA_NAME", raising=False)
    assert Settings(_env_file=None).schema_name == "empresas"


def test_acepta_una_base_que_termina_en_test():
    exigir_base_de_prueba("postgresql+psycopg://u:p@h:5433/bora_test")


@pytest.mark.parametrize("base", ["bora", "bora_test2", "test_bora", "bora_produccion"])
def test_rechaza_una_base_que_no_termina_en_test(base):
    with pytest.raises(BaseNoEsDePruebas):
        exigir_base_de_prueba(f"postgresql+psycopg://u:p@h:5433/{base}")


def test_rechaza_una_url_sin_base():
    with pytest.raises(BaseNoEsDePruebas):
        exigir_base_de_prueba("postgresql+psycopg://u:p@h:5433")
