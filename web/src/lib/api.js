/**
 * The one place that knows where the backend is and how to talk to it.
 *
 * In development Vite proxies /api, /chat and /conversations to FastAPI on
 * :8000, so the base is empty. In production the frontend is on Cloudflare
 * Pages and the API is behind a Cloudflare Tunnel on its own subdomain, so
 * every request is cross-origin and must carry the Access cookie.
 */

const LOCAL_HOSTS = new Set(["localhost", "127.0.0.1", "[::1]"]);

export const API_BASE_URL = LOCAL_HOSTS.has(window.location.hostname)
  ? ""
  : import.meta.env.VITE_API_BASE_URL ?? "https://kairos-api.zhanliang.dev";

/**
 * Where "sign out" goes, or null when there is nothing to sign out of.
 *
 * Kairos keeps no session of its own: signing in is Cloudflare Access. Its
 * logout path on this domain ends the Access session for every Kairos
 * hostname (the API's tokens stop working within half a minute), clears this
 * domain's cookie, and then returns here, where Access asks for a login.
 * On localhost there is no Cloudflare in front, so there is no sign-out.
 */
export function signOutUrl() {
  if (LOCAL_HOSTS.has(window.location.hostname)) return null;
  const home = `${window.location.origin}/`;
  return `${window.location.origin}/cdn-cgi/access/logout?returnTo=${encodeURIComponent(home)}`;
}

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

// Tags every request with this tab, so the live-update stream can tell this
// tab apart from the user's other devices (src/api/live.py). Kept here rather
// than imported from live.js, which imports this module.
export const CLIENT_ID =
  globalThis.crypto?.randomUUID?.() ?? `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;

async function request(path, options = {}) {
  let response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      credentials: "include",
      headers: {
        "X-Kairos-Client": CLIENT_ID,
        ...(options.body ? { "Content-Type": "application/json" } : {}),
      },
      ...options,
    });
  } catch {
    // fetch only throws when there is no readable response: the API is down,
    // or it crashed (an unhandled 500 carries no CORS headers). Browsers word
    // this as "Load failed" or "Failed to fetch", which says nothing.
    throw new ApiError("couldn't reach the Kairos server", 0);
  }

  if (!response.ok) {
    let detail = `${response.status}`;
    try {
      const body = await response.json();
      detail = body.detail ?? detail;
    } catch {
      // Non-JSON error body. The status alone will have to do.
    }
    throw new ApiError(typeof detail === "string" ? detail : JSON.stringify(detail), response.status);
  }

  return response.status === 204 ? null : response.json();
}

const json = (body) => ({ body: JSON.stringify(body) });

/* --- account ------------------------------------------------------------- */

/**
 * Who is signed in, their role, which features they have, and whether they
 * have accepted the current terms. Fails with 401 (no sign-in) or 403
 * "not_invited" before there is an account to describe.
 */
export const getMe = () => request("/api/me");
export const acceptTerms = (version) => request("/api/me/terms", { method: "POST", ...json({ version }) });

/* --- google calendar connection ------------------------------------------ */

/** Google's consent URL. The caller sends the whole page there. */
export const startCalendarConnect = () => request("/api/integrations/google/start");
export const disconnectCalendar = () => request("/api/integrations/google", { method: "DELETE" });

/* --- conversations ------------------------------------------------------- */

export const listConversations = () => request("/conversations");
export const getConversation = (id) => request(`/conversations/${id}`);
export const deleteConversation = (id) => request(`/conversations/${id}`, { method: "DELETE" });
export const renameConversation = (id, title) =>
  request(`/conversations/${id}/title`, { method: "PATCH", ...json({ title }) });

/* --- token usage, owner only ---------------------------------------------- */

/** Totals, breakdowns, running calls and the latest calls, in one snapshot. */
export const getUsage = ({ range, user, feature, limit }) => {
  const query = new URLSearchParams({ range, limit });
  if (user) query.set("user", user);
  if (feature) query.set("feature", feature);
  return request(`/api/usage?${query}`);
};

/* --- calendar ------------------------------------------------------------ */

export const getToday = () => request("/api/calendar/today");

/* --- finance ------------------------------------------------------------- */

export const getSummary = (month) => request(`/api/finance/summary?month=${month}`);
export const getOverview = (month) => request(`/api/finance/overview?month=${month}`);
export const listTransactions = (params) =>
  request(`/api/finance/transactions?${new URLSearchParams(params)}`);
export const createTransaction = (body) =>
  request("/api/finance/transactions", { method: "POST", ...json(body) });
export const updateTransaction = (code, body) =>
  request(`/api/finance/transactions/${code}`, { method: "PATCH", ...json(body) });
export const removeTransaction = (code) =>
  request(`/api/finance/transactions/${code}`, { method: "DELETE" });
export const restoreTransaction = (code) =>
  request(`/api/finance/transactions/${code}/restore`, { method: "POST" });
export const listDeletedTransactions = (limit = 20) =>
  request(`/api/finance/transactions/deleted?limit=${limit}`);
export const listCategories = () => request("/api/finance/categories");
export const createCategory = (body) =>
  request("/api/finance/categories", { method: "POST", ...json(body) });
export const updateCategory = (name, body) =>
  request(`/api/finance/categories/${encodeURIComponent(name)}`, { method: "PATCH", ...json(body) });
export const listSubcategories = (category) =>
  request(`/api/finance/subcategories?category=${encodeURIComponent(category)}`);
export const listAccounts = () => request("/api/finance/accounts");
export const listBudgets = (month) => request(`/api/finance/budgets?month=${month}`);
export const setBudget = (body) => request("/api/finance/budgets", { method: "PUT", ...json(body) });
export const removeBudget = (code) => request(`/api/finance/budgets/${code}`, { method: "DELETE" });
export const getGoal = (month) => request(`/api/finance/goals?month=${month}`);
export const setGoal = (body) => request("/api/finance/goals", { method: "PUT", ...json(body) });
export const createAutoDebit = (body) =>
  request("/api/finance/auto-debits", { method: "POST", ...json(body) });
export const updateAutoDebit = (code, body) =>
  request(`/api/finance/auto-debits/${code}`, { method: "PATCH", ...json(body) });
export const removeAutoDebit = (code) =>
  request(`/api/finance/auto-debits/${code}`, { method: "DELETE" });
export const restoreAutoDebit = (code) =>
  request(`/api/finance/auto-debits/${code}/restore`, { method: "POST" });
export const explainPeriod = (body) =>
  request("/api/finance/explain", { method: "POST", ...json(body) });

/* --- scheduled reports --------------------------------------------------- */

/** The weekly/monthly report email settings, the address they go to, and the last send. */
export const getReportSettings = () => request("/api/finance/reports");
/** Partial update: any of weekly_enabled, monthly_enabled, email_enabled, skin, mode. */
export const saveReportSettings = (body) => request("/api/finance/reports", { method: "PUT", ...json(body) });
/** Email last week's report to the signed-in user now, marked as a test. */
export const sendTestReport = () => request("/api/finance/reports/test", { method: "POST" });

/* --- attachments --------------------------------------------------------- */

/** Where a stored image is served from, for redisplaying a reopened thread. */
export const attachmentUrl = (id) => `${API_BASE_URL}/api/attachments/${id}`;

/* --- chat stream --------------------------------------------------------- */

/**
 * POST /chat/stream and hand back every SSE frame as it arrives.
 *
 * EventSource cannot POST, so this reads the body itself. Frames are
 * separated by a blank line; each carries an `event:` name and one `data:`
 * line of JSON, exactly as `_sse_event` in src/api/main.py writes them.
 */
export async function streamChat({ message, conversationId, images = [], signal, onFrame }) {
  const response = await fetch(`${API_BASE_URL}/chat/stream`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json", "X-Kairos-Client": CLIENT_ID },
    body: JSON.stringify({ message, conversation_id: conversationId ?? null, images }),
    signal,
  });

  if (!response.ok || !response.body) {
    throw new ApiError(`Chat stream failed (${response.status})`, response.status);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });

    let split;
    while ((split = buffer.indexOf("\n\n")) !== -1) {
      const frame = buffer.slice(0, split);
      buffer = buffer.slice(split + 2);

      let name = "message";
      const dataLines = [];
      for (const line of frame.split("\n")) {
        if (line.startsWith("event:")) name = line.slice(6).trim();
        else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
      }
      if (dataLines.length === 0) continue;

      try {
        onFrame(name, JSON.parse(dataLines.join("\n")));
      } catch {
        // A frame we cannot parse is not worth killing the run over.
      }
    }
  }
}
