"""Session authentication for the THE FLUSSINATOR workspace.

The public overview site is static and safe to host on GitHub Pages. The live
control room, however, can change bot settings and run Discord actions, so it
sits behind a case-sensitive password and server-side sessions.

The password is read from ``WORKSPACE_PASSWORD`` in the environment (usually
``.env``). It is never bundled into the frontend and never returned by an API.
"""
from __future__ import annotations

import hmac
import secrets
import threading
import time
from collections import deque
from typing import Any

COOKIE_NAME = "flussinator_session"
SESSION_TTL_SECONDS = 12 * 60 * 60
MAX_FAILURES = 8
FAILURE_WINDOW_SECONDS = 5 * 60


class AuthManager:
    """In-memory session store with a small brute-force guard."""

    def __init__(
        self,
        password: str | None = None,
        *,
        ttl_seconds: int = SESSION_TTL_SECONDS,
        clock=time.monotonic,
    ):
        self._password = password or ""
        self._ttl = max(60, int(ttl_seconds))
        self._clock = clock
        self._sessions: dict[str, float] = {}
        self._failures: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    @property
    def configured(self) -> bool:
        return bool(self._password)

    def _prune_locked(self) -> None:
        now = self._clock()
        expired = [token for token, expiry in self._sessions.items() if expiry <= now]
        for token in expired:
            self._sessions.pop(token, None)
        for ip in list(self._failures):
            bucket = self._failures[ip]
            while bucket and bucket[0] <= now - FAILURE_WINDOW_SECONDS:
                bucket.popleft()
            if not bucket:
                self._failures.pop(ip, None)

    def _retry_after_locked(self, ip: str) -> int:
        bucket = self._failures.get(ip)
        if not bucket:
            return 0
        now = self._clock()
        recent = [stamp for stamp in bucket if stamp > now - FAILURE_WINDOW_SECONDS]
        if len(recent) < MAX_FAILURES:
            return 0
        return max(1, int(FAILURE_WINDOW_SECONDS - (now - min(recent))))

    def login(self, password: Any, *, ip: str = "local") -> tuple[bool, str, int, str | None]:
        """Validate a password. Returns (ok, message, status_code, session_token)."""
        if not self.configured:
            return (
                False,
                "Workspace login is not configured. Set WORKSPACE_PASSWORD in .env and restart.",
                503,
                None,
            )
        if not isinstance(password, str) or not password:
            return False, "Enter the workspace password.", 400, None
        with self._lock:
            self._prune_locked()
            retry = self._retry_after_locked(ip)
            if retry:
                return False, "Too many attempts. Wait a few minutes and try again.", 429, None
            if not hmac.compare_digest(password.encode("utf-8"), self._password.encode("utf-8")):
                bucket = self._failures.setdefault(ip, deque(maxlen=MAX_FAILURES + 4))
                bucket.append(self._clock())
                return False, "Incorrect password.", 401, None
            self._failures.pop(ip, None)
            token = secrets.token_urlsafe(32)
            self._sessions[token] = self._clock() + self._ttl
            return True, "Signed in.", 200, token

    def is_authenticated(self, token: str | None) -> bool:
        if not token:
            return False
        with self._lock:
            self._prune_locked()
            expiry = self._sessions.get(token)
            return expiry is not None and expiry > self._clock()

    def token_from_cookies(self, cookies: dict[str, str] | None) -> str | None:
        if not cookies:
            return None
        return cookies.get(COOKIE_NAME)

    def logout(self, token: str | None) -> None:
        if not token:
            return
        with self._lock:
            self._sessions.pop(token, None)

    def cookie_max_age(self) -> int:
        return self._ttl
