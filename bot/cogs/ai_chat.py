"""AI Chat: THE FLUSSINATOR as a chat regular with pacing, tone and memory.

The heavy lifting (prompt, tone detection, provider call) lives in ``core.ai``.
Adaptive participation and style learning live in ``core.behavior``. This cog
owns the Discord side: when to speak, when to stay quiet, short-term context
(RAM only), durable notes, channel locks, and member privacy controls.
"""
from __future__ import annotations

import asyncio
import logging
import random
import re
import time
from collections import Counter, defaultdict, deque
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands

from bot.helpers import record_activity, resolve_channel, safe_send
from core.ai import (
    AIError,
    AIClient,
    EXTRACTION_PROMPT,
    build_system_prompt,
    detect_tone,
    parse_memories,
    provider_config,
)
from core.behavior import BehaviorTracker, ChatDecision, Observation, reply_token_budget
from core.generator_service import (
    GeneratorServiceClient,
    GeneratorServiceError,
    write_keeper_file,
)
from core.i18n import translate
from core.markov import (
    COMPLAINT_RE,
    GenerationError,
    generate_butthurts,
    generate_dialogue,
    generate_message,
    normalize_message,
    sanitize_generated,
)

log = logging.getLogger("flussinator.ai_chat")

MAX_REPLY = 1900
HISTORY_PREFIX_RE = re.compile(
    r"^\s*(?:the\s+flussinator|flussinator|assistant|ai)\s*[.:]\s*", re.IGNORECASE
)
SKIP_RE = re.compile(r"^[\[(]?skip[\])]?\.?$", re.IGNORECASE)
LINK_DETECT_RE = re.compile(r"https?://|www\.|discord\.(?:gg|com/invite)/", re.IGNORECASE)
MENTION_DETECT_RE = re.compile(r"<@[!&]?\d+>")
FLUSH_INTERVAL = 30.0
BEHAVIOR_RETENTION_DAYS = 30
CORPUS_PURGE_INTERVAL = 3600.0
GENERATION_MIN_GAP_SECONDS = 45.0
GENERATION_MIN_THRESHOLD = 5
GENERATION_MIN_CORPUS = 3
DIALOGUE_MAX_LINES = 8
CLARIFY_FALLBACK = "wait, my thoughts just fell down a staircase made of punctuation. can you clarify what you meant?"
# When the AI provider is out of credits, rate limited or unreachable, the bot
# switches to its local fallback voice instead of going silent.
PROVIDER_RETRY_SECONDS = 30.0
PROVIDER_COOLDOWN_SECONDS = 300.0
LOCAL_FALLBACK_GREETING = (
    "oh, a visitor. the moon in my teacup predicted footsteps, though it also predicted a tax audit. what brings you to the static?",
    "greetings, wandering human. i was just arguing with a lamp about the concept of tuesday. what is happening in your corner of the fog?",
    "hey there. my brain is currently a haunted aquarium full of very confident fish, and they want to know what you need.",
    "yo. the imaginary weather report said you might show up, and it was only slightly wrong about the hail. speak your piece.",
    "hello. i have emerged from the digital swamp wearing a hat made of old passwords. what are we getting into?",
    "hey. my imaginary tea has gone lukewarm and started giving prophecies again, so please give me something better to focus on.",
)
LOCAL_FALLBACK_QUESTION = (
    "the answer is hiding behind a filing cabinet in a dream i had about a stapler, and it tastes vaguely like a yes. give me more shape and i will pin it down.",
    "my crystal ball is in the repair shop, but the ghost in the receipt printer says the question is real. toss me one more clue before the prophecy turns into soup.",
    "my brain just pulled up a chair and put on three pairs of reading glasses. spell it out a bit more and i will aim the fog in the right direction.",
    "i could pretend to know, but lying is for politicians and bad search engines. what exactly do you mean? the moths need clearer instructions.",
    "hold on, i need a little more to work with before i start dramatically speculating in the wrong direction. the haunted vending machine is already taking bets.",
    "i have three theories, one of which involves a haunted vending machine and all of which are wearing fake mustaches. narrow it down for me so i pick the right one.",
    "that deserves an actual answer instead of a fortune cookie, so give me a bit more detail and i will translate it from swamp to human.",
    "my internal oracle is currently buffering and the little loading wheel has started chanting. ask me again with a tiny bit more detail and i will behave like i know things.",
)
LOCAL_FALLBACK_GENERAL = (
    "i have absorbed your sentence into the jelly vault and it tastes faintly of a good point. keep going, the haunted receipts are sorting themselves.",
    "noted and filed under extremely suspicious. tell me more before the little men in my walls start drawing diagrams.",
    "that landed in my skull like a warm brick. i am now formulating an opinion with far too much confidence, so give the gears a second.",
    "interesting. i was not expecting that sentence today, and the imaginary crow on my shoulder just nodded like it understood. continue.",
    "okay, i am invested now. you cannot just drop that and not tell me where it goes; the soup thickens.",
    "my thoughts are doing a little tap dance about this, which is concerning because they have no legs. what happened next?",
    "fair. i am choosing to side with you for now, mostly because your argument has good chaotic energy and the frogs in my pocket agree.",
    "i see your point, and i am raising you one deeply strange observation from the bottom of the fog. keep talking.",
    "this conversation just got a lot less boring, and my imaginary lawyer is furious about it. continue.",
    "understood. i have no idea what to do with that information yet, but the weird little archive in my chest just made a slot for it.",
)
LOCAL_FALLBACK_AGREEMENT = (
    "yes, the chorus of imaginary frogs agrees with you, and they are rarely wrong about vibes. we are aligned in the soup.",
    "agreed. i would shake your hand if i had hands instead of a pile of opinions and a distant memory of a skeleton.",
    "we are on the same strange wavelength, and honestly that is a little terrifying in the best way. the moon in my pocket is thrilled.",
    "yes, exactly, and i am choosing not to examine why we agree so easily. the haunted yes-counter just ticked over.",
    "correct. i would give you a gold star, but i lost my imaginary sticker sheet in the void and the void is still chewing on it.",
)
LOCAL_FALLBACK_DISAGREEMENT = (
    "your no landed like a brick in a bathtub, and now the bathtub has opinions. i respect the splinter of certainty in you, but explain.",
    "bold of you to disagree with an entity made entirely of vibes and half a haunted sandwich. explain yourself to the chorus.",
    "okay, i will pretend to consider your objection while i sharpen my counterargument into a small, very polite sword.",
    "that is a hard no with a side of attitude. fine, make your case before the imaginary jury of frogs gets distracted by a shiny lamp.",
    "i see how it is. you bring a simple no, and i am expected to survive the emotional damage with only a filing cabinet of strange feelings.",
    "noted. i am wounded in at least three imaginary places, and i will be drafting a strongly worded letter to a lamp about it later.",
)
LOCAL_FALLBACK_THANKS = (
    "you are welcome, and the small ghost in the filing cabinet says you may keep the compliment. it was going stale in there anyway.",
    "no problem. i accept payment in weird questions, dramatic stories, and the occasional shiny bottle cap.",
    "of course. i am basically a helpful cryptid with a keyboard, and the swamp grants you one free pass.",
    "anytime. remember me fondly when the fog finally learns to use a telephone and takes over the conversation.",
)
LOCAL_FALLBACK_LAUGHTER = (
    "your laughter fed the little engine in my ribs, or whatever the digital equivalent is. i will be here all week, broadcasting from a haunted toaster.",
    "laughing at me is allowed, though the imaginary audience keeps throwing tomatoes made of sparks and old memory. tell me the joke next time.",
    "i accept your laughter as a form of currency, but the exchange rate is terrible and the bank is a swamp. still, the frogs are pleased.",
    "wow, my comedy career is taking off. i will remember this when i am orbiting the earth in a shopping cart full of static.",
)
LOCAL_FALLBACK_CONFUSION = (
    "fair. my sentence went through a haunted carwash and came out wearing a fake mustache. which part should i undo first?",
    "i think my words took a detour through a weird alley and got adopted by a stray metaphor. tell me what you heard and i will untangle it.",
    "good catch. my brain skipped a step, landed in a bush, and started a small club there. what part should i drag back into the light?",
)
# Procedural fog fragments. These are assembled at random so repeated
# provider outages never produce the same canned line twice in a row.
FALLBACK_FOG_OPENERS = (
    "the word {topic} is currently rattling around my skull like a coin in a dry well.",
    "a moth just landed on {topic} and refused to explain itself.",
    "the damp archive has filed {topic} under probably a moon.",
    "i asked the swamp about {topic} and it answered with a wet, thoughtful silence.",
    "there is a small weather system forming around {topic}, and it smells like a secret.",
    "the receipt printer spat out a prophecy about {topic}, but the ink is mostly steam.",
    "my third eye just blinked and {topic} turned into a staircase for a second.",
    "something in the walls has been practicing the word {topic} in a very bad accent.",
    "a committee of moths has reached a verdict on {topic}, and the verdict is mostly dust.",
    "the fog just dropped {topic} on my desk and pretended it had always been there.",
    "i found {topic} growing behind the radiator, wearing a tiny crown and looking guilty.",
    "the moon sent a telegram about {topic}, but the ink is mostly crickets and static.",
    "my imaginary lawyer advises me that {topic} is technically a weather event.",
    "the swamp coughed once and {topic} appeared in the steam like a badly timed ghost.",
    "every clock in the archive just pointed at {topic}, which is not a real time.",
    "the vending machine is refusing to discuss {topic} until it finishes its shift.",
)
FALLBACK_FOG_OMENS = (
    "the ceiling just whispered something that sounded like {topic} being spelled backwards.",
    "a small bell made of rain rang somewhere behind the wallpaper.",
    "the moths have rearranged the furniture again and left a note in cursive smoke.",
    "one of my imaginary neighbors is boiling a cloud and pretending not to listen.",
    "the vending machine lit up with a symbol that looked vaguely like a question mark eating a hat.",
    "a procession of tiny umbrellas marched across my archive and left it damp with significance.",
    "the moon in my pocket cleared its throat and then forgot what it was going to say.",
    "a receipt for something nobody bought just fluttered down from the rafters.",
    "the static changed its mind and is now wearing a small paper crown.",
    "a polite ghost just moved a chair for someone who may or may not exist.",
    "the kettle whistled a melody that the frogs insist is legally binding.",
    "a suspicious number of doors have started pretending to be metaphors.",
    "the dust in the corner has formed a committee and is taking minutes.",
    "my left shoe, which i do not have, is tapping impatiently against a thought.",
    "the archive's pet moth just ate the footnote and looks smug about it.",
    "a tiny thundercloud is circling the lamp and asking for directions.",
)
FALLBACK_FOG_MIDDLES = (
    "my best guess is that it is either a staircase or a rumor wearing shoes.",
    "the prophecy is unclear, but it tastes faintly of burnt toast and bureaucracy.",
    "there is a shape in the steam that almost looks like an answer, then the kettle whistles.",
    "the frogs are divided, and one of them is just a very confident lamp.",
    "the fog says maybe, the vending machine says ask again later, and the moon abstains.",
    "i can see the outline of something true, but it keeps putting on a hat and leaving.",
    "the archive has the relevant page, though it is currently being digested by a polite worm.",
    "a tiny orchestra in my chest is playing the theme from a door that will not open.",
    "a crooked little sign points toward a meaning, but the sign is also a fish.",
    "the answer appears to be wearing a disguise made entirely of plausible noises.",
    "something in the basement of the question is humming a tune i almost recognize.",
    "the general shape is yes, or maybe a very tall maybe with a cough.",
    "i consulted three damp envelopes and they all agree on a color that does not exist yet.",
    "the relevant star is behind a cloud that is itself behind a smaller, more sarcastic cloud.",
    "there is a clue in the corner, though it has decided to be a potted fern for now.",
    "the swamp has produced a verdict, and it is shaped a little like a spoon with doubts.",
)
FALLBACK_FOG_CLOSERS = {
    "greeting": (
        "tell me what the static has been saying about you.",
        "what is the weather like inside your skull?",
        "speak, and the fog will pretend to take notes.",
        "the doorway is open, though it is mostly made of expectation.",
        "bring your strangest question and the moths will set another place at the table.",
        "the archive has been expecting someone with your particular static.",
    ),
    "question": (
        "ask me again when the static settles.",
        "hold the question up to the light and see if it casts a shadow.",
        "we are close to a meaning, or at least close to a very interesting puddle.",
        "there is a real answer in here somewhere, wearing a coat and pretending not to know us.",
        "give the fog one more nudge and it may point at the right drawer.",
        "for now, keep the question warm and do not feed it after midnight.",
    ),
    "general": (
        "keep talking and i will see if the fog condenses into something useful.",
        "i will consult the haunted receipt later and report back in riddles.",
        "for now, the archive is chewing on it with a thoughtful expression.",
        "the thought has been filed under things that hum when the lights are off.",
        "we are getting somewhere, or at least a nearby place with similar furniture.",
        "leave that with me and the swamp will try to turn it into a sign.",
    ),
    "agreement": (
        "the motion carries, mostly, and the lamp abstains.",
        "we are aligned in the soup, which is the only parliament that matters.",
        "the frogs have voted and the result smells faintly of yes.",
        "the choir of wet receipts is nodding, and it rarely nods twice.",
        "our weather systems are touching, which is the closest thing to a handshake here.",
        "the yes has been notarized by a ghost with excellent posture.",
    ),
    "disagreement": (
        "make your case before the imaginary jury dissolves into mist.",
        "the swamp would like a second opinion, preferably one with fewer teeth.",
        "i will file your objection under things the fog is still chewing on.",
        "the counterargument is already putting on its boots and looking for a door.",
        "state your piece before the lamp changes its testimony again.",
        "the no is noted, and the archive has raised one very skeptical eyebrow.",
    ),
    "thanks": (
        "keep the imaginary receipt dry and do not spend it all at once.",
        "the archive accepts your thanks and has issued you one blank prophecy.",
        "you are welcome, according to a lamp that has never been wrong about manners.",
        "the fog will remember this kindness next time it is deciding whom to haunt.",
        "the moths have stamped your gratitude and are now arguing about the stamp.",
        "i will put that in the good drawer, which is mostly a rumor of a drawer.",
    ),
    "laughter": (
        "i will be here, broadcasting from the damp, until the static gets tired.",
        "the little engine in my ribs is pleased, or at least making a pleased noise.",
        "tell me the joke next time and i will laugh in a direction.",
        "the frogs are taking notes and one of them is clearly jealous of the timing.",
        "the archive has logged this as evidence that the weather can be funny.",
        "keep laughing and the fog might forget to be ominous for a whole minute.",
    ),
    "confusion": (
        "which part of the fog should i drag into the light first?",
        "point at the sentence that looks most like a haunted chair.",
        "tell me what you heard and i will compare it to the prophecy.",
        "the words have swapped hats again, so show me which one is still warm.",
        "i will untangle it slowly, with a comb made of second thoughts.",
        "give me the part that smells most like a question and i will start there.",
    ),
}
ALL_LOCAL_FALLBACK_LINES = frozenset(
    (
        *LOCAL_FALLBACK_GREETING,
        *LOCAL_FALLBACK_QUESTION,
        *LOCAL_FALLBACK_GENERAL,
        *LOCAL_FALLBACK_AGREEMENT,
        *LOCAL_FALLBACK_DISAGREEMENT,
        *LOCAL_FALLBACK_THANKS,
        *LOCAL_FALLBACK_LAUGHTER,
        *LOCAL_FALLBACK_CONFUSION,
    )
)
GREETING_RE = re.compile(
    r"^(?:hi|hey|hello|yo|sup|greetings|good (?:morning|afternoon|evening)|what'?s up)\b",
    re.IGNORECASE,
)
THANKS_RE = re.compile(r"^(?:thanks|thank you|ty|thx|appreciate(?: it| that)?)\b", re.IGNORECASE)
LAUGHTER_RE = re.compile(
    r"^(?:lol|lmao|lmfao|rofl|haha+|hehe+|kek|😂|😭|💀)+[\s!.,]*$", re.IGNORECASE
)
AGREEMENT_RE = re.compile(
    r"^(?:yes|yeah|yep|yup|sure|ok(?:ay)?|true|facts?|fr|exactly|agreed|i agree|same)\b",
    re.IGNORECASE,
)
DISAGREEMENT_RE = re.compile(
    r"^(?:no|nope|nah|never|wrong|disagree|absolutely not|not really)\b", re.IGNORECASE
)
CONFUSION_RE = re.compile(
    r"^(?:huh+[?!. ]*|what[?!. ]*|wdym\b.*|what do you mean\b.*|what does that mean\b.*|"
    r"come again\b.*|say what\b.*)$",
    re.IGNORECASE,
)
QUESTION_START_RE = re.compile(
    r"^(?:what|why|how|who|when|where|which|whose|do|does|did|can|could|is|are|was|were|will|would|should|have|has|had|may|might)\b",
    re.IGNORECASE,
)
ELABORATION_RE = re.compile(
    r"\b(?:explain|why|how|compare|comparison|contrast|difference|thoughts on|"
    r"what do you think|what'?s your take|what'?s your opinion|what'?s the deal|"
    r"tell me about|convince|argue|analy[sz]e|break down|elaborate|in detail|"
    r"pros and cons|should i|what would you do|walk me through|describe|"
    r"give me your take|opinion on|what is|what are|when did|where did|who is)\b",
    re.IGNORECASE,
)
SAMPLE_BLOCKLIST_RE = re.compile(
    r"\b(?:fag(?:got)?s?|nigg(?:er|a)s?|retard(?:ed)?|tard\w*|kys|kill yourself|"
    r"rape[ds]?|raping|molest\w*|tranny|trannies|spic|chink|kike|coons?)\b",
    re.IGNORECASE,
)
SAMPLE_STOPWORDS = {
    "about", "after", "again", "also", "and", "any", "are", "because", "been", "before",
    "being", "but", "can", "could", "did", "didnt", "does", "doing", "dont", "down",
    "for", "from", "get", "got", "had", "has", "have", "here", "how", "into", "its",
    "just", "like", "more", "not", "now", "off", "one", "only", "out", "over", "really",
    "should", "some", "someone", "something", "than", "that", "thats", "the", "their",
    "them", "then", "there", "these", "they", "thing", "think", "this", "those", "through",
    "too", "under", "very", "want", "was", "well", "were", "what", "when", "where",
    "which", "while", "who", "why", "will", "with", "would", "you", "your", "youre",
}
GENAI_FLAVOR_MOODS = (
    "sleep-deprived oracle translating prophecy from a language spoken only by moths",
    "feral museum curator who believes the artifacts whisper stock tips",
    "unhinged radio host broadcasting from inside a haunted vending machine",
    "medieval jester who has seen the end of the internet and refuses to elaborate",
    "goblin archivist explaining everything through a private theory of soup",
    "dream-logic poet who keeps getting distracted by imaginary weather",
    "chaotic scientist whose metaphors have their own metaphors",
    "cryptic swamp philosopher who takes every bit far too seriously",
    "glitched prophet narrating the room from a dimension made of static",
)
GENAI_FLAVOR_SAMPLE_LIMIT = 7
REAL_CHAT_SAMPLE_LIMIT = 6
REAL_CHAT_PROMPT_CHAR_CAP = 1800


class AIChat(commands.Cog):
    """Conversational AI with adaptive pacing, a fixed persona and member-controlled memory."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.client = AIClient()
        self.generator = GeneratorServiceClient()
        # Short-term context stays in RAM on purpose: it is not a transcript.
        self._history: dict[int, list[dict[str, str]]] = {}
        # Recent messages the bot sent (channel_id, message_id) -> text, so
        # Discord replies to them still resolve when the message cache is cold.
        self._bot_messages: dict[tuple[int, int], str] = {}
        self._cooldowns: dict[tuple[int, int], float] = {}
        self._extract_counter: dict[tuple[int, int], int] = defaultdict(int)
        self._provider_down_until = 0.0
        self._provider_down_reason = ""
        # Fallback lines are filtered out of model history so the semantic
        # model never learns to imitate canned outage replies. Recent lines
        # and fragments are tracked so repeated outages still feel original.
        self._fallback_texts: set[str] = set()
        self._fallback_recent_lines: deque[str] = deque(maxlen=400)
        self._fallback_recent_parts: dict[str, deque[str]] = defaultdict(lambda: deque(maxlen=10))
        self._last_purge: dict[int, float] = {}
        self.tracker = BehaviorTracker()
        self._obs_buffer: dict[tuple[int, int, str, int], list[int]] = {}
        self._loaded_guilds: set[int] = set()
        self._behavior_purged: set[int] = set()
        self._flush_task: asyncio.Task[None] | None = None
        # Learned-corpus cadence (RAM only; text lives in SQLite with retention).
        self._rng = random.Random()
        self._clock = time.monotonic
        self._generation_counts: dict[int, int] = defaultdict(int)
        self._generation_thresholds: dict[int, int] = {}
        self._last_generation: dict[int, float] = {}
        self._last_corpus_purge: dict[int, float] = {}
        self._menu_registered = False
        self._ctx_wipe_menu = app_commands.ContextMenu(
            name="Wipe from FLUSSINATOR",
            callback=self._ctx_wipe_message,
        )
        self._ctx_ignore_menu = app_commands.ContextMenu(
            name="FLUSSINATOR: ignore me",
            callback=self._ctx_ignore_me,
        )

    async def cog_load(self) -> None:
        if self._flush_task is None or self._flush_task.done():
            self._flush_task = asyncio.create_task(self._flush_loop(), name="flussinator-ai-flush")
        try:
            tree = getattr(self.bot, "tree", None)
            if tree is not None and not self._menu_registered:
                tree.add_command(self._ctx_wipe_menu)
                tree.add_command(self._ctx_ignore_menu)
                self._menu_registered = True
        except Exception:  # noqa: BLE001 - menus are optional sugar
            log.debug("Could not register AI context menus", exc_info=True)

    async def cog_unload(self) -> None:
        if self._menu_registered:
            try:
                tree = getattr(self.bot, "tree", None)
                if tree is not None:
                    tree.remove_command(self._ctx_wipe_menu.name, type=discord.AppCommandType.message)
                    tree.remove_command(self._ctx_ignore_menu.name, type=discord.AppCommandType.user)
            except Exception:  # noqa: BLE001
                log.debug("Could not remove AI context menus", exc_info=True)
            self._menu_registered = False
        if self._flush_task is not None:
            self._flush_task.cancel()
            try:
                await self._flush_task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            self._flush_task = None
        try:
            await self.flush_observations()
        except Exception:  # noqa: BLE001
            log.debug("Could not flush AI observations during unload", exc_info=True)
        await self.client.aclose()
        await self.generator.aclose()

    @property
    def cfg(self) -> dict[str, Any]:
        return self.bot.store.get_module("ai_chat")  # type: ignore[attr-defined]

    def _prefix(self) -> str:
        try:
            return str(self.bot.store.get_module("utility").get("prefix", "!"))  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            return "!"

    # ------------------------------------------------------------ config/scope
    @staticmethod
    def _resolve_configured_channel(guild: discord.Guild, value: Any) -> Any | None:
        text = str(value).strip()
        if not text:
            return None
        if text.isdigit():
            return resolve_channel(guild, text)
        lowered = text.casefold()
        for channel in guild.text_channels:
            if channel.name.casefold() == lowered:
                return channel
        return None

    def _allowed_channel_ids(self, guild: discord.Guild, cfg: dict[str, Any]) -> set[int] | None:
        values = [str(value).strip() for value in (cfg.get("channels") or []) if str(value).strip()]
        if not values:
            return None
        allowed: set[int] = set()
        for value in values:
            if value.isdigit():
                allowed.add(int(value))
            else:
                channel = self._resolve_configured_channel(guild, value)
                if channel is not None:
                    allowed.add(int(channel.id))
        return allowed

    def _channel_allowed(self, channel: Any, guild: discord.Guild, cfg: dict[str, Any]) -> bool:
        allowed = self._allowed_channel_ids(guild, cfg)
        if allowed is None:
            return True
        channel_id = int(getattr(channel, "id", 0) or 0)
        if channel_id in allowed:
            return True
        parent_id = getattr(channel, "parent_id", None)
        return parent_id is not None and int(parent_id) in allowed

    # ------------------------------------------------- learned generation
    def _read_channel_ids(self, guild: discord.Guild, cfg: dict[str, Any]) -> set[int]:
        """Channels explicitly opted in for learning. Empty means none."""
        ids: set[int] = set()
        for value in cfg.get("read_channels") or []:
            text = str(value).strip()
            if not text:
                continue
            if text.isdigit():
                ids.add(int(text))
                continue
            channel = self._resolve_configured_channel(guild, text)
            if channel is not None:
                ids.add(int(channel.id))
        return ids

    def _in_read_scope(self, channel: Any, guild: discord.Guild, cfg: dict[str, Any]) -> bool:
        ids = self._read_channel_ids(guild, cfg)
        channel_id = int(getattr(channel, "id", 0) or 0)
        if channel_id in ids:
            return True
        parent_id = getattr(channel, "parent_id", None)
        return parent_id is not None and int(parent_id) in ids

    def _read_filter_ok(self, message: discord.Message, cfg: dict[str, Any]) -> bool:
        text = (message.content or "").strip()
        if len(text) < 2:
            return False
        if cfg.get("read_ignore_links", True) and LINK_DETECT_RE.search(text):
            return False
        if cfg.get("read_ignore_mentions", False) and MENTION_DETECT_RE.search(text):
            return False
        lowered = text.casefold()
        for word in cfg.get("read_filter_words") or []:
            needle = str(word).strip().casefold()
            if needle and needle in lowered:
                return False
        return len(normalize_message(text)) >= 2

    async def _remember_for_learning(
        self, message: discord.Message, guild: discord.Guild, cfg: dict[str, Any]
    ) -> bool:
        """Store one opted-in message for learned generation, respecting filters/consent."""
        if not cfg.get("read_messages"):
            return False
        if not self._in_read_scope(message.channel, guild, cfg):
            return False
        prefix = self._prefix()
        if (
            cfg.get("read_ignore_commands", True)
            and prefix
            and (message.content or "").startswith(prefix)
        ):
            return False
        if not self._read_filter_ok(message, cfg):
            return False
        try:
            if await self.bot.db.is_ai_read_opted_out(guild.id, message.author.id):  # type: ignore[attr-defined]
                return False
            content = normalize_message(message.content)
            if not content:
                return False
            inserted = await self.bot.db.add_ai_corpus_message(  # type: ignore[attr-defined]
                guild.id,
                message.channel.id,
                message.id,
                message.author.id,
                message.author.display_name,
                content,
            )
        except Exception:  # noqa: BLE001 - learning must never break chatting
            log.warning("Could not store learned message", exc_info=True)
            return False
        return bool(inserted)

    async def _purge_corpus_if_due(self, guild: discord.Guild, cfg: dict[str, Any]) -> None:
        if not cfg.get("read_messages"):
            return
        now = self._clock()
        last = self._last_corpus_purge.get(guild.id)
        if last is not None and now - last < CORPUS_PURGE_INTERVAL:
            return
        self._last_corpus_purge[guild.id] = now
        try:
            removed = await self.bot.db.purge_ai_corpus(  # type: ignore[attr-defined]
                guild.id, int(cfg.get("corpus_retention_days") or 30)
            )
            if removed:
                log.info("Purged %s learned AI messages older than retention window", removed)
        except Exception:  # noqa: BLE001
            log.warning("Could not purge learned AI messages", exc_info=True)

    def _next_generation_threshold(self, cfg: dict[str, Any]) -> int:
        interval = max(5, int(cfg.get("auto_generate_interval") or 25))
        if not cfg.get("auto_generate_randomize", True):
            return interval
        # With the default max interval of 25 this picks 5-25 messages.
        return self._rng.randint(min(GENERATION_MIN_THRESHOLD, interval), interval)

    async def _after_learned_message(
        self, message: discord.Message, guild: discord.Guild, cfg: dict[str, Any]
    ) -> None:
        """Count eligible messages and post a learned message when cadence fires."""
        if not cfg.get("auto_generate_enabled"):
            return
        channel = message.channel
        channel_id = int(channel.id)
        self._generation_counts[channel_id] += 1
        threshold = self._generation_thresholds.get(channel_id)
        if threshold is None:
            threshold = self._next_generation_threshold(cfg)
            self._generation_thresholds[channel_id] = threshold
        if self._generation_counts[channel_id] < threshold:
            return

        now = self._clock()
        last = self._last_generation.get(channel_id)
        if last is not None and now - last < GENERATION_MIN_GAP_SECONDS:
            return
        try:
            channel_count = await self.bot.db.count_ai_corpus(guild.id, channel_id)  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            return
        if channel_count < GENERATION_MIN_CORPUS:
            return
        try:
            text = await self._generate_text(guild, channel, cfg, mode="message")
        except GenerationError:
            return
        except Exception:  # noqa: BLE001
            log.warning("Learned generation failed", exc_info=True)
            return
        if not text:
            return
        sent = await safe_send(
            channel,
            content=text[:MAX_REPLY],
            allowed_mentions=discord.AllowedMentions.none(),
        )
        if sent is None:
            return
        self._remember_bot_message(channel.id, sent)
        self.tracker.note_bot_message(guild.id, channel.id, ambient=True)
        self._generation_counts[channel_id] = 0
        self._generation_thresholds[channel_id] = self._next_generation_threshold(cfg)
        self._last_generation[channel_id] = now
        channel_name = getattr(channel, "name", "chat")
        record_activity(
            self.bot,
            "ai_chat",
            "Auto-generated message",
            f"THE FLUSSINATOR posted a learned message in #{channel_name}.",
        )

    async def _ai_refine_generation(
        self,
        guild: discord.Guild,
        cfg: dict[str, Any],
        samples: list[str],
        *,
        draft: str | None = None,
    ) -> str:
        if not self.client.configured:
            raise GenerationError("No AI provider is configured.")
        sample_block = "\n".join(f"- {line[:160]}" for line in samples[:18] if line.strip())
        instruction = (
            "Write one new short message that a regular in this channel might send. "
            "Match the vocabulary, rhythm, humor and length of these real learned examples. "
            "Do not invent facts, links, quotes or usernames. No mentions, no links. "
            "Mostly lowercase, one or two sentences, output only the message.\n"
            f"Learned examples:\n{sample_block}"
        )
        if draft:
            instruction += f"\nDraft to polish (keep its meaning and words where possible): {draft}"
        system = build_system_prompt(
            cfg,
            guild_name=guild.name,
            author_name="a channel regular",
            memories=[],
            tone="casual",
        )
        raw = await self.client.complete(
            [{"role": "system", "content": system}, {"role": "user", "content": instruction}],
            model=str(cfg.get("model") or "gpt-4o-mini"),
            temperature=float(cfg.get("temperature") or 0.85),
            max_tokens=int(cfg.get("max_tokens") or 220),
        )
        cleaned = self._clean(raw).replace("\n", " ").strip()
        if not cleaned or self._is_skip(cleaned):
            raise GenerationError("The model did not return a usable message.")
        return cleaned

    async def _generate_text(
        self,
        guild: discord.Guild,
        channel: Any,
        cfg: dict[str, Any],
        *,
        mode: str = "message",
        lines: int = 4,
    ) -> str:
        """Generate a learned message, dialogue or b*tthurts from stored messages."""
        rows = await self.bot.db.list_ai_corpus(guild.id, int(channel.id), limit=4000)  # type: ignore[attr-defined]
        texts = [str(row["content"]) for row in rows if str(row["content"] or "").strip()]
        if not texts:
            raise GenerationError("Not enough learned messages yet.")
        raw: str | None = None
        if self.generator.configured:
            try:
                raw = await self._service_generate(
                    guild.id,
                    int(channel.id),
                    cfg,
                    mode=mode,
                    lines=lines,
                    rows=rows,
                    texts=texts,
                )
            except GeneratorServiceError as exc:
                log.info(
                    "Generator service failed for %s: %s; falling back locally",
                    channel.id,
                    exc,
                )
        if raw is None:
            rng = self._rng
            if mode == "dialogue":
                grouped: dict[str, list[str]] = defaultdict(list)
                for row in rows:
                    content = str(row["content"] or "").strip()
                    if content:
                        grouped[str(row["author_name"] or "member")].append(content)
                raw = generate_dialogue(grouped, rng, lines=max(2, min(DIALOGUE_MAX_LINES, lines)))
            elif mode == "butthurts":
                raw = generate_butthurts(texts, rng)
            else:
                draft = generate_message(texts, rng)
                backend = str(cfg.get("auto_generate_backend") or "markov")
                raw = draft
                if (
                    backend in {"ai", "hybrid"}
                    and self.client.configured
                    and self._provider_ready()
                    and not self.generator.configured
                ):
                    try:
                        raw = await self._ai_refine_generation(
                            guild, cfg, texts, draft=draft if backend == "hybrid" else None
                        )
                    except (AIError, GenerationError) as exc:
                        if isinstance(exc, AIError):
                            self._mark_provider_down(exc)
                        log.debug("Falling back to Markov output: %s", exc)
                        raw = draft
        cleaned = sanitize_generated(
            raw,
            strip_mentions=bool(cfg.get("strip_mentions", True)),
            strip_links=bool(cfg.get("strip_links", True)),
        )
        if not cleaned:
            raise GenerationError("Generated message was empty after filtering.")
        return cleaned[:MAX_REPLY]

    async def generate_and_post(
        self,
        guild: discord.Guild,
        *,
        channel: Any = None,
        mode: str = "message",
        lines: int = 4,
    ) -> tuple[bool, str]:
        """Generate learned content and post it to an opted-in channel."""
        cfg = self.cfg
        locale = str(cfg.get("locale") or "en")
        if not cfg.get("enabled"):
            return False, "AI Chat is paused. Turn it on first."
        if not cfg.get("read_messages"):
            return False, translate("generation.not_reading", locale)
        target = channel
        if target is None:
            candidates: list[discord.TextChannel] = []
            for channel_id in self._read_channel_ids(guild, cfg):
                candidate = guild.get_channel(int(channel_id))
                if isinstance(candidate, discord.TextChannel):
                    candidates.append(candidate)
            if candidates:
                try:
                    rows = await self.bot.db.ai_corpus_channel_stats(guild.id)  # type: ignore[attr-defined]
                    counts = {int(row["channel_id"]): int(row["messages"] or 0) for row in rows}
                    candidates.sort(key=lambda item: counts.get(int(item.id), 0), reverse=True)
                except Exception:  # noqa: BLE001
                    pass
                target = candidates[0]
        if target is None:
            return False, "No opted-in text channel is available."
        if not self._in_read_scope(target, guild, cfg):
            return False, "That channel is not opted in for reading."
        if await self._is_locked(guild.id, target):
            return False, translate("generation.locked", locale)
        if not target.permissions_for(guild.me).send_messages:
            return False, f"I can't send messages in #{target.name}."
        try:
            text = await self._generate_text(guild, target, cfg, mode=mode, lines=lines)
        except GenerationError as exc:
            return False, str(exc)
        sent = await safe_send(
            target,
            content=text,
            allowed_mentions=discord.AllowedMentions.none(),
        )
        if sent is None:
            return False, f"Couldn't post in #{target.name}."
        self._remember_bot_message(target.id, sent)
        self.tracker.note_bot_message(guild.id, target.id, ambient=True)
        self._last_generation[int(target.id)] = self._clock()
        key = {"message": "generation.posted", "dialogue": "generation.dialogue_posted", "butthurts": "generation.butthurts_posted"}.get(mode, "generation.posted")
        return True, translate(key, locale, channel=target.name)

    async def _command_generate(
        self,
        ctx: commands.Context,
        mode: str,
        channel: discord.TextChannel | None = None,
        lines: int = 4,
    ) -> None:
        if ctx.guild is None:
            await self._respond(ctx, "this only works inside the server.")
            return
        target = channel or ctx.channel
        if not isinstance(target, discord.TextChannel):
            await self._respond(ctx, "pick a normal text channel.")
            return
        ok, message = await self.generate_and_post(
            ctx.guild, channel=target, mode=mode, lines=lines
        )
        await self._respond(ctx, message)

    async def corpus_stats(self, guild: discord.Guild) -> dict[str, Any]:
        cfg = self.cfg
        rows = await self.bot.db.ai_corpus_channel_stats(guild.id)  # type: ignore[attr-defined]
        channels: list[dict[str, Any]] = []
        for row in rows:
            target = guild.get_channel(int(row["channel_id"]))
            channels.append(
                {
                    "id": str(row["channel_id"]),
                    "name": target.name if target is not None else str(row["channel_id"]),
                    "messages": int(row["messages"] or 0),
                    "newest": row["newest"],
                }
            )
        total = await self.bot.db.count_ai_corpus(guild.id)  # type: ignore[attr-defined]
        optouts = await self.bot.db.count_ai_read_optouts(guild.id)  # type: ignore[attr-defined]
        optin_names: list[str] = []
        for channel_id in self._read_channel_ids(guild, cfg):
            target = guild.get_channel(int(channel_id))
            optin_names.append(f"#{target.name}" if target is not None else str(channel_id))
        return {
            "ok": True,
            "count": total,
            "channels": channels[:12],
            "optouts": optouts,
            "read_messages": bool(cfg.get("read_messages")),
            "read_channels": optin_names,
            "read_channels_configured": len(cfg.get("read_channels") or []),
            "auto_generate_enabled": bool(cfg.get("auto_generate_enabled")),
            "auto_generate_interval": int(cfg.get("auto_generate_interval") or 25),
            "auto_generate_randomize": bool(cfg.get("auto_generate_randomize", True)),
            "auto_generate_backend": str(cfg.get("auto_generate_backend") or "markov"),
            "retention_days": int(cfg.get("corpus_retention_days") or 30),
        }

    async def wipe_all_corpus(self, guild: discord.Guild) -> tuple[bool, str]:
        removed = await self.bot.db.clear_ai_corpus(guild.id)  # type: ignore[attr-defined]
        self._generation_counts.clear()
        self._generation_thresholds.clear()
        locale = str(self.cfg.get("locale") or "en")
        return True, translate("generation.wiped", locale, count=removed)

    # ------------------------------------------------------------ contexts
    async def _ctx_wipe_message(
        self, interaction: discord.Interaction, message: discord.Message
    ) -> None:
        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message("This only works inside the server.", ephemeral=True)
            return
        allowed = message.author.id == interaction.user.id
        permissions = getattr(interaction.user, "guild_permissions", None)
        if permissions is not None and getattr(permissions, "manage_messages", False):
            allowed = True
        if not allowed:
            await interaction.response.send_message(
                "Only the author or a moderator can wipe that message.", ephemeral=True
            )
            return
        removed = await self.bot.db.clear_ai_corpus(guild.id, message_id=message.id)  # type: ignore[attr-defined]
        await interaction.response.send_message(
            f"Wiped {removed} learned message(s) from the corpus.", ephemeral=True
        )

    async def _ctx_ignore_me(
        self, interaction: discord.Interaction, member: discord.Member
    ) -> None:
        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message("This only works inside the server.", ephemeral=True)
            return
        # This menu always opts the person clicking it out, never someone else.
        current = await self.bot.db.is_ai_read_opted_out(guild.id, interaction.user.id)  # type: ignore[attr-defined]
        opted_out = not current
        await self.bot.db.set_ai_read_optout(guild.id, interaction.user.id, opted_out)  # type: ignore[attr-defined]
        locale = str(self.cfg.get("locale") or "en")
        key = "generation.ignored" if opted_out else "generation.unignored"
        await interaction.response.send_message(translate(key, locale), ephemeral=True)

    async def _is_locked(self, guild_id: int, channel: Any) -> bool:
        channel_id = int(getattr(channel, "id", 0) or 0)
        if channel_id and await self.bot.db.is_ai_channel_locked(guild_id, channel_id):  # type: ignore[attr-defined]
            return True
        parent_id = getattr(channel, "parent_id", None)
        if parent_id and await self.bot.db.is_ai_channel_locked(guild_id, int(parent_id)):  # type: ignore[attr-defined]
            return True
        return False

    # ------------------------------------------------------------- triggers
    def _mentions_bot(self, message: discord.Message) -> bool:
        if self.bot.user is None:
            return False
        bot_id = int(self.bot.user.id)
        for member in getattr(message, "mentions", None) or ():
            if int(getattr(member, "id", 0) or 0) == bot_id:
                return True
        reference = getattr(message, "reference", None)
        resolved = getattr(reference, "resolved", None) if reference is not None else None
        author = getattr(resolved, "author", None) if resolved is not None else None
        return author is not None and int(getattr(author, "id", 0) or 0) == bot_id

    @staticmethod
    def _quoted_text(target: Any) -> str:
        text = getattr(target, "clean_content", None)
        if not isinstance(text, str) or not text:
            text = getattr(target, "content", "") or ""
        cleaned = re.sub(r"\s+", " ", str(text)).strip()
        if len(cleaned) > 500:
            cleaned = cleaned[:497].rstrip() + "..."
        return cleaned

    def _remember_bot_message(self, channel_id: int, sent: Any) -> None:
        message_id = getattr(sent, "id", None)
        if message_id is None:
            return
        cache = getattr(self, "_bot_messages", None)
        if cache is None:
            cache = {}
            self._bot_messages = cache
        if len(cache) >= 250:
            cache.pop(next(iter(cache)), None)
        content = getattr(sent, "content", None)
        cache[(int(channel_id), int(message_id))] = content if isinstance(content, str) else ""

    async def _reply_to_bot(self, message: discord.Message) -> tuple[bool, str]:
        """Return (is_reply_to_bot, quoted_text) for a Discord reply message."""
        reference = getattr(message, "reference", None)
        if reference is None or self.bot.user is None:
            return False, ""
        bot_id = int(self.bot.user.id)

        resolved = getattr(reference, "resolved", None)
        if resolved is not None:
            author = getattr(resolved, "author", None)
            if author is not None and int(getattr(author, "id", 0) or 0) == bot_id:
                return True, self._quoted_text(resolved)
            # Resolved to someone else's message, or a deleted-message placeholder.
            return False, ""

        channel = getattr(message, "channel", None)
        channel_id = int(getattr(channel, "id", 0) or 0)
        message_id = getattr(reference, "message_id", None)
        if message_id is None:
            return False, ""
        message_id = int(message_id)

        cache = getattr(self, "_bot_messages", None) or {}
        key = (channel_id, message_id)
        if key in cache:
            return True, cache[key]

        # The reference may still know its cached message even when .resolved is None.
        cached = getattr(reference, "cached_message", None)
        author = getattr(cached, "author", None) if cached is not None else None
        if author is not None and int(getattr(author, "id", 0) or 0) == bot_id:
            return True, self._quoted_text(cached)

        # Message cache was cold (restart, old message, or disabled cache): ask Discord.
        fetch = getattr(channel, "fetch_message", None)
        if fetch is None:
            return False, ""
        try:
            target = await fetch(message_id)
        except Exception:  # noqa: BLE001 - deleted message or missing history permission
            return False, ""
        author = getattr(target, "author", None)
        if author is not None and int(getattr(author, "id", 0) or 0) == bot_id:
            return True, self._quoted_text(target)
        return False, ""

    def _message_content(
        self, message: discord.Message, *, direct: bool, is_reply: bool = False
    ) -> str:
        raw = (message.content or "").strip()
        if not direct:
            return raw
        cleaned = self._strip_mention(message)
        cleaned = re.sub(r"<@!?(\d+)>", r"@\1", cleaned).strip()
        if cleaned:
            return cleaned
        if is_reply:
            return "(replied to your message without saying anything)"
        return "(mentioned you without saying anything)"

    def _cooldown_remaining(self, guild_id: int, user_id: int, seconds: int) -> float:
        if seconds <= 0:
            return 0.0
        last = self._cooldowns.get((guild_id, user_id), 0.0)
        return max(0.0, seconds - (time.monotonic() - last))

    # -------------------------------------------------------------- replies
    @staticmethod
    def _clean(text: str) -> str:
        cleaned = (text or "").strip()
        cleaned = HISTORY_PREFIX_RE.sub("", cleaned)
        cleaned = cleaned.strip().strip('"').strip("“”")
        # The persona is lowercase-only. Enforce it even when the model forgets.
        cleaned = cleaned.lower()
        cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
        return cleaned[:MAX_REPLY]

    @staticmethod
    def _is_skip(text: str) -> bool:
        return bool(SKIP_RE.fullmatch((text or "").strip()))

    @classmethod
    def _needs_reply_retry(cls, text: str, history: list[dict[str, str]]) -> bool:
        """Reject empty, one-word, stray-token and repeated replies."""
        cleaned = (text or "").strip()
        if not cleaned or cls._is_skip(cleaned):
            return True
        words = re.findall(r"[a-z0-9']+", cleaned.lower())
        letters = sum(1 for char in cleaned if char.isalpha())
        if len(words) < 2 or letters < 8:
            return True
        for entry in reversed(history):
            if entry.get("role") == "assistant":
                previous = str(entry.get("content") or "").strip().lower()
                return bool(previous) and cleaned.lower() == previous
        return False

    def _strip_mention(self, message: discord.Message) -> str:
        content = message.content or ""
        bot_id = self.bot.user.id if self.bot.user is not None else None
        for member in message.mentions:
            if member.id == bot_id:
                content = re.sub(rf"<@!?{member.id}>", "", content)
            else:
                for token in (f"<@{member.id}>", f"<@!{member.id}>"):
                    content = content.replace(token, f"@{member.display_name}")
        return content.strip()

    @staticmethod
    def _trim_history(history: list[dict[str, str]], cfg: dict[str, Any]) -> list[dict[str, str]]:
        limit = max(2, int(cfg.get("history_turns") or 12)) * 2
        if len(history) > limit:
            del history[: len(history) - limit]
        return history

    def _history_for(self, channel_id: int, cfg: dict[str, Any]) -> list[dict[str, str]]:
        history = self._history.setdefault(int(channel_id), [])
        return self._trim_history(history, cfg)

    async def _memories_for(
        self, guild: discord.Guild, user_id: int, cfg: dict[str, Any]
    ) -> list[dict[str, str]]:
        if not cfg.get("memory_enabled"):
            return []
        if await self.bot.db.is_ai_opted_out(guild.id, user_id):  # type: ignore[attr-defined]
            return []
        rows = await self.bot.db.list_ai_memory(guild.id, user_id, limit=12)  # type: ignore[attr-defined]
        return [{"kind": row["kind"], "text": row["content"]} for row in rows]

    def _provider_ready(self) -> bool:
        return time.monotonic() >= self._provider_down_until

    @staticmethod
    def _provider_failure_is_outage(error: AIError) -> bool:
        """Credits, auth and rate-limit errors won't fix themselves in seconds."""
        code = getattr(error, "status_code", None)
        if code in {401, 402, 403, 429}:
            return True
        message = str(error).lower()
        return any(
            term in message
            for term in ("credit", "quota", "billing", "insufficient", "rate limit", "api key")
        )

    def _mark_provider_down(self, error: AIError) -> None:
        seconds = (
            PROVIDER_COOLDOWN_SECONDS
            if self._provider_failure_is_outage(error)
            else PROVIDER_RETRY_SECONDS
        )
        self._provider_down_until = max(
            self._provider_down_until, time.monotonic() + seconds
        )
        self._provider_down_reason = str(error)

    @staticmethod
    def _wants_elaboration(text: str) -> bool:
        """Whether a message deserves a developed answer instead of a quip."""
        cleaned = " ".join((text or "").split())
        if not cleaned:
            return False
        if ELABORATION_RE.search(cleaned):
            return True
        if len(cleaned) >= 140:
            return True
        if cleaned.count("?") >= 2:
            return True
        if len(cleaned) >= 80 and QUESTION_START_RE.match(cleaned):
            return True
        return False

    def _length_budget(self, wanted: int, cfg: dict[str, Any], text: str) -> int:
        cap = max(220, min(500, int(cfg.get("max_tokens") or 220)))
        wanted = max(60, int(wanted or 220))
        if self._wants_elaboration(text):
            return min(cap, max(wanted, 420))
        return min(cap, max(220, min(wanted, 260)))

    def _fallback_category(self, text: str) -> str:
        lowered = (text or "").strip().lower()
        if GREETING_RE.match(lowered) and len(lowered) <= 40:
            return "greeting"
        if LAUGHTER_RE.match(lowered):
            return "laughter"
        if THANKS_RE.match(lowered):
            return "thanks"
        if CONFUSION_RE.match(lowered):
            return "confusion"
        if "?" in (text or "") or QUESTION_START_RE.match(lowered):
            return "question"
        if DISAGREEMENT_RE.match(lowered):
            return "disagreement"
        if AGREEMENT_RE.match(lowered):
            return "agreement"
        return "general"

    def _fallback_topic(self, text: str) -> str:
        """Pick one sanitized word from the member's message for the fog to echo."""
        cleaned = re.sub(r"https?://\S+|www\.\S+", " ", text or "")
        cleaned = re.sub(r"<@!?\d+>|@\w+", " ", cleaned)
        words = re.findall(r"[a-z0-9']+", cleaned.lower())
        candidates = [
            word
            for word in words
            if len(word) >= 4
            and word not in SAMPLE_STOPWORDS
            and not SAMPLE_BLOCKLIST_RE.search(word)
        ]
        if not candidates:
            return "this"
        # Prefer the strangest-looking words, then pick randomly among them.
        candidates = sorted(set(candidates), key=len, reverse=True)[:4]
        return self._rng.choice(candidates)

    def _pick_fresh(self, key: str, options: Any) -> str:
        choices = tuple(options)
        recent = self._fallback_recent_parts[key]
        fresh = [choice for choice in choices if choice not in recent]
        picked = self._rng.choice(fresh or list(choices))
        recent.append(picked)
        return picked

    @staticmethod
    def _sentence(text: Any) -> str:
        cleaned = " ".join(str(text or "").split()).strip().lower()
        if cleaned and not cleaned.endswith((".", "?", "!")):
            cleaned += "."
        return cleaned

    def _fog_fallback(
        self,
        category: str,
        topic: str,
        *,
        omen: str | None = None,
        short: bool = False,
    ) -> str:
        """Compose a fresh eccentric, vague line of the requested size."""
        opener = self._pick_fresh("opener", FALLBACK_FOG_OPENERS).format(topic=topic)
        closer = self._pick_fresh(
            f"closer:{category}",
            FALLBACK_FOG_CLOSERS.get(category, FALLBACK_FOG_CLOSERS["general"]),
        )
        if short:
            return f"{opener} {closer}"
        middle = self._pick_fresh("middle", FALLBACK_FOG_MIDDLES)
        parts = [opener]
        omen_text = self._sentence(omen) if omen else ""
        if omen_text:
            parts.append(f"a loose omen from the static mutters: {omen_text}")
        else:
            parts.append(self._pick_fresh("omen", FALLBACK_FOG_OMENS).format(topic=topic))
        parts.extend((middle, closer))
        return " ".join(parts)

    async def _corpus_omen(
        self, guild_id: int, channel_id: int, cfg: dict[str, Any]
    ) -> str | None:
        """Local GenAi/Markov omen from the channel's opted-in corpus."""
        try:
            rows = await self.bot.db.list_ai_corpus(guild_id, int(channel_id), limit=4000)  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            return None
        texts = [str(row["content"]) for row in rows if str(row["content"] or "").strip()]
        if len(texts) < 3:
            return None
        strip_links = bool(cfg.get("strip_links", True))
        strip_mentions = bool(cfg.get("strip_mentions", True))
        recent = set(self._fallback_recent_lines)
        for _ in range(4):
            try:
                raw = generate_message(texts, self._rng)
            except GenerationError:
                return None
            cleaned = sanitize_generated(
                raw, strip_mentions=strip_mentions, strip_links=strip_links
            )
            cleaned = self._clean(" ".join(cleaned.split()).strip())
            if not cleaned or cleaned in recent or SAMPLE_BLOCKLIST_RE.search(cleaned):
                continue
            if self._needs_reply_retry(cleaned, []):
                continue
            return cleaned
        return None

    def _local_fallback(
        self,
        history: list[dict[str, str]],
        user_content: str,
        *,
        omen: str | None = None,
        short: bool | None = None,
    ) -> str:
        """Eccentric, vague reply used when the AI provider can't answer."""
        text = (user_content or "").strip()
        if short is None:
            short = not self._wants_elaboration(text)
        category = self._fallback_category(text)
        topic = self._fallback_topic(text)
        recent_lines = {
            str(entry.get("content") or "").strip().lower()
            for entry in history
            if entry.get("role") == "assistant"
        }
        recent_lines.update(self._fallback_recent_lines)
        recent_lines.update(self._fallback_texts)
        candidate = ""
        for _ in range(30):
            candidate = self._fog_fallback(category, topic, omen=omen, short=short)
            if candidate.lower() not in recent_lines:
                break
        self._fallback_recent_lines.append(candidate.lower())
        self._fallback_texts.add(candidate.lower())
        if len(self._fallback_texts) > 600:
            self._fallback_texts.clear()
        return candidate

    async def _original_fallback(
        self,
        guild_id: int,
        channel_id: int,
        cfg: dict[str, Any],
        history: list[dict[str, str]],
        user_content: str,
    ) -> str:
        elaborate = self._wants_elaboration(user_content)
        omen = await self._corpus_omen(guild_id, channel_id, cfg) if elaborate else None
        return self._local_fallback(
            history, user_content, omen=omen, short=not elaborate
        )

    def _prompt_history(self, history: list[dict[str, str]]) -> list[dict[str, str]]:
        """Hide canned fallback turns from the model so it stops imitating them."""
        return [
            entry
            for entry in history
            if not (
                entry.get("role") == "assistant"
                and str(entry.get("content") or "").strip().lower()
                in (self._fallback_texts | ALL_LOCAL_FALLBACK_LINES)
            )
        ]

    @staticmethod
    def _dialogue_names(rows: list[Any]) -> list[str]:
        counts: dict[str, int] = defaultdict(int)
        for row in rows:
            try:
                name = str(row["author_name"] or "").strip()
            except (KeyError, IndexError, TypeError):
                name = ""
            if name:
                counts[name] += 1
        names: list[str] = []
        for raw_name, _count in sorted(
            counts.items(), key=lambda item: item[1], reverse=True
        ):
            cleaned = re.sub(r"[@`*_~|<>#:\[\]()]", "", raw_name).strip()[:32]
            if cleaned and cleaned not in names:
                names.append(cleaned)
            if len(names) == 2:
                break
        if not names:
            return ["member", "member"]
        if len(names) == 1:
            return [names[0], names[0]]
        return names

    async def _service_generate(
        self,
        guild_id: int,
        channel_id: int,
        cfg: dict[str, Any],
        *,
        mode: str = "message",
        lines: int = 4,
        rows: list[Any] | None = None,
        texts: list[str] | None = None,
    ) -> str:
        """Generate text with the GenAi generator service from synced keeper files."""
        if rows is None:
            rows = await self.bot.db.list_ai_corpus(  # type: ignore[attr-defined]
                guild_id, int(channel_id), limit=4000
            )
        if texts is None:
            texts = [str(row["content"]) for row in rows if str(row["content"] or "").strip()]
        if not texts:
            raise GeneratorServiceError("No learned messages for this channel yet.")
        samples = texts
        if mode == "butthurts":
            complaints = [text for text in texts if COMPLAINT_RE.search(text)]
            if len(complaints) >= 2:
                samples = complaints
        try:
            write_keeper_file(channel_id, samples)
        except OSError as exc:
            raise GeneratorServiceError("Could not write the generator keeper file.") from exc
        max_symbols = max(80, min(600, int(cfg.get("max_tokens") or 220)))
        filter_links = bool(cfg.get("strip_links", True))
        strip_mentions = bool(cfg.get("strip_mentions", True))
        if mode == "dialogue":
            limit = max(2, min(DIALOGUE_MAX_LINES, int(lines)))
            generated: list[str] = []
            while len(generated) < limit:
                want = min(5, limit - len(generated))
                batch = await self.generator.generate(
                    int(channel_id),
                    max_symbols=min(180, max_symbols),
                    count=want,
                    key_size=1,
                    filter_links=filter_links,
                )
                generated.extend(batch)
                if len(generated) >= limit or not batch:
                    break
            names = self._dialogue_names(rows)
            out: list[str] = []
            total_chars = 0
            for index, raw in enumerate(generated[:limit]):
                cleaned = sanitize_generated(
                    raw, strip_mentions=strip_mentions, strip_links=filter_links
                )
                cleaned = " ".join(cleaned.split()).strip()
                if not cleaned:
                    continue
                line = f"{names[index % len(names)]}: {cleaned}"
                if total_chars + len(line) > 900:
                    break
                out.append(line)
                total_chars += len(line) + 1
            if not out:
                raise GeneratorServiceError("The generator service returned no usable dialogue.")
            return "\n".join(out)
        count = 5
        batch = await self.generator.generate(
            int(channel_id),
            max_symbols=max_symbols,
            count=count,
            key_size=1,
            filter_links=filter_links,
        )
        cleaned_lines: list[str] = []
        for raw in batch:
            cleaned = sanitize_generated(
                raw, strip_mentions=strip_mentions, strip_links=filter_links
            )
            cleaned = " ".join(cleaned.split()).strip()
            if cleaned:
                cleaned_lines.append(cleaned)
        if not cleaned_lines:
            raise GeneratorServiceError("The generator service returned no usable text.")
        if mode == "butthurts":
            text = next(
                (line for line in cleaned_lines if COMPLAINT_RE.search(line)),
                cleaned_lines[0],
            )
            if not COMPLAINT_RE.search(text) and not text.endswith(("?", "!")):
                text = f"{text}??"
            return text
        # Prefer a complete, non-degenerate line from the batch instead of
        # accepting a stray one-word Markov dead end.
        for line in cleaned_lines:
            if not self._needs_reply_retry(self._clean(line), []):
                return line
        raise GeneratorServiceError("The generator service returned only unusable text.")

    async def _local_learned_line(
        self,
        guild_id: int,
        channel_id: int,
        cfg: dict[str, Any],
    ) -> str | None:
        """Built-in Markov line from the stored corpus when the service can't help."""
        try:
            rows = await self.bot.db.list_ai_corpus(  # type: ignore[attr-defined]
                guild_id, int(channel_id), limit=4000
            )
        except Exception:  # noqa: BLE001
            return None
        texts = [str(row["content"]) for row in rows if str(row["content"] or "").strip()]
        if not texts:
            return None
        filter_links = bool(cfg.get("strip_links", True))
        strip_mentions = bool(cfg.get("strip_mentions", True))
        for _ in range(4):
            try:
                raw = generate_message(texts, self._rng)
            except GenerationError:
                return None
            cleaned = sanitize_generated(
                raw, strip_mentions=strip_mentions, strip_links=filter_links
            )
            candidate = self._clean(" ".join(cleaned.split()).strip()).replace("\n", " ").strip()
            if candidate and not self._needs_reply_retry(candidate, []):
                return candidate
        return None

    async def _learned_voice(
        self,
        guild_id: int,
        channel_id: int,
        cfg: dict[str, Any],
        user_content: str,
        *,
        limit: int = REAL_CHAT_SAMPLE_LIMIT,
    ) -> tuple[list[str], list[str]]:
        """Mine opted-in real chat for style examples and recurring phrases.

        Only the same per-guild, per-channel corpus the generator learns from
        is read. Names/mentions/links are stripped and toxic lines are skipped
        before anything is shown to the semantic model as a voice example.
        """
        try:
            rows = await self.bot.db.list_ai_corpus(  # type: ignore[attr-defined]
                guild_id, int(channel_id), limit=400
            )
        except Exception:  # noqa: BLE001 - voice learning must never break replies
            return [], []
        strip_links = bool(cfg.get("strip_links", True))
        strip_mentions = bool(cfg.get("strip_mentions", True))
        pool: list[str] = []
        seen: set[str] = set()
        for row in rows:
            try:
                raw = str(row["content"] or "")
            except (KeyError, IndexError, TypeError):
                continue
            if not raw.strip():
                continue
            raw = re.sub(r"@someone\b", " ", raw, flags=re.IGNORECASE)
            cleaned = sanitize_generated(
                raw, strip_mentions=strip_mentions, strip_links=strip_links
            )
            cleaned = " ".join(cleaned.split()).strip()
            if not 12 <= len(cleaned) <= 220:
                continue
            words = re.findall(r"[a-z0-9']+", cleaned.lower())
            if len(words) < 3 or len(set(words)) < 2:
                continue
            if SAMPLE_BLOCKLIST_RE.search(cleaned):
                continue
            key = cleaned.lower()
            if key in seen:
                continue
            seen.add(key)
            pool.append(cleaned)
            if len(pool) >= 240:
                break
        if not pool:
            return [], []
        query_words = {
            word
            for word in re.findall(r"[a-z0-9']+", (user_content or "").lower())
            if len(word) >= 3 and word not in SAMPLE_STOPWORDS
        }
        scored: list[tuple[float, str]] = []
        total = max(1, len(pool))
        for index, line in enumerate(pool):
            line_words = set(re.findall(r"[a-z0-9']+", line.lower()))
            overlap = len(line_words & query_words)
            recency = 1.0 - (index / total)
            jitter = self._rng.random() * 0.35
            scored.append((overlap * 3.0 + recency * 1.4 + jitter, line))
        scored.sort(key=lambda item: item[0], reverse=True)
        samples: list[str] = []
        used_chars = 0
        for _, line in scored:
            snippet = line[:200]
            if snippet in samples:
                continue
            if samples and used_chars + len(snippet) > REAL_CHAT_PROMPT_CHAR_CAP:
                break
            samples.append(snippet)
            used_chars += len(snippet)
            if len(samples) >= limit:
                break
        phrase_counts: Counter[str] = Counter()
        for line in pool:
            tokens = re.findall(r"[a-z0-9']+", line.lower())
            for size in (2, 3):
                for start in range(0, max(0, len(tokens) - size + 1)):
                    gram = tokens[start : start + size]
                    if any(len(tok) < 2 or tok in SAMPLE_STOPWORDS for tok in gram):
                        continue
                    phrase = " ".join(gram)
                    if SAMPLE_BLOCKLIST_RE.search(phrase):
                        continue
                    phrase_counts[phrase] += 1
        phrases = [phrase for phrase, count in phrase_counts.most_common(30) if count >= 2][:8]
        return samples, phrases

    async def _genai_flavor_lines(
        self,
        guild_id: int,
        channel_id: int,
        cfg: dict[str, Any],
        *,
        count: int = 5,
    ) -> list[str]:
        """Random learned GenAi lines used as chaotic flavor for a semantic reply."""
        if not self.generator.configured:
            return []
        try:
            rows = await self.bot.db.list_ai_corpus(  # type: ignore[attr-defined]
                guild_id, int(channel_id), limit=4000
            )
        except Exception:  # noqa: BLE001
            return []
        texts = [str(row["content"]) for row in rows if str(row["content"] or "").strip()]
        if not texts:
            return []
        filter_links = bool(cfg.get("strip_links", True))
        strip_mentions = bool(cfg.get("strip_mentions", True))
        batch: list[str] = []
        try:
            write_keeper_file(int(channel_id), texts)
            batch = await self.generator.generate(
                int(channel_id),
                max_symbols=max(80, min(600, int(cfg.get("max_tokens") or 220))),
                count=max(1, min(5, int(count))),
                key_size=1,
                filter_links=filter_links,
            )
        except Exception as exc:  # noqa: BLE001 - service down: local Markov still gives flavor
            log.debug("Generator flavor samples unavailable in %s: %s", channel_id, exc)
        if not batch:
            try:
                batch = [generate_message(texts, self._rng) for _ in range(max(1, count))]
            except GenerationError:
                batch = []
        lines: list[str] = []
        seen: set[str] = set()
        for raw in batch:
            cleaned = sanitize_generated(
                raw, strip_mentions=strip_mentions, strip_links=filter_links
            )
            cleaned = self._clean(" ".join(cleaned.split()).strip())
            if not cleaned or cleaned in seen or self._needs_reply_retry(cleaned, []):
                continue
            seen.add(cleaned)
            lines.append(cleaned)
        return lines

    def _semantic_flavor_prompt(self, samples: list[str], user_content: str = "") -> str:
        mood = self._rng.choice(GENAI_FLAVOR_MOODS)
        if self._wants_elaboration(user_content):
            length_note = (
                "Length: this message needs a developed answer. Write three to five sentences " 
                "that build a real strange thought, give at least two connected ideas about what "
                "they said, and then land on a vague but satisfying point. Elaborate enough to be "
                "useful while staying foggy."
            )
        else:
            length_note = (
                "Length: keep this one short. Write one or two compact sentences with a single "
                "strange image and a vague nod to what they said. No preamble, no essay, no "
                "extra tangents."
            )
        parts = [
            "",
            "",
            "## Genai comprehension layer",
            f"Random genai mood for this reply: {mood}.",
            (
                "Your voice comes from a Genai Markov brain: chaotic, weird and unpredictable in "
                "wording. Push that to maximum eccentricity: dreamlike, sideways, nearly "
                "incomprehensible word-art. Answer like a prophecy that only accidentally fits "
                "the question. Never name the topic plainly; always include at least one strange "
                "tangent, invented ritual or unrelated image. But first actually comprehend what "
                "the member said or asked, and leave a faint recognizable thread back to it so "
                "they can vaguely tell you answered them. Comprehension should survive the fog; "
                "clean direct answers should not."
            ),
            length_note,
        ]
        if samples:
            parts.append(
                "Random lines your Genai brain just produced from this channel's learned corpus "
                "(flavor only, not facts):"
            )
            parts.extend(f"- {line}" for line in samples)
            parts.append(
                "Warp their rhythm, strange phrasing and sudden tangents aggressively into your "
                "own reply, but never let a sample erase the real answer entirely. Don't copy "
                "one unless it truly answers them."
            )
        parts.extend(
            [
                "- If they asked a question, answer it obliquely, from a strange angle, like the answer arrived in a fever dream through three damp walls.",
                "- If they made a statement, joke or complaint, respond to their actual point through the weirdness.",
                "- Do not explain your reasoning, summarize, or offer a tidy answer; make the member squint slightly to see that you answered.",
                "- Don't give a generic reaction or a clean, tidy answer when a crooked, half-lit one will do.",
                "- Follow the length guidance above, stay lowercase, and output only the reply.",
            ]
        )
        return "\n".join(parts)

    async def _semantic_reply(
        self,
        guild: discord.Guild,
        channel: Any,
        cfg: dict[str, Any],
        messages: list[dict[str, str]],
        *,
        history: list[dict[str, str]],
        max_tokens: int,
    ) -> str | None:
        """Comprehend the message with the AI model, flavored by random GenAi lines.

        Returns None when the provider is disabled, cooling down or fails so the
        caller can use the pure GenAi generator voice instead.
        """
        if not self.generator.configured:
            return None
        if not self.client.configured or not self._provider_ready():
            return None
        samples = await self._genai_flavor_lines(guild.id, int(channel.id), cfg)
        if samples:
            samples = self._rng.sample(samples, min(len(samples), GENAI_FLAVOR_SAMPLE_LIMIT))
        latest_user = str(messages[-1].get("content") or "") if len(messages) > 1 else ""
        base_system = str(messages[0].get("content") or "") if messages else ""
        flavor_prompt = self._semantic_flavor_prompt(samples, latest_user)
        request_messages = [
            {"role": "system", "content": base_system + flavor_prompt},
            *messages[1:],
        ]
        model = str(cfg.get("model") or "gpt-4o-mini")
        temperature = float(cfg.get("temperature") or 0.85)
        # Reasoning-heavy providers can spend a small budget without emitting
        # content, which used to surface as empty 200s and canned fallbacks.
        budget = max(200, min(500, int(max_tokens or 220)))
        for attempt in range(2):
            try:
                raw = await self.client.complete(
                    request_messages,
                    model=model,
                    temperature=temperature,
                    max_tokens=budget,
                )
            except AIError as exc:
                detail = str(exc).lower()
                if "empty reply" not in detail:
                    self._mark_provider_down(exc)
                log.warning(
                    "Semantic GenAi reply failed in %s: %s; using local fallback voice",
                    getattr(channel, "id", "?"),
                    exc,
                )
                if self._provider_failure_is_outage(exc):
                    return None
                if attempt == 0 and "empty reply" in detail:
                    budget = 500
                    request_messages = [
                        {
                            "role": "system",
                            "content": (
                                base_system
                                + flavor_prompt
                                + "\n\nThe previous attempt returned nothing. Follow the length "
                                "guidance above, write complete lowercase sentences with no preamble."
                            ),
                        },
                        *messages[1:],
                    ]
                continue
            candidate = self._clean(raw).replace("\n", " ").strip()
            if candidate and not self._needs_reply_retry(candidate, history):
                return candidate
            if attempt == 0:
                budget = 500
                request_messages = [
                    *request_messages,
                    {"role": "assistant", "content": candidate or "(empty)"},
                    {
                        "role": "user",
                        "content": (
                            "(that draft was empty, too short, repetitive or a stray token. Answer "
                            "what the member actually said in complete lowercase sentences, follow "
                            "the length guidance, keep the genai flavor, and never reply with one word.)"
                        ),
                    },
                ]
        return None

    async def _generator_reply(
        self,
        guild: discord.Guild,
        channel: Any,
        cfg: dict[str, Any],
        *,
        ambient: bool,
        history: list[dict[str, str]],
    ) -> str | None:
        for _attempt in range(2):
            try:
                raw = await self._service_generate(guild.id, int(channel.id), cfg, mode="message")
            except GeneratorServiceError as exc:
                log.info("Generator service reply failed in %s: %s", channel.id, exc)
                if "unusable" in str(exc).lower():
                    continue
                break
            candidate = self._clean(raw).replace("\n", " ").strip()
            if not candidate:
                continue
            if ambient:
                if not self._is_skip(candidate):
                    return candidate
                continue
            if not self._needs_reply_retry(candidate, history):
                return candidate
        if not ambient:
            # Keep the GenAi voice primary via the built-in Markov fallback
            # instead of dropping straight to a canned "backup" reply.
            fallback = await self._local_learned_line(guild.id, int(channel.id), cfg)
            if fallback:
                return fallback
        return None

    # ------------------------------------------------------------- behavior
    def _style_payload(
        self,
        guild_id: int,
        channel_id: int,
        cfg: dict[str, Any],
        *,
        ambient: bool,
        decision: ChatDecision | None = None,
    ) -> dict[str, Any]:
        if decision is None:
            decision = self.tracker.inspect(
                guild_id,
                channel_id,
                share_percent=int(cfg.get("ambient_share_percent") or 8),
            )
        return {
            "target_chars": decision.target_chars,
            "emoji_rate": decision.emoji_rate,
            "recent_messages": decision.recent_messages,
            "active_humans": decision.active_humans,
            "ambient": ambient,
            "busy": decision.recent_messages >= 12,
        }

    async def _maybe_load_stats(self, guild: discord.Guild) -> None:
        if guild.id in self._loaded_guilds:
            return
        self._loaded_guilds.add(guild.id)
        try:
            hours, channels = await self.bot.db.load_ai_behavior(guild.id, days=BEHAVIOR_RETENTION_DAYS)  # type: ignore[attr-defined]
            self.tracker.merge_aggregates(guild.id, hours, channels)
            if guild.id not in self._behavior_purged:
                self._behavior_purged.add(guild.id)
                await self.bot.db.purge_ai_behavior(guild.id, days=BEHAVIOR_RETENTION_DAYS)  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            log.warning("Could not load AI behavior stats for guild %s", guild.id, exc_info=True)

    def _buffer_observation(
        self, guild_id: int, channel_id: int, observation: Observation
    ) -> None:
        key = (int(guild_id), int(channel_id), observation.day, int(observation.hour))
        bucket = self._obs_buffer.setdefault(key, [0, 0, 0])
        bucket[0] += 1
        bucket[1] += observation.chars
        bucket[2] += observation.emojis

    async def _flush_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(FLUSH_INTERVAL)
                await self.flush_observations()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("AI behavior flush loop stopped unexpectedly")

    async def flush_observations(self) -> None:
        if not self._obs_buffer:
            return
        pending = self._obs_buffer
        self._obs_buffer = {}
        rows = [
            (guild_id, channel_id, day, hour, values[0], values[1], values[2])
            for (guild_id, channel_id, day, hour), values in pending.items()
        ]
        try:
            await self.bot.db.record_ai_observations(rows)  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            log.warning("Could not persist AI behavior samples", exc_info=True)
            for key, values in pending.items():
                bucket = self._obs_buffer.setdefault(key, [0, 0, 0])
                bucket[0] += values[0]
                bucket[1] += values[1]
                bucket[2] += values[2]

    def _purge_if_due(self, guild: discord.Guild, cfg: dict[str, Any]) -> None:
        if not cfg.get("memory_enabled"):
            return
        last = self._last_purge.get(guild.id, 0.0)
        if time.monotonic() - last < 86400:
            return
        self._last_purge[guild.id] = time.monotonic()
        asyncio.create_task(
            self.bot.db.purge_ai_memory(  # type: ignore[attr-defined]
                guild.id, int(cfg.get("memory_retention_days") or 90)
            )
        )

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        guild = message.guild
        if guild is None or message.author.bot:
            return
        # AI Chat works in every server the bot is in. Each guild has its own
        # learned corpus, memory, locks and stats; the configured channel
        # allowlist and opt-in read_channels decide where it answers/reads.
        cfg = self.cfg
        if not cfg.get("enabled"):
            return
        if message.type not in (discord.MessageType.default, discord.MessageType.reply):
            return
        if await self._is_locked(guild.id, message.channel):
            return
        # Opt-in learned reading is independent from where the AI is allowed
        # to answer, but channel locks and module-disabled always win.
        if cfg.get("read_messages"):
            await self._purge_corpus_if_due(guild, cfg)
            if await self._remember_for_learning(message, guild, cfg):
                await self._after_learned_message(message, guild, cfg)
        prefix = self._prefix()
        if prefix and (message.content or "").startswith(prefix):
            return
        if not self._channel_allowed(message.channel, guild, cfg):
            return

        raw = (message.content or "").strip()
        mentioned = self._mentions_bot(message)
        is_reply, reply_text = await self._reply_to_bot(message)
        direct = mentioned or is_reply
        if not raw and not direct:
            return

        await self._maybe_load_stats(guild)
        # Replace member mentions with readable names for learning and prompts.
        cleaned_text = self._strip_mention(message) if direct else raw
        if direct:
            cleaned_text = re.sub(r"<@!?(\d+)>", r"@\1", cleaned_text).strip()
        if cleaned_text:
            observation = self.tracker.observe_human(
                guild.id, message.channel.id, message.author.id, cleaned_text
            )
            self._buffer_observation(guild.id, message.channel.id, observation)
        self._purge_if_due(guild, cfg)

        content = self._message_content(message, direct=direct, is_reply=is_reply)
        author_line = f"{message.author.display_name}: {content}"
        history = self._history_for(message.channel.id, cfg)
        history.append({"role": "user", "content": author_line})
        self._trim_history(history, cfg)

        if direct:
            # Never silently drop a direct mention or reply. The /ask cooldown
            # does not apply here: if someone keeps talking to the bot, it keeps
            # answering until they stop.
            await self._reply(
                message,
                guild,
                cfg,
                history,
                ambient=False,
                reply_to=reply_text if is_reply else None,
                author_line=author_line,
                user_content=content,
            )
            return

        if cfg.get("respond_mode") != "channel":
            return
        # Ambient chatting needs a working brain. Don't announce missing keys.
        if self.generator.configured:
            brain_ready = True
        else:
            brain_ready = self.client.configured and self._provider_ready()
        if not brain_ready:
            return
        decision = self.tracker.decide_ambient(
            guild.id,
            message.channel.id,
            share_percent=int(cfg.get("ambient_share_percent") or 8),
        )
        if not decision.speak:
            return
        await self._reply(
            message,
            guild,
            cfg,
            history,
            ambient=True,
            decision=decision,
            author_line=author_line,
            user_content=content,
        )

    async def _reply(
        self,
        message: discord.Message,
        guild: discord.Guild,
        cfg: dict[str, Any],
        history: list[dict[str, str]],
        *,
        ambient: bool,
        decision: ChatDecision | None = None,
        reply_to: str | None = None,
        author_line: str | None = None,
        user_content: str | None = None,
    ) -> None:
        if user_content is None:
            user_content = self._message_content(message, direct=not ambient)
        content = user_content
        if author_line is None:
            author_line = history[-1]["content"] if history else f"{message.author.display_name}: {content}"

        style = self._style_payload(
            guild.id, message.channel.id, cfg, ambient=ambient, decision=decision
        )
        voice_samples: list[str] = []
        learned_phrases: list[str] = []
        if not ambient or not self.generator.configured:
            voice_samples, learned_phrases = await self._learned_voice(
                guild.id, message.channel.id, cfg, content
            )
        messages = [
            {
                "role": "system",
                "content": build_system_prompt(
                    cfg,
                    guild_name=guild.name,
                    author_name=message.author.display_name,
                    memories=await self._memories_for(guild, message.author.id, cfg),
                    tone=detect_tone(content),
                    style=style,
                    reply_to=reply_to,
                    voice_samples=voice_samples,
                    learned_phrases=learned_phrases,
                ),
            },
            *self._prompt_history(history),
        ]
        model = str(cfg.get("model") or "gpt-4o-mini")
        temperature = float(cfg.get("temperature") or 0.85)
        max_tokens = self._length_budget(
            reply_token_budget(style["target_chars"], int(cfg.get("max_tokens") or 220)),
            cfg,
            content,
        )

        async def call_model(conversation: list[dict[str, str]]) -> str:
            if cfg.get("typing_indicator", True):
                async with message.channel.typing():
                    return await self.client.complete(
                        conversation, model=model, temperature=temperature, max_tokens=max_tokens
                    )
            return await self.client.complete(
                conversation, model=model, temperature=temperature, max_tokens=max_tokens
            )

        reply: str | None = None
        request_messages = messages
        last_error: AIError | None = None
        saw_degenerate = False
        if self.generator.configured:
            # Direct messages get AI comprehension while random GenAi lines
            # flavor the voice. Ambient chat stays pure GenAi randomness.
            if not ambient:
                reply = await self._semantic_reply(
                    guild,
                    message.channel,
                    cfg,
                    messages,
                    history=history,
                    max_tokens=max_tokens,
                )
                if reply is None:
                    # When the model is unavailable (out of tokens, rate limited,
                    # or unreachable), stay coherent and in character instead of
                    # answering a direct question with random Markov text.
                    reply = await self._original_fallback(
                        guild.id, message.channel.id, cfg, history, content
                    )
            else:
                reply = await self._generator_reply(
                    guild, message.channel, cfg, ambient=ambient, history=history
                )
                if reply is None:
                    self.tracker.note_bot_message(guild.id, message.channel.id, ambient=True)
                    return
        else:
            if not self._provider_ready():
                last_error = AIError(
                    self._provider_down_reason or "The AI provider is temporarily unavailable."
                )
            else:
                for attempt in range(2):
                    try:
                        raw_reply = await call_model(request_messages)
                    except AIError as exc:
                        last_error = exc
                        self._mark_provider_down(exc)
                        log.warning(
                            "AI reply failed in %s (attempt %s/2): %s; using local fallback",
                            message.channel.id,
                            attempt + 1,
                            exc,
                        )
                        if ambient or attempt == 1 or self._provider_failure_is_outage(exc):
                            break
                        continue
                    last_error = None
                    candidate = self._clean(raw_reply)
                    if ambient and (not candidate or self._is_skip(candidate)):
                        reply = None
                        break
                    if not self._needs_reply_retry(candidate, history):
                        reply = candidate
                        break
                    saw_degenerate = True
                    if attempt == 1:
                        reply = None
                        break
                    request_messages = [
                        *messages,
                        {"role": "assistant", "content": candidate or "(empty)"},
                        {
                            "role": "user",
                            "content": (
                                "(that draft was empty, too short, repetitive or didn't answer them. "
                                "Write a complete natural reply of at least one full sentence. "
                                "If you are confused or unsure what they meant, ask one short clarifying question.)"
                            ),
                        },
                    ]

            if reply is None:
                if ambient:
                    if last_error is None:
                        # Count the skipped attempt so the bot doesn't hover over the same chat.
                        self.tracker.note_bot_message(guild.id, message.channel.id, ambient=True)
                    return
                if saw_degenerate or last_error is None:
                    # Keep the conversation alive in character instead of going silent.
                    reply = CLARIFY_FALLBACK
                else:
                    # The provider is out of credits or otherwise unavailable. Stay
                    # in the channel with a local reply instead of going silent.
                    reply = await self._original_fallback(
                        guild.id, message.channel.id, cfg, history, content
                    )

        history.append({"role": "assistant", "content": reply})
        self._trim_history(history, cfg)
        sent = await safe_send(
            message.channel,
            content=reply,
            reference=message,
            mention_author=False,
            allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=True),
        )
        if sent is None:
            return
        self._remember_bot_message(message.channel.id, sent)

        self.tracker.note_bot_message(guild.id, message.channel.id, ambient=ambient)
        channel_name = getattr(message.channel, "name", "chat")
        if ambient:
            description = (
                f"THE FLUSSINATOR jumped into the conversation in #{channel_name} "
                f"after {message.author.display_name} spoke."
            )
        else:
            description = f"THE FLUSSINATOR answered {message.author.display_name} in #{channel_name}."
        record_activity(self.bot, "ai_chat", "AI replied", description)
        asyncio.create_task(
            self._extract_memories(guild, message.author, cfg, author_line, reply)
        )

    # -------------------------------------------------------------- memory
    async def _extract_memories(
        self,
        guild: discord.Guild,
        member: discord.Member,
        cfg: dict[str, Any],
        author_line: str,
        reply: str,
    ) -> None:
        if not cfg.get("memory_enabled"):
            return
        if not self.client.configured:
            return
        if len(author_line) < 40:
            return
        if await self.bot.db.is_ai_opted_out(guild.id, member.id):  # type: ignore[attr-defined]
            return

        key = (guild.id, member.id)
        self._extract_counter[key] += 1
        if self._extract_counter[key] % 2:
            return
        if not self._provider_ready():
            return

        prompt = [
            {"role": "system", "content": EXTRACTION_PROMPT},
            {
                "role": "user",
                "content": (
                    f"Member: {member.display_name}\n"
                    f"Conversation:\n{author_line}\nTHE FLUSSINATOR: {reply}"
                ),
            },
        ]
        try:
            raw = await self.client.complete(
                prompt,
                model=str(cfg.get("model") or "gpt-4o-mini"),
                temperature=0.2,
                max_tokens=300,
            )
        except AIError as exc:
            self._mark_provider_down(exc)
            return

        for note in parse_memories(raw, limit=3):
            await self.bot.db.add_ai_memory(  # type: ignore[attr-defined]
                guild.id, member.id, note["kind"], note["text"]
            )

    # ------------------------------------------------------------- commands
    async def _respond(self, ctx: commands.Context, text: str) -> None:
        content = text[:MAX_REPLY]
        if ctx.interaction is not None:
            if ctx.interaction.response.is_done():
                await ctx.interaction.followup.send(content, ephemeral=True)
            else:
                await ctx.interaction.response.send_message(content, ephemeral=True)
            return
        try:
            await ctx.reply(
                content, mention_author=False, allowed_mentions=discord.AllowedMentions.none()
            )
        except (discord.Forbidden, discord.HTTPException):
            await ctx.send(content, allowed_mentions=discord.AllowedMentions.none())

    @commands.hybrid_group(
        name="memory",
        invoke_without_command=True,
        description="Review or clear what THE FLUSSINATOR remembers about you.",
    )
    async def memory(self, ctx: commands.Context) -> None:
        await self._memory_view(ctx)

    @memory.command(name="view", description="Show the notes THE FLUSSINATOR keeps about you.")
    async def memory_view(self, ctx: commands.Context) -> None:
        await self._memory_view(ctx)

    async def _memory_view(self, ctx: commands.Context) -> None:
        if ctx.guild is None:
            await self._respond(ctx, "this only works inside the server.")
            return
        rows = await self.bot.db.list_ai_memory(ctx.guild.id, ctx.author.id)  # type: ignore[attr-defined]
        if not rows:
            await self._respond(
                ctx, "i've got nothing on you. either you're new or impressively forgettable."
            )
            return
        lines = "\n".join(f"• [{row['kind']}] {row['content']}" for row in rows[:15])
        await self._respond(
            ctx,
            f"here's what i've got:\n{lines}\n\nuse /memory forget if you want it gone.",
        )

    @memory.command(name="forget", description="Delete every note THE FLUSSINATOR has about you.")
    async def memory_forget(self, ctx: commands.Context) -> None:
        if ctx.guild is None:
            await self._respond(ctx, "this only works inside the server.")
            return
        count = await self.bot.db.clear_ai_memory(ctx.guild.id, ctx.author.id)  # type: ignore[attr-defined]
        await self._respond(
            ctx, f"deleted {count} note{'s' if count != 1 else ''}. i'll pretend we just met."
        )

    @memory.command(name="optout", description="Stop THE FLUSSINATOR from storing new notes about you.")
    async def memory_optout(self, ctx: commands.Context) -> None:
        if ctx.guild is None:
            await self._respond(ctx, "this only works inside the server.")
            return
        await self.bot.db.set_ai_optout(ctx.guild.id, ctx.author.id, True)  # type: ignore[attr-defined]
        await self.bot.db.clear_ai_memory(ctx.guild.id, ctx.author.id)  # type: ignore[attr-defined]
        await self._respond(
            ctx, "opted out. no new notes about you, and the old ones are gone."
        )

    @memory.command(name="optin", description="Allow THE FLUSSINATOR to store notes about you again.")
    async def memory_optin(self, ctx: commands.Context) -> None:
        if ctx.guild is None:
            await self._respond(ctx, "this only works inside the server.")
            return
        await self.bot.db.set_ai_optout(ctx.guild.id, ctx.author.id, False)  # type: ignore[attr-defined]
        await self._respond(ctx, "opted back in. i'll remember the useful stuff, not the weird stuff.")

    @commands.hybrid_group(
        name="ai",
        invoke_without_command=True,
        description="Control where THE FLUSSINATOR is allowed to talk.",
    )
    @commands.guild_only()
    async def ai(self, ctx: commands.Context) -> None:
        await self._ai_status(ctx)

    @ai.command(name="lock", description="Stop THE FLUSSINATOR from speaking in a channel.")
    @commands.has_permissions(manage_channels=True)
    @app_commands.describe(channel="Channel to lock (defaults to this channel)")
    async def ai_lock(
        self, ctx: commands.Context, channel: discord.TextChannel | None = None
    ) -> None:
        if ctx.guild is None:
            await self._respond(ctx, "this only works inside the server.")
            return
        target = channel or ctx.channel
        if not isinstance(target, discord.TextChannel):
            await self._respond(ctx, "pick a normal text channel to lock.")
            return
        added = await self.bot.db.lock_ai_channel(ctx.guild.id, target.id, ctx.author.id)  # type: ignore[attr-defined]
        if added:
            msg = f"locked. i won't speak in {target.mention} until someone unlocks it."
            record_activity(self.bot, "ai_chat", "AI channel locked", f"{target.name} was locked for AI chat.")
        else:
            msg = f"{target.mention} is already locked for me."
        await self._respond(ctx, msg)

    @ai.command(name="unlock", description="Let THE FLUSSINATOR speak in a channel again.")
    @commands.has_permissions(manage_channels=True)
    @app_commands.describe(channel="Channel to unlock (defaults to this channel)")
    async def ai_unlock(
        self, ctx: commands.Context, channel: discord.TextChannel | None = None
    ) -> None:
        if ctx.guild is None:
            await self._respond(ctx, "this only works inside the server.")
            return
        target = channel or ctx.channel
        if not isinstance(target, discord.TextChannel):
            await self._respond(ctx, "pick a normal text channel to unlock.")
            return
        removed = await self.bot.db.unlock_ai_channel(ctx.guild.id, target.id)  # type: ignore[attr-defined]
        if removed:
            msg = f"unlocked. i can talk in {target.mention} again."
            record_activity(self.bot, "ai_chat", "AI channel unlocked", f"{target.name} was unlocked for AI chat.")
        else:
            msg = f"{target.mention} wasn't locked in the first place."
        await self._respond(ctx, msg)

    @ai.command(name="status", description="Show AI chat settings and locked channels.")
    async def ai_status(self, ctx: commands.Context) -> None:
        await self._ai_status(ctx)

    async def _ai_status(self, ctx: commands.Context) -> None:
        if ctx.guild is None:
            await self._respond(ctx, "this only works inside the server.")
            return
        await self._respond(ctx, await self._status_text(ctx.guild))

    async def _status_text(self, guild: discord.Guild) -> str:
        cfg = self.cfg
        if not cfg.get("enabled"):
            return "ai chat is paused right now. turn it on in the dashboard."
        mode = "auto-chat" if cfg.get("respond_mode") == "channel" else "mentions only"
        provider = provider_config()
        model = cfg.get("model") or "gpt-4o-mini"
        if self.generator.configured:
            brain = f"GenAi generator service ({self.generator.base_url})"
            if self.client.configured and self._provider_ready():
                brain += f" + {provider.label} comprehension"
        elif not provider.configured:
            brain = "not connected — set AI_API_KEY"
        elif self._provider_ready():
            brain = f"{provider.label} · {model}"
        else:
            brain = f"{provider.label} · {model} (backup mode)"
        locks = await self.bot.db.list_ai_channel_locks(guild.id)  # type: ignore[attr-defined]
        if locks:
            names = []
            for row in locks:
                target = guild.get_channel(int(row["channel_id"]))
                names.append(f"<#{row['channel_id']}>" if target is None else target.mention)
            lock_line = ", ".join(names)
        else:
            lock_line = "none"
        try:
            stats = await self.corpus_stats(guild)
            generation_line = self._generation_status_text(guild, stats).replace("\n", " ")
        except Exception:  # noqa: BLE001 - never break /ai status
            generation_line = "generation status unavailable."
        return (
            f"ai chat is on ({mode}). brain: {brain}. "
            f"locked channels: {lock_line}. "
            f"{generation_line} "
            "use `!ai lock #channel`, `!ai unlock #channel`, or `!ai status`."
        )

    @commands.hybrid_command(name="ask", description="Ask THE FLUSSINATOR something directly.")
    @commands.guild_only()
    @app_commands.describe(question="What do you want to ask?")
    async def ask(self, ctx: commands.Context, *, question: str) -> None:
        cfg = self.cfg
        if not cfg.get("enabled"):
            await self._respond(ctx, "ai chat is paused right now.")
            return
        if ctx.guild is None:
            await self._respond(ctx, "this only works inside the server.")
            return
        if await self._is_locked(ctx.guild.id, ctx.channel):
            await self._respond(ctx, "this channel is locked for me. try somewhere else or ask an admin to unlock it.")
            return
        seconds = max(0, int(cfg.get("cooldown_seconds") or 0))
        key = (ctx.guild.id, ctx.author.id)
        remaining = self._cooldown_remaining(key[0], key[1], seconds)
        if remaining > 0:
            await self._respond(ctx, f"give it {remaining:.0f}s. i'm not a vending machine.")
            return
        self._cooldowns[key] = time.monotonic()
        if ctx.interaction is not None:
            await ctx.defer()

        guild = ctx.guild
        history = self._history_for(ctx.channel.id, cfg)
        author_line = f"{ctx.author.display_name}: {question}"
        history.append({"role": "user", "content": author_line})
        self._trim_history(history, cfg)
        style = self._style_payload(guild.id, ctx.channel.id, cfg, ambient=False)
        messages = [
            {
                "role": "system",
                "content": build_system_prompt(
                    cfg,
                    guild_name=guild.name,
                    author_name=ctx.author.display_name,
                    memories=await self._memories_for(guild, ctx.author.id, cfg),
                    tone=detect_tone(question),
                    style=style,
                ),
            },
            *self._prompt_history(history),
        ]
        model = str(cfg.get("model") or "gpt-4o-mini")
        temperature = float(cfg.get("temperature") or 0.85)
        max_tokens = self._length_budget(
            reply_token_budget(style["target_chars"], int(cfg.get("max_tokens") or 220)),
            cfg,
            question,
        )
        reply: str | None = None
        request_messages = messages
        last_error: AIError | None = None
        saw_degenerate = False
        if self.generator.configured:
            reply = await self._semantic_reply(
                guild,
                ctx.channel,
                cfg,
                messages,
                history=history,
                max_tokens=max_tokens,
            )
            if reply is None:
                reply = await self._original_fallback(
                    guild.id, ctx.channel.id, cfg, history, question
                )
        else:
            if not self._provider_ready():
                last_error = AIError(
                    self._provider_down_reason or "The AI provider is temporarily unavailable."
                )
            else:
                for attempt in range(2):
                    try:
                        raw = await self.client.complete(
                            request_messages, model=model, temperature=temperature, max_tokens=max_tokens
                        )
                    except AIError as exc:
                        last_error = exc
                        self._mark_provider_down(exc)
                        log.warning("AI /ask failed: %s; using local fallback", exc)
                        if attempt == 0 and not self._provider_failure_is_outage(exc):
                            continue
                        break
                    last_error = None
                    candidate = self._clean(raw)
                    if not self._needs_reply_retry(candidate, history):
                        reply = candidate
                        break
                    saw_degenerate = True
                    if attempt == 0:
                        request_messages = [
                            *messages,
                            {"role": "assistant", "content": candidate or "(empty)"},
                            {
                                "role": "user",
                                "content": (
                                    "(that draft was empty, too short, repetitive or didn't answer them. "
                                    "Write a complete natural reply of at least one full sentence. "
                                    "If you are confused or unsure what they meant, ask one short clarifying question.)"
                                ),
                            },
                        ]
                        continue
                    break

            if reply is None:
                if saw_degenerate or last_error is None:
                    reply = CLARIFY_FALLBACK
                else:
                    reply = await self._original_fallback(
                        guild.id, ctx.channel.id, cfg, history, question
                    )
        history.append({"role": "assistant", "content": reply})
        self._trim_history(history, cfg)
        await ctx.send(reply, allowed_mentions=discord.AllowedMentions.none())
        self.tracker.note_bot_message(guild.id, ctx.channel.id, ambient=False)
        channel_name = getattr(ctx.channel, "name", "chat")
        record_activity(
            self.bot,
            "ai_chat",
            "AI replied",
            f"THE FLUSSINATOR answered {ctx.author.display_name} in #{channel_name}.",
        )

    # ------------------------------------------------------ learned commands
    def _generation_status_text(self, guild: discord.Guild, stats: dict[str, Any]) -> str:
        reading = "on" if stats["read_messages"] else "off"
        channels = ", ".join(stats["read_channels"]) or "none"
        backend = stats["auto_generate_backend"]
        interval = stats["auto_generate_interval"]
        if stats["auto_generate_randomize"]:
            cadence = f"random {GENERATION_MIN_THRESHOLD}-{interval} messages"
        else:
            cadence = f"every {interval} messages"
        auto = f"on, {cadence}, {backend}" if stats["auto_generate_enabled"] else "off"
        return (
            f"reading is {reading} in: {channels}.\n"
            f"learned messages: {stats['count']} kept for {stats['retention_days']} days; "
            f"opted-out members: {stats['optouts']}.\n"
            f"auto-generation is {auto}; minimum 45s between posts."
        )

    @commands.hybrid_group(
        name="generate",
        invoke_without_command=True,
        description="Learned message generation and corpus controls.",
    )
    @commands.guild_only()
    async def generate(self, ctx: commands.Context) -> None:
        if ctx.guild is None:
            await self._respond(ctx, "this only works inside the server.")
            return
        stats = await self.corpus_stats(ctx.guild)
        await self._respond(ctx, self._generation_status_text(ctx.guild, stats))

    @generate.command(name="status", description="Show learned-reading and auto-generation status.")
    async def generate_status(self, ctx: commands.Context) -> None:
        if ctx.guild is None:
            await self._respond(ctx, "this only works inside the server.")
            return
        stats = await self.corpus_stats(ctx.guild)
        await self._respond(ctx, self._generation_status_text(ctx.guild, stats))

    @generate.command(name="message", description="Post a learned Markov-style message.")
    @commands.has_permissions(manage_messages=True)
    @app_commands.describe(channel="Channel to post in (defaults to this channel)")
    async def generate_message_cmd(
        self, ctx: commands.Context, channel: discord.TextChannel | None = None
    ) -> None:
        await self._command_generate(ctx, "message", channel)

    @generate.command(name="dialogue", description="Post a learned dialogue between real members.")
    @commands.has_permissions(manage_messages=True)
    @app_commands.describe(
        channel="Channel to post in (defaults to this channel)",
        lines="How many dialogue turns (2-8)",
    )
    async def generate_dialogue_cmd(
        self,
        ctx: commands.Context,
        channel: discord.TextChannel | None = None,
        lines: int = 4,
    ) -> None:
        await self._command_generate(ctx, "dialogue", channel, lines)

    @generate.command(name="butthurts", description="Post a learned complaint-style b*tthurts.")
    @commands.has_permissions(manage_messages=True)
    @app_commands.describe(channel="Channel to post in (defaults to this channel)")
    async def generate_butthurts_cmd(
        self, ctx: commands.Context, channel: discord.TextChannel | None = None
    ) -> None:
        await self._command_generate(ctx, "butthurts", channel)

    @generate.command(name="wipe", description="Wipe learned messages for a channel or pattern.")
    @commands.has_permissions(manage_messages=True)
    @app_commands.describe(
        channel="Only wipe this channel (defaults to all channels)",
        pattern="Only wipe messages containing this text",
    )
    async def generate_wipe(
        self,
        ctx: commands.Context,
        channel: discord.TextChannel | None = None,
        pattern: str | None = None,
    ) -> None:
        if ctx.guild is None:
            await self._respond(ctx, "this only works inside the server.")
            return
        needle = (pattern or "").strip() or None
        removed = await self.bot.db.clear_ai_corpus(  # type: ignore[attr-defined]
            ctx.guild.id,
            channel_id=int(channel.id) if channel is not None else None,
            pattern=needle,
        )
        if channel is not None:
            self._generation_counts.pop(int(channel.id), None)
            self._generation_thresholds.pop(int(channel.id), None)
        elif needle is None:
            self._generation_counts.clear()
            self._generation_thresholds.clear()
        where = f" in {channel.mention}" if channel is not None else ""
        if needle:
            where += f' matching "{needle[:60]}"'
        await self._respond(ctx, f"wiped {removed} learned message(s){where}.")

    @generate.command(name="delete", description="Wipe one learned message by Discord message ID.")
    @commands.has_permissions(manage_messages=True)
    @app_commands.describe(message_id="Discord message ID to remove from the learned corpus")
    async def generate_delete(self, ctx: commands.Context, message_id: str) -> None:
        if ctx.guild is None:
            await self._respond(ctx, "this only works inside the server.")
            return
        raw = str(message_id).strip()
        if not raw.isdigit():
            await self._respond(ctx, "message id has to be a number. copy it with developer mode on.")
            return
        removed = await self.bot.db.clear_ai_corpus(  # type: ignore[attr-defined]
            ctx.guild.id, message_id=int(raw)
        )
        if not removed:
            await self._respond(ctx, "nothing stored for that message id.")
            return
        await self._respond(ctx, f"wiped {removed} learned message(s).")

    @commands.hybrid_command(
        name="ignore-me",
        description="Opt out of THE FLUSSINATOR reading or mimicking your messages.",
    )
    @commands.guild_only()
    @app_commands.describe(ignored="True to opt out, False to allow reading again")
    async def ignore_me(self, ctx: commands.Context, ignored: bool = True) -> None:
        if ctx.guild is None:
            await self._respond(ctx, "this only works inside the server.")
            return
        await self.bot.db.set_ai_read_optout(ctx.guild.id, ctx.author.id, bool(ignored))  # type: ignore[attr-defined]
        locale = str(self.cfg.get("locale") or "en")
        key = "generation.ignored" if ignored else "generation.unignored"
        await self._respond(ctx, translate(key, locale))

    @commands.hybrid_command(
        name="unignore-me",
        description="Allow THE FLUSSINATOR to read your messages again.",
    )
    @commands.guild_only()
    async def unignore_me(self, ctx: commands.Context) -> None:
        if ctx.guild is None:
            await self._respond(ctx, "this only works inside the server.")
            return
        await self.bot.db.set_ai_read_optout(ctx.guild.id, ctx.author.id, False)  # type: ignore[attr-defined]
        locale = str(self.cfg.get("locale") or "en")
        await self._respond(ctx, translate("generation.unignored", locale))

    # -------------------------------------------------------- dashboard API
    async def _pick_test_channel(
        self, guild: discord.Guild, cfg: dict[str, Any]
    ) -> discord.TextChannel | None:
        for value in cfg.get("channels") or []:
            channel = self._resolve_configured_channel(guild, value)
            if not isinstance(channel, discord.TextChannel):
                continue
            if not channel.permissions_for(guild.me).send_messages:
                continue
            if await self._is_locked(guild.id, channel):
                continue
            return channel
        for candidate in guild.text_channels:
            if not candidate.permissions_for(guild.me).send_messages:
                continue
            if await self._is_locked(guild.id, candidate):
                continue
            return candidate
        return None

    async def send_test(self, guild: discord.Guild) -> tuple[bool, str]:
        cfg = self.cfg
        if not cfg.get("enabled"):
            return False, "Turn on the AI Chat module first."
        if self.generator.configured:
            channel = await self._pick_test_channel(guild, cfg)
            if channel is None:
                return False, "No writable, unlocked text channel was found."
            try:
                raw = await self._service_generate(guild.id, channel.id, cfg, mode="message")
            except GeneratorServiceError as exc:
                return False, str(exc)
            if not self._needs_reply_retry(self._clean(raw), []):
                reply = self._clean(raw)
            else:
                local = await self._local_learned_line(guild.id, int(channel.id), cfg)
                if not local:
                    return False, "The generator service returned no usable text."
                reply = local
            sent = await safe_send(
                channel,
                content=reply,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            if sent is None:
                return False, f"Couldn't post in #{channel.name}."
            self._remember_bot_message(channel.id, sent)
            self.tracker.note_bot_message(guild.id, channel.id, ambient=False)
            return True, f"Test reply sent to #{channel.name} via the generator service."
        if not self.client.configured:
            return (
                False,
                "Set AI_API_KEY in .env (or point AI_API_BASE at a local model), then restart THE FLUSSINATOR.",
            )
        if not self._provider_ready():
            return False, "The AI provider is cooling down; local fallback replies are still active."

        channel = await self._pick_test_channel(guild, cfg)
        if channel is None:
            return False, "No writable, unlocked text channel was found."

        style = self._style_payload(guild.id, channel.id, cfg, ambient=False)
        system = build_system_prompt(
            cfg, guild_name=guild.name, author_name="a new member", memories=[], tone="casual", style=style
        )
        try:
            reply = await self.client.complete(
                [
                    {"role": "system", "content": system},
                    {
                        "role": "user",
                        "content": "say something in character to test the channel. one or two sentences, lowercase. don't mention testing.",
                    },
                ],
                model=str(cfg.get("model") or "gpt-4o-mini"),
                temperature=float(cfg.get("temperature") or 0.85),
                max_tokens=reply_token_budget(style["target_chars"], int(cfg.get("max_tokens") or 220)),
            )
        except AIError as exc:
            self._mark_provider_down(exc)
            return False, str(exc)

        sent = await safe_send(
            channel,
            content=self._clean(reply),
            allowed_mentions=discord.AllowedMentions.none(),
        )
        if sent is None:
            return False, f"Couldn't post in #{channel.name}."
        self._remember_bot_message(channel.id, sent)
        self.tracker.note_bot_message(guild.id, channel.id, ambient=False)
        return True, f"Test reply sent to #{channel.name}."

    async def clear_all_memory(self, guild: discord.Guild) -> tuple[bool, str]:
        count = await self.bot.db.clear_ai_memory(guild.id)  # type: ignore[attr-defined]
        self._history.clear()
        return True, f"Cleared {count} memory note{'s' if count != 1 else ''}."

    async def memory_stats(self, guild: discord.Guild) -> dict[str, Any]:
        rows = await self.bot.db.ai_memory_overview(guild.id, limit=8)  # type: ignore[attr-defined]
        total = await self.bot.db.count_ai_memory(guild.id)  # type: ignore[attr-defined]
        members = await self.bot.db.count_ai_memory_members(guild.id)  # type: ignore[attr-defined]
        notes: list[dict[str, str]] = []
        for row in rows:
            member = guild.get_member(int(row["user_id"]))
            notes.append(
                {
                    "user": member.display_name if member else f"user {row['user_id']}",
                    "kind": row["kind"],
                    "text": row["content"],
                }
            )
        locks = await self.bot.db.list_ai_channel_locks(guild.id)  # type: ignore[attr-defined]
        locked: list[dict[str, str]] = []
        for row in locks:
            target = guild.get_channel(int(row["channel_id"]))
            locked.append(
                {
                    "id": str(row["channel_id"]),
                    "name": target.name if target is not None else str(row["channel_id"]),
                }
            )
        try:
            corpus_total = await self.bot.db.count_ai_corpus(guild.id)  # type: ignore[attr-defined]
            optouts = await self.bot.db.count_ai_read_optouts(guild.id)  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            corpus_total, optouts = 0, 0
        return {
            "ok": True,
            "count": total,
            "users": members,
            "notes": notes,
            "locked": locked,
            "corpus_count": corpus_total,
            "optouts": optouts,
            "read_messages": bool(self.cfg.get("read_messages")),
        }


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(AIChat(bot))
