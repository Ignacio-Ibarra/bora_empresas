"""Web app de bora_empresas (FastAPI + Jinja + Tailwind/HTMX por CDN, igual que bora_explorer).

Por ahora es de solo lectura y sin login: el login con CAS y los permisos se portan después (docs/empresas.md 3.7).
"""
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path

import json

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import text
from fastapi.templating import Jinja2Templates

from bora_empresas import consultas, correcciones, estado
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

    def _evento(conn, evento_id: int) -> dict:
        fila = conn.execute(text("select * from evento where evento_id = :i"), {"i": evento_id}).mappings().first()
        if fila is None:
            raise HTTPException(404, "El evento no existe")
        return dict(fila)

    def _form(request: Request, ev: dict, error: str | None = None, texto: str | None = None, status: int = 200):
        return templates.TemplateResponse(
            request, "evento.html",
            {"ev": ev, "error": error, "texto": texto if texto is not None else correcciones.datos_a_texto(ev["datos"]),
             "original": correcciones.datos_a_texto(ev["datos_original"])},
            status_code=status,
        )

    @app.get("/evento/{evento_id}")
    def ver_evento(request: Request, evento_id: int):
        with request.app.state.engine.connect() as conn:
            return _form(request, _evento(conn, evento_id))

    @app.post("/evento/{evento_id}")
    def corregir(request: Request, evento_id: int, datos: str = Form(...), descartado: str | None = Form(None)):
        with request.app.state.engine.begin() as conn:
            ev = _evento(conn, evento_id)
            try:
                nuevos = json.loads(datos)
                correcciones.corregir_evento(conn, evento_id, settings.usuario_dev, datos=nuevos, descartado=descartado is not None)
            except (json.JSONDecodeError, correcciones.CorreccionInvalida) as exc:
                return _form(request, ev, error=str(exc), texto=datos, status=400)
        return RedirectResponse(f"/empresa/{ev['empresa_id']}", status_code=303)

    @app.post("/evento/{evento_id}/restaurar")
    def restaurar(request: Request, evento_id: int):
        with request.app.state.engine.begin() as conn:
            ev = _evento(conn, evento_id)
            correcciones.restaurar_evento(conn, evento_id)
        return RedirectResponse(f"/empresa/{ev['empresa_id']}", status_code=303)

    return app


def app_desde_entorno() -> FastAPI:
    """Fábrica para uvicorn: `uvicorn bora_empresas.web.app:app_desde_entorno --factory`."""
    return crear_app()
