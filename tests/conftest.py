"""Shared pytest isolation for THE FLUSSINATOR tests."""
from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _isolate_generator_service(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never let a test talk to live local services or real AI providers."""
    monkeypatch.setenv("GENAI_GENERATOR_URL", "off")
    for name in ("AI_API_KEY", "OPENAI_API_KEY", "AI_API_BASE", "OPENAI_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
