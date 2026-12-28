"""Cliente de la API asíncrona de bora_pipeline (docs/empresas.md 3.3).

`pedir` encola el procesamiento de una empresa y devuelve el `job_id`; `esperar` consulta hasta que termina. El resultado trae, por
aviso, tipo, estado, qué rectifica y el parseo completo con su hash. Se autentica con un token de servicio, no con usuarios.
"""
import time
from typing import Any

import httpx


class PipelineError(RuntimeError):
    """El pipeline no pudo procesar la empresa (o no respondió). `tipo`: no_encontrada | no_soportada | error | timeout | http."""

    def __init__(self, tipo: str, mensaje: str):
        super().__init__(f"{tipo}: {mensaje}")
        self.tipo = tipo
        self.mensaje = mensaje


class PipelineClient:
    def __init__(self, base_url: str, token: str, *, transport: httpx.BaseTransport | None = None, timeout: float = 30.0):
        # trust_env=False: el pipeline es un servicio interno; no hay que mandarlo por el proxy del entorno (HTTP_PROXY, etc.).
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"), headers={"Authorization": f"Bearer {token}"}, transport=transport, timeout=timeout,
            trust_env=False,
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "PipelineClient":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def _json(self, respuesta: httpx.Response) -> dict[str, Any]:
        if respuesta.status_code >= 400:
            try:
                detalle = respuesta.json().get("detail", respuesta.text)
            except ValueError:
                detalle = respuesta.text
            raise PipelineError("http", f"{respuesta.status_code}: {detalle}")
        return respuesta.json()

    def pedir(self, cuit: str, *, razon_social: str | None = None, force: bool = False, solo_aviso: str | None = None,
              solicitado_por: str | None = None) -> dict[str, Any]:
        """Encola el procesamiento. Devuelve {job_id, estado, reutilizado}."""
        cuerpo = {"cuit": cuit, "razon_social": razon_social, "force": force, "solo_aviso": solo_aviso, "solicitado_por": solicitado_por}
        return self._json(self._http.post("/api/empresa", json=cuerpo))

    def job(self, job_id: int) -> dict[str, Any]:
        return self._json(self._http.get(f"/api/empresa/job/{job_id}"))

    def estado_actual(self, cuit: str) -> dict[str, Any]:
        """Lo que ya hay en el pipeline de esa empresa, sin procesar nada."""
        return self._json(self._http.get(f"/api/empresa/{cuit}"))

    def esperar(self, job_id: int, *, intervalo: float = 2.0, timeout: float = 900.0, dormir=time.sleep) -> dict[str, Any]:
        """Consulta el pedido hasta que termina. Devuelve el `resultado`; si falló, levanta PipelineError con el motivo del pipeline."""
        limite = time.monotonic() + timeout
        while True:
            job = self.job(job_id)
            if job["estado"] == "done":
                return job["resultado"]
            if job["estado"] == "failed":
                raise PipelineError(job.get("error_tipo") or "error", job.get("error") or "falló sin detalle")
            if time.monotonic() >= limite:
                raise PipelineError("timeout", f"el pedido {job_id} sigue {job['estado']} después de {timeout:.0f} s")
            dormir(intervalo)

    def procesar(self, cuit: str, **kwargs: Any) -> dict[str, Any]:
        """Pide y espera: devuelve el resultado completo de la empresa."""
        esperar = {k: kwargs.pop(k) for k in ("intervalo", "timeout", "dormir") if k in kwargs}
        return self.esperar(self.pedir(cuit, **kwargs)["job_id"], **esperar)
