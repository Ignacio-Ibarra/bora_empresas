"""Web app de bora_empresas (FastAPI + Jinja + Tailwind/HTMX por CDN, igual que bora_explorer).

Por ahora es de solo lectura y sin login: el login con CAS y los permisos se portan después (docs/empresas.md 3.7).
"""
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.templating import Jinja2Templates

from bora_empresas import consultas, estado
from bora_empresas.config import get_settings
from bora_empresas.db import crear_engine

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
templates.env.filters["cuit"] = lambda v: f"{v[:2]}-{v[2:10]}-{v[10:]}" if v and len(str(v)) == 11 else (v or "—")


def crear_app(dsn: str | None = None, schema: str | None = None) -> FastAPI:
    settings = get_settings()
    dsn = dsn or settings.dsn
    schema = schema or settings.schema_name

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if not dsn:
            raise RuntimeError("Falta BORA_EMPRESAS_DSN (ver .env.example).")
        app.state.engine = crear_engine(dsn, schema)
        yield
        app.state.engine.dispose()

    app = FastAPI(title="BORA Empresas", lifespan=lifespan)

    @app.get("/")
    def lista(request: Request, q: str | None = None):
        with request.app.state.engine.connect() as conn:
            empresas = consultas.listar_empresas(conn, q)
        return templates.TemplateResponse(request, "lista.html", {"empresas": empresas, "q": q or ""})

    @app.get("/empresa/{empresa_id}")
    def ficha(request: Request, empresa_id: int, hasta: str | None = None):
        fecha = None
        if hasta:
            try:
                fecha = date.fromisoformat(hasta).isoformat()
            except ValueError:
                raise HTTPException(400, "La fecha tiene que ser AAAA-MM-DD") from None
        with request.app.state.engine.connect() as conn:
            datos = consultas.obtener_empresa(conn, empresa_id)
            if datos is None:
                raise HTTPException(404, "La empresa no existe")
            datos["hasta"] = fecha
            datos["texto_a_fecha"] = estado.ficha_a_fecha(conn, empresa_id, fecha) if fecha else None
        return templates.TemplateResponse(request, "empresa.html", datos)

    return app


def app_desde_entorno() -> FastAPI:
    """Fábrica para uvicorn: `uvicorn bora_empresas.web.app:app_desde_entorno --factory`."""
    return crear_app()
