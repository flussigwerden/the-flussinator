"""Realistic sample data used while THE FLUSSINATOR runs without a Discord token.

Everything in this module is clearly demo data. When the bot connects to
Discord, the hub swaps these guild details and counters for live values.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from typing import Any

GUILD: dict[str, Any] = {
    "id": "102938475610293847",
    "name": "THE FLUSSINATOR HQ",
    "initials": "KH",
    "icon_url": None,
    "member_count": 48213,
    "online_count": 8932,
    "boosts": 34,
    "boost_tier": 2,
    "created_at": "2021-06-14T09:30:00+00:00",
    "owner_name": "Alex",
}

CHANNELS: list[dict[str, Any]] = [
    {"id": "information", "name": "Information", "type": "category"},
    {"id": "community", "name": "Community", "type": "category"},
    {"id": "support", "name": "Support", "type": "category"},
    {"id": "staff", "name": "Staff", "type": "category"},
    {"id": "voice-hub", "name": "Voice Hub", "type": "category"},
    {"id": "rules", "name": "rules", "type": "text", "category": "Information"},
    {"id": "announcements", "name": "announcements", "type": "text", "category": "Information"},
    {"id": "welcome", "name": "welcome", "type": "text", "category": "Information"},
    {"id": "general", "name": "general", "type": "text", "category": "Community"},
    {"id": "introductions", "name": "introductions", "type": "text", "category": "Community"},
    {"id": "roles", "name": "roles", "type": "text", "category": "Community"},
    {"id": "level-up", "name": "level-up", "type": "text", "category": "Community"},
    {"id": "bot-spam", "name": "bot-spam", "type": "text", "category": "Community"},
    {"id": "staff-chat", "name": "staff-chat", "type": "text", "category": "Staff"},
    {"id": "mod-log", "name": "mod-log", "type": "text", "category": "Staff"},
    {"id": "audit-log", "name": "audit-log", "type": "text", "category": "Staff"},
    {"id": "ticket-logs", "name": "ticket-logs", "type": "text", "category": "Staff"},
    {"id": "open-a-ticket", "name": "open-a-ticket", "type": "text", "category": "Support"},
    {"id": "join-to-create", "name": "Join to Create", "type": "voice", "category": "Voice Hub"},
    {"id": "lounge", "name": "Lounge", "type": "voice", "category": "Voice Hub"},
    {"id": "game-night", "name": "Game Night", "type": "voice", "category": "Community"},
]

ROLES: list[dict[str, Any]] = [
    {"id": "admin", "name": "Admin", "color": "#fb7185", "position": 10},
    {"id": "moderator", "name": "Moderator", "color": "#f59e0b", "position": 9},
    {"id": "support", "name": "Support", "color": "#38bdf8", "position": 8},
    {"id": "veteran", "name": "Veteran", "color": "#f472b6", "position": 7},
    {"id": "trusted", "name": "Trusted", "color": "#a78bfa", "position": 6},
    {"id": "regular", "name": "Regular", "color": "#86efac", "position": 5},
    {"id": "events", "name": "Event pings", "color": "#fbbf24", "position": 4},
    {"id": "announcements", "name": "Announcements", "color": "#f87171", "position": 4},
    {"id": "polls", "name": "Poll pings", "color": "#34d399", "position": 4},
    {"id": "gamer", "name": "Gamer", "color": "#60a5fa", "position": 3},
    {"id": "artist", "name": "Artist", "color": "#f9a8d4", "position": 3},
    {"id": "playtester", "name": "Playtester", "color": "#c4b5fd", "position": 3},
    {"id": "member", "name": "Member", "color": "#c8f56a", "position": 2},
    {"id": "bots", "name": "Bots", "color": "#94a3b8", "position": 1},
]


def _iso(minutes_ago: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat()


def _event(event_id: str, kind: str, title: str, description: str, minutes_ago: float) -> dict[str, Any]:
    return {
        "id": event_id,
        "type": kind,
        "title": title,
        "description": description,
        "timestamp": _iso(minutes_ago),
    }


def build_initial_activity() -> list[dict[str, Any]]:
    return [
        _event(
            "evt_seed_01",
            "automod",
            "Blocked an invite link in #general",
            "THE FLUSSINATOR AutoMod removed a message from @pixelpanda and applied a 10 minute timeout.",
            2,
        ),
        _event(
            "evt_seed_02",
            "welcome",
            "Mika joined the server",
            "Welcome message sent to #welcome · @Member auto-role applied.",
            8,
        ),
        _event(
            "evt_seed_03",
            "moderation",
            "Time-out issued to @noah",
            "Reason: Repeated warnings · 60 minutes by @Alex.",
            21,
        ),
        _event(
            "evt_seed_04",
            "leveling",
            "Jules reached level 12",
            "Level-up announced in #level-up · @Trusted reward is already assigned.",
            34,
        ),
        _event(
            "evt_seed_05",
            "ticket",
            "Ticket #0142 closed",
            "Resolved by @Riley after 18 minutes · Transcript saved to #ticket-logs.",
            61,
        ),
        _event(
            "evt_seed_06",
            "temp_voice",
            "Temporary room created",
            "“🔊 Ava's lounge” opened from Join to Create.",
            84,
        ),
        _event(
            "evt_seed_07",
            "moderation",
            "Warning issued to @sam",
            "Reason: Spamming commands · 2 of 5 warnings.",
            126,
        ),
        _event(
            "evt_seed_08",
            "system",
            "Slash commands synced",
            "34 commands registered with Discord.",
            183,
        ),
        _event(
            "evt_seed_09",
            "ticket",
            "Ticket #0141 opened",
            "Billing question · assigned to @Support.",
            242,
        ),
        _event(
            "evt_seed_10",
            "automod",
            "Blocked mention spam",
            "THE FLUSSINATOR AutoMod timed out @pings for 10 minutes after 8 mentions.",
            318,
        ),
        _event(
            "evt_seed_11",
            "role",
            "Reaction role added",
            "@Quinn picked up the Gamer role from #roles.",
            402,
        ),
    ]


def build_initial_audit() -> list[dict[str, Any]]:
    return [
        {
            "id": "aud_seed_01",
            "module": "welcome",
            "title": "Welcome greeting updated",
            "detail": "Alex polished the welcome message and added auto-role @Member.",
            "timestamp": _iso(47),
            "who": "Alex",
        },
        {
            "id": "aud_seed_02",
            "module": "automod",
            "title": "AutoMod rules tightened",
            "detail": "Mention limit set to 5 · invite filtering enabled.",
            "timestamp": _iso(322),
            "who": "Alex",
        },
        {
            "id": "aud_seed_03",
            "module": "tickets",
            "title": "Tickets module configured",
            "detail": "Support panel colour and support roles updated.",
            "timestamp": _iso(1480),
            "who": "Alex",
        },
        {
            "id": "aud_seed_04",
            "module": "leveling",
            "title": "Level rewards updated",
            "detail": "@Veteran reward added at level 20.",
            "timestamp": _iso(2860),
            "who": "Alex",
        },
    ]


def build_demo_state() -> dict[str, Any]:
    """Return the mutable demo workspace state owned by the hub."""
    return {
        "guild": {**GUILD},
        "channels": [dict(c) for c in CHANNELS],
        "roles": [dict(r) for r in ROLES],
        "metrics": {
            "members": 48213,
            "active": 8932,
            "scanned": 12480,
            "actions": 148,
            "members_delta": 312,
            "active_delta": 6.4,
            "scanned_delta": 12.8,
            "actions_delta": -8.2,
        },
        "sparklines": {
            "members": [45210, 45480, 45610, 45990, 46220, 46410, 46780, 46910, 47150, 47480, 47620, 47920, 48213],
            "active": [6410, 6890, 7120, 6980, 7340, 7810, 8020, 7780, 8190, 8310, 8620, 8790, 8932],
            "scanned": [8200, 9100, 8800, 10200, 11500, 10900, 12100, 11800, 12480, 11050, 11900, 12100, 12480],
            "actions": [98, 122, 110, 134, 151, 140, 168, 155, 147, 162, 139, 156, 148],
        },
        "top_commands": [
            {"name": "/help", "count": 3482},
            {"name": "!rules", "count": 2640},
            {"name": "/rank", "count": 2104},
            {"name": "/ticket", "count": 864},
            {"name": "/warn", "count": 312},
        ],
        "activity": build_initial_activity(),
        "audit": build_initial_audit(),
        "bot": {
            "status": "online",
            "latency_ms": 24,
            "cpu_percent": 8.2,
            "memory_mb": 142.6,
            "uptime_seconds": 16 * 86400 + 5 * 3600 + 42 * 60,
            "version": "1.0.0",
        },
        "id_counter": 100,
    }


_DEMO_NAMES = ["Mika", "Jules", "Quinn", "Ava", "Sam", "Noah", "Riley", "Parker", "Rowan", "Sage", "Emery", "Finley"]


def generate_demo_event(counter: int, rng: random.Random | None = None) -> dict[str, Any]:
    """Create a believable live activity event for the demo ticker."""
    rng = rng or random
    a, b = rng.sample(_DEMO_NAMES, 2)
    kind = rng.choice(
        ["automod", "welcome", "moderation", "leveling", "ticket", "role", "temp_voice", "custom_command"]
    )
    if kind == "automod":
        title = rng.choice(
            ["Blocked an invite link in #general", "Blocked mention spam in #introductions", "Blocked a caps flood in #general"]
        )
        description = f"THE FLUSSINATOR AutoMod removed a message from @{a.lower()} and logged the case."
    elif kind == "welcome":
        title = f"{a} joined the server"
        description = "Welcome message sent to #welcome · @Member auto-role applied."
    elif kind == "moderation":
        title = f"Warning issued to @{a.lower()}"
        description = f"Reason: {rng.choice(['Off-topic spam', 'Heated reply in #general', 'Repeated pings'])} · logged by THE FLUSSINATOR."
    elif kind == "leveling":
        level = rng.randint(6, 24)
        title = f"{a} reached level {level}"
        description = f"Level-up announced in #level-up · +{rng.randint(15, 25)} XP earned."
    elif kind == "ticket":
        title = f"Ticket #{rng.randint(143, 189):04d} opened"
        description = f"{rng.choice(['Account help', 'Report a member', 'Billing question', 'Bug report'])} · assigned to @Support."
    elif kind == "role":
        title = "Reaction role updated"
        description = f"@{a} picked up the {rng.choice(['Gamer', 'Artist', 'Event pings', 'Playtester'])} role from #roles."
    elif kind == "temp_voice":
        title = "Temporary room created"
        description = f"“🔊 {a}'s lounge” opened from Join to Create."
    else:
        title = "Custom command used"
        description = f"@{a} triggered !{rng.choice(['rules', 'socials', 'coffee'])} in #general."
    return {
        "id": f"evt_live_{counter}",
        "type": kind,
        "title": title,
        "description": description,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def sample_facts(kind: str, rng: random.Random | None = None) -> tuple[str, str]:
    """Return a short (detail) string for a simulated live tick."""
    rng = rng or random
    facts = {
        "automod": "AutoMod scanned a message burst",
        "welcome": "A new member joined the server",
        "moderation": "A moderation case was logged",
        "leveling": "XP was awarded in #general",
        "ticket": "Support activity was recorded",
    }
    return kind, facts.get(kind, "A background task completed")
