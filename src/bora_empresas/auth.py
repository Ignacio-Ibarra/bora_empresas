import logging
from abc import ABC, abstractmethod

from cas import CASClient
from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from bora_empresas.auth_config import AuthSettings

logger = logging.getLogger(__name__)


class NotAuthenticated(Exception):
    """Raised from a dependency when the request has no active session."""


def current_user(request: Request) -> str:
    """El login de la sesión (autenticación: quién sos). Qué podés hacer lo decide `permisos` (autorización)."""
    user = request.session.get("user")
    if user is None:
        raise NotAuthenticated()
    return user


class AuthBackend(ABC):
    """Contract that any way of logging in (fake, CAS, whatever) must follow.

    Each backend receives the /login or /logout request and decides what to
    do: show a form, redirect to an external server, process a ticket, etc.
    Once authentication succeeds it must leave request.session["user"] set.
    """

    @abstractmethod
    def login(self, request: Request) -> Response: ...

    @abstractmethod
    def logout(self, request: Request) -> Response: ...


class FakeAuthBackend(AuthBackend):
    """Fake login: does not check a password or anything, trusts whatever
    name the user typed. Only exists to exercise sessions/Depends() before
    wiring up real CAS."""

    def login(self, request: Request) -> Response:
        user = request.query_params.get("user")
        if not user:
            return HTMLResponse("""
                <form method="get">
                    <input name="user" placeholder="usuario (lo que sea)">
                    <button type="submit">Entrar</button>
                </form>
            """)
        request.session["user"] = user
        return RedirectResponse(url="/")

    def logout(self, request: Request) -> Response:
        request.session.clear()
        return RedirectResponse(url="/login")


class CasAuthBackend(AuthBackend):
    """Login real contra un servidor CAS (el mock_cas.py local, o el CAS
    corporativo el dia de manana con solo cambiar AUTH_CAS_SERVER_URL)."""

    def __init__(self, server_url: str, service_url: str, ca_bundle: str | None = None):
        self._client = CASClient(
            version=2,
            server_url=server_url,
            service_url=service_url,
            # str -> requests usa ese archivo como CA de confianza adicional;
            # None -> True, verificacion normal con las CAs publicas de siempre.
            verify_ssl_certificate=ca_bundle if ca_bundle else True,
        )

    def login(self, request: Request) -> Response:
        ticket = request.query_params.get("ticket")
        if ticket is None:
            return RedirectResponse(url=self._client.get_login_url())

        try:
            user, _attributes, _pgtiou = self._client.verify_ticket(ticket)
        except Exception:
            logger.exception("No se pudo validar el ticket contra el CAS")
            return HTMLResponse("No se pudo validar el ticket con el CAS.", status_code=502)

        if user is None:
            return HTMLResponse("Ticket invalido o expirado.", status_code=401)

        request.session["user"] = user
        return RedirectResponse(url="/")

    def logout(self, request: Request) -> Response:
        request.session.clear()
        # redirect_url para que, tras cerrar la sesion en el CAS, el
        # navegador vuelva a nuestro /login (que va a mostrar el login
        # de nuevo, como corresponde a un logout).
        return RedirectResponse(url=self._client.get_logout_url(redirect_url=self._client.service_url))


def get_auth_backend(settings: AuthSettings) -> AuthBackend:
    if settings.backend == "fake":
        return FakeAuthBackend()
    if settings.backend == "cas":
        return CasAuthBackend(
            server_url=settings.cas_server_url,
            service_url=settings.service_url,
            ca_bundle=settings.cas_ca_bundle,
        )
    raise ValueError(f"Unknown AUTH_BACKEND: {settings.backend!r}")
