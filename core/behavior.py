"""Adaptive participation for THE FLUSSINATOR's AI chat.

The bot should feel like a regular in the channel, not a reply machine. This
module watches aggregate rhythm: how busy a channel is, how many people are
talking, how long their messages usually are, how often they use emojis and
which hours the server is normally active. It then decides whether an ambient
reply is worth sending and how long it should be.

Privacy: only counters are persisted. Message text and author IDs stay in RAM
and are dropped as soon as they leave the short recent window.
"""
from __future__ import annotations

import math
import random
import re
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime
from statistics import median
from typing import Callable, Mapping

# Pacing hard limits. Learning decides how often the bot *wants* to speak;
# these caps decide how often it is allowed to.
MIN_AMBIENT_GAP_SECONDS = 50.0
GUILD_AMBIENT_GAP_SECONDS = 18.0
MAX_AMBIENT_PER_10M = 4
MAX_AMBIENT_PER_HOUR = 8
MAX_AMBIENT_PER_DAY = 30
MAX_AMBIENT_PER_GUILD_10M = 10

# "Chat is rolling" thresholds.
ROLLING_WINDOW = 180
ROLLING_MIN_3M = 3
ROLLING_MIN_5M = 5
ROLLING_MIN_AUTHORS = 2

RECENT_PRUNE_SECONDS = 7200
STYLE_SAMPLE_MAX = 80
RECENT_MAX = 400

# Fallback style when there is nothing to learn from yet.
DEFAULT_MEDIAN_CHARS = 55.0
DEFAULT_EMOJI_RATE = 0.08

EMOJI_RE = re.compile(
    "["
    "\U0001F1E0-\U0001F1FF"
    "\U0001F300-\U0001F5FF"
    "\U0001F600-\U0001F64F"
    "\U0001F680-\U0001F6FF"
    "\U0001F700-\U0001F77F"
    "\U0001F780-\U0001F7FF"
    "\U0001F800-\U0001F8FF"
    "\U0001F900-\U0001F9FF"
    "\U0001FA00-\U0001FAFF"
    "\u2600-\u26FF"
    "\u2700-\u27BF"
    "\u2B00-\u2BFF"
    "]"
)
CUSTOM_EMOJI_RE = re.compile(r"<a?:[A-Za-z0-9_]+:\d+>")


def count_emojis(text: str) -> int:
    """Count custom + unicode emojis without touching normal text."""
    if not text:
        return 0
    custom = len(CUSTOM_EMOJI_RE.findall(text))
    remainder = CUSTOM_EMOJI_RE.sub("", text)
    return custom + len(EMOJI_RE.findall(remainder))


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def reply_token_budget(target_chars: int, cap: int = 220) -> int:
    """Turn the channel's learned reply length into a max_tokens budget."""
    wanted = math.ceil(max(24, int(target_chars)) * 1.8 / 4.0) + 24
    return int(max(60, min(int(cap), wanted)))


@dataclass(frozen=True)
class Observation:
    """Aggregate values from one human message, ready to be persisted."""

    day: str
    hour: int
    chars: int
    emojis: int


@dataclass
class ChatDecision:
    """What the tracker thinks about speaking in a channel right now."""

    speak: bool
    reason: str
    probability: float
    target_chars: int
    recent_messages: int
    active_humans: int
    emoji_rate: float
    hour_factor: float
    ambient: bool = True


class BehaviorTracker:
    """Keeps recent channel rhythm in memory and decides ambient replies."""

    def __init__(
        self,
        *,
        rng: random.Random | None = None,
        clock: Callable[[], float] = time.time,
    ):
        self._rng = rng or random.Random()
        self._clock = clock
        self._recent: dict[int, deque[tuple[float, int]]] = defaultdict(
            lambda: deque(maxlen=RECENT_MAX)
        )
        self._style: dict[int, deque[tuple[int, int]]] = defaultdict(
            lambda: deque(maxlen=STYLE_SAMPLE_MAX)
        )
        self._last_bot: dict[int, float] = {}
        self._ambient_channel: dict[int, deque[float]] = defaultdict(deque)
        self._ambient_guild: dict[int, deque[float]] = defaultdict(deque)
        # Long-term aggregates loaded from SQLite.
        self._channel_totals: dict[int, dict[int, list[int]]] = defaultdict(dict)
        self._hour_totals: dict[int, list[int]] = defaultdict(lambda: [0] * 24)

    # ------------------------------------------------------------ learning
    def merge_aggregates(
        self,
        guild_id: int,
        hour_counts: Mapping[int, int] | None,
        channel_totals: Mapping[int, tuple[int, int, int]] | None,
    ) -> None:
        """Add counters loaded from SQLite without double counting live ones."""
        hours = self._hour_totals[int(guild_id)]
        for hour, count in (hour_counts or {}).items():
            hours[int(hour) % 24] += max(0, int(count))
        channels = self._channel_totals[int(guild_id)]
        for channel_id, values in (channel_totals or {}).items():
            messages, chars, emojis = (max(0, int(part)) for part in values)
            current = channels.setdefault(int(channel_id), [0, 0, 0])
            current[0] += messages
            current[1] += chars
            current[2] += emojis

    def observe_human(
        self,
        guild_id: int,
        channel_id: int,
        author_id: int,
        text: str,
        *,
        now: float | None = None,
    ) -> Observation:
        """Learn from one real human message and return its aggregate sample."""
        ts = self._now(now)
        content = (text or "").strip()
        chars = len(content)
        emojis = count_emojis(content)
        local = datetime.fromtimestamp(ts).astimezone()
        observation = Observation(
            day=local.date().isoformat(), hour=local.hour, chars=chars, emojis=emojis
        )

        recent = self._recent[int(channel_id)]
        recent.append((ts, int(author_id)))
        cutoff = ts - RECENT_PRUNE_SECONDS
        while recent and recent[0][0] < cutoff:
            recent.popleft()

        # Image-only / empty messages still count as activity, but shouldn't
        # drag the typical text length toward zero.
        if chars > 0:
            self._style[int(channel_id)].append((chars, emojis))

        current = self._channel_totals[int(guild_id)].setdefault(int(channel_id), [0, 0, 0])
        current[0] += 1
        current[1] += chars
        current[2] += emojis
        self._hour_totals[int(guild_id)][observation.hour] += 1
        return observation

    def note_bot_message(
        self,
        guild_id: int,
        channel_id: int,
        *,
        ambient: bool,
        now: float | None = None,
    ) -> None:
        """Record that the bot just spoke, so ambient chat can keep its distance."""
        ts = self._now(now)
        self._last_bot[int(channel_id)] = ts
        if ambient:
            self._ambient_channel[int(channel_id)].append(ts)
            self._ambient_guild[int(guild_id)].append(ts)
            self._prune_bot(int(guild_id), int(channel_id), ts)

    # -------------------------------------------------------------- queries
    def _now(self, now: float | None) -> float:
        return float(self._clock() if now is None else now)

    @staticmethod
    def _since(times, cutoff: float) -> int:
        return sum(1 for value in times if value >= cutoff)

    def _prune_bot(self, guild_id: int, channel_id: int, ts: float) -> None:
        day_cutoff = ts - 86400
        for bucket in (
            self._ambient_channel[channel_id],
            self._ambient_guild[guild_id],
        ):
            while bucket and bucket[0] < day_cutoff:
                bucket.popleft()

    def _profile(self, guild_id: int, channel_id: int) -> tuple[int, float]:
        gid, cid = int(guild_id), int(channel_id)
        samples = list(self._style.get(cid) or ())
        totals = self._channel_totals.get(gid, {}).get(cid)
        if samples:
            recent = samples[-60:]
            length = float(median(chars for chars, _ in recent))
            emoji_rate = sum(emojis for _, emojis in recent) / len(recent)
            # With only a few live samples, blend in the persisted channel
            # average so one word or one emoji doesn't swing the style.
            if totals and totals[0] >= 20 and len(recent) < 20:
                weight = len(recent) / 20.0
                length = length * weight + (totals[1] / totals[0]) * (1 - weight)
                emoji_rate = emoji_rate * weight + (totals[2] / totals[0]) * (1 - weight)
        elif totals and totals[0] > 0:
            length = totals[1] / totals[0]
            emoji_rate = totals[2] / totals[0]
        else:
            length = DEFAULT_MEDIAN_CHARS
            emoji_rate = DEFAULT_EMOJI_RATE
        target_chars = int(round(_clamp(length * 1.45, 30.0, 220.0)))
        return target_chars, float(emoji_rate)

    def _hour_factor(self, guild_id: int, ts: float) -> float:
        hours = self._hour_totals.get(int(guild_id)) or [0] * 24
        total = sum(hours)
        if total < 30:
            return 1.0
        local_hour = datetime.fromtimestamp(ts).astimezone().hour
        ratio = (hours[local_hour] / total) / (1.0 / 24.0)
        # Quiet hours reduce the desire to chime in; peak hours get a small lift.
        return round(_clamp(0.65 + 0.35 * ratio, 0.55, 1.05), 3)

    def _snapshot(
        self,
        guild_id: int,
        channel_id: int,
        *,
        share_percent: int = 8,
        now: float | None = None,
    ) -> ChatDecision:
        ts = self._now(now)
        gid, cid = int(guild_id), int(channel_id)
        self._prune_bot(gid, cid, ts)
        recent = self._recent.get(cid)
        if recent:
            cutoff = ts - RECENT_PRUNE_SECONDS
            while recent and recent[0][0] < cutoff:
                recent.popleft()
        events = list(recent or ())
        times_3m = [t for t, _ in events if t >= ts - ROLLING_WINDOW]
        times_5m = [t for t, _ in events if t >= ts - 300]
        times_10m = [t for t, _ in events if t >= ts - 600]
        times_60m = [t for t, _ in events if t >= ts - 3600]
        authors_15m = {author for t, author in events if t >= ts - 900}
        target_chars, emoji_rate = self._profile(gid, cid)

        hour_factor = self._hour_factor(gid, ts)
        configured_share = _clamp(float(share_percent) / 100.0, 0.02, 0.20)
        target_share = configured_share * hour_factor
        # Never try to out-talk the room: cap the bot below one voice per human.
        active_humans = max(1, len(authors_15m))
        target_share = min(target_share, 1.0 / (active_humans + 1.0))

        cap_10m = max(
            1, min(MAX_AMBIENT_PER_10M, int(round(len(times_10m) * target_share + 0.4)))
        )
        cap_hour = max(
            2, min(MAX_AMBIENT_PER_HOUR, int(round(len(times_60m) * target_share + 1.0)))
        )

        ambient_channel = self._ambient_channel.get(cid) or ()
        ambient_guild = self._ambient_guild.get(gid) or ()
        ambient_10m = self._since(ambient_channel, ts - 600)
        ambient_hour = self._since(ambient_channel, ts - 3600)
        ambient_day = self._since(ambient_channel, ts - 86400)
        guild_10m = self._since(ambient_guild, ts - 600)
        last_bot = self._last_bot.get(cid)
        last_guild = ambient_guild[-1] if ambient_guild else None

        reason = "ok"
        if len(times_3m) < ROLLING_MIN_3M or len(times_5m) < ROLLING_MIN_5M:
            reason = "chat is slow"
        elif len(authors_15m) < ROLLING_MIN_AUTHORS:
            reason = "not enough voices"
        elif hour_factor <= 0.70 and len(times_5m) < 10:
            reason = "quiet hour"
        elif last_bot is not None and ts - last_bot < MIN_AMBIENT_GAP_SECONDS:
            reason = "just spoke"
        elif last_guild is not None and ts - last_guild < GUILD_AMBIENT_GAP_SECONDS:
            reason = "guild gap"
        elif ambient_10m >= cap_10m:
            reason = "ten-minute cap"
        elif ambient_hour >= cap_hour:
            reason = "hourly cap"
        elif ambient_day >= MAX_AMBIENT_PER_DAY:
            reason = "daily cap"
        elif guild_10m >= MAX_AMBIENT_PER_GUILD_10M:
            reason = "guild cap"

        probability = round(target_share, 4) if reason == "ok" else 0.0
        return ChatDecision(
            speak=False,
            reason=reason,
            probability=probability,
            target_chars=target_chars,
            recent_messages=len(times_5m),
            active_humans=len(authors_15m),
            emoji_rate=round(emoji_rate, 3),
            hour_factor=hour_factor,
        )

    def inspect(
        self,
        guild_id: int,
        channel_id: int,
        *,
        share_percent: int = 8,
        now: float | None = None,
    ) -> ChatDecision:
        """Style/activity snapshot without rolling the dice."""
        return self._snapshot(guild_id, channel_id, share_percent=share_percent, now=now)

    def decide_ambient(
        self,
        guild_id: int,
        channel_id: int,
        *,
        share_percent: int = 8,
        now: float | None = None,
        rng: random.Random | None = None,
    ) -> ChatDecision:
        """Decide whether to join the conversation on a non-directed message."""
        decision = self._snapshot(
            guild_id, channel_id, share_percent=share_percent, now=now
        )
        if decision.reason != "ok":
            return decision
        roll = (rng or self._rng).random()
        if roll < decision.probability:
            decision.speak = True
            decision.reason = "join"
        else:
            decision.reason = "roll missed"
        return decision

    def ambient_summary(
        self, guild_id: int, channel_id: int, *, now: float | None = None
    ) -> dict[str, int]:
        """Small debug/stats snapshot used by tests and dashboards."""
        ts = self._now(now)
        gid, cid = int(guild_id), int(channel_id)
        ambient = self._ambient_channel.get(cid) or ()
        return {
            "channel_10m": self._since(ambient, ts - 600),
            "channel_hour": self._since(ambient, ts - 3600),
            "channel_day": self._since(ambient, ts - 86400),
            "guild_10m": self._since(self._ambient_guild.get(gid) or (), ts - 600),
        }
