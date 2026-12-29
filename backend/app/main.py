import logging
import os
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from redis import Redis
from rq import Worker
from sqlalchemy import text

from backend.app.api.monitoring import router as monitoring_router
from backend.app.api.routes import router
from backend.app.auth import router as auth_router
from backend.app.config import get_settings
from backend.app.db import session_factory
from backend.app.errors import AppError

log = logging.getLogger("scitrace.api")
app = FastAPI(title="Scitrace API", version="0.1.0")
for _router in (auth_router, router, monitoring_router):
    app.include_router(_router)


def _error(request: Request, status: int, code: str, message: str, details=None) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {
        "code": code, "message": message, "details": details or {},
        "request_id": getattr(request.state, "request_id", None)}})


@app.middleware("http")
async def request_context(request: Request, call_next):
    request.state.request_id = str(uuid.uuid4())
    # Refuse an obviously oversized body before it is read (allowance for multipart framing).
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > get_settings().max_upload_bytes + 64 * 1024:
        return _error(request, 413, "FILE_TOO_LARGE", "The request exceeds the upload limit.")
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    return response


@app.exception_handler(AppError)
def app_error(request: Request, error: AppError):
    return _error(request, error.status, error.code, error.message, error.details)


@app.exception_handler(RequestValidationError)
def invalid_request(request: Request, error: RequestValidationError):
    fields = [".".join(map(str, e["loc"])) for e in error.errors()]
    return _error(request, 422, "INVALID_REQUEST", "The request is invalid.", {"fields": fields})


@app.exception_handler(Exception)
def unexpected(request: Request, error: Exception):
    log.error("request_id=%s unhandled error", getattr(request.state, "request_id", None),
              exc_info=error)
    return _error(request, 500, "INTERNAL_ERROR", "Something went wrong.")


@app.get("/health/live")
def live():
    return {"status": "ok"}


@app.get("/health/worker")
def workers():
    try:
        connection = Redis.from_url(get_settings().redis_url, socket_connect_timeout=2)
        state = {"workers": Worker.count(connection=connection),
                 "scheduler": bool(connection.exists("scitrace:scheduler"))}
    except Exception:
        state = {"workers": 0, "scheduler": False}
    return JSONResponse(state, status_code=200 if state["workers"] and state["scheduler"] else 503)


@app.get("/health/ready")
def ready():
    def database():
        with session_factory()() as db:
            db.execute(text("SELECT 1 FROM projects LIMIT 1"))

    def redis():
        Redis.from_url(get_settings().redis_url, socket_connect_timeout=2).ping()

    def storage():
        root = get_settings().artifact_root
        root.mkdir(parents=True, exist_ok=True)
        if not os.access(root, os.W_OK):
            raise OSError("not writable")

    checks = {}
    for name, check in (("database", database), ("redis", redis), ("storage", storage)):
        try:
            check()
            checks[name] = "ok"
        except Exception:
            checks[name] = "unavailable"
    healthy = all(v == "ok" for v in checks.values())
    return JSONResponse({"status": "ok" if healthy else "degraded", "checks": checks},
                        status_code=200 if healthy else 503)
