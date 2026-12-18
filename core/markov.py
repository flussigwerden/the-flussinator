"""Learned, Markov-style message generation for THE FLUSSINATOR.

This is the heart of the GenAI-inspired reading features: opt-in channel
messages are stored (30 days by default), tokenized and learned into a small
Markov model. Output is always derived from real server messages:

* regular learned messages
* dialogues between real members (one learned chain per member)
* "b*tthurts" rants built from complaint-style messages

Nothing here talks to Discord. The AI Chat cog owns filters, consent,
cadence and posting; this module owns text processing and generation.
"""
from __future__ import annotations

import random
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Iterable, Mapping

BOS = "\x02"
EOS = "\x03"

MAX_SOURCE_CHARS = 600
MIN_MESSAGE_TOKENS = 2

URL_RE = re.compile(r"(?:https?://|www\.)\S+|(?:discord\.(?:gg|com/invite)/\S+)", re.IGNORECASE)
MENTION_RE = re.compile(r"<@[!&]?\d+>|<#\d+>|<@&\d+>|@everyone\b|@here\b|@someone\b", re.IGNORECASE)
CUSTOM_EMOJI_RE = re.compile(r"<a?:([A-Za-z0-9_]+):\d+>")
CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
TOKEN_RE = re.compile(r"[^\W_]+(?:'[^\W_]+)?|[^\w\s]", re.UNICODE)
SPACE_RE = re.compile(r"[ \t\f\v]+")
NEWLINE_RE = re.compile(r"\s*\n+\s*")
LINK_RE = re.compile(
    r"\[([^\]]+)\]\((?:https?://|www\.)[^)]+\)|(?:https?://|www\.)\S+|(?:discord\.(?:gg|com/invite)/\S+)",
    re.IGNORECASE,
)

# Cues that make a message read like a complaint / hot take. Used to seed
# the "b*tthurts" generator, with a graceful fallback when the corpus is tame.
COMPLAINT_RE = re.compile(
    r"\b(?:why|hate|annoying|annoyed|worst|tired of|sick of|can'?t stand|"
    r"stupid|dumb|wtf|bruh|unbelievable|ridiculous|scam|trash|garbage|"
    r"ruined|broken|fix|literally|actually|stop|never|always|who asked|"
    r"what is|how hard|nobody|terrible|awful|ugh|hell|sucks|mid|lazy|"
    r"overrated|underrated|clown|nonsense|seriously)\b|\?\?|!!|\bno way\b",
    re.IGNORECASE,
)


class GenerationError(RuntimeError):
    """Not enough learned material to generate anything sensible."""


def normalize_message(text: str) -> str:
    """Clean a raw Discord message before it is stored as learning material."""
    cleaned = CUSTOM_EMOJI_RE.sub(r":\1:", str(text or ""))
    cleaned = cleaned.replace("\u200b", "").replace("\ufeff", "")
    cleaned = MENTION_RE.sub("@someone", cleaned)
    cleaned = SPACE_RE.sub(" ", cleaned)
    cleaned = NEWLINE_RE.sub(" ", cleaned)
    return cleaned.strip()[:MAX_SOURCE_CHARS]


def sanitize_generated(text: str, *, strip_mentions: bool = True, strip_links: bool = True) -> str:
    """Make generated text safe to post: no pings, no links, no control chars."""
    cleaned = str(text or "")
    if strip_links:
        cleaned = LINK_RE.sub(lambda match: match.group(1) or "", cleaned)
    cleaned = CONTROL_RE.sub("", cleaned)
    if strip_mentions:
        cleaned = MENTION_RE.sub("", cleaned)
        # Anything that still looks like a user/role/channel token.
        cleaned = re.sub(r"<@[!&]?\d+>|<#\d+>", "", cleaned)
    cleaned = SPACE_RE.sub(" ", cleaned)
    cleaned = re.sub(r"\s+([,.!?;:])", r"\1", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()[:MAX_SOURCE_CHARS]


def tokenize(text: str) -> list[str]:
    """Split normalized message text into word/punctuation tokens."""
    return [token.lower() for token in TOKEN_RE.findall(normalize_message(text))]


def detokenize(tokens: Iterable[str]) -> str:
    """Join tokens back into readable-ish text."""
    out = ""
    for token in tokens:
        if token in {BOS, EOS}:
            continue
        if not out:
            out = token
        elif token in {",", ".", "!", "?", ";", ":", "%", ")", "]", "}", "'s", "'t", "'re", "'ve", "'ll", "'d", "'m"}:
            out += token
        elif out.endswith(("(", "[", "{", "/", "-", ":")):
            out += token
        else:
            out += " " + token
    return out.strip()


@dataclass
class MarkovChain:
    """Order-2 word chain with order-1 backoff for sparse corpora."""

    order: int = 2
    starts: list[tuple[str, ...]] = field(default_factory=list)
    transitions: dict[tuple[str, ...], Counter[str]] = field(default_factory=dict)
    backoff: dict[str, Counter[str]] = field(default_factory=dict)
    message_count: int = 0
    token_count: int = 0

    @property
    def trained(self) -> bool:
        return bool(self.starts and self.transitions)

    def train(self, texts: Iterable[str]) -> "MarkovChain":
        for text in texts:
            tokens = tokenize(text)
            if len(tokens) < MIN_MESSAGE_TOKENS:
                continue
            self.message_count += 1
            self.token_count += len(tokens)
            padded = [BOS] * max(1, self.order - 1) + tokens + [EOS]
            if self.order == 1:
                self.starts.append((BOS,))
            else:
                self.starts.append(tuple(padded[: self.order]))
            for index in range(len(padded) - self.order):
                state = tuple(padded[index : index + self.order])
                nxt = padded[index + self.order]
                self.transitions.setdefault(state, Counter())[nxt] += 1
                self.backoff.setdefault(state[-1], Counter())[nxt] += 1
        return self

    def _next_token(self, state: tuple[str, ...], rng: random.Random) -> str | None:
        options = self.transitions.get(state)
        if options:
            return rng.choices(list(options), weights=list(options.values()), k=1)[0]
        # Back off to the final token, then to random starts.
        last = state[-1] if state else BOS
        options = self.backoff.get(last)
        if options:
            return rng.choices(list(options), weights=list(options.values()), k=1)[0]
        return None

    def generate(
        self,
        rng: random.Random | None = None,
        *,
        max_tokens: int = 45,
        max_attempts: int = 8,
    ) -> str:
        if not self.trained:
            raise GenerationError("Not enough learned messages yet.")
        rng = rng or random.Random()
        best = ""
        for _ in range(max_attempts):
            state = rng.choice(self.starts)
            tokens: list[str] = []
            seen_states: Counter[tuple[str, ...]] = Counter({state: 1})
            for _step in range(max_tokens):
                nxt = self._next_token(state, rng)
                if nxt is None or nxt == EOS:
                    break
                if nxt == BOS:
                    continue
                tokens.append(nxt)
                if len(state) > 1:
                    state = state[1:] + (nxt,)
                else:
                    state = (nxt,)
                seen_states[state] += 1
                # Refuse to loop forever on a tiny corpus.
                if seen_states[state] > 3:
                    break
            candidate = detokenize(tokens).strip()
            if len(candidate) > len(best):
                best = candidate
            words = candidate.split()
            if len(words) >= 3 and len(candidate) <= 280 and not candidate.endswith((",", "and", "or", "the", "to", "of")):
                return candidate
        if not best:
            raise GenerationError("The learned model could not form a message.")
        return best


def build_chain(texts: Iterable[str], *, order: int = 2) -> MarkovChain:
    return MarkovChain(order=order).train(texts)


def generate_message(texts: Iterable[str], rng: random.Random | None = None) -> str:
    texts = list(texts)
    chain = build_chain(texts)
    if not chain.trained:
        raise GenerationError("Not enough learned messages yet.")
    return chain.generate(rng)


def _author_name(value: str) -> str:
    cleaned = re.sub(r"[@`*_~|<>#:\[\]()]", "", str(value or "")).strip()
    return (cleaned or "member")[:32]


def generate_dialogue(
    by_author: Mapping[str, Iterable[str]],
    rng: random.Random | None = None,
    *,
    lines: int = 4,
) -> str:
    """Build a short back-and-forth from members' own learned chains."""
    rng = rng or random.Random()
    lines = max(2, min(8, int(lines)))
    chains: list[tuple[str, MarkovChain]] = []
    for raw_name, texts in by_author.items():
        chain = build_chain(texts)
        if chain.trained and chain.message_count >= 1:
            chains.append((_author_name(raw_name), chain))
    chains.sort(key=lambda pair: pair[1].message_count, reverse=True)
    if not chains:
        raise GenerationError("No member has enough learned messages for a dialogue yet.")
    if len(chains) == 1:
        chains.append(chains[0])

    participants = chains[:2] if len(chains) >= 2 else chains
    # Prefer the two most active members, but if only one real member is in the
    # corpus, alternate with the guild-wide chain under their own name once
    # rather than inventing a second person.
    out: list[str] = []
    total_chars = 0
    for index in range(lines):
        name, chain = participants[index % len(participants)]
        try:
            text = chain.generate(rng, max_tokens=22, max_attempts=6)
        except GenerationError:
            continue
        line = f"{name}: {text}"
        if total_chars + len(line) > 900:
            break
        out.append(line)
        total_chars += len(line) + 1
    if not out:
        raise GenerationError("Could not form a dialogue from the learned messages.")
    return "\n".join(out)


def generate_butthurts(texts: Iterable[str], rng: random.Random | None = None) -> str:
    """Generate a complaint-flavoured message from learned server rants."""
    all_texts = [text for text in texts if normalize_message(text)]
    if not all_texts:
        raise GenerationError("Not enough learned messages yet.")
    complaints = [text for text in all_texts if COMPLAINT_RE.search(text)]
    source = complaints if len(complaints) >= 2 else all_texts
    text = generate_message(source, rng)
    text = sanitize_generated(text)
    # Keep the bit going when the learned line is too calm.
    if not COMPLAINT_RE.search(text) and not text.endswith(("?", "!")):
        text = f"{text}??" if text else text
    return text


def complaint_ratio(texts: Iterable[str]) -> float:
    values = [text for text in texts if text]
    if not values:
        return 0.0
    return sum(1 for text in values if COMPLAINT_RE.search(text)) / len(values)
