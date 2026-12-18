/* Tiny API client for the THE FLUSSINATOR dashboard. */

const JSON_HEADERS = { "Content-Type": "application/json" };

async function request(path, options = {}) {
  let response;
  try {
    response = await fetch(path, {
      credentials: "same-origin",
      ...options,
      headers: { Accept: "application/json", ...(options.headers || {}) },
    });
  } catch (error) {
    throw new Error("THE FLUSSINATOR can't reach the workspace server. Is the PC online and the bot still running?");
  }

  let body = null;
  try {
    body = await response.json();
  } catch (error) {
    body = null;
  }

  if (!response.ok) {
    const message =
      (body && (body.detail || body.message)) ||
      `THE FLUSSINATOR couldn't complete that request (${response.status}).`;
    const failure = new Error(typeof message === "string" ? message : JSON.stringify(message));
    failure.status = response.status;
    failure.body = body;
    if (response.status === 401 && !options.skipAuthEvent) {
      window.dispatchEvent(new CustomEvent("flussinator:unauthorized"));
    }
    throw failure;
  }

  return body;
}

export const api = {
  authStatus: () => request("/api/auth/status", { skipAuthEvent: true }),
  login: (password) =>
    request("/api/auth/login", {
      method: "POST",
      skipAuthEvent: true,
      headers: JSON_HEADERS,
      body: JSON.stringify({ password }),
    }),
  logout: () => request("/api/auth/logout", { method: "POST", skipAuthEvent: true }),
  bootstrap: () => request("/api/bootstrap"),
  health: () => request("/api/health", { skipAuthEvent: true }),

  patchModule: (moduleId, config) =>
    request(`/api/modules/${encodeURIComponent(moduleId)}`, {
      method: "PATCH",
      headers: JSON_HEADERS,
      body: JSON.stringify(config),
    }),

  resetModule: (moduleId) =>
    request(`/api/modules/${encodeURIComponent(moduleId)}/reset`, { method: "POST" }),

  runAction: (action, payload = {}) =>
    request(`/api/actions/${encodeURIComponent(action)}`, {
      method: "POST",
      headers: JSON_HEADERS,
      body: JSON.stringify(payload),
    }),
};

/**
 * Keep a WebSocket open to the hub. Reconnects with a small backoff and
 * reports connection changes so the UI can keep its status honest.
 */
export function connectSocket(handlers = {}) {
  let socket = null;
  let closedByUs = false;
  let attempts = 0;
  let reconnectTimer = null;

  const open = () => {
    if (closedByUs) return;
    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    try {
      socket = new WebSocket(`${protocol}//${window.location.host}/ws`);
    } catch (error) {
      schedule();
      return;
    }

    socket.addEventListener("open", () => {
      attempts = 0;
      handlers.onOpen?.();
    });

    socket.addEventListener("message", (event) => {
      let message;
      try {
        message = JSON.parse(event.data);
      } catch (error) {
        return;
      }
      handlers.onMessage?.(message);
    });

    socket.addEventListener("close", () => {
      handlers.onClose?.();
      schedule();
    });

    socket.addEventListener("error", () => {
      try {
        socket.close();
      } catch (error) {
        /* already closing */
      }
    });
  };

  const schedule = () => {
    if (closedByUs) return;
    attempts += 1;
    const delay = Math.min(12000, 900 * 2 ** Math.min(attempts, 4));
    window.clearTimeout(reconnectTimer);
    reconnectTimer = window.setTimeout(open, delay);
  };

  open();

  return {
    close() {
      closedByUs = true;
      window.clearTimeout(reconnectTimer);
      try {
        socket?.close();
      } catch (error) {
        /* nothing to do */
      }
    },
  };
}
