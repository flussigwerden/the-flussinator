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

Then open **http://127.0.0.1:8000**.

On Windows you can also double-click `start.bat`.

| Flag | What it does |
| --- | --- |
| `--no-bot` | Dashboard only, always demo mode |
| `--port 8100` | Use another port |
| `--host 0.0.0.0` | Listen on your network (no auth — see below) |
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

Slash commands are synced to `GUILD_ID` on startup so they appear instantly.
On the dashboard, **Sync commands** forces a refresh.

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
| **AI Chat** | A resident AI with a fixed personality, tone awareness, learned channel rhythm, adaptive auto-chat, short-term context, channel locks and member-controlled long-term memory |

Each page has a live Discord-style preview that updates as you type, a short
explanation of what the bot needs, and a one-click reset to defaults.

### AI Chat

AI Chat gives your server an opinionated, lowercase, dry-humoured regular. The
personality brief lives in **AI Chat → Personality** and can be edited like any
other setting; tone cues and relevant memory notes are layered on at reply time.

It uses any OpenAI-compatible chat-completions endpoint. Configure it in `.env`:

```env
AI_API_KEY=your-provider-key
# Optional: OpenRouter, a local model, or another compatible endpoint
# AI_API_BASE=https://openrouter.ai/api/v1
# Local models don't need a key: AI_API_BASE=http://127.0.0.1:11434/v1
```

Then pick a model in the dashboard (for example `gpt-4o-mini` or
`openai/gpt-4o-mini`) and **Test reply**. The bot must be connected to Discord
for live replies.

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
  answers (subject to the per-member cooldown), even when auto-chat decides the
  room is too quiet. `/ask` works as a direct slash/prefix command.
- **Reply awareness:** replying directly to one of THE FLUSSINATOR's messages
  counts as direct conversation — no mention needed. The bot resolves the quoted
  message (falling back to its recent sent-message cache if Discord's cache is
  cold), passes it to the model as thread context, and answers as the next turn
  in the member's tone and length.
- **Channel locks:** members with **Manage Channels** can mute AI chat in a
  channel with `!ai lock #channel` (or `/ai lock`). Locks are stored in SQLite,
  survive restarts, and override mentions, `/ask` and auto-chat there. Unlock
  with `!ai unlock #channel` and check status with `!ai status`.
- **Safety:** the built-in ground rules always come last in the system prompt
  and override conflicting persona text — no slurs or targeted harassment, no
  piling on someone in distress, no storing whole transcripts or sensitive data.

### Lifecycle commands

```
/warn  /timeout  /kick  /ban  /clear  /lock  /unlock
/rank  /leaderboard  /embed  /ticket-panel  /help
/ask  /memory view  /memory forget  /memory optin  /memory optout
/ai lock  /ai unlock  /ai status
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
core/demo.py           demo guild, channels, roles, activity
bot/client.py          discord.py client, cog loading, live payload publishing
bot/runtime.py         bot lifecycle + dashboard action bridge
bot/helpers.py         resolvers, templates, log/activity helpers
bot/database.py        SQLite (warnings, levels, tickets, temp rooms, AI memory)
bot/cogs/              one file per module
web/                   the dashboard (plain HTML/CSS/ES modules, no build step)
data/config.json       your saved settings (created on first run)
data/kestrel.sqlite3   bot state (warnings, XP, tickets, temp rooms, AI memory, chat locks, aggregate behavior stats)
docs/                  static overview site (GitHub Pages)
Dockerfile             container image for 24/7 hosting
docker-compose.yml     restart-always deployment with a persistent data volume
scripts/               Windows autostart / keep-alive runner
```

---

## Public overview site (GitHub Pages)

`docs/` contains a static, login-free overview site for THE FLUSSINATOR —
landing page, module features, command reference and privacy notes. It reuses the
control room's theme, fonts and icon, with no build step. The live dashboard is
**not** part of this site; it stays on your host.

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
- The dashboard port is bound to `127.0.0.1:8000` on the host. It has no login, so
  reach it through an SSH tunnel (`ssh -L 8000:127.0.0.1:8000 user@vps`) or a
  private reverse proxy with your own auth. Do not expose it publicly.
- `.env` is read by Compose via `env_file` and is excluded from the image.

The same `Dockerfile` works on any container host that supports a persistent
volume and restart policy (Railway, Render, Fly.io, a NAS, etc.). Keep `.env` out
of git and set its variables as host secrets there.

### Option B — Windows autostart (this PC)

`scripts/run_forever.ps1` runs the bot in a loop and restarts it after 5 seconds
if it exits. `scripts/install_autostart.ps1` registers it as a hidden Scheduled
Task that starts at logon, never times out, and retries on failure:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_autostart.ps1
Start-ScheduledTask -TaskName "THE FLUSSINATOR"
```

Logs go to `%LOCALAPPDATA%\THE FLUSSINATOR\logs\bot.log`. This keeps the bot up
while the Windows user is signed in; it is not a substitute for an always-on
server. Stop it with `Disable-ScheduledTask -TaskName "THE FLUSSINATOR"` or
`Stop-ScheduledTask -TaskName "THE FLUSSINATOR"`, and use the task only when you
are not already running `run.py` by hand.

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
| `GUILD_ID` | first guild | Home server for command sync and primary data |
| `KESTREL_DATA_DIR` | `data` | Where config and the database live |
| `KESTREL_HOST` | `127.0.0.1` | Dashboard bind address |
| `KESTREL_PORT` | `8000` | Dashboard port |
| `AI_API_KEY` | — | Key for the AI Chat provider (any OpenAI-compatible endpoint) |
| `AI_API_BASE` | `https://api.openai.com/v1` | Chat-completions base URL; point it at OpenRouter or a local model |

---

## Security

THE FLUSSINATOR v1 is a **single-owner local tool**. There is no login, and the API is
open to anything that can reach the port. It binds to `127.0.0.1` by default for
that reason.

- Keep it on localhost, or put it behind a private network with your own auth.
- Never commit `.env` — it is already in `.gitignore`.
- Your token is only read by the Python process; it is never sent to the browser.

---

## Development

```bash
.venv\Scripts\python.exe -m pytest            # tests
.venv\Scripts\python.exe run.py --reload      # reload on changes
http://127.0.0.1:8000/api/docs                # interactive API docs
```

The dashboard talks to the server through:

- `GET /api/bootstrap` — everything the UI needs for a first paint
- `PATCH /api/modules/{id}` — save a module's settings
- `POST /api/modules/{id}/reset` — restore defaults
- `POST /api/actions/{action}` — `sync-commands`, `test-welcome`, `send-test-embed`, `post-ticket-panel`
- `WS /ws` — ticks, activity events, settings-change broadcasts and bot status

---

## Troubleshooting

**The dashboard says "Control room unavailable".**
The server isn't running or crashed. Check the terminal running `run.py`.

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
