# THE FLUSSINATOR

> Your server, in perfect formation.

THE FLUSSINATOR is a self-hosted Discord bot **and** a control room for it. The dashboard
is a local web app: modules on the left, live Discord-style previews on the right,
and every setting saved straight to disk as you type.

It runs immediately in **demo mode** with realistic sample data, so you can explore
the whole product before you have a bot token. Add a token and the same UI switches
to live Discord data.

**Public overview site:** https://flussigwerden.github.io/the-flussinator/

---

## Quick start

```bash
# 1. Create a virtual environment (Python 3.10+)
python -m venv .venv

# 2. Install dependencies
.venv\Scripts\python.exe -m pip install -r requirements.txt   # Windows
# source .venv/bin/activate && pip install -r requirements.txt  # macOS / Linux

# 3. Run it
.venv\Scripts\python.exe run.py
```

Then create `.env` from `.env.example`, set a case-sensitive `WORKSPACE_PASSWORD`, and open
**http://127.0.0.1:8000**. The control room asks for that password before loading any
settings, actions or WebSocket events. The password is checked server-side and is never
bundled into the page.

On Windows you can also double-click `start.bat`.

| Flag | What it does |
| --- | --- |
| `--no-bot` | Dashboard only, always demo mode |
| `--port 8100` | Use another port |
| `--host 0.0.0.0` | Listen on your network (still password-gated — see Security below) |
| `--reload` | Auto-reload for development |

---

## Demo mode vs live mode

THE FLUSSINATOR checks for `DISCORD_TOKEN` at startup.

- **No token** → demo workspace. 48k sample members, channels, roles, activity,
  audit history and a simulated live feed ticking every few seconds.
- **Token present** → THE FLUSSINATOR logs into Discord, publishes real guild data,
  starts its cogs, and the dashboard switches to live mode once the gateway is ready.

Every page is labelled, so you always know which mode you're in.

---

## Connecting the bot

1. Open the [Discord Developer Portal](https://discord.com/developers/applications)
   and create a **New Application**.
2. Add a **Bot** user and copy the token.
3. Under **Bot → Privileged Gateway Intents**, enable:
   - **Server Members Intent** — welcome messages, join/leave logs, auto-roles
   - **Message Content Intent** — prefix commands, AutoMod, custom commands, XP
4. Copy `.env.example` to `.env`:

   ```env
   DISCORD_TOKEN=your-bot-token
   GUILD_ID=your-server-id
   ```

   Enable Developer Mode in Discord to copy the server ID
   (right-click server → Copy Server ID).
5. Invite the bot with the `bot` and `applications.commands` scopes. Administrator
   is the easiest start while testing; you can trim permissions later.
6. Restart `run.py`.

Slash commands are synced to every server the bot is in on startup, and to new
servers as soon as it joins, so they appear instantly. On the dashboard,
**Sync commands** forces a refresh. The `GUILD_ID` server is the home server
shown in the workspace and used by primary-only modules (AutoMod, Welcome,
Logs, Leveling, Tickets, Temp Voice and custom commands); **AI Chat works in
every server the bot is in**, using the configured channel allowlist and
opt-in reading channels, with learned corpora, memory, locks and stats scoped
per server.

---

## Modules

| Module | What it does |
| --- | --- |
| **Moderation** | Warn / timeout / kick / ban / clear, warning thresholds with automatic escalation, DM notices, mod-log cases |
| **AutoMod** | Invite, link, mention, caps, bad-word and spam filters with delete / warn / timeout actions and exemptions |
| **Welcome** | Join and leave messages, optional embed, auto-role, welcome DM |
| **Server Logs** | Message, member, moderation, role, voice and server events routed to a log channel |
| **Roles & Reaction Roles** | Reaction menus (toggle, add-only, one-per-message) plus self-assignable role lists |
| **Leveling** | Message XP with cooldown, rank cards, level-up announcements, level rewards and role stacking |
| **Custom Commands** | Prefix commands with text or embed responses and `{user}` / `{server}` placeholders |
| **Embeds** | Send polished embeds from the dashboard, with an Embed Studio and test send |
| **Tickets** | Button panel, private ticket channels, support pings, transcripts to a log channel |
| **Temp Voice** | "Join to create" hub that spawns personal rooms and cleans them up |
| **Utility & Info** | `/help`, `/ping`, `/botinfo`, `/serverinfo`, `/userinfo`, `/avatar`, prefix support |
| **AI Chat** | A resident AI with a fixed personality, tone awareness, learned channel rhythm, adaptive auto-chat, short-term context, channel locks, member-controlled long-term memory, plus opt-in learned reading and Markov-style auto-generation (messages, dialogues, b*tthurts) |

Each page has a live Discord-style preview that updates as you type, a short
explanation of what the bot needs, and a one-click reset to defaults.

### AI Chat

AI Chat gives your server an opinionated, lowercase, dry-humoured regular. The
personality brief lives in **AI Chat → Personality** and can be edited like any
other setting; tone cues and relevant memory notes are layered on at reply time.

It can use any OpenAI-compatible chat-completions endpoint, or the self-hosted
[GenAi markov generator service](https://gitlab.com/genai-bot/generator-service).
The GenAi generator service is the default voice and learned-generation brain:
direct questions, mentions, replies and `/ask` are comprehended by the configured
model and seasoned with random GenAi flavor drawn from the channel's learned
corpus, while ambient chat and auto-generated posts stay pure GenAi randomness.
Configure the provider in `.env` as the comprehension layer:

```env
AI_API_KEY=your-provider-key
# Optional: OpenRouter, a local model, or another compatible endpoint
# AI_API_BASE=https://openrouter.ai/api/v1
# Local models don't need a key: AI_API_BASE=http://127.0.0.1:11434/v1

# Default: local GenAi generator service supplies the voice and learned output.
# GENAI_GENERATOR_URL=http://127.0.0.1:3000
# Set GENAI_GENERATOR_URL=off to use the external AI provider instead.
```

The local GenAi generator service defaults to `http://127.0.0.1:3000`, and
`run_forever.ps1` supervises `genai_generator.exe` under
`%LOCALAPPDATA%\THE FLUSSINATOR\bin\genai_generator` on that loopback port.
Before each request THE FLUSSINATOR mirrors the channel's opted-in,
retention-limited learned corpus into
`data/generator_keeper/{channel_id}.txt`; the service builds its markov model
from those messages and returns JSON strings. Direct replies blend that GenAi
randomness (a random mood plus fresh Markov lines from the service) with actual
comprehension of the member's message so questions get answered instead of
getting gibberish. For ambient chat and learned auto-generation it prefers
complete, non-degenerate lines from each batch, retries once, and falls back to
the built-in local Markov voice before using a short in-character reply. Set
`GENAI_GENERATOR_URL=off` to disable the service and use the external AI
provider only.

The **Personality** section of AI Chat in the workspace stays editable at all
times: `system_prompt` and `extra_instructions` are saved to `data/config.json`
and apply to model-written direct replies, comprehension and any AI polish.

Then pick a model in the dashboard (for example `gpt-4o-mini` or
`openai/gpt-4o-mini`) and **Test reply**. The bot must be connected to Discord
for live replies. With the generator service enabled, **Test reply** posts a
generated line from the learned corpus instead.

- **Short-term context** is kept in RAM per channel and disappears on restart.
- **Long-term memory** stores only durable notes (preferences, hobbies, running
  jokes) in SQLite, with automatic retention limits. Private or sensitive
  details are excluded by the extraction prompt and scrubbed before storage.
- **Member control:** `/memory view` shows a member their notes,
  `/memory forget` deletes them, and `/memory optout` stops new notes and wipes
  existing ones. These controls always work, even if long-term memory is turned
  off later. The dashboard Memory card shows stored notes and can clear all
  server memory at once.
- **Adaptive auto-chat:** switch Reply mode to **Auto chat** to let THE FLUSSINATOR
  join conversations where it's allowed. It learns the channel's real rhythm —
  message length, emoji use, busy hours, how many people are talking — and keeps
  only aggregate counters in SQLite (never message text). It stays quiet while
  chat is slow, needs a rolling conversation before chiming in, and enforces
  per-channel and per-server gaps and caps so it can't flood. The configured
  participation percentage is a ceiling, not a target.
- **Direct conversation:** mention or reply to THE FLUSSINATOR and it always
  answers, even when auto-chat decides the room is too quiet. Direct replies and
  mentions are never dropped by the `/ask` cooldown; if someone keeps talking to
  the bot, it keeps answering. `/ask` works as a direct slash/prefix command.
- **No dead-end replies:** one-word or stray replies (like `at` or `i`) are
  detected and retried once with a corrective instruction. If the model still
  produces nothing usable, the bot asks a short clarifying question instead of
  going silent. The model is also instructed to keep the conversation going and
  ask for clarification when a message is confusing.
- **Learns the room's real voice:** direct replies pass the semantic model
  sanitized examples of real opted-in messages from the same channel plus
  recurring phrases from that chat, so it picks up the server's rhythm,
  vocabulary, humor and attitude without copying lines verbatim. Toxic lines,
  mentions and links are filtered out before anything reaches the prompt.
  Durable memory extraction now also runs while the GenAi generator service is
  enabled, so preferences, hobbies and running jokes are remembered between
  conversations.
- **Nearly incomprehensible, still vaguely there:** the persona is a
  dream-logical swamp oracle. Replies arrive like a prophecy that only
  accidentally fits: they never name the topic plainly, always swerve into an
  invented ritual or unrelated image, and still leave a faint glowing thread
  back to what the member actually said. Reply size varies with the message:
  greetings, one-liners, yes-or-no answers and jokes get one or two short
  sentences; real questions, explanations and anything that needs unpacking
  get three to five developed sentences. Spelling, grammar, punctuation,
  complete clauses, lowercase and the serious-tone drop-the-fog rule still hold.
- **Runs without credits:** if the AI provider is out of credits, rate-limited,
  rejecting the key or unreachable, THE FLUSSINATOR keeps answering direct
  mentions, replies and `/ask` in lowercase with fresh, eccentric, vague local
  replies. Each line is assembled from a shuffled opener, a local GenAi/Markov
  omen mined from the channel's opted-in corpus (when available), an invented
  middle image and a category-specific closer built around a sanitized word
  from the member's message. Short comments get only the opener and closer;
  real questions also get the Markov omen and middle image. Recently used
  lines and fragments are remembered so outages don't repeat canned one-liners. Fallback turns are also hidden
  from model history so the AI never learns to imitate outages. The provider
  gets a larger token budget and one empty-reply retry before falling back, so
  transient empty 200s recover on their own. It cools down before retrying
  outage errors so a dead account doesn't slow every reply. Ambient chat and
  learned auto-generation still use the GenAi generator service (then local
  Markov) and are unaffected by provider credits.
  If Discord itself fails to connect at startup (for example while the network
  is still waking up), the runtime keeps retrying automatically until it
  reconnects, and the scheduled task re-checks the runner every five minutes.
- **Reply awareness:** replying directly to one of THE FLUSSINATOR's messages
  counts as direct conversation — no mention needed. The bot resolves the quoted
  message (falling back to its recent sent-message cache if Discord's cache is
  cold), passes it to the model as thread context, and answers as the next turn
  in the member's tone and length. Direct replies are comprehended and answer
  the actual question or point while still borrowing random GenAi phrasing;
  ambient chat stays pure GenAi randomness.
- **Channel locks:** members with **Manage Channels** can mute AI chat in a
  channel with `!ai lock #channel` (or `/ai lock`). Locks are stored in SQLite,
  survive restarts, and override mentions, `/ask` and auto-chat there. Unlock
  with `!ai unlock #channel` and check status with `!ai status`.
- **Safety:** the built-in ground rules always come last in the system prompt
  and override conflicting persona text — no slurs or targeted harassment, no
  piling on someone in distress, no storing whole transcripts or sensitive data.

#### GenAI-inspired learned reading and auto-generation

Non-image generation features inspired by GenAI's public feature list. Ambient
chat and `/generate` use the self-hosted GenAi generator service when configured
(`core/generator_service.py`); direct replies use the configured model for
comprehension with random GenAi lines layered in as flavor. The built-in Markov
chain (`core/markov.py`) is the local fallback and works with no external
process:

- **Opt-in reading only:** `read_messages` is off by default, and only channels in
  `read_channels` are ever stored. Channel locks, `/ignore-me` opt-outs, filter
  words, link/command/mention skips all apply before something is stored.
- **30-day retention:** stored messages are purged automatically after
  `corpus_retention_days` (default 30). Links and mentions are normalized before
  storage; generated output strips mentions and links by default.
- **Three generators:** `/generate message` posts a learned line, `/generate dialogue`
  alternates lines from two members' own learned chains, and `/generate butthurts`
  builds a rant-style b*tthurts from complaint-heavy messages.
- **Auto-generation cadence:** when enabled, eligible messages are counted per
  channel; with randomization on it picks a fresh threshold of 5 to
  `auto_generate_interval` messages (default 5–25) before a learned line may be
  posted, or a fixed `auto_generate_interval` when randomization is off. A
  45-second minimum gap prevents spam. The generator can be `markov` (fully
  local), `ai` (model writes from real samples) or `hybrid` (Markov draft + AI polish,
  falling back to Markov on any failure).
- **Member controls:** `/ignore-me` opts a member out and immediately deletes their
  learned lines; `/unignore-me` reverses it. `/generate wipe` deletes by channel or
  text pattern, `/generate delete` removes one message by ID, and the dashboard
  generation card can post or wipe the whole corpus. Members can also right-click
  a message to wipe it or themselves to opt out.
- **Localization seam:** status strings live in `core/i18n.py` keyed by `locale`
  (`en` ships today).

### Lifecycle commands

```
/warn  /timeout  /kick  /ban  /clear  /lock  /unlock
/rank  /leaderboard  /embed  /ticket-panel  /help
/ask  /memory view  /memory forget  /memory optin  /memory optout
/ai lock  /ai unlock  /ai status
/generate status  /generate message  /generate dialogue  /generate butthurts
/generate wipe  /generate delete  /ignore-me  /unignore-me
```

Most moderation commands also work with the prefix (`!warn`, `!clear`, …) unless
you turn off prefix commands in **Utility & Info**.

---

## Where things live

```
run.py                 launcher (uvicorn + .env loading)
server/main.py         FastAPI app, routes, static files
server/hub.py          dashboard state: demo/live modes, actions, WebSocket feed
core/config.py         defaults + validation for every module
core/ai.py             persona prompt, tone detection, provider client and memory parsing
core/behavior.py       aggregate channel rhythm learning and adaptive auto-chat pacing
core/markov.py         tokenizer, Markov chain, dialogue and b*tthurts generators, output sanitizer
core/generator_service.py client + keeper sync for the self-hosted GenAi generator service
core/i18n.py           localization seam for learned-generation status strings
core/demo.py           demo guild, channels, roles, activity
server/auth.py         server-side sessions, password check and brute-force guard
bot/client.py          discord.py client, cog loading, live payload publishing
bot/runtime.py         bot lifecycle + dashboard action bridge
bot/helpers.py         resolvers, templates, log/activity helpers
bot/database.py        SQLite (warnings, levels, tickets, temp rooms, AI memory, learned corpus, opt-outs)
bot/cogs/              one file per module
web/                   the dashboard (plain HTML/CSS/ES modules, no build step)
data/config.json       your saved settings (created on first run)
data/kestrel.sqlite3   bot state (warnings, XP, tickets, temp rooms, AI memory, learned corpus, chat locks, behavior stats)
docs/                  static overview site with live status tag (GitHub Pages)
Dockerfile             container image for 24/7 hosting
docker-compose.yml     restart-always deployment with a persistent data volume
scripts/               Windows autostart / keep-alive supervisor + Cloudflare tunnel heartbeat
```

---

## Public overview site (GitHub Pages)

`docs/` contains the static overview site for THE FLUSSINATOR — landing page,
module features, command reference and privacy notes. It reuses the control room's
theme, fonts and icon, with no build step. The live dashboard is **not** hosted on
GitHub Pages; it stays on the host PC and is exposed through a password-gated
Cloudflare quick tunnel while the PC is online.

The landing page status tag is live: it reads a public heartbeat (`status.json`
in a gist owned by `flussigwerden`) for the current tunnel URL, then verifies
`/api/health` directly from the browser. It shows **Online** only when the
heartbeat is fresh and the workspace reports a healthy, connected live Discord
bot; otherwise it shows **Offline** with an honest note. The password is never
part of the overview site or the heartbeat.

It is live at **https://flussigwerden.github.io/the-flussinator/** from the public
GitHub repository **flussigwerden/the-flussinator**.

To publish it again after editing `docs/`:

1. Push this repository to GitHub on the `main` branch.
2. In the repository, open **Settings → Pages → Build and deployment** and set
   **Source** to **GitHub Actions**.
3. Push a change under `docs/` (or run the **Deploy overview site to GitHub Pages**
   workflow manually). `.github/workflows/pages.yml` publishes `docs/` to
   `https://<owner>.github.io/<repo>/`.

`docs/.nojekyll` disables Jekyll processing and all asset links are relative, so
the site works from any repository path.

---

## Run it 24/7

THE FLUSSINATOR needs a persistent process with a writable directory for `data/`
(the SQLite database and `config.json`) and your `.env` secrets.

### Option A — Docker on a VPS (recommended for real uptime)

Any small Linux VPS (or a home server) with Docker:

```bash
# On the host, copy the project (including .env and data/) and run:
docker compose up -d --build
docker compose logs -f
```

- `restart: unless-stopped` brings the bot back after crashes and reboots.
- `./data` is mounted at `/data`; `KESTREL_DATA_DIR=/data` keeps config, SQLite and
  memory across redeploys.
- The dashboard port is bound to `127.0.0.1:8000` on the host and is protected by
  the `WORKSPACE_PASSWORD` login. Reach it through an SSH tunnel
  (`ssh -L 8000:127.0.0.1:8000 user@vps`) or put a TLS reverse proxy in front of it.
  Never commit the password or reuse a weak one; sessions are HttpOnly cookies and
  failed logins are rate-limited per client IP.
- `.env` is read by Compose via `env_file` and is excluded from the image.

The same `Dockerfile` works on any container host that supports a persistent
volume and restart policy (Railway, Render, Fly.io, a NAS, etc.). Keep `.env` out
of git and set its variables as host secrets there.

### Option B — Windows autostart (this PC)

`scripts/run_forever.ps1` supervises four things while the Windows user is signed
in: the bot + dashboard (restarted after 5 seconds if it exits), the local GenAi
generator service (`genai_generator.exe`, when installed at
`%LOCALAPPDATA%\THE FLUSSINATOR\bin\genai_generator`, bound to `127.0.0.1:3000`),
a Cloudflare quick tunnel (`cloudflared.exe`, auto-downloaded to
`%LOCALAPPDATA%\THE FLUSSINATOR\bin` if missing) that exposes the workspace over
HTTPS, and the public heartbeat gist. `scripts/install_autostart.ps1` registers it
as a hidden Scheduled Task that starts at logon, never times out, and retries on
failure:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_autostart.ps1
Start-ScheduledTask -TaskName "THE FLUSSINATOR"
```

Logs go to `%LOCALAPPDATA%\THE FLUSSINATOR\logs\`:

- `bot.log` — dashboard/bot output
- `supervisor.log` — restarts, tunnel URL, health/heartbeat publishes
- `generator.log` / `generator.err.log` — GenAi generator service output
- `tunnel.log` — cloudflared output
- `status.json` — last heartbeat written locally

The current tunnel URL is also shown on the GitHub Pages overview once the
heartbeat is published. The page status tag flips to **Offline** automatically if
the heartbeat is stale, the tunnel stops answering, or the bot is not connected.
Cloudflare quick-tunnel URLs are random and change whenever the tunnel restarts;
the runner republishes the new URL automatically. Logs and heartbeat publishing
require the `gh` CLI to be authenticated on the same Windows account (it stores
the token in the credential manager and refreshes it automatically). Stop with
`Stop-ScheduledTask -TaskName "THE FLUSSINATOR"`; if old child processes linger,
end their `python`, `genai_generator`, and `cloudflared` processes before starting
`run.py` by hand. Use the task only when you are not already running `run.py`
yourself.

---

## Configuration

Everything is plain Python + vanilla JS. There is no Node toolchain, no bundler
and no build step — the browser loads ES modules directly from `/static`.

---

## Configuration

Settings are edited in the dashboard and stored in `data/config.json`. You can
edit that file by hand too; THE FLUSSINATOR validates and merges it against the defaults
on startup, so unknown or malformed values fall back safely.

Useful environment variables (`.env`):

| Variable | Default | Purpose |
| --- | --- | --- |
| `DISCORD_TOKEN` | — | Bot token. Blank = demo mode |
| `GUILD_ID` | first guild | Home server for the workspace and primary-only modules; AI Chat and slash commands work in every server the bot joins |
| `KESTREL_DATA_DIR` | `data` | Where config and the database live |
| `KESTREL_HOST` | `127.0.0.1` | Dashboard bind address |
| `KESTREL_PORT` | `8000` | Dashboard port |
| `WORKSPACE_PASSWORD` | — | Required case-sensitive password for the live workspace (server-side only) |
| `WORKSPACE_ALLOWED_ORIGINS` | GitHub Pages + localhost | Extra comma-separated CORS origins for health/status reads |
| `FLUSSINATOR_TUNNEL` | `on` | Set to `off` to skip the Cloudflare tunnel in `run_forever.ps1` |
| `AI_API_KEY` | — | Key for the AI Chat provider (any OpenAI-compatible endpoint) |
| `AI_API_BASE` | `https://api.openai.com/v1` | Chat-completions base URL; point it at OpenRouter or a local model |
| `GENAI_GENERATOR_URL` | `http://127.0.0.1:3000` | Base URL of the local GenAi generator service (default voice/randomness for direct replies, ambient chat, `/ask` and `/generate`); set to `off` to disable |
| `GENAI_GENERATOR_PORT` | `3000` | Port `run_forever.ps1` passes to the supervised generator service (`PORT`) |
| `GENAI_GENERATOR_KEEPER_PATH` | `data/generator_keeper` | Keeper folder where opted-in channel corpus files are written (must match the service's `KEEPER_PATH`) |
| `FLUSSINATOR_GENERATOR` | `on` | Set to `off` to stop `run_forever.ps1` supervising the generator service |

---

## Security

The live control room is password-gated server-side. Leave `WORKSPACE_PASSWORD`
unset and the workspace stays locked with a setup message; there is no default
password. Sessions are random tokens stored in memory, delivered as `HttpOnly`,
`SameSite=Lax` cookies (marked `Secure` behind HTTPS), and expire after 12 hours
(or immediately on sign-out). Login failures are rate-limited per client IP.

- `/api/health`, `/api/auth/status`, `/api/auth/login` and `/api/auth/logout` are
  the only public API paths. Bootstrap, module settings, actions, OpenAPI and the
  `/ws` WebSocket all require a valid session.
- Cross-origin access is limited to configured `WORKSPACE_ALLOWED_ORIGINS` and
  read-only methods, so the GitHub Pages status tag can read health/status without
  being able to authenticate or modify anything. Browsers cannot read cookies
  across origins, and the tunnel URL is only the login-gated workspace.
- The password lives only in `.env` on the host. It is never included in
  `web/`, `docs/`, the heartbeat gist, logs, or any API response.
- Rotate the password by editing `.env` and restarting the task; all sessions are
  in memory and disappear on restart.
- Keep `.env` out of git — it is already in `.gitignore`. The Discord token is
  only read by the Python process and never sent to the browser.

---

## Development

```bash
.venv\Scripts\python.exe -m pytest            # tests
.venv\Scripts\python.exe run.py --reload      # reload on changes
http://127.0.0.1:8000/api/docs                # interactive API docs
```

The dashboard talks to the server through:

- `POST /api/auth/login` / `POST /api/auth/logout` / `GET /api/auth/status` — session auth
- `GET /api/health` — public health (`status`, `mode`, `connected`, `connection_error`)
- `GET /api/bootstrap` — everything the UI needs for a first paint (auth required)
- `PATCH /api/modules/{id}` — save a module's settings
- `POST /api/modules/{id}/reset` — restore defaults
- `POST /api/actions/{action}` — includes `sync-commands`, `test-welcome`,
  `send-test-embed`, `post-ticket-panel`, `test-ai-chat`, `ai-memory-stats`,
  `ai-corpus-stats`, `wipe-ai-corpus`, `post-generated-message`, `purge-ai-memory`
- `WS /ws` — ticks, activity events, settings-change broadcasts and bot status

The protected endpoints answer `401` until a session cookie is present; the
WebSocket closes with code `4401` without one.

---

## Troubleshooting

**The dashboard asks for a password or says "Workspace password not configured".**
Set `WORKSPACE_PASSWORD` in `.env` on the host and restart the scheduled task (or `run.py`).
The password is case-sensitive. If a session expires after 12 hours or a restart, sign in again.

**The dashboard says "Control room unavailable".**
The server isn't running or crashed. Check the terminal running `run.py` (or
`%LOCALAPPDATA%\THE FLUSSINATOR\logs\bot.log` and `supervisor.log` for the scheduled task).

**The GitHub Pages status tag says Offline while the PC is on.**
Check `supervisor.log` for the tunnel URL and heartbeat publishes. Confirm `gh auth status`
works for the Windows account running the task, that port `8000` answers `/api/health`,
and that the bot is actually connected (`mode: "live"`, `connected: true`). The tag
also requires the heartbeat to be less than 3 minutes old; restart the scheduled task
if the supervisor is stuck.

**The bot connects but nothing happens.**
Enable the **Message Content** and **Server Members** intents in the Developer
Portal, then restart. THE FLUSSINATOR logs the exact error in the terminal.

**Slash commands don't appear.**
Set `GUILD_ID` to your server, restart, and use **Sync commands** on the
dashboard. Global commands can take up to an hour; guild commands are instant.

**Settings don't save.**
The save pill in the top bar shows the real state. If it says "Couldn't save",
the terminal has the validation message — usually a channel or role that no
longer exists.

**Something looks wrong after upgrading.**
Reset the affected module from its **About this module** card. Settings are
merged with defaults on load, so a reset is always safe.

---

## License

Private project. Use it, change it, make it yours.
