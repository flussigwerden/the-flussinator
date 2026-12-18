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
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from core.config import DEFAULT_MODULES, ConfigStore, ConfigValidationError
from server.auth import COOKIE_NAME, AuthManager
from server.hub import BRAND, ActionError, Hub

ROOT_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT_DIR / "web"

PUBLIC_API_PATHS = {
    "/api/health",
    "/api/auth/status",
    "/api/auth/login",
    "/api/auth/logout",
}
PROTECTED_EXTRA_PATHS = {"/openapi.json"}
DEFAULT_CORS_ORIGINS = {
    "https://flussigwerden.github.io",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
    "http://localhost:8100",
    "http://127.0.0.1:8100",
}

log = logging.getLogger("kestrel.server")


def _load_env() -> None:
    try:
        from dotenv import load_dotenv
    except Exception:  # noqa: BLE001 - python-dotenv is optional at runtime
        return
    load_dotenv(ROOT_DIR / ".env")


def create_app(
    data_dir: str | os.PathLike[str] | None = None,
    *,
    start_bot: bool = True,
    workspace_password: str | None = None,
) -> FastAPI:
    """Build a dashboard app. Pass ``data_dir`` to isolate config/state.

    ``workspace_password`` is for tests; production reads WORKSPACE_PASSWORD
    from the environment (``.env``). It is never shipped to the browser.
    """
    _load_env()
    resolved_data = Path(data_dir) if data_dir is not None else Path(
        os.getenv("KESTREL_DATA_DIR") or (ROOT_DIR / "data")
    )
    resolved_data.mkdir(parents=True, exist_ok=True)
    store = ConfigStore(resolved_data / "config.json")
    hub = Hub(store)
    password = (
        workspace_password
        if workspace_password is not None
        else os.getenv("WORKSPACE_PASSWORD", "")
    )
    auth = AuthManager(password)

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
    app.state.auth = auth

    allowed_origins = set(DEFAULT_CORS_ORIGINS)
    extra_origins = os.getenv("WORKSPACE_ALLOWED_ORIGINS", "")
    allowed_origins.update(origin.strip().rstrip("/") for origin in extra_origins.split(",") if origin.strip())
    app.add_middleware(
        CORSMiddleware,
        allow_origins=sorted(allowed_origins),
        allow_credentials=False,
        allow_methods=["GET", "OPTIONS"],
        allow_headers=["Accept", "Content-Type"],
        max_age=600,
    )

    def _is_public(path: str) -> bool:
        return path in PUBLIC_API_PATHS

    def _request_ip(request: Request) -> str:
        for header in ("cf-connecting-ip", "x-forwarded-for"):
            raw = request.headers.get(header)
            if raw:
                return raw.split(",")[0].strip()
        return request.client.host if request.client else "local"

    def _set_session_cookie(response: JSONResponse, request: Request, token: str) -> None:
        forwarded = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
        secure = request.url.scheme == "https" or forwarded == "https"
        response.set_cookie(
            key=COOKIE_NAME,
            value=token,
            max_age=auth.cookie_max_age(),
            httponly=True,
            secure=secure,
            samesite="lax",
            path="/",
        )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        path = request.url.path
        protected = (path.startswith("/api/") and not _is_public(path)) or path in PROTECTED_EXTRA_PATHS
        if request.method == "OPTIONS":
            response = await call_next(request)
        elif protected and not auth.is_authenticated(auth.token_from_cookies(request.cookies)):
            response = JSONResponse(status_code=401, content={"detail": "Login required."})
        else:
            response = await call_next(request)
        if path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        return response

    # ------------------------------------------------------------------ auth
    @app.get("/api/auth/status", tags=["auth"])
    async def auth_status(request: Request) -> dict[str, Any]:
        token = auth.token_from_cookies(request.cookies)
        return {
            "ok": True,
            "configured": auth.configured,
            "authenticated": auth.is_authenticated(token),
        }

    @app.post("/api/auth/login", tags=["auth"])
    async def auth_login(request: Request, payload: dict[str, Any] = Body(default={})) -> JSONResponse:
        password_value = payload.get("password") if isinstance(payload, dict) else None
        ok, message, status_code, token = auth.login(password_value, ip=_request_ip(request))
        if not ok or not token:
            headers = {"Retry-After": "300"} if status_code == 429 else None
            return JSONResponse(
                status_code=status_code,
                content={"ok": False, "authenticated": False, "detail": message},
                headers=headers,
            )
        response = JSONResponse(
            {"ok": True, "authenticated": True, "message": "Signed in."}
        )
        _set_session_cookie(response, request, token)
        return response

    @app.post("/api/auth/logout", tags=["auth"])
    async def auth_logout(request: Request) -> JSONResponse:
        auth.logout(auth.token_from_cookies(request.cookies))
        response = JSONResponse({"ok": True, "authenticated": False, "message": "Signed out."})
        response.delete_cookie(COOKIE_NAME, path="/")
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
        if not auth.is_authenticated(auth.token_from_cookies(websocket.cookies)):
            await websocket.close(code=4401)
            return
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
