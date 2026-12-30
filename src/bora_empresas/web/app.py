"""Web app de bora_empresas (FastAPI + Jinja + Tailwind/HTMX por CDN, igual que bora_explorer).

Login por CAS (o `fake` en desarrollo) y autorización por permisos (RBAC, docs/empresas.md 3.7): cada ruta pide su permiso en el
backend; las plantillas usan `can()` solo para mostrar u ocultar. Un usuario nuevo entra sin permisos.
"""
import json
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import text
from starlette.middleware.sessions import SessionMiddleware

from bora_empresas import consultas, correcciones, pedidos, permisos
from bora_empresas.auth import NotAuthenticated, current_user, get_auth_backend
from bora_empresas.auth_config import get_auth_settings
from bora_empresas.config import get_settings
from bora_empresas.db import crear_engine
from bora_empresas.nucleo import personas as personas_n
from bora_empresas.pipeline_client import PipelineClient
from fastapi.templating import Jinja2Templates

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
templates.env.filters["cuit"] = lambda v: f"{v[:2]}-{v[2:10]}-{v[10:]}" if v and len(str(v)) == 11 and str(v).isdigit() else (v or "—")


@dataclass
class Acceso:
    """Quién es el usuario de este pedido y qué permisos tiene (se carga una vez por pedido)."""
    login: str
    permisos: frozenset[str]

    def can(self, permiso: str) -> bool:
        if permiso not in permisos.PERMISOS:
            raise ValueError(f"permiso desconocido: {permiso!r}")
        return permiso in self.permisos


def acceso_actual(request: Request, login: str = Depends(current_user)) -> Acceso:
    """Autenticado + permisos. La primera vez que el usuario entra en la sesión se crea (sin permisos) o se actualiza su ingreso."""
    if getattr(request.state, "acceso", None) is None:
        with request.app.state.engine.begin() as conn:
            if not request.session.get("registrado"):
                permisos.registrar_ingreso(conn, login, get_settings().owners_set)
                request.session["registrado"] = True
            request.state.acceso = Acceso(login, frozenset(permisos.permisos_de(conn, login)))
    return request.state.acceso


def requerir(permiso: str):
    """Dependencia de ruta: 403 si el usuario no tiene el permiso. Es la defensa real; esconder botones no protege nada."""
    if permiso not in permisos.PERMISOS:
        raise ValueError(f"permiso desconocido: {permiso!r}")

    def dependencia(acceso: Acceso = Depends(acceso_actual)) -> Acceso:
        if not acceso.can(permiso):
            raise HTTPException(403, f"No tenés el permiso «{permiso}»")
        return acceso

    return dependencia


def render(request: Request, nombre: str, contexto: dict, status: int = 200):
    acceso = getattr(request.state, "acceso", None)
    contexto = {**contexto, "usuario": acceso.login if acceso else None, "can": acceso.can if acceso else (lambda p: False)}
    return templates.TemplateResponse(request, nombre, contexto, status_code=status)


def crear_app(dsn: str | None = None, schema: str | None = None, auth_schema: str | None = None) -> FastAPI:
    settings = get_settings()
    dsn = dsn or settings.dsn
    schema = schema or settings.schema_name
    auth_schema = auth_schema or settings.auth_schema_name
    auth_settings = get_auth_settings()
    auth_backend = get_auth_backend(auth_settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if not dsn:
            raise RuntimeError("Falta BORA_EMPRESAS_DSN (ver .env.example).")
        app.state.engine = crear_engine(dsn, schema, auth_schema)
        with app.state.engine.begin() as conn:
            permisos.sincronizar_catalogo(conn)           # el catálogo de permisos sale del código
        worker = None
        if settings.pedidos_worker and settings.pipeline_url and settings.pipeline_token:
            worker = pedidos.Worker(app.state.engine, PipelineClient(settings.pipeline_url, settings.pipeline_token, timeout=60.0))
            worker.iniciar()
        yield
        if worker:
            worker.parar()
        app.state.engine.dispose()

    app = FastAPI(title="BORA Empresas", lifespan=lifespan)
    app.add_middleware(SessionMiddleware, secret_key=auth_settings.session_secret_key, https_only=False)

    @app.exception_handler(NotAuthenticated)
    def ir_al_login(request: Request, exc: NotAuthenticated):
        return RedirectResponse(url="/login")

    @app.exception_handler(HTTPException)
    def error_http(request: Request, exc: HTTPException):
        if exc.status_code == 403:
            return render(request, "sin_permiso.html", {"detalle": exc.detail}, 403)
        return HTMLResponse(f"<h1>{exc.status_code}</h1><p>{exc.detail}</p>", status_code=exc.status_code)

    # Entrada y salida del login: nunca piden estar logueado.
    @app.get("/login")
    def login(request: Request):
        return auth_backend.login(request)

    @app.get("/logout")
    def logout(request: Request):
        return auth_backend.logout(request)

    protegido = APIRouter(dependencies=[Depends(acceso_actual)])

    @protegido.get("/", dependencies=[Depends(requerir("empresa.ver"))])
    def lista(request: Request, q: str | None = None):
        with request.app.state.engine.connect() as conn:
            empresas = consultas.listar_empresas(conn, q)
        return render(request, "lista.html", {"empresas": empresas, "q": q or ""})

    @protegido.get("/empresa/{empresa_id}", dependencies=[Depends(requerir("empresa.ver"))])
    def ficha(request: Request, empresa_id: int, hasta: str | None = None):
        fecha = None
        if hasta:
            try:
                fecha = date.fromisoformat(hasta).isoformat()
            except ValueError:
                raise HTTPException(400, "La fecha tiene que ser AAAA-MM-DD") from None
        ver_docs = request.state.acceso.can("persona.ver_documento")
        with request.app.state.engine.connect() as conn:
            datos = consultas.obtener_empresa(conn, empresa_id, ver_documentos=ver_docs)
            if datos is None:
                raise HTTPException(404, "La empresa no existe")
            datos["hasta"] = fecha
            datos["texto_a_fecha"] = consultas.ficha_a_fecha(conn, empresa_id, fecha, ver_docs) if fecha else None
            nombre = consultas.razon_social_a_fecha(conn, empresa_id, fecha) if fecha else None
            if nombre:                                      # el título también sigue a la denominación de esa fecha
                datos["empresa"] = {**datos["empresa"], "razon_social": nombre}
        return render(request, "empresa.html", datos)

    def _evento(conn, evento_id: int) -> dict:
        fila = conn.execute(text("select * from evento where evento_id = :i"), {"i": evento_id}).mappings().first()
        if fila is None:
            raise HTTPException(404, "El evento no existe")
        return dict(fila)

    def _form(request: Request, ev: dict, error: str | None = None, texto: str | None = None, status: int = 200):
        return render(
            request, "evento.html",
            {"ev": ev, "error": error, "texto": texto if texto is not None else correcciones.datos_a_texto(ev["datos"]),
             "original": correcciones.datos_a_texto(ev["datos_original"])},
            status,
        )

    @protegido.get("/evento/{evento_id}", dependencies=[Depends(requerir("evento.corregir"))])
    def ver_evento(request: Request, evento_id: int):
        with request.app.state.engine.connect() as conn:
            return _form(request, _evento(conn, evento_id))

    @protegido.post("/evento/{evento_id}", dependencies=[Depends(requerir("evento.corregir"))])
    def corregir(request: Request, evento_id: int, datos: str = Form(...), descartado: str | None = Form(None)):
        login = request.state.acceso.login
        with request.app.state.engine.begin() as conn:
            ev = _evento(conn, evento_id)
            try:
                correcciones.corregir_evento(conn, evento_id, login, datos=json.loads(datos), descartado=descartado is not None)
            except (json.JSONDecodeError, correcciones.CorreccionInvalida) as exc:
                return _form(request, ev, error=str(exc), texto=datos, status=400)
            permisos.auditar(conn, login, "evento.corregir", ev["empresa_id"],
                             {"evento_id": evento_id, "aviso": ev["aviso_id_bora"], "clase": ev["clase"], "descartado": descartado is not None})
        return RedirectResponse(f"/empresa/{ev['empresa_id']}", status_code=303)

    @protegido.post("/evento/{evento_id}/restaurar", dependencies=[Depends(requerir("evento.corregir"))])
    def restaurar(request: Request, evento_id: int):
        login = request.state.acceso.login
        with request.app.state.engine.begin() as conn:
            ev = _evento(conn, evento_id)
            correcciones.restaurar_evento(conn, evento_id)
            permisos.auditar(conn, login, "evento.restaurar", ev["empresa_id"], {"evento_id": evento_id, "aviso": ev["aviso_id_bora"], "clase": ev["clase"]})
        return RedirectResponse(f"/empresa/{ev['empresa_id']}", status_code=303)

    def _persona(conn, persona_id: int) -> dict:
        fila = conn.execute(text("select * from persona where persona_id = :i"), {"i": persona_id}).mappings().first()
        if fila is None:
            raise HTTPException(404, "La persona no existe")
        return dict(fila)

    def _otras_empresas(conn, pr: dict) -> list[dict]:
        """Las otras empresas donde figura la misma persona (la corrección es global)."""
        if pr.get("persona_fisica_id") is None:
            return []
        return [e for e in personas_n.empresas_de(conn, pr["persona_fisica_id"]) if e["empresa_id"] != pr["empresa_id"]]

    def _form_persona(request: Request, pr: dict, otras: list[dict], error: str | None = None, valores: dict | None = None, status: int = 200,
                      confirmar: bool = False, existente: list[dict] | None = None):
        valores = valores or {"nombre": pr["nombre"], "dni": pr["dni"] or "", "cuit": pr["cuit"] or ""}
        return render(request, "persona.html", {"pr": pr, "error": error, "v": valores, "otras": otras, "confirmar": confirmar, "existente": existente}, status)

    # Editar una persona muestra su DNI y CUIT en claro: pide también el permiso de verlos.
    _editar_persona = [Depends(requerir("persona.corregir")), Depends(requerir("persona.ver_documento"))]

    @protegido.get("/persona/{persona_id}", dependencies=_editar_persona)
    def ver_persona(request: Request, persona_id: int):
        with request.app.state.engine.connect() as conn:
            pr = _persona(conn, persona_id)
            return _form_persona(request, pr, _otras_empresas(conn, pr))

    @protegido.post("/persona/{persona_id}", dependencies=_editar_persona)
    def corregir_persona(request: Request, persona_id: int, nombre: str = Form(""), dni: str = Form(""), cuit: str = Form(""),
                         confirmar: str = Form(""), unir: str = Form("")):
        login = request.state.acceso.login
        valores = {"nombre": nombre, "dni": dni, "cuit": cuit}
        with request.app.state.engine.begin() as conn:
            pr = _persona(conn, persona_id)
            otras = _otras_empresas(conn, pr)
            if otras and not confirmar:                       # la corrección es global: antes de aplicarla se muestran las otras empresas
                return _form_persona(request, pr, otras, valores=valores, confirmar=True)
            try:
                if pr.get("persona_fisica_id") is not None:
                    resultado = personas_n.corregir(conn, pr["persona_fisica_id"], login, nombre=nombre, dni=dni, cuit=cuit, unir=bool(unir))
                    cambios, otros_datos = resultado.cambios, {"empresas": resultado.empresas, "unida_con": resultado.unida_con}
                else:                                         # persona sin mapa a la persona global (no debería pasar): corrección de esta empresa
                    cambios, otros_datos = correcciones.corregir_persona(conn, persona_id, login, nombre=nombre, dni=dni, cuit=cuit), {}
            except personas_n.PersonaExistente as exc:
                return _form_persona(request, pr, otras, error=str(exc), valores=valores, confirmar=True, existente=exc.empresas)
            except (correcciones.CorreccionInvalida, personas_n.IdentidadContradictoria) as exc:
                return _form_persona(request, pr, otras, error=str(exc), valores=valores, status=400)
            # la auditoría guarda qué campos cambiaron y los números enmascarados, nunca en claro
            enmascarado = {k: [permisos.enmascarar_numero(a) if k != "nombre" and a else a, permisos.enmascarar_numero(b) if k != "nombre" and b else b]
                           for k, (a, b) in cambios.items()}
            permisos.auditar(conn, login, "persona.corregir", pr["empresa_id"], {"persona_id": persona_id, "cambios": enmascarado, **otros_datos})
        return RedirectResponse(f"/empresa/{pr['empresa_id']}", status_code=303)

    @protegido.post("/persona/{persona_id}/restaurar", dependencies=_editar_persona)
    def restaurar_persona(request: Request, persona_id: int):
        login = request.state.acceso.login
        with request.app.state.engine.begin() as conn:
            pr = _persona(conn, persona_id)
            if pr.get("persona_fisica_id") is not None:
                empresas = personas_n.restaurar(conn, pr["persona_fisica_id"])
            else:
                correcciones.restaurar_persona(conn, persona_id)
                empresas = [pr["empresa_id"]]
            permisos.auditar(conn, login, "persona.restaurar", pr["empresa_id"], {"persona_id": persona_id, "empresas": empresas})
        return RedirectResponse(f"/empresa/{pr['empresa_id']}", status_code=303)

    # ------------------------------------------------------------------ pedidos de alta
    def _pantalla_pedidos(request: Request, texto: str = "", errores: list[str] | None = None, avisos: list[str] | None = None, status: int = 200):
        with request.app.state.engine.connect() as conn:
            filas = conn.execute(text(
                "select p.*, e.razon_social as empresa from pedido p left join empresas e using (empresa_id) order by p.pedido_id desc limit 100"
            )).mappings().all()
        trabajando = bool(get_settings().pedidos_worker and get_settings().pipeline_url and get_settings().pipeline_token)
        return render(request, "pedidos.html", {"pedidos": [dict(f) for f in filas], "texto": texto, "errores": errores or [],
                                                "avisos": avisos or [], "trabajando": trabajando}, status)

    @protegido.get("/pedidos", dependencies=[Depends(requerir("empresa.ver"))])
    def ver_pedidos(request: Request):
        return _pantalla_pedidos(request)

    @protegido.post("/pedidos", dependencies=[Depends(requerir("empresa.pedir_alta"))])
    def pedir_alta(request: Request, cuits: str = Form("")):
        login = request.state.acceso.login
        items, errores = pedidos.parsear_lista(cuits)
        if errores or not items:
            return _pantalla_pedidos(request, cuits, errores or ["Escribí al menos un CUIT."], status=400)
        with request.app.state.engine.begin() as conn:
            creados = pedidos.crear_pedidos(conn, items, login)
            permisos.auditar(conn, login, "pedido.crear", None, {"cuits": [c["cuit"] for c in creados if c["nuevo"]]})
        repetidos = [c["cuit"] for c in creados if not c["nuevo"]]
        if repetidos:
            return _pantalla_pedidos(request, avisos=[f"{c} ya tenía un pedido en curso." for c in repetidos])
        return RedirectResponse("/pedidos", status_code=303)

    app.include_router(protegido)
    return app


def app_desde_entorno() -> FastAPI:
    """Fábrica para uvicorn: `uvicorn bora_empresas.web.app:app_desde_entorno --factory`."""
    return crear_app()
