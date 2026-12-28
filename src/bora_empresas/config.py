from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuración por variables de entorno con prefijo BORA_EMPRESAS_ (o un .env, fuera de git)."""

    model_config = SettingsConfigDict(
        env_prefix="BORA_EMPRESAS_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # URL de SQLAlchemy con psycopg 3, por ejemplo postgresql+psycopg://usuario:clave@host:5433/base
    dsn: str | None = None
    # Base de pruebas: su nombre tiene que terminar en _test (ver db.exigir_base_de_prueba).
    test_dsn: str | None = None
    # Schema de la aplicación dentro de la base única `bora` (un schema por fuente, ver docs/empresas.md 3.2).
    schema_name: str = "empresas"
    # Quién figura como autor de las correcciones mientras no haya login (el login con CAS reemplaza esto).
    usuario_dev: str = "dev"


@lru_cache
def get_settings() -> Settings:
    return Settings()
