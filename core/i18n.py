"""Tiny localization seam for the reading/auto-generation features.

The workspace is English today; `translate` keeps user-facing generation
strings in one catalog so community translations can be dropped in later
without touching the cog. Unknown keys fall back to English.
"""
from __future__ import annotations

DEFAULT_LOCALE = "en"

CATALOG: dict[str, dict[str, str]] = {
    "en": {
        "generation.not_reading": "message reading is off for this channel.",
        "generation.nothing_learned": "i haven't learned enough from this channel yet.",
        "generation.posted": "learned message posted in #{channel}.",
        "generation.dialogue_posted": "learned dialogue posted in #{channel}.",
        "generation.butthurts_posted": "b*tthurts posted in #{channel}.",
        "generation.ignored": "got it. i won't read or mimic your messages.",
        "generation.unignored": "okay. your messages can be read again.",
        "generation.wiped": "wiped {count} learned message(s).",
        "generation.locked": "this channel is locked for me.",
    }
}


def normalize_locale(value: str | None) -> str:
    text = (value or DEFAULT_LOCALE).strip().replace("_", "-").lower()
    return text or DEFAULT_LOCALE


def translate(key: str, locale: str | None = None, **params: object) -> str:
    """Look up a localized string, falling back to English and then the key."""
    language = normalize_locale(locale)
    template = CATALOG.get(language, {}).get(key) or CATALOG[DEFAULT_LOCALE].get(key) or key
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return template
