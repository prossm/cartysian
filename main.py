"""FastAPI app entrypoint."""
from __future__ import annotations

import base64
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi import FastAPI, Request
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.base import BaseHTTPMiddleware

from config import env_config, setup_logging
from db import engine
from routes import dashboard as dashboard_router
from routes import items as items_router
from routes import orders as orders_router
from routes import schedules as schedules_router
from routes import settings as settings_router
from services import scheduler as sched_svc

ROOT = Path(__file__).resolve().parent
log = logging.getLogger(__name__)


def run_migrations() -> None:
    (ROOT / "data").mkdir(exist_ok=True)
    cfg = AlembicConfig(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", env_config().database_url)
    command.upgrade(cfg, "head")


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    log.info("starting Instacart Staples")
    run_migrations()
    sched_svc.init_scheduler()
    try:
        yield
    finally:
        log.info("shutting down")
        sched_svc.shutdown_scheduler()
        engine.dispose()


class BasicAuthMiddleware(BaseHTTPMiddleware):
    """Simple basic auth, only enforced if BASIC_AUTH_USER is set in env."""

    def __init__(self, app, user: str, password: str):
        super().__init__(app)
        self.user = user
        self.password = password

    async def dispatch(self, request: Request, call_next):
        auth = request.headers.get("authorization", "")
        if not auth.lower().startswith("basic "):
            return self._challenge()
        try:
            decoded = base64.b64decode(auth.split(" ", 1)[1]).decode("utf-8", errors="ignore")
            user, _, pw = decoded.partition(":")
        except Exception:
            return self._challenge()
        if user != self.user or pw != self.password:
            return self._challenge()
        return await call_next(request)

    def _challenge(self) -> Response:
        return Response(
            "Authentication required",
            status_code=401,
            headers={"WWW-Authenticate": 'Basic realm="instacart-staples"'},
        )


def create_app() -> FastAPI:
    cfg = env_config()
    app = FastAPI(title="Instacart Staples", lifespan=lifespan)

    if cfg.basic_auth_user and cfg.basic_auth_pass:
        app.add_middleware(BasicAuthMiddleware, user=cfg.basic_auth_user, password=cfg.basic_auth_pass)

    templates = Jinja2Templates(directory=str(ROOT / "templates"))
    app.state.templates = templates

    static_dir = ROOT / "static"
    static_dir.mkdir(exist_ok=True)
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    app.include_router(dashboard_router.router)
    app.include_router(items_router.router)
    app.include_router(schedules_router.router)
    app.include_router(orders_router.router)
    app.include_router(settings_router.router)

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    cfg = env_config()
    uvicorn.run("main:app", host=cfg.app_host, port=cfg.app_port, reload=False)
