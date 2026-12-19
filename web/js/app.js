/* THE FLUSSINATOR control room — application shell, routing, autosave and live feed. */

import { api, connectSocket } from "./api.js";
import { MODULES } from "./schema.js";
import { icon } from "./icons.js";
import {
  esc,
  formatNumber,
  formatUptime,
  initials,
  setSaveState,
  toast,
  openModal,
  confirmDialog,
  copyText,
} from "./ui.js";
import {
  renderSidebar,
  renderTopbar,
  renderOverview,
  renderModulePage,
  renderActivity,
  renderActivityList,
  renderAuditList,
  renderRecentActivity,
  renderTopCommands,
  filteredActivity,
} from "./views.js";
import { bindModuleForm } from "./fields.js";
import { previewFor } from "./previews.js";

const KIND_ICONS = { text: "hash", voice: "volume", dm: "mail", category: "layout" };
const HEX_RE = /^#[0-9a-fA-F]{6}$/;

const state = {
  data: null,
  route: { page: "overview" },
  theme: document.documentElement.dataset.theme === "light" ? "light" : "dark",
  navQuery: "",
  activityTab: "activity",
  activityFilter: "all",
  activityQuery: "",
  studio: null,
  save: { state: "saved", label: "All changes saved" },
};

let socket = null;
let saveTimer = null;
let pendingModule = null;
let inFlight = false;

/* ---------------------------------------------------------------- boot */

function bootSplash() {
  return `<div class="boot-splash" role="status" aria-live="polite">
    <svg class="brand-mark" width="52" height="52" viewBox="0 0 64 64" fill="none" aria-hidden="true">
      <rect width="64" height="64" rx="18" fill="url(#boot-mark)"></rect>
      <path d="M16 43 32 13l16 30-8.7-4.8L32 50l-7.3-11.8L16 43Z" fill="#0A1117"></path>
      <circle cx="32" cy="31" r="2.6" fill="#C8F56A"></circle>
      <defs><linearGradient id="boot-mark" x1="10" y1="6" x2="54" y2="60" gradientUnits="userSpaceOnUse">
        <stop stop-color="#DBFF8C"></stop><stop offset="1" stop-color="#A9E443"></stop>
      </linearGradient></defs>
    </svg>
    <span>Opening the control room</span>
    <span class="boot-bar"><span></span></span>
  </div>`;
}

function bootErrorMessage(error) {
  return `<div class="error-panel">
    ${icon("alert", 26)}
    <h2>Control room unavailable</h2>
    <p>${esc(error.message || "THE FLUSSINATOR couldn't load the dashboard.")}</p>
    <p>Check that the host PC is online and the scheduled task is running, then try again.</p>
    <button class="btn primary" type="button" data-action="retry-boot">${icon("refresh", 14)} Retry</button>
  </div>`;
}

function loginMarkup(errorMessage = "", configured = true) {
  if (!configured) {
    return `<div class="login-shell">
      <div class="login-card">
        <div class="login-brand">
          <span class="brand-mark">${brandMarkSvg(44)}</span>
          <div><strong>THE FLUSSINATOR.</strong><span>Control room</span></div>
        </div>
        <h2>Workspace password not configured</h2>
        <p class="login-copy">Add <code class="code-inline">WORKSPACE_PASSWORD</code> to <code class="code-inline">.env</code> on the host machine, restart the scheduled task, then reload this page.</p>
        <button class="btn primary" type="button" data-action="retry-boot">${icon("refresh", 14)} Retry</button>
      </div>
    </div>`;
  }
  return `<div class="login-shell">
    <form class="login-card" id="login-form" autocomplete="off">
      <div class="login-brand">
        <span class="brand-mark">${brandMarkSvg(44)}</span>
        <div><strong>THE FLUSSINATOR.</strong><span>Private control room</span></div>
      </div>
      <h2>Password required</h2>
      <p class="login-copy">This workspace can change the live bot and run Discord actions. Enter the case-sensitive workspace password to continue.</p>
      <label class="login-field">
        <span>Workspace password</span>
        <input class="input" type="password" name="password" id="workspace-password" autocomplete="current-password" required autofocus spellcheck="false" />
      </label>
      <p class="login-error" id="login-error" role="alert" ${errorMessage ? "" : "hidden"}>${esc(errorMessage)}</p>
      <button class="btn primary login-submit" type="submit" id="login-submit">${icon("lock", 14)} Unlock workspace</button>
      <p class="login-footnote">Sessions are issued server-side and expire after 12 hours. The password is never included in this page.</p>
    </form>
  </div>`;
}

function brandMarkSvg(size = 44) {
  return `<svg class="brand-mark" width="${size}" height="${size}" viewBox="0 0 64 64" fill="none" aria-hidden="true">
    <rect width="64" height="64" rx="18" fill="url(#login-mark)"></rect>
    <path d="M16 43 32 13l16 30-8.7-4.8L32 50l-7.3-11.8L16 43Z" fill="#0A1117"></path>
    <circle cx="32" cy="31" r="2.6" fill="#C8F56A"></circle>
    <defs><linearGradient id="login-mark" x1="10" y1="6" x2="54" y2="60" gradientUnits="userSpaceOnUse">
      <stop stop-color="#DBFF8C"></stop><stop offset="1" stop-color="#A9E443"></stop>
    </linearGradient></defs>
  </svg>`;
}

function showLogin(errorMessage = "", configured = true) {
  if (socket) {
    socket.close();
    socket = null;
  }
  state.data = null;
  const shell = document.getElementById("app-shell");
  if (shell) shell.classList.add("is-login");
  const sidebar = document.getElementById("sidebar");
  const topbar = document.getElementById("topbar");
  if (sidebar) sidebar.innerHTML = "";
  if (topbar) topbar.innerHTML = "";
  const view = document.getElementById("view");
  if (view) view.innerHTML = loginMarkup(errorMessage, configured);
  document.title = "Sign in · THE FLUSSINATOR";
  const input = document.getElementById("workspace-password");
  if (input) input.focus();
}

async function submitLogin(form) {
  const input = form.querySelector("#workspace-password");
  const errorBox = form.querySelector("#login-error");
  const button = form.querySelector("#login-submit");
  const password = input?.value || "";
  if (errorBox) {
    errorBox.hidden = true;
    errorBox.textContent = "";
  }
  if (button) {
    button.disabled = true;
    button.textContent = "Checking…";
  }
  try {
    await api.login(password);
    if (input) input.value = "";
    await boot();
  } catch (error) {
    if (input) input.select();
    if (errorBox) {
      errorBox.textContent = error.message || "Incorrect password.";
      errorBox.hidden = false;
    }
    if (button) {
      button.disabled = false;
      button.innerHTML = `${icon("lock", 14)} Unlock workspace`;
    }
  }
}

async function boot() {
  const view = document.getElementById("view");
  if (view) view.innerHTML = bootSplash();
  const shell = document.getElementById("app-shell");
  try {
    const auth = await api.authStatus();
    if (!auth.configured) {
      showLogin("", false);
      return;
    }
    if (!auth.authenticated) {
      showLogin();
      return;
    }
    if (shell) shell.classList.remove("is-login");
    const data = await api.bootstrap();
    state.data = data;
    if (!state.studio) initStudio();
    if (!location.hash) history.replaceState(null, "", "#/overview");
    state.route = parseHash();
    renderAll();
    startSocket();
  } catch (error) {
    if (error.status === 401) {
      showLogin();
      return;
    }
    if (view) view.innerHTML = bootErrorMessage(error);
  }
}

function initStudio() {
  const embeds = state.data?.modules?.embeds;
  state.studio = {
    title: "A new chapter for THE FLUSSINATOR HQ",
    description:
      "Community night starts at **8pm**. Bring a friend, pick a voice room, and let's make something worth remembering.",
    color: embeds?.default_color || "#c8f56a",
    footer: embeds?.default_footer || "THE FLUSSINATOR HQ",
  };
}

function parseHash() {
  const raw = decodeURIComponent(location.hash.replace(/^#\/?/, "")).split("?")[0];
  if (!raw || raw === "overview") return { page: "overview" };
  if (raw === "activity") return { page: "activity" };
  if (MODULES[raw]) return { page: raw, moduleId: raw };
  return { page: "overview" };
}

/* -------------------------------------------------------------- render */

function enabledModuleCount() {
  return Object.values(MODULES).filter((module) => state.data?.modules?.[module.id]?.enabled).length;
}

function renderAll() {
  if (!state.data) return;
  const sidebar = document.getElementById("sidebar");
  const topbar = document.getElementById("topbar");
  if (sidebar) sidebar.innerHTML = renderSidebar(state);
  if (topbar) topbar.innerHTML = renderTopbar(state);
  applyNavFilter();
  renderView();
  applySaveState();
}

function renderView() {
  if (!state.data) return;
  const view = document.getElementById("view");
  if (!view) return;

  const { route } = state;
  let html = "";
  let title = "Overview";

  if (route.page === "overview") {
    html = renderOverview(state);
    title = "Overview";
  } else if (route.page === "activity") {
    html = renderActivity(state);
    title = "Activity";
  } else {
    const module = MODULES[route.page];
    if (!module) {
      state.route = { page: "overview" };
      return renderView();
    }
    html = renderModulePage(state, route.page);
    title = module.name;
  }

  view.innerHTML = html;
  document.title = `${title} · THE FLUSSINATOR`;

  const page = view.querySelector(".page");
  if (page && MODULES[route.page]) {
    bindModuleForm(page, {
      module: MODULES[route.page],
      config: state.data.modules[route.page],
      data: state.data,
      onChange: (key) => handleFieldChange(route.page, key),
    });
    if (route.page === "embeds") bindStudio(page);
    if (route.page === "ai_chat") {
      loadAiMemory();
      loadAiCorpus();
    }
  }
}

async function loadAiMemory() {
  const card = document.querySelector("[data-ai-memory-card]");
  if (!card) return;
  const badge = card.querySelector("[data-ai-memory-badge]");
  const notesBox = card.querySelector("[data-ai-memory-notes]");
  try {
    const result = await api.runAction("ai-memory-stats", {});
    const count = Number(result.count) || 0;
    const users = Number(result.users) || 0;
    if (badge) badge.textContent = `${count} note${count === 1 ? "" : "s"} · ${users} member${users === 1 ? "" : "s"}`;
    if (notesBox) {
      const notes = result.notes || [];
      notesBox.innerHTML = notes.length
        ? notes
            .map((note) => `<span class="info-chip" title="${esc(note.kind)}">${esc(note.user)} · ${esc(note.text)}</span>`)
            .join("")
        : `<span class="tiny-chip">${icon("lock", 11)} Nothing stored yet</span>`;
    }
  } catch (error) {
    if (badge) badge.textContent = "Memory stats unavailable";
    if (notesBox) notesBox.innerHTML = `<span class="tiny-chip">${icon("lock", 11)} ${esc(error.message)}</span>`;
  }
}

async function loadAiCorpus() {
  const card = document.querySelector("[data-ai-corpus-card]");
  if (!card) return;
  const badge = card.querySelector("[data-ai-corpus-badge]");
  const summary = card.querySelector("[data-ai-corpus-summary]");
  const channelsBox = card.querySelector("[data-ai-corpus-channels]");
  const buttons = card.querySelectorAll("[data-action='post-generated-message'], [data-action='wipe-ai-corpus']");
  try {
    const result = await api.runAction("ai-corpus-stats", {});
    const count = Number(result.count) || 0;
    const optouts = Number(result.optouts) || 0;
    const enabled = Boolean(state.data?.modules?.ai_chat?.enabled);
    const reading = Boolean(state.data?.modules?.ai_chat?.read_messages);
    if (badge) badge.textContent = `${count} learned line${count === 1 ? "" : "s"}`;
    if (summary) {
      const auto = result.auto_generate_enabled
        ? `auto-generation on (${result.auto_generate_randomize ? `random 5-${Number(result.auto_generate_interval) || 25}` : `every ${Number(result.auto_generate_interval) || 25}`} messages, ${result.auto_generate_backend})`
        : "auto-generation off";
      summary.innerHTML = `
        <span class="info-chip">${icon("eye", 11)} reading ${reading ? "on" : "off"}</span>
        <span class="info-chip">${icon("clock", 11)} ${esc(String(result.retention_days || 30))}-day retention</span>
        <span class="info-chip">${icon("shield", 11)} ${optouts} opted out</span>
        <span class="info-chip">${icon("sparkles", 11)} ${esc(auto)}</span>`;
    }
    if (channelsBox) {
      const channels = result.channels || [];
      const configured = result.read_channels || [];
      channelsBox.innerHTML = configured.length
        ? configured
            .map((name) => {
              const entry = channels.find((item) => `#${item.name}` === name);
              return `<span class="tiny-chip">${icon("hash", 10)} ${esc(name)} · ${entry ? `${Number(entry.messages) || 0} stored` : "no messages yet"}</span>`;
            })
            .join("")
        : `<span class="tiny-chip">${icon("lock", 10)} No channels opted in yet</span>`;
    }
    buttons.forEach((button) => {
      button.disabled = !enabled || !reading || count === 0;
    });
  } catch (error) {
    if (badge) badge.textContent = "Learned corpus unavailable";
    if (summary) summary.innerHTML = `<span class="tiny-chip">${icon("lock", 11)} ${esc(error.message)}</span>`;
  }
}

function bindStudio(page) {
  page.querySelectorAll("[data-studio-field]").forEach((input) => {
    input.addEventListener("input", () => {
      const field = input.dataset.studioField;
      if (field === "title" || field === "description" || field === "footer") {
        state.studio[field] = input.value;
      } else if (field === "color-picker" || field === "color") {
        const value = input.value.trim();
        if (!HEX_RE.test(value)) return;
        state.studio.color = value.toLowerCase();
        const sibling =
          field === "color-picker"
            ? page.querySelector('[data-studio-field="color"]')
            : page.querySelector('[data-studio-field="color-picker"]');
        if (sibling) sibling.value = value.toLowerCase();
      }
      refreshPreview("embeds");
    });
  });
}

function refreshPreview(moduleId) {
  if (state.route.page !== moduleId) return;
  const live = document.getElementById("preview-live");
  if (!live) return;
  const module = MODULES[moduleId];
  if (!module) return;
  const preview = previewFor(moduleId, state.data.modules[moduleId], state.data, state);
  live.innerHTML = preview.html;
  const card = document.getElementById("preview-card");
  const channel = card?.querySelector("[data-preview-channel]");
  if (channel) {
    channel.innerHTML = `${icon(KIND_ICONS[preview.kind] || "hash", 11)}<span>${esc(preview.channel)}</span>`;
  }
}

function applyNavFilter() {
  const query = state.navQuery.trim().toLowerCase();
  let visible = 0;

  document.querySelectorAll(".nav-item").forEach((item) => {
    const match = !query || item.textContent.toLowerCase().includes(query);
    item.hidden = !match;
    if (match) visible += 1;
  });

  document.querySelectorAll("[data-nav-group]").forEach((group) => {
    if (!query) {
      group.hidden = false;
      return;
    }
    group.hidden = ![...group.querySelectorAll(".nav-item")].some((item) => !item.hidden);
  });

  const empty = document.querySelector("[data-nav-empty]");
  if (empty) empty.hidden = !query || visible > 0;

  const wrap = document.querySelector("[data-nav-search-wrap]");
  if (wrap) wrap.classList.toggle("has-value", Boolean(state.navQuery));
}

function refreshSidebar() {
  if (!state.data) return;
  const sidebar = document.getElementById("sidebar");
  if (sidebar) sidebar.innerHTML = renderSidebar(state);
  applyNavFilter();
}

function refreshTopbar() {
  if (!state.data) return;
  const topbar = document.getElementById("topbar");
  if (topbar) topbar.innerHTML = renderTopbar(state);
  applySaveState();
}

/* ------------------------------------------------------------ autosave */

function updateSave(stateName, label) {
  state.save = { state: stateName, label };
  setSaveState(stateName, label);
}

function applySaveState() {
  if (pendingModule || inFlight) {
    setSaveState("saving", "Saving…");
  } else {
    setSaveState(state.save.state, state.save.label);
  }
}

function handleFieldChange(moduleId, key) {
  refreshPreview(moduleId);
  queueSave(moduleId);
  if (key === "default_color" && state.route.page !== "embeds") {
    /* no-op: keeps the check explicit for future studio defaults */
  }
}

function queueSave(moduleId) {
  pendingModule = moduleId;
  updateSave("saving", "Saving…");
  window.clearTimeout(saveTimer);
  saveTimer = window.setTimeout(() => flushSave(), 480);
}

async function flushSave() {
  const moduleId = pendingModule;
  if (!moduleId) return;
  pendingModule = null;
  window.clearTimeout(saveTimer);
  inFlight = true;
  updateSave("saving", "Saving…");

  try {
    const result = await api.patchModule(moduleId, state.data.modules[moduleId]);
    if (!pendingModule) applyModuleResult(moduleId, result.module);
    if (result.audit) addAudit(result.audit);
    updateSave("saved", "All changes saved");
    if (moduleId === "ai_chat" && state.route.page === "ai_chat") loadAiCorpus();
  } catch (error) {
    updateSave("error", "Couldn't save");
    toast("Couldn't save settings", error.message, { tone: "error" });
  } finally {
    inFlight = false;
    if (pendingModule) {
      updateSave("saving", "Saving…");
      window.clearTimeout(saveTimer);
      saveTimer = window.setTimeout(() => flushSave(), 360);
    } else if (state.save.state === "saving") {
      updateSave("saved", "All changes saved");
    }
  }
}

/**
 * Merge a server response into the live module object. The open form and the
 * preview hold a reference to this object, so never replace it while mounted.
 */
function applyModuleResult(moduleId, module) {
  const current = state.data.modules[moduleId];
  if (!current) {
    state.data.modules[moduleId] = module;
    return state.data.modules[moduleId];
  }
  Object.assign(current, module);
  return current;
}

/* ------------------------------------------------------------- actions */

function setLoading(button, loading) {
  if (!button) return;
  if (loading) {
    if (!button.dataset.originalHtml) button.dataset.originalHtml = button.innerHTML;
    button.disabled = true;
    button.classList.add("is-loading");
    button.innerHTML = `<span class="spinner-mini"></span><span>Working…</span>`;
  } else {
    button.classList.remove("is-loading");
    if (button.dataset.originalHtml) {
      button.innerHTML = button.dataset.originalHtml;
      delete button.dataset.originalHtml;
    }
    button.disabled = false;
  }
}

const ACTION_LABELS = {
  "sync-commands": "Commands synced",
  "test-welcome": "Test welcome",
  "send-test-embed": "Test embed",
  "post-ticket-panel": "Support panel",
  "test-ai-chat": "AI test reply",
  "purge-ai-memory": "Memory cleared",
  "wipe-ai-corpus": "Learned messages wiped",
  "post-generated-message": "Learned message posted",
};

async function runAction(action, payload = {}, button = null) {
  if (pendingModule) await flushSave();
  setLoading(button, true);
  try {
    const result = await api.runAction(action, payload);
    if (result.ok === false) {
      toast("Action failed", result.message || "THE FLUSSINATOR couldn't complete that action.", { tone: "error" });
      return;
    }
    if (result.activity) addActivity(result.activity);
    if (action === "sync-commands" && Number.isFinite(Number(result.count))) {
      state.data.bot.commands = Number(result.count);
      updateLiveDom();
    }
    toast(ACTION_LABELS[action] || "Done", result.message || "THE FLUSSINATOR completed the action.", {
      tone: "success",
    });
  } catch (error) {
    toast("Action failed", error.message, { tone: "error" });
  } finally {
    setLoading(button, false);
    updateModuleChrome(state.route.page);
    updateWelcomeAction();
  }
}

async function toggleModule(moduleId, button) {
  if (!state.data?.modules?.[moduleId]) return;
  const config = state.data.modules[moduleId];
  const next = !config.enabled;
  config.enabled = next;
  updateModuleSwitches(moduleId);
  updateModuleChrome(moduleId);
  updateWelcomeAction();
  refreshSidebar();

  try {
    const result = await api.patchModule(moduleId, state.data.modules[moduleId]);
    if (pendingModule === moduleId) {
      pendingModule = null;
      window.clearTimeout(saveTimer);
    }
    applyModuleResult(moduleId, result.module);
    if (result.audit) addAudit(result.audit);
    updateModuleSwitches(moduleId);
    updateModuleChrome(moduleId);
    updateWelcomeAction();
    refreshSidebar();
    toast(next ? "Module enabled" : "Module paused", `${MODULES[moduleId].name} is ${next ? "active" : "paused"}.`, {
      tone: next ? "success" : "info",
    });
  } catch (error) {
    config.enabled = !next;
    updateModuleSwitches(moduleId);
    updateModuleChrome(moduleId);
    updateWelcomeAction();
    refreshSidebar();
    toast("Couldn't change module", error.message, { tone: "error" });
  }
}

function updateModuleSwitches(moduleId) {
  const enabled = Boolean(state.data.modules[moduleId].enabled);
  document.querySelectorAll(`[data-toggle-module="${CSS.escape(moduleId)}"]`).forEach((button) => {
    button.classList.toggle("is-on", enabled);
    button.setAttribute("aria-checked", String(enabled));
    button.dataset.enabled = String(enabled);
    button.setAttribute("aria-label", `${enabled ? "Pause" : "Enable"} ${MODULES[moduleId].name}`);
  });
}

function updateModuleChrome(moduleId) {
  if (!state.data) return;
  if (!moduleId || state.route.page !== moduleId) {
    updateWelcomeAction();
    return;
  }
  const enabled = Boolean(state.data.modules[moduleId]?.enabled);
  const stateLabel = document.querySelector("[data-module-state-label]");
  if (stateLabel) stateLabel.textContent = enabled ? "Active" : "Paused";
  const info = document.querySelector("[data-info-status]");
  if (info) {
    info.textContent = enabled ? "Active" : "Paused";
    info.classList.toggle("off", !enabled);
  }
  const hint = document.querySelector("[data-preview-hint]");
  if (hint) hint.textContent = enabled ? "Updates as you type" : "Module paused · settings still save";
  document.querySelectorAll("[data-preview-action]").forEach((button) => {
    button.disabled = !enabled;
  });
  const action = document.querySelector('[data-action="test-welcome"]');
  if (action) action.disabled = !state.data.modules.welcome.enabled;
}

function updateWelcomeAction() {
  if (!state.data) return;
  document.querySelectorAll('[data-action="test-welcome"]').forEach((button) => {
    button.disabled = !state.data.modules.welcome?.enabled;
  });
}

/* ------------------------------------------------------- live feed glue */

function addActivity(event) {
  if (!event?.id || !state.data) return;
  const list = state.data.activity || (state.data.activity = []);
  if (list.some((entry) => entry.id === event.id)) return;
  list.unshift(event);
  list.splice(150);

  const badge = document.querySelector("[data-activity-count]");
  if (badge) badge.textContent = list.length > 99 ? "99+" : String(list.length);

  const recent = document.querySelector("[data-recent-activity]");
  if (recent) recent.innerHTML = renderRecentActivity(list);

  if (state.route.page === "activity" && state.activityTab === "activity") refreshActivityList();
}

function addAudit(entry) {
  if (!entry || !state.data) return;
  const list = state.data.audit || (state.data.audit = []);
  list.unshift(entry);
  list.splice(80);
  if (state.route.page === "activity" && state.activityTab === "audit") refreshActivityList();
}

function refreshActivityList() {
  const container = document.querySelector("[data-activity-list]");
  if (!container) return;
  const isAudit = state.activityTab === "audit";
  container.className = isAudit ? "audit-list" : "timeline-list";
  container.innerHTML = isAudit ? renderAuditList(state) : renderActivityList(state);

  const summary = document.querySelector("[data-activity-summary]");
  if (summary) {
    if (isAudit) {
      summary.textContent = `${(state.data.audit || []).length} changes · newest first`;
    } else {
      const { events } = filteredActivity(state);
      summary.textContent = `${events.length} entries · newest first`;
    }
  }
}

function startSocket() {
  socket?.close();
  socket = connectSocket({
    onMessage: handleSocketMessage,
    onOpen: () => {
      /* The HTTP bootstrap is authoritative; the socket only carries deltas. */
    },
  });
}

function handleSocketMessage(message) {
  if (!state.data || !message) return;
  if (message.type === "tick") applyTick(message);
  else if (message.type === "activity") addActivity(message.event);
  else if (message.type === "bot.status") applyBotStatus(message.bot, message.guild);
}

function applyTick(message) {
  const data = state.data;
  if (message.guild) Object.assign(data.guild, message.guild);
  if (message.bot) Object.assign(data.bot, message.bot);
  if (message.kpis) {
    for (const kpi of data.kpis || []) {
      if (message.kpis[kpi.id] != null) kpi.value = message.kpis[kpi.id];
    }
  }
  if (message.top_commands) data.top_commands = message.top_commands;
  updateLiveDom();
}

function updateLiveDom() {
  const data = state.data;
  if (!data) return;

  document.querySelectorAll("[data-live-kpi]").forEach((node) => {
    const kpi = (data.kpis || []).find((entry) => entry.id === node.dataset.liveKpi);
    if (kpi) node.textContent = formatNumber(kpi.value);
  });

  document.querySelectorAll("[data-guild-members]").forEach((node) => {
    node.textContent = formatNumber(data.guild.member_count);
  });
  document.querySelectorAll("[data-hero-online]").forEach((node) => {
    node.textContent = formatNumber(data.guild.online_count);
  });
  document.querySelectorAll("[data-guild-sub]").forEach((node) => {
    node.textContent = `${formatNumber(data.guild.member_count)} members · ${enabledModuleCount()} modules on`;
  });
  document.querySelectorAll("[data-bot-latency]").forEach((node) => {
    node.textContent = `${Math.round(data.bot.latency_ms || 0)}ms`;
  });

  setText("[data-live-latency]", `${Math.round(data.bot.latency_ms || 0)} <small>ms</small>`);
  setText("[data-live-uptime]", formatUptime(data.bot.uptime_seconds));
  setText("[data-live-memory]", `${Number(data.bot.memory_mb || 0).toFixed(1)} <small>MB</small>`);
  setText("[data-live-commands]", formatNumber(data.bot.commands));

  const cpu = Math.min(100, Math.max(0, Number(data.bot.cpu_percent) || 0));
  setText("[data-live-cpu-label]", `${cpu.toFixed(0)}%`);
  document.querySelectorAll("[data-live-cpu-bar]").forEach((bar) => {
    bar.style.width = `${cpu}%`;
  });
  const memory = Math.min(100, Math.max(0, ((Number(data.bot.memory_mb) || 0) / 256) * 100));
  document.querySelectorAll("[data-live-memory-bar]").forEach((bar) => {
    bar.style.width = `${memory}%`;
  });

  const top = document.querySelector("[data-top-commands]");
  if (top) top.innerHTML = renderTopCommands(data);

  const health = document.querySelector("[data-health-card]");
  if (health) updateBotChrome();
}

function setText(selector, html) {
  document.querySelectorAll(selector).forEach((node) => {
    node.innerHTML = html;
  });
}

function applyBotStatus(bot, guild) {
  if (!bot) return;
  const previousMode = state.data.bot.mode;
  Object.assign(state.data.bot, bot);
  if (guild) Object.assign(state.data.guild, guild);

  if (bot.mode && bot.mode !== previousMode) {
    toast(
      bot.mode === "live" ? "THE FLUSSINATOR is live" : "Demo workspace",
      bot.mode === "live"
        ? "Real Discord data is now flowing into the dashboard."
        : "THE FLUSSINATOR is still using local sample data.",
      { tone: bot.mode === "live" ? "success" : "info" }
    );
    renderAll();
    return;
  }

  refreshSidebar();
  updateLiveDom();
  updateBotChrome();
}

function updateBotChrome() {
  if (!state.data) return;
  const bot = state.data.bot;
  const label = bot.mode === "live" ? "Online" : "Demo workspace";
  const cls = bot.mode === "live" ? "" : "demo";
  document.querySelectorAll("[data-bot-pill]").forEach((node) => {
    node.className = `status-pill ${cls}`;
    node.textContent = label;
  });
  document.querySelectorAll("[data-bot-status-copy]").forEach((node) => {
    node.textContent = label;
  });
  const connection = document.querySelector("[data-bot-connection]");
  if (connection) {
    connection.textContent = bot.mode === "live" ? "Connected to Discord" : "Local demo data";
  }
}

/* --------------------------------------------------------------- modals */

function modalStatus(title, subtitle, tone = "lime", iconName = "check-circle", badge = "Live", badgeClass = "") {
  return `<div class="modal-status">
    <span class="icon-tile sm tone-${tone}">${icon(iconName, 15)}</span>
    <div><strong>${esc(title)}</strong><span>${esc(subtitle)}</span></div>
    <span class="status-pill ${badgeClass}">${esc(badge)}</span>
  </div>`;
}

function openConnectModal() {
  const data = state.data;
  const bot = data.bot;
  const guild = data.guild;
  const live = bot.mode === "live";

  const body = live
    ? `${modalStatus(
        `Connected as ${bot.username || "THE FLUSSINATOR."}`,
        `${guild.name} · ${formatNumber(guild.member_count)} members · ${Math.round(bot.latency_ms || 0)}ms`,
        "lime",
        "check-circle",
        "Live"
      )}
      <dl class="info-rows">
        <div class="info-row"><dt>Connection</dt><dd>Discord gateway</dd></div>
        <div class="info-row"><dt>Library</dt><dd>${esc(bot.library || "discord.py")}</dd></div>
        <div class="info-row"><dt>Commands</dt><dd>${formatNumber(bot.commands)} registered</dd></div>
        <div class="info-row"><dt>Shards</dt><dd>${Number(bot.shards) || 1}</dd></div>
        <div class="info-row"><dt>Uptime</dt><dd>${formatUptime(bot.uptime_seconds)}</dd></div>
      </dl>
      <div class="modal-note">${icon("info", 14)}<span>The dashboard is reading live guild data. New activity and counters update automatically over the local WebSocket feed.</span></div>`
    : `${modalStatus(
        "Demo workspace",
        "THE FLUSSINATOR is running locally with realistic sample data.",
        "amber",
        "power",
        "Demo",
        "demo"
      )}
      <ol class="connect-steps">
        <li class="connect-step">
          <div>
            <strong>Create the Discord application</strong>
            <p>Open the Developer Portal, create a New Application, and add a Bot user.</p>
            <a class="connect-link" href="https://discord.com/developers/applications" target="_blank" rel="noopener">
              Open Developer Portal ${icon("external", 11)}
            </a>
          </div>
        </li>
        <li class="connect-step">
          <div>
            <strong>Enable the gateway intents</strong>
            <p>In the Bot tab, turn on <code>Message Content</code> and <code>Server Members</code>. THE FLUSSINATOR needs both for welcome messages, AutoMod and logs.</p>
          </div>
        </li>
        <li class="connect-step">
          <div>
            <strong>Add the token and your server ID</strong>
            <p>Copy <code>.env.example</code> to <code>.env</code>, then fill in both values.</p>
            <div class="code-block">DISCORD_TOKEN=your-bot-token
GUILD_ID=your-server-id
<button class="copy-btn" type="button" data-action="copy-code" data-copy="DISCORD_TOKEN=your-bot-token&#10;GUILD_ID=your-server-id" aria-label="Copy environment values">${icon("copy", 12)}</button></div>
          </div>
        </li>
        <li class="connect-step">
          <div>
            <strong>Invite THE FLUSSINATOR</strong>
            <p>Use OAuth2 → URL Generator with the <code>bot</code> and <code>applications.commands</code> scopes. Administrator is the easiest start while you test.</p>
          </div>
        </li>
        <li class="connect-step">
          <div>
            <strong>Restart the app</strong>
            <p>Stop and run <code>python run.py</code> again. The dashboard switches to live mode as soon as the bot is ready.</p>
          </div>
        </li>
      </ol>
      <div class="modal-note">${icon("lock", 14)}<span>Your token stays in the local <code>.env</code> file. The dashboard never sends it to the browser, and nothing is exposed beyond this machine by default.</span></div>`;

  const footer = live
    ? `<button class="btn ghost" type="button" data-modal-dismiss>Close</button>
       <button class="btn primary" type="button" data-action="sync-commands">${icon("refresh", 13)} Sync commands</button>`
    : `<button class="btn ghost" type="button" data-modal-dismiss>Got it</button>
       <a class="btn primary" href="https://discord.com/developers/applications" target="_blank" rel="noopener">Developer Portal ${icon("external", 13)}</a>`;

  openModal({
    title: live ? "THE FLUSSINATOR is connected" : "Connect THE FLUSSINATOR to Discord",
    subtitle: live
      ? "Live data is flowing into this control room."
      : "Five small steps and this control room becomes real.",
    body,
    footer,
    wide: true,
  });
}

function openServerModal() {
  const data = state.data;
  const guild = data.guild;
  const bot = data.bot;
  const created = new Date(guild.created_at || "");
  const createdText = Number.isNaN(created.getTime())
    ? "—"
    : created.toLocaleDateString(undefined, { month: "long", day: "numeric", year: "numeric" });

  const body = `
    <div class="modal-status">
      <span class="guild-avatar">${esc(guild.initials || initials(guild.name))}</span>
      <div><strong>${esc(guild.name)}</strong><span>Server ID ${esc(guild.id)}</span></div>
      <span class="status-pill ${bot.mode === "live" ? "" : "demo"}">${bot.mode === "live" ? "Live" : "Demo"}</span>
    </div>
    <dl class="info-rows">
      <div class="info-row"><dt>Members</dt><dd>${formatNumber(guild.member_count)}</dd></div>
      <div class="info-row"><dt>Online now</dt><dd>${formatNumber(guild.online_count)}</dd></div>
      <div class="info-row"><dt>Boosts</dt><dd>${formatNumber(guild.boosts)} · tier ${Number(guild.boost_tier) || 0}</dd></div>
      <div class="info-row"><dt>Owner</dt><dd>${esc(guild.owner_name || "—")}</dd></div>
      <div class="info-row"><dt>Created</dt><dd>${esc(createdText)}</dd></div>
      <div class="info-row"><dt>Modules active</dt><dd>${enabledModuleCount()} of ${Object.keys(MODULES).length}</dd></div>
    </dl>
    <div class="modal-note">${icon("info", 14)}<span>${
      bot.mode === "live"
        ? "These values come straight from Discord and refresh with every tick."
        : "This is a realistic demo workspace. Connect a bot token to replace it with your real server."
    }</span></div>`;

  openModal({
    title: "Server details",
    subtitle: "The workspace THE FLUSSINATOR is currently looking after.",
    body,
    footer: `<button class="btn ghost" type="button" data-modal-dismiss>Close</button>
      <button class="btn primary" type="button" data-action="open-connect">${icon("server", 13)} Connection</button>`,
  });
}

function openProfileModal() {
  const data = state.data;
  const body = `
    <div class="modal-status">
      <span class="guild-avatar">${esc(data.user.initials)}</span>
      <div><strong>${esc(data.user.name)}</strong><span>${esc(data.user.role)} · authenticated session</span></div>
      <span class="status-pill">Owner</span>
    </div>
    <dl class="info-rows">
      <div class="info-row"><dt>Workspace</dt><dd>${esc(data.guild.name)}</dd></div>
      <div class="info-row"><dt>THE FLUSSINATOR</dt><dd>v${esc(data.brand.version)}</dd></div>
      <div class="info-row"><dt>Mode</dt><dd>${data.bot.mode === "live" ? "Live Discord" : "Demo workspace"}</dd></div>
      <div class="info-row"><dt>Session</dt><dd>Server-side cookie · expires after 12 hours</dd></div>
    </dl>
    <div class="modal-note">${icon("lock", 14)}<span>This workspace is gated by the server-side password in <code>WORKSPACE_PASSWORD</code>. The password never reaches the browser, and signing out revokes this session immediately.</span></div>`;

  openModal({
    title: "Your profile",
    subtitle: "Authenticated ownership of this THE FLUSSINATOR workspace.",
    body,
    footer: `<button class="btn ghost" type="button" data-modal-dismiss>Close</button>
      <button class="btn danger" type="button" data-action="logout">${icon("power", 13)} Sign out</button>`,
  });
}

/* --------------------------------------------------------------- events */

async function handleAction(element) {
  const action = element.dataset.action;
  switch (action) {
    case "toggle-nav":
      document.body.classList.toggle("nav-open");
      break;
    case "toggle-theme": {
      const next = document.documentElement.dataset.theme === "light" ? "dark" : "light";
      document.documentElement.dataset.theme = next;
      state.theme = next;
      try {
        localStorage.setItem("kestrel-theme", next);
      } catch (error) {
        /* private mode */
      }
      refreshTopbar();
      break;
    }
    case "open-connect":
      openConnectModal();
      break;
    case "open-server":
      openServerModal();
      break;
    case "open-profile":
      openProfileModal();
      break;
    case "clear-search": {
      state.navQuery = "";
      const input = document.getElementById("nav-search");
      if (input) {
        input.value = "";
        input.focus();
      }
      applyNavFilter();
      break;
    }
    case "sync-commands":
      await runAction("sync-commands", {}, element);
      break;
    case "test-welcome":
      await runAction("test-welcome", {}, element);
      break;
    case "purge-ai-memory": {
      const confirmed = await confirmDialog({
        title: "Clear AI memory?",
        message: "Every stored preference, fact and running joke is deleted. This cannot be undone.",
        confirmLabel: "Clear memory",
        tone: "danger",
      });
      if (confirmed) {
        await runAction("purge-ai-memory", {}, element);
        await loadAiMemory();
      }
      break;
    }
    case "post-generated-message": {
      await runAction("post-generated-message", { mode: element.dataset.mode || "message" }, element);
      await loadAiCorpus();
      break;
    }
    case "wipe-ai-corpus": {
      const confirmed = await confirmDialog({
        title: "Wipe learned messages?",
        message: "Every stored message used for Markov generation is deleted. Replies and long-term memory notes are not touched.",
        confirmLabel: "Wipe corpus",
        tone: "danger",
      });
      if (confirmed) {
        await runAction("wipe-ai-corpus", {}, element);
        await loadAiCorpus();
      }
      break;
    }
    case "refresh-ai-corpus":
      await loadAiCorpus();
      await loadAiMemory();
      break;
    case "logout":
      await logoutWorkspace(element);
      break;
    case "run-preview": {
      const previewAction = element.dataset.previewAction;
      const payload = previewAction === "send-test-embed" ? { ...state.studio } : {};
      await runAction(previewAction, payload, element);
      break;
    }
    case "reset-module":
      await resetModule(element.dataset.module, element);
      break;
    case "copy-code": {
      const ok = await copyText(element.dataset.copy || "");
      toast(ok ? "Copied" : "Couldn't copy", ok ? "Values are on your clipboard." : "Select the text manually.", {
        tone: ok ? "success" : "error",
      });
      break;
    }
    case "retry-boot":
      boot();
      break;
    default:
      break;
  }
}

async function resetModule(moduleId, button) {
  const module = MODULES[moduleId];
  if (!module) return;
  const confirmed = await confirmDialog({
    title: `Reset ${module.name}?`,
    message: `Every setting in <strong>${esc(module.name)}</strong> returns to its original default. This cannot be undone.`,
    confirmLabel: "Reset module",
    tone: "danger",
  });
  if (!confirmed) return;

  setLoading(button, true);
  try {
    const result = await api.resetModule(moduleId);
    applyModuleResult(moduleId, result.module);
    if (result.audit) addAudit(result.audit);
    if (moduleId === "embeds" && state.studio) {
      state.studio.color = result.module.default_color;
      state.studio.footer = result.module.default_footer;
    }
    if (pendingModule === moduleId) {
      pendingModule = null;
      window.clearTimeout(saveTimer);
    }
    updateSave("saved", "All changes saved");
    if (state.route.page === moduleId) renderView();
    refreshSidebar();
    toast("Module reset", `${module.name} is back to its original settings.`, { tone: "success" });
  } catch (error) {
    toast("Couldn't reset module", error.message, { tone: "error" });
    setLoading(button, false);
  }
}

function closeNav() {
  document.body.classList.remove("nav-open");
}

async function logoutWorkspace(button) {
  setLoading(button, true);
  try {
    await api.logout();
  } catch (error) {
    /* clearing the local view is still the right move */
  }
  pendingModule = null;
  window.clearTimeout(saveTimer);
  const modalRoot = document.getElementById("modal-root");
  if (modalRoot) modalRoot.innerHTML = "";
  showLogin("Signed out. Enter the workspace password to return.");
}

function bindGlobal() {
  document.addEventListener("submit", (event) => {
    const form = event.target.closest?.("#login-form");
    if (!form) return;
    event.preventDefault();
    submitLogin(form);
  });

  window.addEventListener("flussinator:unauthorized", () => {
    if (state.data) showLogin("Your session expired. Sign in again.");
  });

  document.addEventListener("click", (event) => {
    if (!event.target.closest?.(".multi")) {
      document.querySelectorAll(".multi.open").forEach((multi) => multi.classList.remove("open"));
    }

    const actionElement = event.target.closest("[data-action]");
    if (actionElement) {
      event.preventDefault();
      handleAction(actionElement);
      return;
    }

    const toggle = event.target.closest("[data-toggle-module]");
    if (toggle) {
      event.preventDefault();
      toggleModule(toggle.dataset.toggleModule, toggle);
      return;
    }

    const tab = event.target.closest("[data-activity-tab]");
    if (tab) {
      event.preventDefault();
      state.activityTab = tab.dataset.activityTab;
      renderView();
      return;
    }

    const filter = event.target.closest("[data-activity-filter]");
    if (filter) {
      event.preventDefault();
      state.activityFilter = filter.dataset.activityFilter;
      renderView();
      return;
    }

    if (event.target.closest(".nav-item")) closeNav();
  });

  document.addEventListener("input", (event) => {
    const navSearch = event.target.closest("[data-nav-search]");
    if (navSearch) {
      state.navQuery = navSearch.value;
      applyNavFilter();
      return;
    }

    const activitySearch = event.target.closest("[data-activity-search]");
    if (activitySearch) {
      state.activityQuery = activitySearch.value;
      refreshActivityList();
    }
  });

  document.addEventListener("keydown", (event) => {
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
      event.preventDefault();
      if (window.matchMedia("(max-width: 960px)").matches) document.body.classList.add("nav-open");
      const input = document.getElementById("nav-search");
      input?.focus();
      input?.select();
      return;
    }

    if (event.key === "Escape") {
      document.querySelectorAll(".multi.open").forEach((multi) => multi.classList.remove("open"));
      if (state.navQuery) {
        state.navQuery = "";
        const input = document.getElementById("nav-search");
        if (input) input.value = "";
        applyNavFilter();
        return;
      }
      closeNav();
    }
  });

  document.getElementById("sidebar-scrim")?.addEventListener("click", closeNav);

  window.addEventListener("hashchange", () => {
    if (!state.data) return;
    state.route = parseHash();
    closeNav();
    renderAll();
    window.scrollTo({ top: 0, behavior: "auto" });
  });

  window.addEventListener("beforeunload", (event) => {
    if (!pendingModule) return;
    event.preventDefault();
    event.returnValue = "";
  });
}

/* ---------------------------------------------------------------- start */

bindGlobal();
boot();
