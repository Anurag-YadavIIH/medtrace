"""Application factory. Serve with ``uvicorn medtrace.main:create_app --factory``."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from medtrace import __version__
from medtrace.api.v1 import router as api_router
from medtrace.auth import LoginRequiredError, login_url
from medtrace.config import DEV_SIGNING_KEY, DEV_STAFF_PIN, Settings, get_settings
from medtrace.db import Base, build_engine, build_session_factory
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
    if settings.signing_key.get_secret_value() == DEV_SIGNING_KEY:
        logger.warning("Using the development signing key. Set MEDTRACE_SIGNING_KEY in production.")
    if settings.staff_pin.get_secret_value() == DEV_STAFF_PIN:
        logger.warning("Using the development staff PIN 1234. Set MEDTRACE_STAFF_PIN.")

    engine = build_engine(settings.database_url)
    # Prototype: create tables directly. Switch to Alembic migrations before production.
    Base.metadata.create_all(engine)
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
