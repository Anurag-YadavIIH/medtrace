"""Application factory. Serve with ``uvicorn medtrace.main:create_app --factory``."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from medtrace import __version__
from medtrace.api.v1 import router as api_router
from medtrace.auth import LoginRequiredError, login_url
from medtrace.config import Settings, get_settings
from medtrace.db import build_engine, build_session_factory, prepare_database
from medtrace.domain.errors import DomainError
from medtrace.http_errors import status_for
from medtrace.seed import seed_demo_data
from medtrace.services.druginfo import DrugInfoClient
from medtrace.services.qr import QrSigner
from medtrace.web.routes import TEMPLATES, public, staff

logger = logging.getLogger("medtrace")
SESSION_HOURS = 12


def create_app(settings: Settings | None = None, druginfo: DrugInfoClient | None = None) -> FastAPI:
    settings = settings or get_settings()
    insecure = settings.insecure_defaults()
    if insecure and settings.public_deployment:
        # Never serve real traffic with the public development secrets from the repo.
        return _setup_needed_app(insecure)
    for name in insecure:
        logger.warning("Using the development value of %s. Set it before going live.", name)

    engine = build_engine(settings.database_url)
    # Prototype: create tables directly. Switch to Alembic migrations before production.
    prepare_database(engine)
    session_factory = build_session_factory(engine)
    if settings.seed_demo_data:
        with session_factory() as session:
            seed_demo_data(session)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        engine.dispose()  # close pooled connections on shutdown

    app = FastAPI(title="MedTrace", version=__version__, lifespan=lifespan)
    app.state.session_factory = session_factory
    app.state.staff_pin = settings.staff_pin.get_secret_value()
    app.state.druginfo = druginfo or DrugInfoClient(enabled=settings.openfda_enabled)
    app.state.signer = QrSigner(
        base_url=settings.public_base_url,
        key=settings.signing_key.get_secret_value().encode(),
        sig_length=settings.signature_length,
    )
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.session_secret.get_secret_value(),
        session_cookie="medtrace_staff",
        max_age=SESSION_HOURS * 3600,
        same_site="lax",  # blocks cross-site form posts riding on the cookie
        https_only=settings.uses_https,
    )

    app.mount("/static", StaticFiles(directory=Path(__file__).parent / "web" / "static"))
    app.include_router(api_router)
    app.include_router(public)
    app.include_router(staff)

    @app.exception_handler(LoginRequiredError)
    async def _login_required(request: Request, exc: LoginRequiredError) -> Response:
        if request.url.path.startswith("/api/"):
            return JSONResponse(
                {"error": {"code": "login_required", "message": "Staff sign-in required."}},
                status_code=401,
            )
        return RedirectResponse(login_url(exc.next_path), status_code=303)

    @app.exception_handler(DomainError)
    async def _domain_error(request: Request, exc: DomainError) -> Response:
        code = status_for(exc)
        if request.url.path.startswith("/api/"):
            return JSONResponse(
                {"error": {"code": exc.code, "message": exc.message}}, status_code=code
            )
        return TEMPLATES.TemplateResponse(
            request, "error.html", {"message": exc.message, "code": exc.code}, status_code=code
        )

    @app.get("/health", tags=["ops"])
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    return app


def _setup_needed_app(missing: list[str]) -> FastAPI:
    """A one-page app shown on a public host until its secrets are set."""
    items = "".join(f"<li><code>{name}</code></li>" for name in missing)
    page = (
        "<!doctype html><meta name=viewport content='width=device-width,initial-scale=1'>"
        "<title>MedTrace setup</title><body style='font:16px/1.5 system-ui;max-width:640px;"
        "margin:40px auto;padding:0 16px'><h1>MedTrace needs setting up</h1>"
        "<p>Add these environment variables in your hosting dashboard "
        "(Vercel: Project &gt; Settings &gt; Environment Variables), then redeploy:</p>"
        f"<ul>{items}</ul><p>Use a long random value for the keys and a PIN only staff know."
        "</p></body>"
    )
    app = FastAPI(title="MedTrace (setup needed)", version=__version__)

    @app.api_route("/{_path:path}", methods=["GET", "POST"], include_in_schema=False)
    def setup_needed(_path: str) -> HTMLResponse:
        return HTMLResponse(page, status_code=503)

    return app
