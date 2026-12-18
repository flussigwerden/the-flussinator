/* Small, dependency-free enhancements for the public overview site. */
(() => {
  const root = document.documentElement;
  const themeKey = "flussinator-site-theme";
  const themeButton = document.querySelector("[data-theme-toggle]");
  const nav = document.querySelector("[data-nav]");
  const navToggle = document.querySelector("[data-nav-toggle]");
  const navLinks = document.querySelector("[data-nav-links]");

  function applyTheme(theme) {
    const next = theme === "light" ? "light" : "dark";
    root.dataset.theme = next;
    if (themeButton) {
      themeButton.setAttribute("aria-label", next === "dark" ? "Switch to light theme" : "Switch to dark theme");
      themeButton.innerHTML = next === "dark" ? sunIcon() : moonIcon();
    }
    try {
      localStorage.setItem(themeKey, next);
    } catch (error) {
      /* private windows can block storage */
    }
  }

  function sunIcon() {
    return '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="4.2"></circle><path d="M12 2.5v2.2M12 19.3v2.2M4.3 4.3l1.6 1.6M18.1 18.1l1.6 1.6M2.5 12h2.2M19.3 12h2.2M4.3 19.7l1.6-1.6M18.1 5.9l1.6-1.6"></path></svg>';
  }

  function moonIcon() {
    return '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20.2 15.1A8.6 8.6 0 0 1 8.9 3.8 8.6 8.6 0 1 0 20.2 15.1Z"></path></svg>';
  }

  let storedTheme = null;
  try {
    storedTheme = localStorage.getItem(themeKey);
  } catch (error) {
    storedTheme = null;
  }
  applyTheme(storedTheme || "dark");

  if (themeButton) {
    themeButton.addEventListener("click", () => {
      applyTheme(root.dataset.theme === "dark" ? "light" : "dark");
    });
  }

  if (navToggle && navLinks) {
    navToggle.addEventListener("click", () => {
      const open = navLinks.classList.toggle("is-open");
      navToggle.setAttribute("aria-expanded", String(open));
    });
    navLinks.addEventListener("click", (event) => {
      if (event.target.closest("a")) {
        navLinks.classList.remove("is-open");
        navToggle.setAttribute("aria-expanded", "false");
      }
    });
  }

  function updateNav() {
    if (nav) nav.classList.toggle("is-scrolled", window.scrollY > 8);
  }
  updateNav();
  window.addEventListener("scroll", updateNav, { passive: true });

  const reveals = document.querySelectorAll(".reveal");
  if ("IntersectionObserver" in window && reveals.length) {
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            entry.target.classList.add("is-visible");
            observer.unobserve(entry.target);
          }
        }
      },
      { threshold: 0.12, rootMargin: "0px 0px -30px" }
    );
    reveals.forEach((node) => observer.observe(node));
  } else {
    reveals.forEach((node) => node.classList.add("is-visible"));
  }

  document.querySelectorAll("[data-year]").forEach((node) => {
    node.textContent = String(new Date().getFullYear());
  });

  /* ---------------------------------------------- live workspace status */
  const WORKSPACE_STATUS_URL =
    "https://gist.githubusercontent.com/flussigwerden/844fd9ed8f634ac9660be315e878f07f/raw/status.json";
  const HEARTBEAT_MAX_AGE_MS = 3 * 60 * 1000;
  const statusBadges = document.querySelectorAll("[data-workspace-status]");
  const workspaceLinks = document.querySelectorAll("[data-workspace-link]");
  const statusNotes = document.querySelectorAll("[data-workspace-status-note]");

  async function fetchJsonWithTimeout(url, timeoutMs) {
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), timeoutMs);
    try {
      const response = await fetch(url, {
        cache: "no-store",
        credentials: "omit",
        signal: controller.signal,
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      return await response.json();
    } finally {
      window.clearTimeout(timer);
    }
  }

  function safeWorkspaceUrl(value) {
    if (typeof value !== "string" || !value) return null;
    try {
      const url = new URL(value);
      if (url.protocol !== "https:") return null;
      if (!url.hostname.endsWith(".trycloudflare.com")) return null;
      return url.origin;
    } catch (error) {
      return null;
    }
  }

  function applyWorkspaceStatus(state, label, note, workspaceUrl = null) {
    const online = state === "online";
    statusBadges.forEach((badge) => {
      badge.textContent = label;
      badge.classList.toggle("badge-live", online);
      badge.classList.toggle("badge-offline", state === "offline");
    });
    statusNotes.forEach((node) => {
      node.textContent = note;
      node.dataset.state = state;
    });
    workspaceLinks.forEach((link) => {
      const labelNode = link.querySelector("[data-workspace-link-label]");
      if (online && workspaceUrl) {
        link.href = workspaceUrl;
        link.target = "_blank";
        link.rel = "noopener";
        link.classList.remove("is-offline");
        link.removeAttribute("aria-disabled");
        link.removeAttribute("tabindex");
        if (labelNode) labelNode.textContent = "Open the control room";
      } else {
        link.href = "#";
        link.removeAttribute("target");
        link.classList.add("is-offline");
        link.setAttribute("aria-disabled", "true");
        link.setAttribute("tabindex", "-1");
        if (labelNode) labelNode.textContent = state === "offline" ? "Control room offline" : "Checking control room…";
      }
    });
  }

  let statusCheckInFlight = false;
  async function refreshWorkspaceStatus() {
    if (statusCheckInFlight) return;
    if (!statusBadges.length && !workspaceLinks.length && !statusNotes.length) return;
    statusCheckInFlight = true;
    try {
      const heartbeat = await fetchJsonWithTimeout(
        `${WORKSPACE_STATUS_URL}?cb=${Date.now()}`,
        7000
      );
      const workspaceUrl = safeWorkspaceUrl(heartbeat.workspace_url);
      const updatedAt = Date.parse(heartbeat.updated_at || "");
      const age = Date.now() - updatedAt;
      const fresh = Number.isFinite(updatedAt) && age >= -120000 && age <= HEARTBEAT_MAX_AGE_MS;
      if (!workspaceUrl || !fresh) {
        applyWorkspaceStatus(
          "offline",
          "Offline",
          "The workspace heartbeat is stale, so the host PC looks offline right now. This page checks again automatically."
        );
        return;
      }
      const health = await fetchJsonWithTimeout(`${workspaceUrl}/api/health?cb=${Date.now()}`, 8000);
      const online =
        Boolean(health) &&
        health.status === "ok" &&
        health.mode === "live" &&
        health.connected === true &&
        !health.connection_error;
      if (online) {
        applyWorkspaceStatus(
          "online",
          "Online",
          "The control room is online. Open it and sign in with the workspace password.",
          workspaceUrl
        );
      } else {
        applyWorkspaceStatus(
          "offline",
          "Offline",
          "The host is reachable but the Discord bot workspace is not healthy right now. This page checks again automatically."
        );
      }
    } catch (error) {
      applyWorkspaceStatus(
        "offline",
        "Offline",
        "The control room did not answer, so the host PC or bot looks offline right now. This page checks again automatically."
      );
    } finally {
      statusCheckInFlight = false;
    }
  }

  if (statusBadges.length || workspaceLinks.length || statusNotes.length) {
    refreshWorkspaceStatus();
    window.setInterval(refreshWorkspaceStatus, 20000);
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) refreshWorkspaceStatus();
    });
  }
})();
