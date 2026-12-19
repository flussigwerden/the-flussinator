"""Client for the GenAi markov generator service.

Repository: https://github.com/genai-bot/generator-service (moved to GitLab).

The service is a small HTTP server that builds a Markov model from messages
provided by a "keeper" (local ``{channel_id}.txt`` files or a remote URL) and
answers ``GET /?channel_id=...`` with a JSON array of generated strings.

This module owns the HTTP call and the local keeper files. THE FLUSSINATOR
keeps storing its learned corpus in SQLite; right before asking the service for
text we mirror the channel's learned messages into the keeper folder so the
service only ever sees the same opted-in, retention-limited corpus.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable

import httpx

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_KEEPER_DIR = ROOT / "data" / "generator_keeper"
DEFAULT_GENERATOR_URL = "http://127.0.0.1:3000"
DISABLED_GENERATOR_VALUES = {"", "off", "none", "false", "disabled", "0"}
DEFAULT_TIMEOUT = 20.0
MAX_SYMBOLS_LIMIT = 2000
MAX_COUNT = 5


class GeneratorServiceError(RuntimeError):
    """The generator service could not produce usable text."""


def generator_service_url() -> str:
    """Base URL of the generator service, or an empty string when disabled.

    The local GenAi generator service on loopback is the default brain. Set
    ``GENAI_GENERATOR_URL=off`` (or empty) to use the external AI provider only.
    """
    raw = os.getenv("GENAI_GENERATOR_URL")
    if raw is None:
        return DEFAULT_GENERATOR_URL
    cleaned = raw.strip().rstrip("/")
    if cleaned.lower() in DISABLED_GENERATOR_VALUES:
        return ""
    return cleaned


def keeper_dir() -> Path:
    raw = (os.getenv("GENAI_GENERATOR_KEEPER_PATH") or "").strip()
    if raw:
        return Path(raw)
    return DEFAULT_KEEPER_DIR


def write_keeper_file(
    channel_id: int | str,
    lines: Iterable[str],
    directory: Path | None = None,
) -> Path:
    """Write one line per learned message for the generator service's keeper."""
    target_dir = Path(directory) if directory is not None else keeper_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    cleaned: list[str] = []
    for raw in lines:
        text = " ".join(str(raw or "").replace("\r", " ").replace("\n", " ").split())
        if text:
            cleaned.append(text)
    target = target_dir / f"{int(channel_id)}.txt"
    temp = target.with_suffix(".tmp")
    temp.write_text("\n".join(cleaned), encoding="utf-8")
    os.replace(temp, target)
    return target


class GeneratorServiceClient:
    """Async HTTP client for the GenAi generator service."""

    def __init__(self, base_url: str | None = None, timeout: float = DEFAULT_TIMEOUT):
        self.base_url = (
            base_url.strip().rstrip("/") if base_url is not None else generator_service_url()
        )
        self.timeout = timeout
        self._client = httpx.AsyncClient(timeout=timeout)

    @property
    def configured(self) -> bool:
        return bool(self.base_url)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def generate(
        self,
        channel_id: int | str,
        *,
        max_symbols: int = 300,
        count: int = 1,
        key_size: int = 1,
        begin: str | None = None,
        filter_links: bool = True,
        keep_case: bool = False,
    ) -> list[str]:
        if not self.configured:
            raise GeneratorServiceError("The generator service URL is not configured.")
        params: dict[str, str] = {
            "channel_id": str(int(channel_id)),
            "max_symbols": str(max(1, min(MAX_SYMBOLS_LIMIT, int(max_symbols)))),
            "count": str(max(1, min(MAX_COUNT, int(count)))),
            "key_size": str(max(1, min(3, int(key_size)))),
            "filter_links": "true" if filter_links else "false",
            "keep_case": "true" if keep_case else "false",
        }
        if begin:
            params["begin"] = begin
        try:
            response = await self._client.get(f"{self.base_url}/", params=params)
        except httpx.HTTPError as exc:
            raise GeneratorServiceError("Couldn't reach the generator service.") from exc
        if response.status_code == 404:
            raise GeneratorServiceError("No learned messages for this channel yet.")
        if response.status_code == 400:
            raise GeneratorServiceError("The generator service rejected the request.")
        if response.status_code == 429:
            raise GeneratorServiceError("The generator service is rate limiting requests.")
        if response.status_code >= 400:
            raise GeneratorServiceError(
                f"The generator service returned {response.status_code}."
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise GeneratorServiceError("The generator service returned invalid JSON.") from exc
        if not isinstance(data, list):
            raise GeneratorServiceError("The generator service returned an unexpected response.")
        results = [str(item).strip() for item in data if str(item or "").strip()]
        if not results:
            raise GeneratorServiceError("The generator service returned no text.")
        return results
