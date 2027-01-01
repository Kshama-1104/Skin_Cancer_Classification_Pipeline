"""FastAPI entrypoint for the Skin Cancer Classification AI Platform API (Phases 1 & 2)."""

from __future__ import annotations

from contextlib import asynccontextmanager
import re
from typing import Optional
import uuid

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from api.app.api.v1.endpoints.health import router as health_router
from api.app.api.v1.router import api_v1_router
from api.app.auth.rate_limit import DatabaseRateLimiter, SlidingWindowRateLimiter, _parse_ip
from api.app.core.config import RESEARCH_DISCLAIMER, Settings, get_settings
from api.app.core.exceptions import (
    ApiBaseError,
    QuotaExceededError,
    RateLimitExceededError,
)
from api.app.core.logging import configure_logging, get_logger
from api.app.db.base import Base
from api.app.db.session import create_db_engine, create_session_factory
from api.app.research.job_manager import ResearchJobManager
from api.app.schemas.errors import ErrorResponse
from api.app.services.image_service import ImageValidationService
from api.app.services.inference_service import InferenceService


LOGGER = get_logger("main")
SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_API_STRICT_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
_DOCS_COMPAT_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "img-src 'self' data: https://fastapi.tiangolo.com; "
    "font-src 'self' https://cdn.jsdelivr.net data:; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'"
)


def _is_trusted_https_request(scope: Scope, req_headers: Headers, settings: Settings) -> bool:
    """Return True only when TLS terminated locally or at a configured trusted proxy."""
    if str(scope.get("scheme", "")).lower() == "https":
        return True
    trusted_nets = settings.trusted_proxy_networks
    if not trusted_nets:
        return False
    client = scope.get("client")
    peer_host = client[0] if client and len(client) > 0 else ""
    peer_ip = _parse_ip(peer_host)
    if peer_ip is None or not any(peer_ip in net for net in trusted_nets):
        return False
    proto_raw = req_headers.get("x-forwarded-proto", "").strip()
    if not proto_raw:
        return False
    proto_hops = [part.strip().lower() for part in proto_raw.split(",") if part.strip()]
    return bool(proto_hops and proto_hops[-1] == "https")


def _apply_security_headers(
    headers: MutableHeaders,
    *,
    path: str,
    request_id: str,
    settings: Settings,
    emit_hsts: bool,
) -> None:
    api_prefix = settings.api_v1_prefix.rstrip("/")
    is_api_route = path == api_prefix or path.startswith(f"{api_prefix}/")
    is_docs_route = settings.effective_api_docs_enabled and path in (
        "/docs",
        "/docs/oauth2-redirect",
        "/redoc",
    )
    headers["X-Request-ID"] = request_id
    headers["X-Content-Type-Options"] = "nosniff"
    headers["X-Frame-Options"] = "DENY"
    headers["Referrer-Policy"] = "no-referrer"
    headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    headers["Content-Security-Policy"] = _DOCS_COMPAT_CSP if is_docs_route else _API_STRICT_CSP
    if is_api_route:
        headers["Cache-Control"] = "no-store"
        headers["Pragma"] = "no-cache"
    if emit_hsts:
        headers["Strict-Transport-Security"] = (
            f"max-age={settings.hsts_max_age_seconds}; includeSubDomains"
        )


class SecurityHeadersAndRequestContextMiddleware:
    """Outermost pure ASGI middleware enforcing request IDs and HTTP security headers."""

    def __init__(self, app: ASGIApp, *, settings: Settings) -> None:
        self.app = app
        self.settings = settings

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        req_headers = Headers(scope=scope)
        incoming_id = req_headers.get("x-request-id", "")
        request_id = incoming_id if SAFE_REQUEST_ID_RE.match(incoming_id) else str(uuid.uuid4())
        scope.setdefault("state", {})["request_id"] = request_id

        path = scope.get("path", "")
        emit_hsts = self.settings.enable_hsts and _is_trusted_https_request(scope, req_headers, self.settings)

        async def send_with_security_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                _apply_security_headers(
                    MutableHeaders(scope=message),
                    path=path,
                    request_id=request_id,
                    settings=self.settings,
                    emit_hsts=emit_hsts,
                )
            await send(message)

        await self.app(scope, receive, send_with_security_headers)

API_DESCRIPTION = f"""
Skin Cancer Classification AI Platform API exposing verified PyTorch inference, developer accounts,
Argon2id + JWT authentication, and HMAC-SHA256 API key management.

### Authentication
- Register via `POST /api/v1/auth/register` and login via `POST /api/v1/auth/login` for JWT Bearer tokens.
- Create an API key via `POST /api/v1/api-keys` (raw secret shown once) and pass it as `Authorization: Bearer <api_key>` to `POST /api/v1/predict`.

### Research Disclaimer
{RESEARCH_DISCLAIMER}
"""


def _register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(RateLimitExceededError)
    async def handle_rate_limit(request: Request, exc: RateLimitExceededError) -> JSONResponse:
        req_id = getattr(request.state, "request_id", None)
        body = ErrorResponse(
            error_code=exc.error_code,
            message=exc.message,
            request_id=req_id,
            detail=exc.detail,
        )
        return JSONResponse(
            status_code=exc.status_code,
            content=body.model_dump(),
            headers={"Retry-After": str(exc.retry_after_seconds)},
        )

    @app.exception_handler(QuotaExceededError)
    async def handle_quota_limit(request: Request, exc: QuotaExceededError) -> JSONResponse:
        req_id = getattr(request.state, "request_id", None)
        body = ErrorResponse(
            error_code=exc.error_code,
            message=exc.message,
            request_id=req_id,
            detail=exc.detail,
        )
        return JSONResponse(
            status_code=exc.status_code,
            content=body.model_dump(),
            headers={"Retry-After": str(exc.retry_after_seconds)},
        )

    @app.exception_handler(ApiBaseError)
    async def handle_api_error(request: Request, exc: ApiBaseError) -> JSONResponse:
        req_id = getattr(request.state, "request_id", None)
        body = ErrorResponse(
            error_code=exc.error_code,
            message=exc.message,
            request_id=req_id,
            detail=exc.detail,
        )
        return JSONResponse(status_code=exc.status_code, content=body.model_dump())

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        del exc
        req_id = getattr(request.state, "request_id", None)
        body = ErrorResponse(
            error_code="validation_error",
            message="Invalid request payload or missing required field.",
            request_id=req_id,
        )
        return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, content=body.model_dump())

    @app.exception_handler(HTTPException)
    async def handle_http_exception(request: Request, exc: HTTPException) -> JSONResponse:
        req_id = getattr(request.state, "request_id", None)
        body = ErrorResponse(
            error_code="http_error",
            message=str(exc.detail) if exc.status_code < 500 else "Internal server error.",
            request_id=req_id,
        )
        return JSONResponse(
            status_code=exc.status_code,
            content=body.model_dump(),
            headers=exc.headers,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        req_id = getattr(request.state, "request_id", None) or str(uuid.uuid4())
        # Emit exception class only (never raw exception text) to prevent credential/DSN leakage in logs.
        LOGGER.error(
            "Unhandled server exception (request_id=%s, error_type=%s)",
            req_id,
            type(exc).__name__,
        )
        body = ErrorResponse(
            error_code="internal_server_error",
            message="An unexpected internal server error occurred.",
            request_id=req_id,
        )
        resp = JSONResponse(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, content=body.model_dump())
        settings: Settings = request.app.state.settings
        emit_hsts = settings.enable_hsts and _is_trusted_https_request(
            request.scope, Headers(scope=request.scope), settings
        )
        _apply_security_headers(
            resp.headers,
            path=request.url.path,
            request_id=req_id,
            settings=settings,
            emit_hsts=emit_hsts,
        )
        return resp


def create_app(custom_settings: Optional[Settings] = None) -> FastAPI:
    """Build FastAPI application with explicit DB, storage, & model lifecycle."""
    settings = custom_settings or get_settings()
    settings.validate_runtime_security(role="api" if settings.app_env in ("production", "staging") else None)
    configure_logging(level=settings.log_level, json_format=settings.log_json)

    db_engine = create_db_engine(settings)
    session_factory = create_session_factory(db_engine)
    inference_service = InferenceService(settings=settings)
    image_service = ImageValidationService(settings=settings)
    fallback_limiter = SlidingWindowRateLimiter()
    rate_limiter = DatabaseRateLimiter(
        session_factory=session_factory,
        settings=settings,
        fallback_limiter=fallback_limiter,
    )
    research_job_manager = ResearchJobManager(
        settings=settings,
        session_factory=session_factory,
        image_service=image_service,
        model_registry=inference_service.registry,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if settings.database_url.startswith("sqlite"):
            Base.metadata.create_all(bind=db_engine)
        LOGGER.info(
            "Initializing Core AI Platform API (role_mode=%s, embedded_worker=%s, storage=%s)...",
            settings.research_role_mode,
            settings.effective_embedded_worker_enabled,
            app.state.research_job_manager.storage.backend_name,
        )
        app.state.inference_service.initialize()
        if settings.effective_embedded_worker_enabled:
            app.state.research_job_manager.start()
        else:
            app.state.research_job_manager.init_api_mode()
        yield
        LOGGER.info("Shutting down Core AI Platform API services...")
        app.state.research_job_manager.shutdown()
        app.state.inference_service.shutdown()
        app.state.db_engine.dispose()

    docs_enabled = settings.effective_api_docs_enabled
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=API_DESCRIPTION,
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
        lifespan=lifespan,
    )

    app.state.settings = settings
    app.state.db_engine = db_engine
    app.state.session_factory = session_factory
    app.state.inference_service = inference_service
    app.state.image_service = image_service
    app.state.rate_limiter = rate_limiter
    app.state.auth_rate_limiter = rate_limiter
    app.state.research_rate_limiter = rate_limiter
    app.state.research_job_manager = research_job_manager

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    )
    app.add_middleware(SecurityHeadersAndRequestContextMiddleware, settings=settings)

    _register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(api_v1_router, prefix=settings.api_v1_prefix)
    return app


app = create_app()
