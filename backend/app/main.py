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
import uuid
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, status
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from .core.config import settings
from .core.logging_config import setup_structured_logging, correlation_id_ctx, ai_metrics_tracker
from .db.database import init_db
from .api.router import api_router
from .services.scheduler import proactive_scheduler
from .services.github_agent_service import github_analysis_worker
from .models.schemas import HealthResponse

# Initialize production-grade structured JSON logging
setup_structured_logging()
logger = logging.getLogger("main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Fail closed in production if insecure secrets or dev flags are active
    settings.validate_production_secrets()

    # Startup: Initialize database tables & seed data
    logger.info("Initializing SQLite database tables and core taxonomy...")
    try:
        init_db()
    except Exception as exc:
        logger.error(f"Database initialization encountered an error: {exc}")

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
        "activity tracking, ATS analysis, and SQLite persistence."
    ),
    version=settings.VERSION,
    lifespan=lifespan
)

# CORS Configuration allowing Vite frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def correlation_and_timing_middleware(request, call_next):
    """Assigns unique correlation ID and monitors request duration."""
    cid = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    token = correlation_id_ctx.set(cid)
    start_time = time.perf_counter()
    try:
        response = await call_next(request)
        duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
        response.headers["X-Request-ID"] = cid
        response.headers["X-Response-Time-MS"] = str(duration_ms)
        logger.info(
            f"{request.method} {request.url.path} -> {response.status_code} ({duration_ms}ms)",
            extra={
                "event": "http_request",
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": duration_ms
            }
        )
        return response
    finally:
        correlation_id_ctx.reset(token)


@app.middleware("http")
async def add_security_headers(request, call_next):
    """Adds essential production security headers to all HTTP responses."""
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    if request.url.path.startswith("/api/auth"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


# Mount Unified API Router
app.include_router(api_router)

# Support root-level WebSocket path /ws/peer-room/{room_id} in addition to /api/ws/peer-room/{room_id}
from .api.routes.peer_room import peer_room_websocket
app.add_api_websocket_route("/ws/peer-room/{room_id}", peer_room_websocket)


@app.get("/health", response_model=HealthResponse, tags=["System"])
@app.get("/api/health", response_model=HealthResponse, tags=["System"])
def health_check():
    """System health check probe."""
    return HealthResponse(
        status="healthy",
        service=settings.PROJECT_NAME,
        version=settings.VERSION,
        schedulerActive=proactive_scheduler.is_running
    )


@app.get("/api/ready", tags=["System"])
def readiness_check():
    """Readiness probe verifying SQLite database responsiveness and scheduler state."""
    try:
        from .db.database import engine
        from sqlalchemy import text
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {
            "status": "ready",
            "database": "connected",
            "scheduler": "running" if proactive_scheduler.is_running else "idle",
            "version": settings.VERSION
        }
    except Exception as exc:
        logger.error(f"Readiness check failed: {exc}")
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "status": "not_ready",
                "database": "disconnected",
                "error": str(exc)
            }
        )


@app.get("/api/monitoring/metrics", tags=["System"])
def telemetry_metrics():
    """Telemetry metrics endpoint for observability, latency, and AI provider reliability."""
    return {
        "status": "healthy",
        "service": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "scheduler": proactive_scheduler.get_status(),
        "ai_metrics": ai_metrics_tracker.get_metrics()
    }


# -------------------------------------------------------------------------
# Static Frontend Files (Unified Full-Stack Production Deployment)
# -------------------------------------------------------------------------
from pathlib import Path
from fastapi import HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

DIST_DIR = Path(__file__).resolve().parent.parent.parent / "dist"

if DIST_DIR.is_dir():
    assets_dir = DIST_DIR / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str):
        # Exclude backend API and documentation routes
        if full_path.startswith(("api", "health", "docs", "redoc", "openapi.json")):
            raise HTTPException(status_code=404, detail="Not Found")
        
        target_file = DIST_DIR / full_path
        if target_file.is_file():
            return FileResponse(str(target_file))
        
        index_file = DIST_DIR / "index.html"
        if index_file.is_file():
            return FileResponse(str(index_file))
        raise HTTPException(status_code=404, detail="Frontend index.html not found")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
