"""Shared pytest isolation for THE FLUSSINATOR tests."""
from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _isolate_generator_service(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never let a test talk to a live local generator service from .env."""
    monkeypatch.delenv("GENAI_GENERATOR_URL", raising=False)
