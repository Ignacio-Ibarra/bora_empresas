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
    # API del pipeline (bora_pipeline, POST /api/empresa) y su token de servicio (BORA_API_TOKEN del pipeline).
    pipeline_url: str | None = None
    pipeline_token: str | None = None
    # Si la web levanta el hilo que procesa los pedidos de alta (necesita pipeline_url y pipeline_token). Un solo proceso web.
    pedidos_worker: bool = True
    # Schemas del núcleo del modelo (docs/plan_nucleo.md): personas físicas, domicilios, y partes con sus vínculos.
    personas_schema_name: str = "personas"
    domicilios_schema_name: str = "domicilios"
    partes_schema_name: str = "partes"
    # Schema de usuarios, roles y permisos (RBAC): aparte del de la aplicación.
    auth_schema_name: str = "auth"
    # Logins (los del CAS) que reciben el rol owner al ingresar, separados por coma. Todo otro usuario entra sin permisos.
    owners: str = ""

    @property
    def owners_set(self) -> frozenset[str]:
        return frozenset(x.strip() for x in self.owners.split(",") if x.strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()
