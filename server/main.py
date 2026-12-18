"""FastAPI application for THE FLUSSINATOR dashboard.

Run everything with ``python run.py``. ``create_app`` is a factory so tests can
spin up an isolated data directory without touching the real workspace.
"""
from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from core.config import DEFAULT_MODULES, ConfigStore, ConfigValidationError
from server.hub import BRAND, ActionError, Hub

ROOT_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT_DIR / "web"

log = logging.getLogger("kestrel.server")


def _load_env() -> None:
    try:
        from dotenv import load_dotenv
    except Exception:  # noqa: BLE001 - python-dotenv is optional at runtime
        return
    load_dotenv(ROOT_DIR / ".env")


def create_app(data_dir: str | os.PathLike[str] | None = None, *, start_bot: bool = True) -> FastAPI:
    """Build a dashboard app. Pass ``data_dir`` to isolate config/state."""
    _load_env()
    resolved_data = Path(data_dir) if data_dir is not None else Path(
        os.getenv("KESTREL_DATA_DIR") or (ROOT_DIR / "data")
    )
    resolved_data.mkdir(parents=True, exist_ok=True)
    store = ConfigStore(resolved_data / "config.json")
    hub = Hub(store)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        token = os.getenv("DISCORD_TOKEN", "").strip()
        runtime = None
        if start_bot and token:
            try:
                from bot.runtime import BotRuntime

                runtime = BotRuntime(store, hub, resolved_data)
                hub.attach_runtime(runtime)
            except Exception:  # noqa: BLE001 - dashboard still runs in demo mode
                log.exception("Could not prepare the Discord runtime; using demo mode")
                hub.connection_failed("The Discord bot could not be prepared. Check the server logs for details.")
        await hub.start()
        try:
            yield
        finally:
            await hub.stop()

    app = FastAPI(
        title="THE FLUSSINATOR Dashboard",
        version=BRAND["version"],
        description="Local control room for THE FLUSSINATOR Discord bot.",
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
    )
    app.state.hub = hub
    app.state.store = store
    app.state.data_dir = resolved_data

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        return response

    def _ensure_module(module_id: str) -> None:
        if module_id not in DEFAULT_MODULES:
            raise HTTPException(status_code=404, detail=f"Unknown module: {module_id}")

    # ------------------------------------------------------------------ API
    @app.get("/api/health", tags=["system"])
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "mode": hub.mode,
            "version": BRAND["version"],
            "connected": hub.mode == "live",
            "connection_error": hub.connection_error,
        }

    @app.get("/api/bootstrap", tags=["dashboard"])
    async def bootstrap() -> dict[str, Any]:
        return hub.bootstrap()

    @app.get("/api/modules/{module_id}", tags=["modules"])
    async def get_module(module_id: str) -> dict[str, Any]:
        _ensure_module(module_id)
        return {"module": store.get_module(module_id)}

    @app.patch("/api/modules/{module_id}", tags=["modules"])
    async def patch_module(module_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        _ensure_module(module_id)
        try:
            return hub.patch_module(module_id, payload)
        except ConfigValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/modules/{module_id}/reset", tags=["modules"])
    async def reset_module(module_id: str) -> dict[str, Any]:
        _ensure_module(module_id)
        return hub.reset_module(module_id)

    @app.post("/api/actions/{action}", tags=["actions"])
    async def run_action(action: str, payload: dict[str, Any] | None = Body(default=None)) -> dict[str, Any]:
        try:
            return await hub.run_action(action, payload or {})
        except ActionError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket) -> None:
        await hub.websocket_session(websocket)

    # ------------------------------------------------------------- frontend
    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(WEB_DIR / "index.html")

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon() -> FileResponse:
        return FileResponse(WEB_DIR / "favicon.svg", media_type="image/svg+xml")

    if WEB_DIR.exists():
        app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")

    @app.exception_handler(404)
    async def not_found(request: Request, exc: Exception):
        if request.url.path.startswith("/api/") or request.url.path == "/ws":
            return JSONResponse(status_code=404, content={"detail": "Not found"})
        # The frontend uses hash routing, so any other path lands on the app.
        if request.method == "GET" and "." not in Path(request.url.path).name:
            return FileResponse(WEB_DIR / "index.html")
        return JSONResponse(status_code=404, content={"detail": "Not found"})

    return app


app = create_app()
