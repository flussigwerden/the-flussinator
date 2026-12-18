"""Learned generation (Markov) tests."""
from __future__ import annotations

import random

import pytest

from core.markov import (
    GenerationError,
    generate_butthurts,
    generate_dialogue,
    generate_message,
    normalize_message,
    sanitize_generated,
)

CORPUS = [
    "honestly the patch notes are kind of unhinged today",
    "the patch notes always read like a threat",
    "who keeps buffing the tutorial boss every patch",
    "the tutorial boss is still harder than the final raid",
    "i keep telling you the raid is basically a tutorial boss",
]

RANTS = [
    "why is the launcher broken again, i literally just fixed it",
    "this update is so annoying, the servers are trash today",
    "who thought this patch was a good idea, seriously",
    "the patch notes are always ridiculous and nobody asked",
]


def test_normalize_message_cleans_mentions_emoji_and_newlines() -> None:
    cleaned = normalize_message("hey <@123456789> look <:cat:987654321>\nthis   is  fine")
    assert "<@123456789>" not in cleaned
    assert ":cat:" in cleaned
    assert "\\n" not in cleaned
    assert "  " not in cleaned


def test_markov_generates_from_corpus_and_is_stripped() -> None:
    text = generate_message(CORPUS, random.Random(7))
    assert len(text) >= 3
    assert text == text.lower()
    assert "<@" not in text


def test_markov_needs_material() -> None:
    with pytest.raises(GenerationError):
        generate_message(["hi"])
    with pytest.raises(GenerationError):
        generate_message([])


def test_dialogue_uses_member_chains_and_lines_limit() -> None:
    dialogue = generate_dialogue(
        {
            "mika": CORPUS[:3],
            "rowan": CORPUS[2:],
        },
        random.Random(3),
        lines=4,
    )
    lines = dialogue.splitlines()
    assert 2 <= len(lines) <= 4
    assert any(line.startswith("mika:") or line.startswith("rowan:") for line in lines)
    assert all(len(line) < 200 for line in lines)


def test_butthurts_prefers_complaint_style_and_strips_links() -> None:
    texts = RANTS + ["check https://example.com/leak <@42> for the details"]
    text = generate_butthurts(texts, random.Random(11))
    assert text
    assert "http" not in text
    assert "<@" not in text


def test_sanitize_generated_strips_mentions_links_and_markdown_links() -> None:
    raw = "hey <@123> and <@&456> check https://example.com or [this](https://x.test) <#789>"
    cleaned = sanitize_generated(raw)
    assert "123" not in cleaned
    assert "456" not in cleaned
    assert "789" not in cleaned
    assert "https://" not in cleaned
    assert "example.com" not in cleaned
    assert "this" in cleaned

    keep_links = sanitize_generated("read https://example.com", strip_links=False)
    assert "https://example.com" in keep_links
