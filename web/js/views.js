/* Page renderers. Every screen is a pure function of dashboard state. */

import { MODULES, MODULE_GROUPS, ACTIVITY_FILTERS, ACTIVITY_META, moduleList } from "./schema.js";
import { icon, brandMark } from "./icons.js";
import {
  esc,
  formatNumber,
  timeAgo,
  formatUptime,
  greeting,
  sparkline,
  initials,
  compactNumber,
} from "./ui.js";
import { renderModuleForm } from "./fields.js";
import { previewFor } from "./previews.js";

const KPI_COLORS = {
  teal: "#5eead4",
  blue: "#7dd3fc",
  amber: "#fbbf24",
  rose: "#fb7185",
  lime: "#c8f56a",
  violet: "#c4b5fd",
  slate: "#94a3b8",
};

const KIND_ICONS = { text: "hash", voice: "volume", dm: "mail", category: "layout" };

function hasImage(value) {
  return typeof value === "string" && /^https?:\/\//.test(value);
}

function guildAvatar(guild, className = "guild-avatar") {
  const image = hasImage(guild.icon_url);
  return `<span class="${className}${image ? " has-image" : ""}" ${
    image ? `style="background-image:url('${esc(guild.icon_url)}')"` : ""
  } aria-hidden="true">${image ? "" : esc(guild.initials || initials(guild.name))}</span>`;
}

function statusInfo(bot) {
  if (bot.mode === "live") {
    if (bot.connection_error) return { label: "Attention", cls: "paused", dot: "" };
    return { label: "Online", cls: "", dot: "" };
  }
  if (bot.connection_error) return { label: "Connection issue", cls: "paused", dot: "demo" };
  return { label: "Demo workspace", cls: "demo", dot: "demo" };
}

function metaFor(type) {
  return ACTIVITY_META[type] || ACTIVITY_META.system;
}

/* ------------------------------------------------------------- sidebar */

function navItem(module, state) {
  const enabled = Boolean(state.data.modules[module.id]?.enabled);
  const active = state.route.page === module.id;
  return `<a class="nav-item${active ? " active" : ""}" href="#/${module.id}" data-nav="${module.id}">
    <span class="nav-icon">${icon(module.icon, 16)}</span>
    <span class="nav-name">${esc(module.name)}</span>
    <span class="nav-state${enabled ? "" : " is-off"}" data-nav-state="${module.id}" title="${enabled ? "Enabled" : "Paused"}"></span>
  </a>`;
}

export function renderSidebar(state) {
  const { data, route } = state;
  const guild = data.guild;
  const bot = data.bot;
  const status = statusInfo(bot);
  const enabledCount = moduleList().filter((module) => data.modules[module.id]?.enabled).length;
  const navQuery = state.navQuery || "";
  const activityCount = data.activity?.length || 0;

  return `
    <div class="sidebar-top">
      <div class="brand">
        <span class="brand-mark">${brandMark(38)}</span>
        <div class="brand-copy">
          <span class="brand-name">THE FLUSSINATOR.</span>
          <span class="brand-meta"><span class="brand-version">v${esc(data.brand.version)}</span> Control room</span>
        </div>
      </div>

      <button class="guild-switcher" type="button" data-action="open-server" aria-label="Server details">
        ${guildAvatar(guild)}
        <span class="guild-copy">
          <strong>${esc(guild.name)}</strong>
          <span data-guild-sub>${formatNumber(guild.member_count)} members · ${enabledCount} modules on</span>
        </span>
        ${icon("chevron-down", 15)}
      </button>

      <div class="nav-search${navQuery ? " has-value" : ""}" data-nav-search-wrap>
        ${icon("search", 14)}
        <input id="nav-search" type="search" placeholder="Find a setting" value="${esc(navQuery)}"
          autocomplete="off" spellcheck="false" aria-label="Filter modules" data-nav-search />
        <kbd>Ctrl K</kbd>
        <button class="search-clear" type="button" data-action="clear-search" aria-label="Clear search">${icon("x", 12)}</button>
      </div>
    </div>

    <nav class="sidebar-nav" id="sidebar-nav" aria-label="Settings">
      <div class="nav-group" data-nav-group>
        <div class="nav-label">Workspace</div>
        <a class="nav-item${route.page === "overview" ? " active" : ""}" href="#/overview" data-nav="overview">
          <span class="nav-icon">${icon("layout-dashboard", 16)}</span>
          <span class="nav-name">Overview</span>
        </a>
        <a class="nav-item${route.page === "activity" ? " active" : ""}" href="#/activity" data-nav="activity">
          <span class="nav-icon">${icon("pulse", 16)}</span>
          <span class="nav-name">Activity</span>
          <span class="nav-badge" data-activity-count>${activityCount > 99 ? "99+" : activityCount}</span>
        </a>
      </div>

      ${MODULE_GROUPS.map(
        (group) => `
        <div class="nav-group" data-nav-group>
          <div class="nav-label">${esc(group.label)}</div>
          ${group.modules.map((id) => navItem(MODULES[id], state)).join("")}
        </div>`
      ).join("")}

      <div class="nav-empty" data-nav-empty hidden>
        <strong>No matches</strong>
        Try “welcome”, “logs” or “roles”.
      </div>
    </nav>

    <div class="sidebar-footer">
      <div class="bot-card">
        <div class="bot-card-head">
          <span class="brand-mark bot-avatar">${brandMark(31)}</span>
          <div class="bot-ident">
            <strong>${esc(bot.username || "THE FLUSSINATOR.")}</strong>
            <span class="bot-state">
              <i class="state-dot ${status.dot}"></i>
              <span data-bot-status-copy>${esc(status.label)}</span>
              <span class="dot-sep"></span>
              <span data-bot-latency>${Math.round(bot.latency_ms || 0)}ms</span>
            </span>
          </div>
          <span class="mini-mode">${bot.mode === "live" ? "LIVE" : "DEMO"}</span>
        </div>
        <div class="bot-card-stats">
          <span>${icon("users", 11)} <span data-guild-members>${formatNumber(guild.member_count)}</span></span>
          <span>${icon("cpu", 11)} ${Number(bot.cpu_percent || 0).toFixed(0)}%</span>
          <span>${icon("clock", 11)} ${formatUptime(bot.uptime_seconds)}</span>
        </div>
        <button class="bot-card-btn" type="button" data-action="open-connect">
          ${bot.mode === "live" ? "Bot details" : "Connect Discord"}
          ${icon("arrow-up-right", 13)}
        </button>
      </div>
    </div>
  `;
}

/* -------------------------------------------------------------- topbar */

function crumbsFor(state) {
  const { route } = state;
  if (route.page === "overview") return { group: "Workspace", label: "Overview" };
  if (route.page === "activity") return { group: "Workspace", label: "Activity" };
  const module = MODULES[route.page];
  return { group: module?.group || "Workspace", label: module?.name || "Overview" };
}

export function renderTopbar(state) {
  const { data } = state;
  const crumbs = crumbsFor(state);
  const light = state.theme === "light";

  return `
    <div class="topbar-inner">
      <button class="icon-btn mobile-menu" type="button" data-action="toggle-nav" aria-label="Open navigation">
        ${icon("menu", 17)}
      </button>
      <div class="crumbs">
        <span class="crumb-group">${esc(crumbs.group)}</span>
        ${icon("chevron-right", 12)}
        <span class="crumb-current">${esc(crumbs.label)}</span>
      </div>
      <div class="topbar-right">
        <div class="save-state" data-save-state data-state="saved" role="status" aria-live="polite">
          ${icon("check", 13)}<span>All changes saved</span>
        </div>
        <button class="icon-btn" type="button" data-action="toggle-theme" title="${light ? "Switch to dark" : "Switch to light"}" aria-label="Toggle theme">
          ${icon(light ? "moon" : "sun", 16)}
        </button>
        <button class="icon-btn" type="button" data-action="open-connect" title="Connect the Discord bot" aria-label="Connect the Discord bot">
          ${icon("help", 16)}
        </button>
        <button class="user-avatar" type="button" data-action="open-profile" title="${esc(data.user.name)} · ${esc(data.user.role)}" aria-label="Your profile">
          ${esc(data.user.initials)}
          <span class="presence-dot" aria-hidden="true"></span>
        </button>
      </div>
    </div>
  `;
}

/* ------------------------------------------------------------ overview */

function kpiCard(kpi) {
  const accent = KPI_COLORS[kpi.accent] || KPI_COLORS.lime;
  const deltaNumber = Number(kpi.delta);
  const display =
    kpi.id === "members"
      ? `${deltaNumber > 0 ? "+" : ""}${formatNumber(deltaNumber)}`
      : `${deltaNumber > 0 ? "+" : ""}${deltaNumber}%`;
  const arrow = kpi.direction === "down" ? "arrow-up-right" : "arrow-up-right";

  return `
    <article class="kpi-card">
      <div class="kpi-head">
        <span class="kpi-label">${esc(kpi.label)}</span>
        <span class="icon-tile sm tone-${esc(kpi.accent)}">${icon(kpi.icon, 15)}</span>
      </div>
      <div class="kpi-value" data-live-kpi="${esc(kpi.id)}">${formatNumber(kpi.value)}</div>
      <div class="kpi-foot">
        <span class="delta ${esc(kpi.tone)}">
          <span style="display:inline-flex;transform:${kpi.direction === "down" ? "rotate(90deg)" : "none"}">${icon(arrow, 9)}</span>
          ${esc(display)}
        </span>
        <span>${esc(kpi.delta_label)}</span>
      </div>
      <div class="kpi-spark" aria-hidden="true">${sparkline(kpi.spark, { id: kpi.id, color: accent })}</div>
    </article>
  `;
}

function activityItem(event) {
  const meta = metaFor(event.type);
  return `
    <div class="activity-item">
      <span class="activity-icon tone-${meta.tone}">${icon(meta.icon, 14)}</span>
      <div class="activity-copy">
        <div class="activity-title">
          <strong>${esc(event.title)}</strong>
          <time datetime="${esc(event.timestamp)}">${timeAgo(event.timestamp)}</time>
        </div>
        <p>${esc(event.description)}</p>
      </div>
    </div>`;
}

export function renderRecentActivity(events = [], limit = 6) {
  if (!events.length) {
    return `<div class="activity-empty">${icon("pulse", 22)}<span>Nothing yet. THE FLUSSINATOR will log activity here.</span></div>`;
  }
  return events.slice(0, limit).map(activityItem).join("");
}

function moduleRows(data) {
  return moduleList()
    .map((module) => {
      const enabled = Boolean(data.modules[module.id]?.enabled);
      return `
        <div class="module-row" data-module-row="${module.id}">
          <a class="module-row-link" href="#/${module.id}">
            <span class="module-icon tone-${module.tone}">${icon(module.icon, 17)}</span>
            <span class="module-copy">
              <strong>${esc(module.name)}</strong>
              <span>${esc(module.short)}</span>
            </span>
          </a>
          <button class="switch ${enabled ? "is-on" : ""}" type="button" role="switch" aria-checked="${enabled}"
            aria-label="${enabled ? "Pause" : "Enable"} ${esc(module.name)}" data-toggle-module="${module.id}" data-enabled="${enabled}">
            <span></span>
          </button>
        </div>`;
    })
    .join("");
}

export function renderTopCommands(data) {
  const commands = data.top_commands || [];
  const max = Math.max(1, ...commands.map((command) => Number(command.count) || 0));
  if (!commands.length) {
    return `<div class="bar-list"><div class="activity-empty">${icon("terminal", 20)}<span>No commands used yet.</span></div></div>`;
  }
  const tones = ["", "tone-teal", "tone-blue", "tone-amber", "tone-rose"];
  return `<div class="bar-list">
    ${commands
      .slice(0, 6)
      .map(
        (command, index) => `
      <div class="bar-row">
        <div class="bar-meta">
          <span>${esc(command.name)}</span>
          <b>${formatNumber(command.count)}</b>
        </div>
        <div class="bar-track">
          <span class="bar-fill ${tones[index % tones.length]}" style="width:${Math.max(4, (Number(command.count) / max) * 100)}%"></span>
        </div>
      </div>`
      )
      .join("")}
  </div>`;
}

function healthCard(data) {
  const bot = data.bot;
  const status = statusInfo(bot);
  const cpu = Math.min(100, Math.max(0, Number(bot.cpu_percent) || 0));
  const memory = Math.min(100, Math.max(0, ((Number(bot.memory_mb) || 0) / 256) * 100));
  const welcomeEnabled = Boolean(data.modules.welcome?.enabled);

  return `
    <section class="card" data-health-card>
      <div class="card-head">
        <div class="card-head-copy">
          <div class="card-eyebrow">Runtime</div>
          <h2>Bot health</h2>
        </div>
        <span class="status-pill ${status.cls}" data-bot-pill>${esc(status.label)}</span>
      </div>
      <div class="health-body">
        <div class="health-ident">
          <span class="health-mark">${brandMark(45)}</span>
          <div>
            <strong>THE FLUSSINATOR <span class="version-chip">v${esc(bot.version || data.brand.version)}</span></strong>
            <span>${esc(bot.library || "discord.py")} · ${Number(bot.shards) || 1} shard</span>
          </div>
        </div>
        <div class="health-grid">
          <div class="health-metric"><span>Latency</span><b data-live-latency>${Math.round(bot.latency_ms || 0)} <small>ms</small></b></div>
          <div class="health-metric"><span>Uptime</span><b data-live-uptime>${formatUptime(bot.uptime_seconds)}</b></div>
          <div class="health-metric"><span>Memory</span><b data-live-memory>${Number(bot.memory_mb || 0).toFixed(1)} <small>MB</small></b></div>
          <div class="health-metric"><span>Commands</span><b data-live-commands>${formatNumber(bot.commands)}</b></div>
          <div class="health-metric wide">
            <div class="metric-label"><span>CPU</span><b data-live-cpu-label>${cpu.toFixed(0)}%</b></div>
            <div class="meter"><span data-live-cpu-bar style="width:${cpu}%"></span></div>
          </div>
          <div class="health-metric wide">
            <div class="metric-label"><span>Memory footprint</span><b>${memory.toFixed(0)}% of 256 MB</b></div>
            <div class="meter"><span class="teal" data-live-memory-bar style="width:${memory}%"></span></div>
          </div>
        </div>
        <div class="health-actions">
          <button class="btn" type="button" data-action="sync-commands">${icon("refresh", 13)} Sync commands</button>
          <button class="btn" type="button" data-action="test-welcome" ${welcomeEnabled ? "" : "disabled"}>${icon("play", 12)} Test welcome</button>
        </div>
        <div class="health-foot">
          ${icon("wifi", 11)}
          <span data-bot-connection>${bot.mode === "live" ? "Connected to Discord" : "Local demo data"}</span>
          <span class="dot-sep"></span>
          <span>Live feed</span>
        </div>
      </div>
    </section>`;
}

export function renderOverview(state) {
  const { data } = state;
  const guild = data.guild;
  const bot = data.bot;
  const status = statusInfo(bot);
  const enabledModules = moduleList().filter((module) => data.modules[module.id]?.enabled);
  const firstModule = enabledModules[0] || MODULES.welcome;
  const automodRules = [
    data.modules.automod?.block_invites,
    data.modules.automod?.block_links,
    data.modules.automod?.block_mentions,
    data.modules.automod?.block_caps,
    data.modules.automod?.bad_words_enabled,
    data.modules.automod?.spam_enabled,
  ].filter(Boolean).length;
  const now = new Date(data.server_time || Date.now());
  const activity = data.activity?.slice(0, 6) || [];

  return `
    <div class="page">
      <section class="hero">
        <div class="hero-copy">
          <div class="eyebrow">
            <span class="eyebrow-dot"></span>
            ${bot.mode === "live" ? "Live workspace" : "Demo workspace"}
            <span class="dot-sep"></span>
            <span>${esc(now.toLocaleDateString(undefined, { weekday: "long", month: "short", day: "numeric" }))}</span>
          </div>
          <h1>${greeting(now)}, ${esc(data.user.name)}.</h1>
          <p>
            THE FLUSSINATOR is keeping <strong>${esc(guild.name)}</strong> in formation —
            <strong>${formatNumber(guild.member_count)}</strong> members,
            <strong>${enabledModules.length}</strong> modules online and every case accounted for.
          </p>
          <div class="hero-actions">
            <a class="btn primary" href="#/${firstModule.id}">
              Open ${esc(firstModule.name)} ${icon("arrow-right", 14)}
            </a>
            <button class="btn ghost" type="button" data-action="open-connect">
              ${icon(bot.mode === "live" ? "server" : "power", 14)}
              ${bot.mode === "live" ? "View connection" : "Connect Discord"}
            </button>
          </div>
          <div class="hero-meta">
            <span><i class="state-dot ${status.dot}"></i> ${esc(status.label)}</span>
            <span>${icon("users", 11)} <span data-hero-online>${formatNumber(guild.online_count)}</span> online</span>
            <span>${icon("zap", 11)} ${Math.round(bot.latency_ms || 0)} ms latency</span>
          </div>
        </div>
        <div class="hero-art" aria-hidden="true">
          <span class="orbit orbit-a"></span>
          <span class="orbit orbit-b"></span>
          <span class="hero-mark">${brandMark(102)}</span>
          <span class="float-chip chip-a tone-lime">
            <span class="float-icon">${icon("shield-check", 13)}</span>
            <div><b>AutoMod</b><span>${automodRules} filters active</span></div>
          </span>
          <span class="float-chip chip-b tone-teal">
            <span class="float-icon">${icon("hand", 13)}</span>
            <div><b>Welcome</b><span>Greeting ready</span></div>
          </span>
          <span class="float-chip chip-c tone-blue">
            <span class="float-icon">${icon("command", 13)}</span>
            <div><b>${formatNumber(bot.commands)} commands</b><span>Synced with Discord</span></div>
          </span>
        </div>
      </section>

      <div class="kpi-grid">${(data.kpis || []).map(kpiCard).join("")}</div>

      <div class="overview-grid">
        <div class="stack">
          <section class="card">
            <div class="card-head">
              <div class="card-head-copy">
                <div class="card-eyebrow">Control</div>
                <h2>Modules</h2>
                <p>${enabledModules.length} of ${moduleList().length} active · click a row to configure</p>
              </div>
              <a class="text-link" href="#/activity">View activity ${icon("arrow-right", 12)}</a>
            </div>
            <div class="module-grid">${moduleRows(data)}</div>
          </section>

          <section class="card">
            <div class="card-head">
              <div class="card-head-copy">
                <div class="card-eyebrow">Live feed</div>
                <h2>Recent activity</h2>
              </div>
              <a class="text-link" href="#/activity">Open feed ${icon("arrow-right", 12)}</a>
            </div>
            <div class="activity-list" data-recent-activity>
              ${renderRecentActivity(activity)}
            </div>
          </section>
        </div>

        <div class="stack">
          ${healthCard(data)}

          <section class="card">
            <div class="card-head">
              <div class="card-head-copy">
                <div class="card-eyebrow">Most used</div>
                <h2>Top commands</h2>
              </div>
              <span class="badge">This week</span>
            </div>
            <div data-top-commands>${renderTopCommands(data)}</div>
          </section>
        </div>
      </div>
    </div>`;
}

/* --------------------------------------------------------- module page */

function previewChannelTag(preview) {
  const iconName = KIND_ICONS[preview.kind] || "hash";
  return `<span class="channel-tag" data-preview-channel>${icon(iconName, 11)}<span>${esc(preview.channel)}</span></span>`;
}

function studioCard(state) {
  const draft = state.studio || {};
  return `
    <section class="studio-card" data-studio-card>
      <div class="studio-head">
        <h2>${icon("layout", 15)} Embed studio</h2>
        <span class="badge">Local draft</span>
      </div>
      <div class="studio-body">
        <div class="field-row">
          <div class="field">
            <div class="field-main">
              <div class="field-copy"><span class="field-label">Title</span><p class="field-desc">Optional headline.</p></div>
              <div class="field-control"><input class="input" type="text" maxlength="256" data-studio-field="title" value="${esc(draft.title || "")}" /></div>
            </div>
          </div>
          <div class="field">
            <div class="field-main">
              <div class="field-copy"><span class="field-label">Footer</span><p class="field-desc">Small print at the bottom.</p></div>
              <div class="field-control"><input class="input" type="text" maxlength="256" data-studio-field="footer" value="${esc(draft.footer || "")}" /></div>
            </div>
          </div>
        </div>
        <div class="field">
          <div class="field-main">
            <div class="field-copy"><span class="field-label">Description</span><p class="field-desc">Markdown is supported. This is not saved to the module.</p></div>
            <div class="field-control wide"><textarea class="textarea" rows="3" maxlength="4000" data-studio-field="description">${esc(draft.description || "")}</textarea></div>
          </div>
        </div>
        <div class="field">
          <div class="field-main">
            <div class="field-copy"><span class="field-label">Accent colour</span><p class="field-desc">Overrides the default for this draft.</p></div>
            <div class="field-control grow">
              <div class="color-field">
                <label class="color-swatch" title="Pick a colour">
                  <input type="color" value="${esc(draft.color || "#c8f56a")}" data-studio-field="color-picker" aria-label="Draft colour" />
                </label>
                <input class="input mono-input color-hex" type="text" maxlength="7" spellcheck="false" value="${esc(draft.color || "#c8f56a")}" data-studio-field="color" aria-label="Draft colour hex" />
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>`;
}

function aiMemoryCard(state) {
  return `
    <section class="studio-card" data-ai-memory-card>
      <div class="studio-head">
        <h2>${icon("scroll", 15)} What THE FLUSSINATOR remembers</h2>
        <span class="badge" data-ai-memory-badge>Loading…</span>
      </div>
      <div class="studio-body">
        <p class="field-desc" style="margin:0">Only durable preferences, hobbies and running jokes are stored — never private conversations. Members can review and wipe their own notes with <code class="code-inline">/memory view</code> and <code class="code-inline">/memory forget</code>.</p>
        <div class="info-chips" data-ai-memory-notes><span class="tiny-chip">${icon("lock", 11)} Checking stored notes…</span></div>
        <div class="info-actions">
          <button class="btn danger sm" type="button" data-action="purge-ai-memory">
            ${icon("trash", 13)} Clear all memory
          </button>
        </div>
      </div>
    </section>`;
}

function aiCorpusCard() {
  return `
    <section class="studio-card" data-ai-corpus-card>
      <div class="studio-head">
        <h2>${icon("eye", 15)} Learned reading &amp; auto-generation</h2>
        <span class="badge" data-ai-corpus-badge>Loading…</span>
      </div>
      <div class="studio-body">
        <p class="field-desc" style="margin:0">GenAI-style Markov learning only reads channels you explicitly opt in below. Messages are stored for 30 days by default, members can opt out with <code class="code-inline">/ignore-me</code>, and channel locks always win. Generated output never pings anyone.</p>
        <div class="info-chips" data-ai-corpus-summary><span class="tiny-chip">${icon("sparkles", 11)} Checking learned corpus…</span></div>
        <div class="info-chips" data-ai-corpus-channels></div>
        <div class="info-actions">
          <button class="btn sm" type="button" data-action="post-generated-message" data-mode="message">
            ${icon("message", 13)} Post learned message
          </button>
          <button class="btn sm" type="button" data-action="post-generated-message" data-mode="dialogue">
            ${icon("scroll", 13)} Post dialogue
          </button>
          <button class="btn sm" type="button" data-action="post-generated-message" data-mode="butthurts">
            ${icon("alert", 13)} Post b*tthurts
          </button>
          <button class="btn ghost sm" type="button" data-action="refresh-ai-corpus">
            ${icon("refresh", 13)} Refresh
          </button>
          <button class="btn danger sm" type="button" data-action="wipe-ai-corpus">
            ${icon("trash", 13)} Wipe learned messages
          </button>
        </div>
      </div>
    </section>`;
}

export function renderModulePage(state, moduleId) {
  const module = MODULES[moduleId];
  const data = state.data;
  const config = data.modules[moduleId];
  const preview = previewFor(moduleId, config, data, state);
  const enabled = Boolean(config.enabled);
  const fieldCount = module.sections.reduce((total, section) => total + section.fields.length, 0);
  const action = module.previewAction;

  return `
    <div class="page">
      <section class="module-hero tone-${module.tone}">
        <span class="module-icon tone-${module.tone}">${icon(module.icon, 22)}</span>
        <div class="module-hero-copy">
          <div class="eyebrow">
            ${esc(module.group)}
            <span class="dot-sep"></span>
            <span data-module-state-label>${enabled ? "Active" : "Paused"}</span>
          </div>
          <h1>${esc(module.name)}</h1>
          <p>${esc(module.description)}</p>
          <div class="module-meta">
            <span class="meta-chip">${icon("zap", 11)} ${esc(module.triggers)}</span>
            <span class="meta-chip">${icon("command", 11)} ${esc(module.commands.slice(0, 2).join(" · "))}</span>
            <span class="meta-chip">${icon("key", 11)} ${module.permissions.length} permissions</span>
          </div>
        </div>
        <div class="module-hero-side">
          <div class="enable-control">
            <span>Module</span>
            <button class="switch lg ${enabled ? "is-on" : ""}" type="button" role="switch" aria-checked="${enabled}"
              aria-label="${enabled ? "Pause" : "Enable"} ${esc(module.name)}" data-toggle-module="${moduleId}" data-enabled="${enabled}">
              <span></span>
            </button>
          </div>
        </div>
      </section>

      ${moduleId === "embeds" ? studioCard(state) : ""}
      ${moduleId === "ai_chat" ? aiMemoryCard(state) : ""}
      ${moduleId === "ai_chat" ? aiCorpusCard() : ""}

      <div class="module-layout">
        <div class="module-settings">
          ${renderModuleForm(module, config, data)}
        </div>

        <aside class="module-aside">
          <section class="preview-card" id="preview-card">
            <div class="preview-head">
              <div class="preview-head-left">
                <span class="live-dot"></span>
                <strong>Live preview</strong>
                ${previewChannelTag(preview)}
              </div>
              <span class="badge">${esc(module.group)}</span>
            </div>
            <div class="preview-body" id="preview-live" data-preview-module="${moduleId}">${preview.html}</div>
            <div class="preview-actions">
              ${
                action
                  ? `<button class="btn sm" type="button" data-action="run-preview" data-preview-action="${esc(action.action)}"
                       ${enabled ? "" : "disabled"}>${icon(action.icon || "send", 12)} ${esc(action.label)}</button>`
                  : `<span class="tiny-chip">${icon("eye", 11)} Preview only</span>`
              }
              <span class="hint" data-preview-hint>${enabled ? "Updates as you type" : "Module paused · settings still save"}</span>
            </div>
          </section>

          <div class="tip-card">
            ${icon("lightbulb", 16)}
            <strong>THE FLUSSINATOR tip</strong>
            <p>${esc(module.tip)}</p>
          </div>

          <section class="info-card">
            <div class="info-head">
              <h2>${icon("info", 14)} About this module</h2>
              <span class="badge">${esc(module.group)}</span>
            </div>
            <div class="info-body">
              <dl class="info-rows">
                <div class="info-row"><dt>Status</dt><dd class="status-inline ${enabled ? "" : "off"}" data-info-status>${enabled ? "Active" : "Paused"}</dd></div>
                <div class="info-row"><dt>Trigger</dt><dd>${esc(module.triggers)}</dd></div>
                <div class="info-row"><dt>Config key</dt><dd>${esc(module.id)}</dd></div>
                <div class="info-row"><dt>Settings</dt><dd>${fieldCount} controls</dd></div>
              </dl>
              <div class="info-chips">
                ${module.commands.map((command) => `<span class="info-chip cmd">${esc(command)}</span>`).join("")}
              </div>
              <div class="info-chips">
                ${module.permissions.map((permission) => `<span class="info-chip">${esc(permission)}</span>`).join("")}
              </div>
              <p class="info-note">Permissions THE FLUSSINATOR needs in Discord. Settings save to <code class="code-inline">data/config.json</code> automatically.</p>
              <div class="info-actions">
                <button class="btn danger sm" type="button" data-action="reset-module" data-module="${moduleId}">
                  ${icon("rotate", 13)} Reset to defaults
                </button>
              </div>
            </div>
          </section>
        </aside>
      </div>
    </div>`;
}

/* ------------------------------------------------------------ activity */

function auditItem(entry, data) {
  const module = MODULES[entry.module];
  return `
    <div class="audit-item">
      <span class="audit-mark">${icon(module?.icon || "sliders", 14)}</span>
      <div class="audit-copy">
        <strong>${esc(entry.title)}</strong>
        <p>${esc(entry.detail)}</p>
      </div>
      <div class="audit-meta">
        <span>${timeAgo(entry.timestamp)}</span>
        <span>${esc(entry.who || data.user.name)}</span>
      </div>
    </div>`;
}

export function filteredActivity(state) {
  const { data } = state;
  const query = (state.activityQuery || "").trim().toLowerCase();
  const filter = ACTIVITY_FILTERS.find((entry) => entry.id === state.activityFilter) || ACTIVITY_FILTERS[0];
  const events = (data.activity || []).filter((event) => {
    if (filter.types.length && !filter.types.includes(event.type)) return false;
    if (!query) return true;
    return `${event.title} ${event.description} ${event.type}`.toLowerCase().includes(query);
  });
  return { events, filter, query };
}

export function renderActivityList(state) {
  const { events } = filteredActivity(state);
  if (!events.length) {
    return `<div class="timeline-empty">${icon("pulse", 22)}<span>No activity matches this view yet.<br />Try another filter or clear the search.</span></div>`;
  }
  return events
    .map((event) => {
      const meta = metaFor(event.type);
      return `
        <div class="timeline-item">
          <span class="timeline-icon tone-${meta.tone}">${icon(meta.icon, 14)}</span>
          <div class="timeline-copy">
            <div class="timeline-title">
              <strong>${esc(event.title)}</strong>
              <time datetime="${esc(event.timestamp)}">${timeAgo(event.timestamp)}</time>
            </div>
            <p>${esc(event.description)}</p>
            <span class="timeline-kind">${esc(meta.label)}</span>
          </div>
        </div>`;
    })
    .join("");
}

export function renderAuditList(state) {
  const { data } = state;
  const query = (state.activityQuery || "").trim().toLowerCase();
  const entries = (data.audit || []).filter((entry) => {
    if (!query) return true;
    return `${entry.title} ${entry.detail} ${entry.module}`.toLowerCase().includes(query);
  });
  if (!entries.length) {
    return `<div class="timeline-empty">${icon("sliders", 22)}<span>No settings changes match this view.</span></div>`;
  }
  return entries.map((entry) => auditItem(entry, data)).join("");
}

export function renderActivity(state) {
  const { data } = state;
  const isAudit = state.activityTab === "audit";
  const { events, filter } = filteredActivity(state);
  const auditCount = (data.audit || []).length;

  return `
    <div class="page">
      <div class="page-head">
        <div class="page-head-copy">
          <div class="eyebrow"><span class="eyebrow-dot"></span>Workspace<span class="dot-sep"></span>Live feed</div>
          <h1>Activity</h1>
          <p class="lede">Everything THE FLUSSINATOR has done, in order. Filter by module or search the trail when you need the exact moment.</p>
        </div>
        <div class="page-head-actions">
          <span class="status-pill ${statusInfo(data.bot).cls}">${esc(statusInfo(data.bot).label)}</span>
          <a class="btn sm ghost" href="#/overview">${icon("layout-dashboard", 13)} Overview</a>
        </div>
      </div>

      <div class="activity-toolbar">
        <div class="segmented" role="tablist" aria-label="Activity type">
          <button type="button" role="tab" class="${isAudit ? "" : "active"}" data-activity-tab="activity" aria-selected="${!isAudit}">Bot activity</button>
          <button type="button" role="tab" class="${isAudit ? "active" : ""}" data-activity-tab="audit" aria-selected="${isAudit}">Settings changed ${auditCount ? `· ${auditCount}` : ""}</button>
        </div>

        ${
          isAudit
            ? ""
            : `<div class="filter-chips" role="group" aria-label="Filter activity">
                ${ACTIVITY_FILTERS.map(
                  (entry) => `<button class="filter-chip ${entry.id === filter.id ? "active" : ""}" type="button"
                    data-activity-filter="${entry.id}" aria-pressed="${entry.id === filter.id}">${esc(entry.label)}</button>`
                ).join("")}
              </div>`
        }

        <label class="search-inline">
          ${icon("search", 13)}
          <input type="search" placeholder="${isAudit ? "Search changes" : "Search activity"}" value="${esc(state.activityQuery || "")}"
            data-activity-search aria-label="Search activity" />
        </label>
      </div>

      <section class="timeline">
        <div class="timeline-head">
          <h2>${isAudit ? "Settings changes" : "Bot activity"}</h2>
          <span data-activity-summary>${isAudit ? `${auditCount} changes · newest first` : `${events.length} entries · newest first`}</span>
        </div>
        <div class="${isAudit ? "audit-list" : "timeline-list"}" data-activity-list>
          ${isAudit ? renderAuditList(state) : renderActivityList(state)}
        </div>
      </section>
    </div>`;
}
