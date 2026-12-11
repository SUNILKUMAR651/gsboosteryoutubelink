from __future__ import annotations

import logging
import re
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from services.api.app.core.config import get_settings
from services.api.app.db.seed import seed_defaults
from services.api.app.db.session import SessionLocal, init_db
from services.api.app.routers import admin, auth, billing, documents, jobs, lectures, workspace

logging.basicConfig(
    level=logging.INFO,
    format='{"time":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","message":"%(message)s"}',
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    db = SessionLocal()
    try:
        seed_defaults(db)
    finally:
        db.close()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.APP_NAME,
        version="1.0.0",
        description="BoardVerse AI — Visual Lecture Board Extraction & PDF Generation SaaS API",
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def attach_request_id(request: Request, call_next):
        req_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.request_id = req_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = req_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        return response

    # Register CORSMiddleware last so it wraps all routes, middlewares, and error handlers.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_origin_regex=settings.CORS_ORIGIN_REGEX or None,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID", "Content-Disposition"],
    )

    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException):
        req_id = getattr(request.state, "request_id", str(uuid.uuid4()))
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "request_id": req_id,
                "error_code": f"HTTP_{exc.status_code}",
                "message": str(exc.detail),
            },
        )

    def _cors_headers_for_origin(origin: str | None) -> dict[str, str]:
        if not origin:
            return {}
        allowed = origin in settings.cors_origin_list or bool(
            settings.CORS_ORIGIN_REGEX and re.fullmatch(settings.CORS_ORIGIN_REGEX, origin)
        )
        if not allowed:
            return {}
        return {
            "Access-Control-Allow-Origin": origin,
            "Access-Control-Allow-Credentials": "true",
            "Access-Control-Expose-Headers": "X-Request-ID, Content-Disposition",
            "Vary": "Origin",
        }

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        req_id = getattr(request.state, "request_id", str(uuid.uuid4()))
        logger.exception("Unhandled exception on %s %s (request_id=%s)", request.method, request.url.path, req_id)
        return JSONResponse(
            status_code=500,
            headers=_cors_headers_for_origin(request.headers.get("origin")),
            content={
                "request_id": req_id,
                "error_code": "INTERNAL_SERVER_ERROR",
                "message": "An unexpected server error occurred. Please retry.",
            },
        )

    @app.get("/")
    def root():
        return {
            "status": "ok",
            "service": "boardverse-api",
            "env": settings.APP_ENV,
            "health": "/health",
            "docs": "/docs",
            "api_prefix": settings.API_V1_PREFIX,
        }

    @app.get("/health")
    def health():
        return {"status": "ok", "service": "boardverse-api", "env": settings.APP_ENV}

    prefix = settings.API_V1_PREFIX
    app.include_router(auth.router, prefix=prefix)
    app.include_router(auth.users_router, prefix=prefix)
    app.include_router(workspace.router, prefix=prefix)
    app.include_router(lectures.router, prefix=prefix)
    app.include_router(jobs.router, prefix=prefix)
    app.include_router(documents.router, prefix=prefix)
    app.include_router(billing.router, prefix=prefix)
    app.include_router(admin.router, prefix=prefix)

    return app


app = create_app()
