/* Shared UI helpers: escaping, formatting, modals, toasts and charts. */

import { icon } from "./icons.js";

const numberFormat = new Intl.NumberFormat("en-US");

export function esc(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function formatNumber(value) {
  const number = Number(value);
  return Number.isFinite(number) ? numberFormat.format(Math.round(number)) : "—";
}

export function compactNumber(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return "—";
  if (Math.abs(number) >= 1000) {
    return `${(number / 1000).toFixed(number >= 10000 ? 0 : 1).replace(/\.0$/, "")}k`;
  }
  return String(Math.round(number));
}

export function initials(name) {
  const parts = String(name || "K")
    .replace(/[-_]+/g, " ")
    .split(/\s+/)
    .filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return String(name || "K").slice(0, 2).toUpperCase();
}

export function timeAgo(iso, now = Date.now()) {
  const then = new Date(iso).getTime();
  if (!Number.isFinite(then)) return "just now";
  const seconds = Math.max(0, Math.round((now - then) / 1000));
  if (seconds < 45) return "just now";
  if (seconds < 3600) return `${Math.round(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.round(seconds / 3600)}h ago`;
  if (seconds < 604800) return `${Math.round(seconds / 86400)}d ago`;
  return new Date(then).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

export function clockTime(iso) {
  const date = iso ? new Date(iso) : new Date();
  if (Number.isNaN(date.getTime())) return "Today at 09:41";
  return `Today at ${date.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}`;
}

export function formatUptime(seconds) {
  const total = Math.max(0, Math.round(Number(seconds) || 0));
  const days = Math.floor(total / 86400);
  const hours = Math.floor((total % 86400) / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  if (days > 0) return `${days}d ${hours}h`;
  if (hours > 0) return `${hours}h ${minutes}m`;
  return `${minutes}m ${total % 60}s`;
}

export function greeting(date = new Date()) {
  const hour = date.getHours();
  if (hour < 5) return "Still up";
  if (hour < 12) return "Good morning";
  if (hour < 18) return "Good afternoon";
  return "Good evening";
}

export function clamp(value, min, max) {
  return Math.min(max, Math.max(min, Number(value)));
}

export function debounce(fn, wait = 450) {
  let timer = null;
  const debounced = (...args) => {
    window.clearTimeout(timer);
    timer = window.setTimeout(() => fn(...args), wait);
  };
  debounced.cancel = () => window.clearTimeout(timer);
  debounced.flush = (...args) => {
    window.clearTimeout(timer);
    fn(...args);
  };
  return debounced;
}

/* ------------------------------------------------------------- sparkline */

export function sparkline(values = [], { id = "spark", color = "#c8f56a", width = 132, height = 46 } = {}) {
  const points = values.map(Number).filter((value) => Number.isFinite(value));
  if (points.length < 2) return "";

  const min = Math.min(...points);
  const max = Math.max(...points);
  const span = max - min || 1;
  const padX = 2;
  const padTop = 6;
  const padBottom = 5;
  const usableW = width - padX * 2;
  const usableH = height - padTop - padBottom;

  const coords = points.map((value, index) => [
    padX + (index / (points.length - 1)) * usableW,
    padTop + (1 - (value - min) / span) * usableH,
  ]);

  // Smooth the line with a light Catmull-Rom → Bézier pass.
  let line = `M ${coords[0][0].toFixed(2)} ${coords[0][1].toFixed(2)}`;
  for (let i = 0; i < coords.length - 1; i += 1) {
    const p0 = coords[i - 1] || coords[i];
    const p1 = coords[i];
    const p2 = coords[i + 1];
    const p3 = coords[i + 2] || p2;
    const c1x = p1[0] + (p2[0] - p0[0]) / 6;
    const c1y = p1[1] + (p2[1] - p0[1]) / 6;
    const c2x = p2[0] - (p3[0] - p1[0]) / 6;
    const c2y = p2[1] - (p3[1] - p1[1]) / 6;
    line += ` C ${c1x.toFixed(2)} ${c1y.toFixed(2)}, ${c2x.toFixed(2)} ${c2y.toFixed(2)}, ${p2[0].toFixed(2)} ${p2[1].toFixed(2)}`;
  }

  const last = coords[coords.length - 1];
  const area = `${line} L ${width - padX} ${height} L ${padX} ${height} Z`;
  const gradientId = `spark-fill-${id}`.replace(/[^a-zA-Z0-9_-]/g, "");

  return `<svg viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" role="img" aria-label="Trend">
    <defs>
      <linearGradient id="${gradientId}" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" stop-color="${color}" stop-opacity="0.22"></stop>
        <stop offset="1" stop-color="${color}" stop-opacity="0"></stop>
      </linearGradient>
    </defs>
    <path d="${area}" fill="url(#${gradientId})"></path>
    <path class="spark-line" d="${line}" stroke="${color}"></path>
    <circle class="spark-last" cx="${last[0].toFixed(2)}" cy="${last[1].toFixed(2)}" r="2.4" fill="${color}" stroke-width="0"></circle>
  </svg>`;
}

/* ---------------------------------------------------------------- toasts */

export function toast(title, message = "", { tone = "success", timeout = 4600 } = {}) {
  const root = document.getElementById("toast-root");
  if (!root) return;

  while (root.children.length >= 4) root.firstElementChild?.remove();

  const names = { success: "check-circle", error: "alert", info: "info" };
  const element = document.createElement("div");
  element.className = `toast ${tone}`;
  element.setAttribute("role", tone === "error" ? "alert" : "status");
  element.innerHTML = `
    <span class="toast-icon">${icon(names[tone] || "info", 15)}</span>
    <div class="toast-copy">
      <strong>${esc(title)}</strong>
      ${message ? `<p>${esc(message)}</p>` : ""}
    </div>
    <button class="toast-close" type="button" aria-label="Dismiss">${icon("x", 12)}</button>
  `;

  const dismiss = () => {
    if (!element.isConnected) return;
    element.classList.add("leaving");
    window.setTimeout(() => element.remove(), 210);
  };

  element.querySelector(".toast-close").addEventListener("click", dismiss);
  root.append(element);
  window.setTimeout(dismiss, timeout);
}

/* ---------------------------------------------------------------- modals */

let activeModal = null;

export function openModal({
  title,
  subtitle = "",
  body = "",
  footer = "",
  wide = false,
  onMount,
  onClose,
} = {}) {
  const root = document.getElementById("modal-root");
  if (!root) return null;

  if (activeModal) activeModal.close();

  root.innerHTML = `
    <div class="modal-backdrop" data-modal-dismiss></div>
    <div class="modal${wide ? " wide" : ""}" role="dialog" aria-modal="true" aria-label="${esc(title)}">
      <div class="modal-head">
        <div class="modal-head-copy">
          <h2>${esc(title)}</h2>
          ${subtitle ? `<p>${esc(subtitle)}</p>` : ""}
        </div>
        <button class="modal-close" type="button" data-modal-dismiss aria-label="Close">${icon("x", 15)}</button>
      </div>
      <div class="modal-body">${body}</div>
      ${footer ? `<div class="modal-foot">${footer}</div>` : ""}
    </div>
  `;
  root.classList.add("open");
  document.body.style.overflow = "hidden";

  const element = root.querySelector(".modal");

  const close = () => {
    if (activeModal !== instance) return;
    activeModal = null;
    root.classList.remove("open");
    root.innerHTML = "";
    document.body.style.overflow = "";
    document.removeEventListener("keydown", onKey);
    onClose?.();
  };

  const onKey = (event) => {
    if (event.key === "Escape") {
      event.preventDefault();
      close();
    }
  };

  const instance = { element, close, root };
  activeModal = instance;

  root.querySelectorAll("[data-modal-dismiss]").forEach((node) => {
    node.addEventListener("click", close);
  });
  document.addEventListener("keydown", onKey);
  onMount?.(element, close);

  window.setTimeout(() => {
    const target = element.querySelector("input:not([type=hidden]), textarea, select, button");
    target?.focus({ preventScroll: true });
  }, 40);

  return instance;
}

export function confirmDialog({
  title = "Are you sure?",
  message = "",
  confirmLabel = "Confirm",
  cancelLabel = "Cancel",
  tone = "primary",
} = {}) {
  return new Promise((resolve) => {
    let settled = false;
    const finish = (value) => {
      if (settled) return;
      settled = true;
      resolve(value);
      modal?.close();
    };

    const modal = openModal({
      title,
      subtitle: "This change takes effect immediately.",
      body: `<p class="confirm-copy">${message}</p>`,
      footer: `
        <button class="btn ghost" type="button" data-confirm="no">${esc(cancelLabel)}</button>
        <button class="btn ${tone === "danger" ? "danger" : "primary"}" type="button" data-confirm="yes">${esc(confirmLabel)}</button>
      `,
      onMount: (element) => {
        element.querySelector('[data-confirm="no"]')?.addEventListener("click", () => finish(false));
        element.querySelector('[data-confirm="yes"]')?.addEventListener("click", () => finish(true));
      },
      onClose: () => {
        if (!settled) {
          settled = true;
          resolve(false);
        }
      },
    });
  });
}

/* --------------------------------------------------------------- clipboard */

export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch (error) {
    try {
      const area = document.createElement("textarea");
      area.value = text;
      area.setAttribute("readonly", "");
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.append(area);
      area.select();
      const ok = document.execCommand("copy");
      area.remove();
      return ok;
    } catch (secondError) {
      return false;
    }
  }
}

/* ------------------------------------------------------------- save state */

export function setSaveState(state, label) {
  const node = document.querySelector("[data-save-state]");
  if (!node) return;
  node.dataset.state = state;
  const labels = {
    saved: label || "All changes saved",
    saving: label || "Saving…",
    error: label || "Couldn't save",
    idle: label || "All changes saved",
  };
  const iconName = state === "saving" ? null : state === "error" ? "alert" : "check";
  node.innerHTML = state === "saving"
    ? `<span class="spinner-mini" aria-hidden="true"></span><span>${esc(labels[state])}</span>`
    : `<span data-save-icon>${icon(iconName, 13)}</span><span>${esc(labels[state])}</span>`;
}
