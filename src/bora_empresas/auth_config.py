from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class AuthSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="AUTH_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    backend: str = "fake"
    session_secret_key: str = "dev-secret-change-in-production"

    # Usados solo por el backend "cas". server_url por defecto apunta al
    # mock_cas.py local; service_url es la URL de vuelta a nuestro /login.
    cas_server_url: str = "http://127.0.0.1:9000/cas/"
    service_url: str = "http://127.0.0.1:8001/login"

    # Ruta a un .pem con CAs adicionales de confianza (para un CAS con
    # certificado de una CA interna que Python no reconoce por defecto,
    # como la del banco). None = verificacion normal, sin nada extra.
    cas_ca_bundle: str | None = None

    @field_validator("cas_server_url")
    @classmethod
    def _ensure_trailing_slash(cls, value: str) -> str:
        # python-cas arma las URLs internas con urljoin(server_url, "login").
        # Sin la barra final, urljoin descarta el ultimo segmento del path:
        # urljoin("http://host/cas", "login") -> "http://host/login" (mal).
        return value if value.endswith("/") else value + "/"


@lru_cache
def get_auth_settings() -> AuthSettings:
    return AuthSettings()
