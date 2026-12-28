"""
FastAPI Main Application Entrypoint
AI Career Preparation Agent
"""

import os
# Prevent thread-pool memory explosion in containerized environments (Render 512MB RAM)
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("VECLIB_MAXIMUM_THREADS", "1")
os.environ.setdefault("NUMEXPR_NUM_THREADS", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .api.deps import verify_internal_operational_access
from .api.router import api_router
from .api.routes.peer_room import peer_room_websocket
from .core.config import _parse_bool, get_runtime_setting, is_runtime_production, settings
from .core.logging_config import (
    ai_metrics_tracker,
    correlation_id_ctx,
    sanitize_correlation_id,
    setup_structured_logging,
)
from .db.database import engine, init_db
from .models.schemas import HealthResponse
from .services.github_agent_service import github_analysis_worker
from .services.scheduler import proactive_scheduler

# Initialize production-grade structured JSON logging
setup_structured_logging()
logger = logging.getLogger("main")

_ALLOWED_CORS_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
_ALLOWED_CORS_HEADERS = [
    "Authorization",
    "Content-Type",
    "Accept",
    "Origin",
    "X-Request-ID",
    "X-Internal-Secret",
    "X-Room-Token",
    "X-Reverse-Session-Token",
]
_API_CSP_POLICY = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
_DEFAULT_SPA_CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https://accounts.google.com https://apis.google.com; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com data:; "
    "img-src 'self' data: blob: https:; "
    "media-src 'self' blob: data:; "
    "connect-src 'self' ws: wss: https://accounts.google.com https://api.github.com; "
    "frame-src 'self' https://accounts.google.com; "
    "frame-ancestors 'none'; "
    "base-uri 'self'"
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Fail closed in production if insecure secrets or dev flags are active
    settings.validate_production_secrets()

    # Startup: Initialize database tables & seed core taxonomy — FAIL FAST on error
    logger.info("Initializing database connectivity and schema verification...")
    try:
        init_db()
    except Exception as exc:
        logger.critical("Fatal database initialization failure: %s", type(exc).__name__, exc_info=True)
        raise

    # Start proactive background scheduler
    logger.info("Starting proactive daily practice reminder scheduler...")
    proactive_scheduler.start()

    # Start bounded GitHub repository review worker
    logger.info("Starting GitHub project analysis worker...")
    github_analysis_worker.start()

    yield

    # Shutdown: Stop background workers
    logger.info("Shutting down AI Career Preparation Agent Backend...")
    github_analysis_worker.stop()
    proactive_scheduler.stop()


app = FastAPI(
    title=settings.PROJECT_NAME,
    description=(
        "Autonomous career intelligence backend powering proactive practice reminders, "
        "activity tracking, ATS analysis, and relational persistence."
    ),
    version=settings.VERSION,
    lifespan=lifespan,
    docs_url=None if settings.is_production() else "/docs",
    redoc_url=None if settings.is_production() else "/redoc",
    openapi_url=None if settings.is_production() else "/openapi.json",
)

# Restrictive CORS Configuration scoped to verified origins, methods, and headers
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.get_cors_origins(),
    allow_credentials=True,
    allow_methods=_ALLOWED_CORS_METHODS,
    allow_headers=_ALLOWED_CORS_HEADERS,
    expose_headers=["X-Request-ID", "X-Response-Time-MS", "Retry-After", "X-ATS-Recalculated", "X-ATS-Score"],
)
app.add_middleware(GZipMiddleware, minimum_size=1024)


# =============================================================================
# Global Consistent Error Handlers (No Raw Internal Exception Disclosure)
# =============================================================================

@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    cid = correlation_id_ctx.get("-")
    headers = dict(exc.headers or {})
    headers["X-Request-ID"] = cid
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "detail": exc.detail,
            "error": exc.detail if isinstance(exc.detail, str) else "Request failed",
            "status_code": exc.status_code,
            "correlation_id": cid,
        },
        headers=headers,
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    cid = correlation_id_ctx.get("-")
    safe_errors = []
    for err in exc.errors():
        safe_errors.append({
            "loc": err.get("loc", []),
            "msg": err.get("msg", "Invalid value"),
            "type": err.get("type", "validation_error"),
        })
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={
            "detail": safe_errors,
            "error": "Request validation failed.",
            "status_code": status.HTTP_422_UNPROCESSABLE_ENTITY,
            "correlation_id": cid,
        },
        headers={"X-Request-ID": cid},
    )


@app.exception_handler(SQLAlchemyError)
async def sqlalchemy_exception_handler(request: Request, exc: SQLAlchemyError):
    cid = correlation_id_ctx.get("-")
    logger.error(
        "Database error on %s %s: %s",
        request.method,
        request.url.path,
        type(exc).__name__,
        exc_info=True,
        extra={"event": "db_error", "method": request.method, "path": request.url.path},
    )
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "detail": "A database error occurred while processing your request.",
            "error": "Database error",
            "status_code": status.HTTP_500_INTERNAL_SERVER_ERROR,
            "correlation_id": cid,
        },
        headers={"X-Request-ID": cid},
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    cid = correlation_id_ctx.get("-")
    logger.error(
        "Unhandled exception on %s %s: %s",
        request.method,
        request.url.path,
        type(exc).__name__,
        exc_info=True,
        extra={"event": "unhandled_exception", "method": request.method, "path": request.url.path},
    )
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "detail": "An internal server error occurred. Please try again later.",
            "error": "Internal server error",
            "status_code": status.HTTP_500_INTERNAL_SERVER_ERROR,
            "correlation_id": cid,
        },
        headers={"X-Request-ID": cid},
    )


@app.middleware("http")
async def correlation_and_timing_middleware(request: Request, call_next):
    """Assigns validated correlation ID and monitors request duration."""
    cid = sanitize_correlation_id(request.headers.get("X-Request-ID"))
    token = correlation_id_ctx.set(cid)
    start_time = time.perf_counter()
    try:
        response = await call_next(request)
        duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
        response.headers["X-Request-ID"] = cid
        response.headers["X-Response-Time-MS"] = str(duration_ms)
        logger.info(
            "%s %s -> %s (%sms)",
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
            extra={
                "event": "http_request",
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": duration_ms,
            },
        )
        return response
    finally:
        correlation_id_ctx.reset(token)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    """Adds hardened security headers including CSP and conditional HSTS."""
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(), payment=(), usb=(), camera=(self), microphone=(self)"

    # Apply strict CSP to API endpoints and compatible CSP to SPA responses
    path = request.url.path
    if path.startswith("/api") or path == "/health":
        response.headers.setdefault("Content-Security-Policy", _API_CSP_POLICY)
    else:
        response.headers.setdefault(
            "Content-Security-Policy",
            settings.CSP_POLICY or _DEFAULT_SPA_CSP_POLICY,
        )

    # Apply HSTS ONLY when HTTPS is actually enforced
    forwarded_proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    is_https_request = request.url.scheme == "https" or forwarded_proto == "https"
    hsts_enabled = _parse_bool(get_runtime_setting("ENABLE_HSTS", "ENABLE_HSTS"), False)
    if (hsts_enabled or is_runtime_production()) and is_https_request:
        response.headers["Strict-Transport-Security"] = (
            f"max-age={settings.HSTS_MAX_AGE_SECONDS}; includeSubDomains"
        )

    if path.startswith("/api/auth"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


# Mount Unified API Router
app.include_router(api_router)

# Support root-level WebSocket path /ws/peer-room/{room_id} in addition to /api/ws/peer-room/{room_id}
app.add_api_websocket_route("/ws/peer-room/{room_id}", peer_room_websocket)


@app.get("/health", response_model=HealthResponse, tags=["System"])
@app.get("/api/health", response_model=HealthResponse, tags=["System"])
def health_check():
    """System liveness probe."""
    return HealthResponse(
        status="healthy",
        service=settings.PROJECT_NAME,
        version=settings.VERSION,
        schedulerActive=proactive_scheduler.is_running,
    )


@app.get("/api/ready", tags=["System"])
def readiness_check():
    """Readiness probe verifying database responsiveness (plus safe Redis status) without disclosing internal errors."""
    from .core.redis_client import get_redis_status

    cid = correlation_id_ctx.get("-")
    redis_status = get_redis_status()
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {
            "status": "ready",
            "database": "connected",
            "redis": redis_status,
            "scheduler": "running" if proactive_scheduler.is_running else "idle",
            "version": settings.VERSION,
        }
    except Exception:
        logger.error("Readiness check failed", exc_info=True)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "status": "not_ready",
                "database": "disconnected",
                "redis": redis_status,
                "error": "Database connectivity check failed.",
                "correlation_id": cid,
            },
            headers={"X-Request-ID": cid},
        )


@app.get(
    "/api/monitoring/metrics",
    tags=["System"],
    dependencies=[Depends(verify_internal_operational_access)],
)
def telemetry_metrics():
    """Protected telemetry metrics endpoint (requires X-Internal-Secret or admin JWT)."""
    return {
        "status": "healthy",
        "service": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "scheduler": proactive_scheduler.get_status(),
        "ai_metrics": ai_metrics_tracker.get_metrics(),
    }


# -------------------------------------------------------------------------
# Static Frontend Files (Unified Full-Stack Production Deployment)
# -------------------------------------------------------------------------
DIST_DIR = Path(__file__).resolve().parent.parent.parent / "dist"

if DIST_DIR.is_dir():
    assets_dir = DIST_DIR / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    _DIST_ROOT = DIST_DIR.resolve()

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str):
        if full_path.startswith(("api", "health", "docs", "redoc", "openapi.json")):
            raise HTTPException(status_code=404, detail="Not Found")

        # Strict path traversal containment guard
        target_file = (DIST_DIR / full_path).resolve()
        if not target_file.is_relative_to(_DIST_ROOT):
            raise HTTPException(status_code=403, detail="Access denied.")

        if target_file.is_file():
            return FileResponse(str(target_file))

        index_file = (DIST_DIR / "index.html").resolve()
        if index_file.is_file() and index_file.is_relative_to(_DIST_ROOT):
            return FileResponse(str(index_file))
        raise HTTPException(status_code=404, detail="Frontend index.html not found")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=False)
