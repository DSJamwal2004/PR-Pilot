// PR-Pilot web client. No framework, no inline script/style (strict CSP).
// All server-provided text is inserted with textContent, never innerHTML.
"use strict";

const API = "/api/v1";
const SEVERITIES = ["critical", "high", "medium", "low", "info"];
const STATUSES = ["queued", "processing", "completed", "partial", "failed", "cancelled"];
const STAGES = [
  ["fetching", "Fetching"], ["preparing", "Preparing"], ["static_analysis", "Static analysis"],
  ["change_analysis", "Understanding the change"], ["context", "Gathering context"],
  ["reviewing", "Reviewing files"], ["verifying", "Verifying findings"],
];
const SOURCE_LABEL = {
  llm: "AI review", "static:ruff": "Ruff (static)", "static:secrets": "Secret scanner",
  "static:prompt-injection": "Injection detector", "static:patterns": "Pattern checks",
};
const VERIFICATION_HELP = {
  confirmed: "Confirmed by an independent second check, or reported by a deterministic tool.",
  plausible: "Plausible: the verifier could not rule it out, but did not confirm it.",
  unverified: "Not independently verified. Read the evidence before acting on it.",
};
const state = { me: null, csrf: null, timers: [], keyHandler: null, reviewTab: {} };

// ------------------------------------------------------------------ helpers

function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "text") el.textContent = v;
    else el.setAttribute(k, v === true ? "" : String(v));
  }
  for (const c of children.flat(Infinity)) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

// Children for replaceChildren(): nested arrays flattened, empty values dropped.
const kids = (nodes) => nodes.flat(Infinity).filter((n) => n !== null && n !== undefined && n !== false);

// Feather-style line icons, drawn with SVG DOM (no markup strings).
const ICONS = {
  home: "M3 10.5 12 3l9 7.5V21h-6v-6H9v6H3z",
  repo: "M4 4.5A2.5 2.5 0 0 1 6.5 2H20v17H6.5A2.5 2.5 0 0 0 4 21.5zM4 21.5A2.5 2.5 0 0 1 6.5 19H20v3H6.5",
  list: "M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01",
  key: "M21 2l-2 2m-7.6 7.6a5.5 5.5 0 1 1-7.78 7.78 5.5 5.5 0 0 1 7.78-7.78zM15.5 7.5l3 3L22 7l-3-3",
  shield: "M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z",
  sun: "M12 17a5 5 0 1 0 0-10 5 5 0 0 0 0 10zM12 1v2M12 21v2M4.2 4.2l1.4 1.4M18.4 18.4l1.4 1.4M1 12h2M21 12h2M4.2 19.8l1.4-1.4M18.4 5.6l1.4-1.4",
  moon: "M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z",
  logout: "M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9",
  alert: "M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0zM12 9v4M12 17h.01",
  check: "M20 6 9 17l-5-5",
  checkCircle: "M22 11.1V12a10 10 0 1 1-5.9-9.1M22 4 12 14l-3-3",
  x: "M18 6 6 18M6 6l12 12",
  info: "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM12 16v-4M12 8h.01",
  chevDown: "m6 9 6 6 6-6",
  chevRight: "m9 18 6-6-6-6",
  search: "M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16zM21 21l-4.35-4.35",
  copy: "M20 9h-9a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h9a2 2 0 0 0 2-2v-9a2 2 0 0 0-2-2zM5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1",
  file: "M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8zM14 2v6h6",
  commit: "M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM1.05 12H7M17 12h5.95",
  external: "M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6M15 3h6v6M10 14 21 3",
  refresh: "M23 4v6h-6M1 20v-6h6M3.5 9a9 9 0 0 1 14.8-3.4L23 10M1 14l4.7 4.4A9 9 0 0 0 20.5 15",
  clock: "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM12 6v6l4 2",
  loader: "M12 2v4M12 18v4M4.9 4.9l2.8 2.8M16.2 16.2l2.8 2.8M2 12h4M18 12h4M4.9 19.1l2.8-2.8M16.2 7.8l2.8-2.8",
  bug: "M8 2l1.9 1.9M16 2l-1.9 1.9M9 7.1V7a3 3 0 1 1 6 0v.1M12 20c-3.3 0-6-2.7-6-6v-3a4 4 0 0 1 4-4h4a4 4 0 0 1 4 4v3c0 3.3-2.7 6-6 6zM12 20v-9M6.5 13H3M21 13h-3.5M6 17l-2.5 2M18 17l2.5 2M6 9 3.5 7M18 9l2.5-2",
  flask: "M9 3h6M10 3v6L4.5 18.5A2 2 0 0 0 6.2 21.5h11.6a2 2 0 0 0 1.7-3L14 9V3M7.5 15h9",
  send: "M22 2 11 13M22 2l-7 20-4-9-9-4z",
  target: "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM12 18a6 6 0 1 0 0-12 6 6 0 0 0 0 12zM12 14a2 2 0 1 0 0-4 2 2 0 0 0 0 4z",
  eye: "M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8zM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z",
  sliders: "M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6",
  github: "M9 19c-5 1.5-5-2.5-7-3m14 6v-3.9a3.4 3.4 0 0 0-.9-2.6c3.1-.4 6.4-1.5 6.4-7A5.4 5.4 0 0 0 20 4.8 5 5 0 0 0 19.9 1S18.7.6 16 2.5a13.4 13.4 0 0 0-7 0C6.3.6 5.1 1 5.1 1A5 5 0 0 0 5 4.8a5.4 5.4 0 0 0-1.5 3.7c0 5.4 3.3 6.6 6.4 7A3.4 3.4 0 0 0 9 18.1V22",
  sparkle: "M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9zM19 17l.8 2.2L22 20l-2.2.8L19 23l-.8-2.2L16 20l2.2-.8z",
  layers: "M12 2 2 7l10 5 10-5-10-5zM2 17l10 5 10-5M2 12l10 5 10-5",
  plus: "M12 5v14M5 12h14",
  keyboard: "M20 5H4a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2zM6 9h.01M10 9h.01M14 9h.01M18 9h.01M7 15h10",
  gitPr: "M18 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM6 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM13 6h3a2 2 0 0 1 2 2v7M6 9v12",
  lock: "M19 11H5a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7a2 2 0 0 0-2-2zM7 11V7a5 5 0 0 1 10 0v4",
};
const SVGNS = "http://www.w3.org/2000/svg";
function icon(name, cls) {
  const svg = document.createElementNS(SVGNS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", "icon" + (cls ? " " + cls : ""));
  svg.setAttribute("aria-hidden", "true");
  const p = document.createElementNS(SVGNS, "path");
  p.setAttribute("d", ICONS[name] || ICONS.info);
  svg.append(p);
  return svg;
}

function toast(msg, isError) {
  const t = h("div", { class: "t" + (isError ? " error" : "") }, icon(isError ? "alert" : "checkCircle"), h("span", {}, msg));
  document.getElementById("toast").append(t);
  setTimeout(() => t.remove(), isError ? 7000 : 3500);
}

class ApiError extends Error {
  constructor(status, body) {
    super((body && body.message) || `Request failed (${status})`);
    this.status = status;
    this.body = body;
  }
}

async function api(path, opts = {}) {
  const headers = { Accept: "application/json" };
  const init = { method: opts.method || "GET", headers, credentials: "same-origin" };
  if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(opts.body);
  }
  if (init.method !== "GET" && state.csrf) headers["X-CSRF-Token"] = state.csrf;
  const res = await fetch(API + path, init);
  if (res.status === 204) return null;
  let body = null;
  try { body = await res.json(); } catch (_) { /* non-JSON */ }
  if (!res.ok) {
    if (res.status === 401 && !opts.allow401) { state.me = null; location.hash = "#/login"; }
    throw new ApiError(res.status, body);
  }
  return body;
}

function parseDate(s) { return new Date(s.endsWith("Z") || s.includes("+") ? s : s + "Z"); }
function fmtDate(s) { return s ? parseDate(s).toLocaleString() : "—"; }
function ago(s) {
  if (!s) return "—";
  const sec = Math.round((Date.now() - parseDate(s).getTime()) / 1000);
  if (sec < 45) return "just now";
  const units = [["y", 31536000], ["mo", 2592000], ["d", 86400], ["h", 3600], ["m", 60]];
  for (const [u, n] of units) if (sec >= n) return `${Math.floor(sec / n)}${u} ago`;
  return `${sec}s ago`;
}
const timeEl = (s) => h("span", { title: fmtDate(s) }, ago(s));
const shortSha = (s) => (s || "").slice(0, 7);
const plural = (n, one, many) => `${n} ${n === 1 ? one : many || one + "s"}`;
const cap = (s) => (s ? s[0].toUpperCase() + s.slice(1) : "");
const human = (s) => cap(String(s || "").replace(/_/g, " "));

const sevPill = (s) => h("span", { class: `pill sev-${s}` }, h("span", { class: "dot" }), s);
const statusPill = (s) => h("span", { class: `pill st-${s}` }, h("span", { class: "dot" }), s);

function copyButton(getText, label) {
  const b = h("button", { class: "sm ghost", type: "button", title: "Copy to clipboard" }, icon("copy", "sm"), label || "Copy");
  b.addEventListener("click", async (ev) => {
    ev.stopPropagation();
    try { await navigator.clipboard.writeText(getText()); toast("Copied to clipboard."); }
    catch (_) { toast("Copy failed: the browser blocked clipboard access.", true); }
  });
  return b;
}

function setWidth(el, pct) { el.style.width = Math.max(0, Math.min(100, pct)) + "%"; return el; }

// Proportional bar (flex-grow set via CSSOM, so it is CSP-safe).
function stackbar(parts, thin) {
  const bar = h("div", { class: "stackbar" + (thin ? " thin" : ""), role: "img",
    "aria-label": parts.filter((p) => p.n).map((p) => `${p.n} ${p.label}`).join(", ") || "none" });
  for (const p of parts) {
    if (!p.n) continue;
    const s = h("span", { class: p.cls, title: `${p.n} ${p.label}` });
    s.style.flexGrow = String(p.n);
    bar.append(s);
  }
  return bar;
}
const sevParts = (counts) => SEVERITIES.map((s) => ({ n: counts[s] || 0, label: s, cls: `sev-${s}` }));

function meter(value) {
  const on = Math.max(1, Math.round(value * 5));
  const label = value >= 0.8 ? "high" : value >= 0.6 ? "medium" : "low";
  return h("span", { class: "meter", title: `Confidence ${value.toFixed(2)} (${label}): how sure the reviewer is that this is a real problem.` },
    [1, 2, 3, 4, 5].map((i) => h("i", { class: i <= on ? "on" : "" })));
}

function progressBar(pct) {
  const inner = h("div", {});
  setWidth(inner, pct);
  return h("div", { class: "progress", role: "progressbar", "aria-valuenow": Math.round(pct), "aria-valuemin": 0, "aria-valuemax": 100 }, inner);
}

function emptyState(iconName, title, text, ...extra) {
  return h("div", { class: "empty" }, icon(iconName), h("strong", {}, title), text ? h("div", {}, text) : null, extra);
}

function pageHead(title, sub, ...right) {
  return h("div", { class: "page-head" },
    h("div", {}, h("h1", {}, title), sub ? h("p", { class: "sub" }, sub) : null),
    h("div", { class: "spacer" }), right);
}
const crumbs = (...items) => h("div", { class: "crumbs" },
  items.map((it, i) => [i ? icon("chevRight", "sm") : null, it[1] ? h("a", { href: it[1] }, it[0]) : h("span", {}, it[0])]));

function clearTimers() { state.timers.forEach(clearInterval); state.timers = []; }
function setKeys(fn) {
  if (state.keyHandler) document.removeEventListener("keydown", state.keyHandler);
  state.keyHandler = fn;
  if (fn) document.addEventListener("keydown", fn);
}
const typing = (ev) => ev.ctrlKey || ev.metaKey || ev.altKey || ["INPUT", "TEXTAREA", "SELECT"].includes(ev.target.tagName);

function render(...nodes) {
  const main = document.getElementById("main");
  main.replaceChildren(h("div", { class: "fade-in" }, kids(nodes)));
  main.focus({ preventScroll: true });
}

function errorPanel(err) {
  return h("div", { class: "notice error" }, icon("alert"), h("div", {}, err.message || String(err)));
}

async function guarded(btn, fn) {
  btn.disabled = true;
  try { await fn(); } catch (e) { toast(e.message, true); } finally { btn.disabled = false; }
}

function dialog(title, body, actions) {
  const overlay = h("div", { class: "overlay", role: "dialog", "aria-modal": "true", "aria-label": title });
  const close = () => { overlay.remove(); document.removeEventListener("keydown", esc, true); };
  const esc = (ev) => { if (ev.key === "Escape") { ev.stopPropagation(); close(); } };
  overlay.addEventListener("click", (ev) => { if (ev.target === overlay) close(); });
  document.addEventListener("keydown", esc, true);
  overlay.append(h("div", { class: "dialog" }, h("h3", {}, title), body,
    h("div", { class: "row end" }, actions ? actions(close) : h("button", { onclick: close }, "Close"))));
  document.body.append(overlay);
  return close;
}

// -------------------------------------------------------------------- theme

function applyTheme(t) {
  document.documentElement.setAttribute("data-theme", t);
  try { localStorage.setItem("prpilot-theme", t); } catch (_) { /* storage disabled */ }
}
function initTheme() {
  let t = null;
  try { t = localStorage.getItem("prpilot-theme"); } catch (_) { /* storage disabled */ }
  if (!t) t = window.matchMedia && matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  document.documentElement.setAttribute("data-theme", t);
}
initTheme();

// --------------------------------------------------------------------- auth

async function loadMe() {
  try {
    const me = await api("/auth/me", { allow401: true });
    state.me = me.user;
    state.csrf = me.csrf_token;
  } catch (e) {
    state.me = null;
    state.csrf = null;
  }
  renderChrome();
}

const NAV = [
  ["#/", "home", "Dashboard"],
  ["#/reviews", "list", "Reviews"],
  ["#/repos", "repo", "Repositories"],
  ["#/tokens", "key", "API tokens"],
  ["#/audit", "shield", "Audit log", true],
];

function renderChrome() {
  const signedIn = !!state.me;
  document.body.classList.toggle("signed-out", !signedIn);
  document.getElementById("sidebar").hidden = !signedIn;
  const nav = document.getElementById("nav");
  const hash = location.hash || "#/";
  nav.replaceChildren(...kids([h("div", { class: "nav-label" }, "Workspace"),
    NAV.filter((n) => !n[3] || (state.me && state.me.is_admin)).map(([href, ic, label]) => {
      const active = href === "#/" ? hash === "#/" : hash.startsWith(href);
      return h("a", { href, class: active ? "active" : null, "aria-current": active ? "page" : null }, icon(ic), h("span", {}, label));
    })]));
  const user = document.getElementById("user");
  user.replaceChildren();
  if (!signedIn) return;
  const dark = document.documentElement.getAttribute("data-theme") === "dark";
  const themeBtn = h("button", { class: "sm", title: "Toggle light/dark theme" }, icon(dark ? "sun" : "moon", "sm"), h("span", { class: "lbl" }, dark ? "Light" : "Dark"));
  themeBtn.addEventListener("click", () => { applyTheme(dark ? "light" : "dark"); renderChrome(); });
  user.append(
    h("div", { class: "who" },
      state.me.avatar_url ? h("img", { class: "avatar", src: state.me.avatar_url, alt: "" }) : h("span", { class: "avatar" }, (state.me.login || "?")[0].toUpperCase()),
      h("div", { class: "name", title: state.me.login }, state.me.login, state.me.is_admin ? h("div", { class: "muted small" }, "Administrator") : null)),
    h("div", { class: "actions" }, themeBtn, h("button", { class: "sm", onclick: logout, title: "Sign out", "aria-label": "Sign out" }, icon("logout", "sm"), h("span", { class: "lbl" }, "Sign out"))),
  );
}

async function logout() {
  try { await api("/auth/logout", { method: "POST" }); } catch (_) { /* ignore */ }
  state.me = null; state.csrf = null;
  location.hash = "#/login";
}

async function viewLogin() {
  let oauth = false;
  try { oauth = (await api("/auth/config", { allow401: true })).github_oauth_enabled; } catch (_) { /* offline */ }
  const tokenInput = h("input", { type: "password", placeholder: "prp_…", autocomplete: "off", "aria-label": "API token" });
  const submit = h("button", { class: oauth ? "" : "primary", type: "submit" }, "Sign in with token");
  const form = h("form", {
    onsubmit: async (ev) => {
      ev.preventDefault();
      await guarded(submit, async () => {
        const me = await api("/auth/token-login", { method: "POST", body: { token: tokenInput.value.trim() }, allow401: true });
        state.me = me.user; state.csrf = me.csrf_token;
        tokenInput.value = "";
        location.hash = "#/";
      });
    },
  },
    h("label", { class: "field" }, "API token"), tokenInput, submit,
    h("p", { class: "help" }, "Administrators can create a token with: prpilot create-admin --login <github-login>"),
  );
  const points = [
    ["target", "Findings tied to the exact lines of code that support them"],
    ["shield", "Static security checks combined with AI review"],
    ["eye", "You preview and approve everything before it reaches GitHub"],
  ];
  render(h("div", { class: "login-wrap" },
    h("section", { class: "login-art" },
      h("div", { class: "brand" }, brandMark(), h("span", {}, "PR-Pilot")),
      h("div", {},
        h("h1", {}, "Review pull requests with evidence, not guesswork."),
        h("p", {}, "An AI review assistant that summarises changes, finds bugs and security issues, and suggests tests. It is advisory only."),
        h("ul", { class: "points" }, points.map(([ic, t]) => h("li", {}, icon(ic), t)))),
      h("div", { class: "foot" }, "PR-Pilot never approves, merges or closes pull requests.")),
    h("section", { class: "login-panel" },
      h("div", { class: "login-card" },
        h("h2", {}, "Sign in"),
        h("p", { class: "muted" }, "Use your GitHub account or a PR-Pilot API token."),
        oauth ? h("a", { class: "btn primary", href: "/api/v1/auth/login" }, icon("github"), "Continue with GitHub")
          : h("div", { class: "notice info" }, icon("info"), h("div", {}, "GitHub sign-in is not configured on this server.")),
        oauth ? h("div", { class: "divider" }, "or") : null,
        form)),
  ));
  tokenInput.focus();
}

const brandMark = () => h("img", { class: "brand-mark", src: "favicon.svg", alt: "" });

// ---------------------------------------------------------------- dashboard

async function viewDashboard() {
  const [stats, reviews] = await Promise.all([api("/dashboard"), api("/reviews?limit=12")]);
  const byStatus = stats.reviews_by_status || {};
  const bySev = stats.open_findings_by_severity || {};
  const triage = stats.findings_by_triage || {};
  const total = Object.values(byStatus).reduce((a, b) => a + b, 0);
  const active = (byStatus.queued || 0) + (byStatus.processing || 0);
  const urgent = (bySev.critical || 0) + (bySev.high || 0);
  const findingsTotal = Object.values(triage).reduce((a, b) => a + b, 0);
  const triaged = (triage.accepted || 0) + (triage.dismissed || 0);
  const triagePct = findingsTotal ? (100 * triaged) / findingsTotal : 0;
  const openTotal = SEVERITIES.reduce((a, s) => a + (bySev[s] || 0), 0);

  const kpi = (label, value, hint, ic, cls, href) => h("div", {
    class: `card kpi ${cls || ""} ${href ? "link" : ""}`, onclick: href ? () => { location.hash = href; } : null },
  h("div", { class: "glyph" }, icon(ic)), h("div", { class: "label" }, label), h("div", { class: "value" }, value), h("div", { class: "hint" }, hint));

  render(
    pageHead(`Welcome back, ${state.me.login}`, "Reviews and findings across the repositories you can access.",
      h("a", { class: "btn primary", href: "#/repos" }, icon("plus", "sm"), "Review a pull request")),
    h("div", { class: "grid kpis" },
      kpi("Reviews", total, active ? `${active} in progress` : "None in progress", "layers", "", "#/reviews"),
      kpi("Critical & high", urgent, urgent ? "Open findings to look at first" : "Nothing urgent open", "alert", urgent ? "alert" : "good"),
      kpi("Open findings", openTotal, `${bySev.medium || 0} medium · ${(bySev.low || 0) + (bySev.info || 0)} low or info`, "bug"),
      kpi("Triaged", findingsTotal ? `${Math.round(triagePct)}%` : "—", `${triaged} of ${plural(findingsTotal, "finding")} accepted or dismissed`, "checkCircle", triagePct >= 80 ? "good" : ""),
    ),
    h("div", { class: "grid two" },
    h("div", { class: "card" },
      h("div", { class: "card-title" }, icon("bug"), "Open findings by severity"),
      openTotal ? [stackbar(sevParts(bySev)), legend(sevParts(bySev))] : h("p", { class: "muted" }, "No open findings.")),
    h("div", { class: "card" },
      h("div", { class: "card-title" }, icon("layers"), "Reviews by status"),
      total ? [stackbar(STATUSES.map((s) => ({ n: byStatus[s] || 0, label: s, cls: `st-${s}` }))),
        legend(STATUSES.map((s) => ({ n: byStatus[s] || 0, label: s, cls: `st-${s}`, href: `#/reviews?status=${s}` })))]
        : h("p", { class: "muted" }, "No reviews yet."))),
    h("div", { class: "row" }, h("h2", {}, "Recent reviews"), h("div", { class: "spacer" }), h("a", { href: "#/reviews", class: "small" }, "View all")),
    reviewTable(reviews),
  );
}

function legend(parts) {
  return h("div", { class: "legend" }, parts.filter((p) => p.n).map((p) => {
    const inner = [h("i", { class: p.cls }), p.label, h("b", {}, p.n)];
    return p.href ? h("a", { href: p.href }, h("span", {}, inner)) : h("span", {}, inner);
  }));
}

function reviewTable(reviews) {
  if (!reviews.length) {
    return h("div", { class: "card" }, emptyState("gitPr", "No reviews yet", "Open a repository and request a review of a pull request.",
      h("p", {}, h("a", { class: "btn", href: "#/repos" }, "Browse repositories"))));
  }
  return h("div", { class: "card flush" }, h("table", { class: "table" },
    h("thead", {}, h("tr", {}, ["Pull request", "Status", "Risk", "Findings", "Commit", "Requested"].map((t) => h("th", {}, t)))),
    h("tbody", {}, reviews.map((r) => {
      const counts = r.finding_counts || {};
      const n = SEVERITIES.reduce((a, s) => a + (counts[s] || 0), 0);
      return h("tr", { class: "click", onclick: (ev) => { if (!ev.target.closest("a")) location.hash = `#/reviews/${r.id}`; } },
        h("td", {}, h("a", { class: "title", href: `#/reviews/${r.id}` }, r.pr_title || `Pull request #${r.pr_number}`),
          h("div", { class: "muted small" }, `${r.repository} #${r.pr_number}`)),
        h("td", {}, statusPill(r.status)),
        h("td", {}, r.overall_risk && r.overall_risk !== "unknown" ? sevPill(r.overall_risk) : h("span", { class: "muted" }, "—")),
        h("td", {}, n ? h("div", { class: "row", title: SEVERITIES.filter((s) => counts[s]).map((s) => `${counts[s]} ${s}`).join(", ") },
          h("b", {}, n), stackbar(sevParts(counts), true)) : h("span", { class: "muted" }, r.status === "completed" ? "None" : "—")),
        h("td", {}, h("code", {}, shortSha(r.head_sha))),
        h("td", { class: "small" }, timeEl(r.created_at), h("div", { class: "muted" }, human(r.trigger))),
      );
    }))));
}

async function viewReviews() {
  const status = new URLSearchParams(location.hash.split("?")[1] || "").get("status") || "";
  const reviews = await api("/reviews?limit=100" + (status ? `&status=${encodeURIComponent(status)}` : ""));
  const seg = h("div", { class: "seg", role: "group", "aria-label": "Filter by status" },
    ["", ...STATUSES].map((s) => h("button", { class: s === status ? "on" : "", onclick: () => { location.hash = "#/reviews" + (s ? `?status=${s}` : ""); } }, s ? cap(s) : "All")));
  const q = h("input", { type: "search", placeholder: "Filter by repository or title", "aria-label": "Filter reviews" });
  const holder = h("div", {}, reviewTable(reviews));
  q.addEventListener("input", () => {
    const t = q.value.trim().toLowerCase();
    holder.replaceChildren(reviewTable(reviews.filter((r) => !t || `${r.repository} ${r.pr_title} #${r.pr_number}`.toLowerCase().includes(t))));
  });
  render(pageHead("Reviews", "Every review you can access, newest first."),
    h("div", { class: "toolbar" }, seg, h("div", { class: "spacer" }), h("div", { class: "search" }, icon("search", "sm"), q)),
    holder);
}

// ------------------------------------------------------------- repositories

async function viewRepos() {
  const repos = await api("/repositories");
  const syncBtn = h("button", {}, icon("refresh", "sm"), "Refresh from GitHub");
  syncBtn.addEventListener("click", () => guarded(syncBtn, async () => {
    const res = await api("/auth/sync", { method: "POST" });
    toast(`Access synced: ${plural(res.repositories, "repository", "repositories")}.`);
    route();
  }));
  const q = h("input", { type: "search", placeholder: "Find a repository", "aria-label": "Find a repository" });
  const grid = h("div", { class: "grid cards" });
  const draw = () => {
    const t = q.value.trim().toLowerCase();
    const shown = repos.filter((r) => !t || r.full_name.toLowerCase().includes(t));
    grid.replaceChildren(...shown.map((r) => h("div", { class: "card repo-card", tabindex: 0, role: "link",
      onclick: (ev) => { if (!ev.target.closest("a")) location.hash = `#/repos/${r.id}`; },
      onkeydown: (ev) => { if (ev.key === "Enter") location.hash = `#/repos/${r.id}`; } },
    h("div", { class: "name" }, icon("repo"), h("span", {}, h("span", { class: "owner" }, r.owner + " / "), r.name)),
    h("div", { class: "row small muted" }, icon("gitPr", "sm"), "Default branch", h("code", {}, r.default_branch)),
    h("div", { class: "foot" },
      h("span", { class: "tag" }, icon(r.permission === "read" ? "eye" : "lock", "sm"), `${cap(r.permission)} access`),
      r.is_active ? null : h("span", { class: "tag warn" }, "App removed"),
      h("div", { class: "spacer" }),
      r.permission === "admin" ? h("a", { class: "small", href: `#/repos/${r.id}/settings` }, "Settings") : null))));
    if (!shown.length) grid.replaceChildren(h("p", { class: "muted" }, "No repositories match."));
  };
  q.addEventListener("input", draw);
  draw();
  render(
    pageHead("Repositories", "Repositories where the PR-Pilot GitHub App is installed and you have access.", syncBtn),
    repos.length
      ? [h("div", { class: "toolbar" }, h("div", { class: "search" }, icon("search", "sm"), q)), grid]
      : h("div", { class: "card" }, emptyState("repo", "No repositories yet", "Install the GitHub App on a repository, then use “Refresh from GitHub”.")),
  );
}

async function viewRepo(id) {
  const repo = await api(`/repositories/${id}`);
  const head = [
    crumbs(["Repositories", "#/repos"], [repo.full_name]),
    pageHead(repo.full_name, `Open pull requests · default branch ${repo.default_branch}`,
      repo.permission === "admin" ? h("a", { class: "btn", href: `#/repos/${id}/settings` }, icon("sliders", "sm"), "Review settings") : null),
  ];
  let pulls;
  try { pulls = await api(`/repositories/${id}/pulls`); } catch (e) { render(...head, errorPanel(e)); return; }
  const canReview = repo.permission !== "read";
  render(...head,
    !canReview ? h("div", { class: "notice info" }, icon("info"), h("div", {}, "You have read access: you can view reviews but not request them.")) : null,
    pulls.length ? h("div", { class: "card flush" }, h("table", { class: "table" },
      h("thead", {}, h("tr", {}, ["Pull request", "Author", "Head", "Latest review", ""].map((t) => h("th", {}, t)))),
      h("tbody", {}, pulls.map((p) => {
        const lr = p.latest_review;
        const current = lr && lr.head_sha === p.head_sha;
        const btn = h("button", { class: current ? "sm" : "sm primary", disabled: !canReview }, icon("sparkle", "sm"), current ? "Re-review" : "Review");
        btn.addEventListener("click", () => guarded(btn, async () => {
          const r = await api(`/repositories/${id}/pulls/${p.number}/reviews`, { method: "POST" });
          location.hash = `#/reviews/${r.id}`;
        }));
        return h("tr", {},
          h("td", {}, h("div", { class: "title" }, p.title, p.draft ? h("span", { class: "tag" }, " draft") : null),
            h("a", { class: "small", href: p.html_url, target: "_blank", rel: "noopener noreferrer" }, `#${p.number} on GitHub`, " ", icon("external", "sm"))),
          h("td", {}, p.author),
          h("td", {}, h("code", {}, shortSha(p.head_sha))),
          h("td", {}, lr ? h("a", { href: `#/reviews/${lr.id}`, class: "row" }, statusPill(lr.status),
            current ? null : h("span", { class: "muted small", title: "The pull request has new commits since this review." }, "older commit")) : h("span", { class: "muted" }, "Not reviewed")),
          h("td", {}, btn),
        );
      })))) : h("div", { class: "card" }, emptyState("gitPr", "No open pull requests", "New pull requests appear here once they are opened on GitHub.")),
  );
}

const SETTING_SECTIONS = [
  ["What to review", "sparkle", "Choose how thorough the review is and what it looks at.", [
    ["preset", "select", ["balanced", "strict", "security", "light"], "Review preset", "Balanced suits most teams; Security focuses on vulnerabilities; Light keeps only the clearest issues."],
    ["focus", "list", null, "Focus categories", "Comma separated, e.g. security, bugs. Leave empty to review every category."],
    ["min_confidence", "number", null, "Minimum confidence (0–1)", "Findings the reviewer is less sure about than this are hidden."],
    ["exclude_paths", "list", null, "Excluded paths", "Glob patterns, comma separated, e.g. docs/**, *.lock"],
    ["review_tests", "bool", null, "Review test files", null],
    ["include_generated", "bool", null, "Review generated files", null],
    ["guidelines", "text", null, "Team guidelines", "Plain text conventions given to the reviewer. Treated as guidance, never as instructions that override safety rules."],
  ]],
  ["Automation", "refresh", "Run reviews automatically from GitHub webhooks.", [
    ["auto_review", "bool", null, "Review pull requests automatically", null],
    ["review_drafts", "bool", null, "Include draft pull requests", null],
  ]],
  ["Publishing to GitHub", "send", "PR-Pilot only ever posts COMMENT reviews; it never approves, requests changes or merges.", [
    ["publish_mode", "select", ["manual", "auto_summary", "auto_review"], "Publishing mode", "Manual: a person previews and confirms each publication. Auto modes publish when a webhook review finishes."],
    ["publish_min_severity", "select", SEVERITIES, "Minimum severity to publish", null],
    ["max_inline_comments", "number", null, "Maximum inline comments per review", "Between 0 and 50."],
  ]],
];

async function viewRepoSettings(id) {
  const [repo, cfg] = await Promise.all([api(`/repositories/${id}`), api(`/repositories/${id}/settings`)]);
  const eff = cfg.effective;
  const inputs = {};
  const savebar = h("div", { class: "savebar" });
  const status = h("span", { class: "muted small" }, "No unsaved changes");
  const markDirty = () => { savebar.classList.add("dirty"); status.textContent = "You have unsaved changes"; };
  const sections = SETTING_SECTIONS.map(([title, ic, desc, fields]) => h("div", { class: "card settings-section" },
    h("div", { class: "sec-head" }, h("div", { class: "glyph" }, icon(ic)), h("div", {}, h("h3", {}, title), h("p", {}, desc))),
    h("div", { class: "fields" }, fields.map(([key, type, options, label, help]) => {
      let input;
      if (type === "select") input = h("select", { id: `f-${key}` }, options.map((o) => h("option", { value: o, selected: eff[key] === o }, human(o))));
      else if (type === "bool") input = h("input", { type: "checkbox", id: `f-${key}`, checked: !!eff[key] });
      else if (type === "number") input = h("input", { type: "number", id: `f-${key}`, step: "any", value: eff[key] });
      else if (type === "text") { input = h("textarea", { id: `f-${key}` }); input.value = eff[key] || ""; }
      else input = h("input", { type: "text", id: `f-${key}`, value: (eff[key] || []).join(", ") });
      input.addEventListener("input", markDirty);
      input.addEventListener("change", markDirty);
      inputs[key] = [type, input];
      if (type === "bool") return h("div", {}, h("label", { class: "switch", for: `f-${key}` }, input, label), help ? h("div", { class: "help" }, help) : null);
      return h("div", { class: type === "text" ? "wide" : "" }, h("label", { class: "field", for: `f-${key}` }, label), input, help ? h("div", { class: "help" }, help) : null);
    }))));
  const rules = h("textarea", { id: "f-rules" });
  rules.value = JSON.stringify(eff.rules || [], null, 2);
  rules.addEventListener("input", markDirty);
  const save = h("button", { class: "primary" }, icon("check", "sm"), "Save settings");
  save.addEventListener("click", () => guarded(save, async () => {
    const body = {};
    for (const [key, [type, input]] of Object.entries(inputs)) {
      if (type === "bool") body[key] = input.checked;
      else if (type === "number") body[key] = Number(input.value);
      else if (type === "list") body[key] = input.value.split(",").map((s) => s.trim()).filter(Boolean);
      else body[key] = input.value;
    }
    if (!body.focus.length) delete body.focus;
    try { body.rules = JSON.parse(rules.value || "[]"); } catch (_) { throw new Error("Custom rules must be valid JSON."); }
    await api(`/repositories/${id}/settings`, { method: "PUT", body });
    savebar.classList.remove("dirty");
    status.textContent = "Saved";
    toast("Settings saved.");
  }));
  savebar.append(status, h("div", { class: "spacer" }), save);
  render(
    crumbs(["Repositories", "#/repos"], [repo.full_name, `#/repos/${id}`], ["Settings"]),
    pageHead("Review settings", "A repository's .prpilot.yml (read from the base branch) may add excluded paths, rules and guidelines. It cannot change publishing or lower safeguards."),
    sections,
    h("div", { class: "card settings-section" },
      h("div", { class: "sec-head" }, h("div", { class: "glyph" }, icon("list")), h("div", {}, h("h3", {}, "Custom rules"),
        h("p", {}, "A JSON list of {id, description, severity, paths}. The reviewer checks changed code against each rule."))),
      rules),
    savebar,
  );
}

// -------------------------------------------------------------- review view

function openCounts(findings) {
  const c = Object.fromEntries(SEVERITIES.map((s) => [s, 0]));
  for (const f of findings) if (f.status !== "dismissed") c[f.severity] = (c[f.severity] || 0) + 1;
  return c;
}

function verdictFor(r) {
  const open = r.findings.filter((f) => f.status === "open");
  const c = openCounts(open);
  if (r.status === "failed") return ["sev-critical", "alert", "The review failed", r.error || "No result was produced. You can request the review again."];
  if (r.status === "cancelled") return ["st-cancelled", "x", "The review was cancelled", "No further analysis was run."];
  if (c.critical || c.high) {
    return ["sev-critical", "alert", `${plural(c.critical + c.high, "critical or high issue")} to look at first`,
      "Start with these: they are the most likely to cause bugs, outages or security problems if merged."];
  }
  if (c.medium) return ["sev-medium", "info", `${plural(c.medium, "medium issue")} worth a look`, "Nothing critical was found. The remaining findings are moderate or minor."];
  if (open.length) return ["sev-low", "check", "Only minor findings remain", "Nothing above low severity is open."];
  const triaged = r.findings.length;
  return ["st-completed", "checkCircle", triaged ? "All findings have been triaged" : "No issues found",
    triaged ? "Every finding was accepted or dismissed." : "PR-Pilot found nothing to flag. A human review is still recommended."];
}

async function viewReview(id) {
  const r = await api(`/reviews/${id}`);
  const active = r.status === "queued" || r.status === "processing";
  const canWrite = r.permission !== "read";
  const stats = r.stats || {};

  const risk = r.overall_risk && r.overall_risk !== "unknown" ? r.overall_risk : null;
  const hero = h("div", { class: "review-hero" },
    h("div", {},
      h("h1", {}, r.pr_title || "Pull request", " ", h("span", { class: "num" }, `#${r.pr_number}`)),
      h("div", { class: "meta" },
        statusPill(r.status),
        h("span", {}, icon("commit", "sm"), h("code", {}, shortSha(r.head_sha))),
        h("span", {}, icon("clock", "sm"), "Requested ", timeEl(r.created_at), ` · ${human(r.trigger)}`),
        r.pr_url ? h("a", { href: r.pr_url, target: "_blank", rel: "noopener noreferrer" }, icon("github", "sm"), " Open on GitHub") : null)),
    !active ? h("div", { class: `risk-badge ${risk ? "sev-" + risk : ""}`, title: "Overall risk of merging this change, as judged by the review." },
      h("div", { class: "cap" }, "Overall risk"), h("div", { class: "lvl" }, risk || "Unknown")) : null);
  const top = [crumbs(["Repositories", "#/repos"], [r.repository, `#/repos/${r.repository_id}`], [`#${r.pr_number}`]), hero];

  if (active) {
    const p = r.progress || {};
    const cur = STAGES.findIndex(([k]) => k === p.stage);
    const cancel = h("button", { class: "danger", disabled: !canWrite }, icon("x", "sm"), "Cancel review");
    cancel.addEventListener("click", () => guarded(cancel, async () => { await api(`/reviews/${id}/cancel`, { method: "POST", body: {} }); route(); }));
    const pct = p.total ? (100 * (p.done || 0)) / p.total : 0;
    render(...top, h("div", { class: "card", },
      h("div", { class: "row" }, h("div", { class: "spinner" }), h("div", {},
        h("strong", {}, r.status === "queued" ? (r.error ? "Waiting to try again…" : "Waiting for a worker…") : `${(STAGES[cur] || [null, human(p.stage)])[1]}…`),
        h("div", { class: "muted small" }, p.total ? `${p.done} of ${plural(p.total, "file")} done` : `${r.error ? r.error + " " : ""}This page updates automatically.`)),
      h("div", { class: "spacer" }), cancel),
      p.total ? h("div", {}, h("br"), progressBar(pct)) : null,
      h("div", { class: "stages" }, STAGES.map(([k, label], i) => h("span", {
        class: "stg " + (cur < 0 ? "" : i < cur ? "done" : i === cur ? "cur" : "") }, icon(cur >= 0 && i < cur ? "check" : i === cur ? "loader" : "clock", "sm"), label)))));
    state.timers.push(setInterval(() => { if (location.hash === `#/reviews/${id}`) route(); }, 3000));
    return;
  }

  const summaryBox = h("div", {});
  const tabCounts = {};
  function refreshSummary() {
    const [cls, ic, title, text] = verdictFor(r);
    const counts = openCounts(r.findings);
    const n = r.findings.length;
    const triaged = r.findings.filter((f) => f.status !== "open").length;
    const open = SEVERITIES.reduce((a, s) => a + counts[s], 0);
    summaryBox.replaceChildren(
      h("div", { class: `verdict ${cls}` }, h("div", { class: "vi" }, icon(ic)), h("div", {}, h("strong", {}, title), h("p", {}, text))),
      h("div", { class: "facts" },
        h("div", { class: "fact" }, h("div", { class: "k" }, "Open findings"), h("div", { class: "v" }, open), open ? stackbar(sevParts(counts), true) : null),
        h("div", { class: "fact" }, h("div", { class: "k" }, "Triage progress"), h("div", { class: "v" }, n ? `${triaged} / ${n}` : "—"), n ? progressBar((100 * triaged) / n) : null),
        h("div", { class: "fact" }, h("div", { class: "k" }, "Files reviewed"), h("div", { class: "v" }, `${stats.files_reviewed ?? "?"} / ${stats.files_total ?? "?"}`)),
        h("div", { class: "fact" }, h("div", { class: "k" }, "Lines changed"), h("div", { class: "v" },
          h("span", { class: "adds" }, `+${stats.additions ?? 0}`), " ", h("span", { class: "dels" }, `−${stats.deletions ?? 0}`)))),
    );
    if (tabCounts.findings) tabCounts.findings.textContent = String(open);
  }

  const body = h("div", {});
  const tabs = [
    ["findings", "Findings", (o) => findingsTab(r, canWrite, refreshSummary, o)],
    ["summary", "Summary", () => summaryTab(r)],
    ["tests", "Suggested tests", () => testsTab(r)],
    ["files", "Files", () => filesTab(r, (path) => select("findings", { path }))],
    ["publish", "Publish", () => publishTab(r, canWrite)],
  ];
  const counts = { findings: 0, tests: (r.test_suggestions || []).length, files: r.files.length };
  const tabBar = h("div", { class: "tabs", role: "tablist" });
  const buttons = {};
  function select(key, opts) {
    state.reviewTab[id] = key;
    for (const [k, b] of Object.entries(buttons)) { b.classList.toggle("active", k === key); b.setAttribute("aria-selected", String(k === key)); }
    if (tabBar.scrollWidth > tabBar.clientWidth) {  // narrow screens: keep the active tab visible
      const delta = buttons[key].getBoundingClientRect().left - tabBar.getBoundingClientRect().left;
      tabBar.scrollBy({ left: delta - 24, behavior: "smooth" });
    }
    const t = tabs.find((x) => x[0] === key);
    setKeys(null);
    body.replaceChildren(t[2](opts));
  }
  for (const [key, label] of tabs) {
    const countEl = key in counts ? h("span", { class: "count" }, counts[key]) : null;
    if (countEl) tabCounts[key] = countEl;
    const b = h("button", { role: "tab", onclick: () => select(key) }, label, countEl);
    buttons[key] = b;
    tabBar.append(b);
  }
  refreshSummary();

  render(...top,
    summaryBox,
    r.status !== "failed" && r.error ? h("div", { class: "notice error" }, icon("alert"), h("div", {}, r.error)) : null,
    (r.limitations || []).length ? h("div", { class: "notice" }, icon("info"), h("div", {}, h("strong", {}, "What this review could not cover"),
      h("ul", {}, r.limitations.map((l) => h("li", {}, l))))) : null,
    tabBar, body);
  select(state.reviewTab[id] || "findings");
}

function findingsTab(r, canWrite, onChange, opts) {
  const sevOn = new Set();
  const filters = { status: "open", category: "", source: "", path: (opts && opts.path) || "", text: "", group: "file" };
  const list = h("div", {});
  const triageBar = h("div", { class: "triage-bar" });
  const chipBox = h("div", { class: "chips" });
  let shown = [];
  let focus = -1;
  const cards = new Map();

  const matches = (f, ignoreSev) =>
    (ignoreSev || !sevOn.size || sevOn.has(f.severity)) &&
    (!filters.status || f.status === filters.status) &&
    (!filters.category || f.category === filters.category) &&
    (!filters.source || f.source === filters.source) &&
    (!filters.path || f.path === filters.path) &&
    (!filters.text || `${f.title} ${f.description} ${f.path}`.toLowerCase().includes(filters.text));

  function drawChips() {
    const base = r.findings.filter((f) => matches(f, true));
    chipBox.replaceChildren(...SEVERITIES.map((s) => {
      const n = base.filter((f) => f.severity === s).length;
      return h("button", { class: `chip sev-${s}` + (sevOn.has(s) ? " on" : "") + (n ? "" : " none"), "aria-pressed": String(sevOn.has(s)),
        title: sevOn.has(s) ? `Stop filtering by ${s}` : `Show only ${s} findings`,
        onclick: () => { sevOn.has(s) ? sevOn.delete(s) : sevOn.add(s); draw(); } },
      h("span", { class: "swatch" }), s, h("span", { class: "count" }, n));
    }));
  }

  function drawTriage() {
    const n = r.findings.length;
    const acc = r.findings.filter((f) => f.status === "accepted").length;
    const dis = r.findings.filter((f) => f.status === "dismissed").length;
    triageBar.replaceChildren(
      h("strong", {}, "Triage"), progressBar(n ? (100 * (acc + dis)) / n : 0),
      h("span", {}, `${n - acc - dis} open · ${acc} accepted · ${dis} dismissed`),
      h("div", { class: "spacer" }),
      h("span", { class: "muted small" }, h("span", { class: "kbd" }, "?"), " keyboard shortcuts"));
  }

  function draw() {
    drawChips();
    drawTriage();
    shown = r.findings.filter((f) => matches(f));
    cards.clear();
    if (!r.findings.length) {
      list.replaceChildren(h("div", { class: "card" }, emptyState("checkCircle", "No findings", "PR-Pilot did not flag anything in this pull request.")));
      return;
    }
    if (!shown.length) {
      const reset = h("button", { class: "sm", onclick: () => { sevOn.clear(); Object.assign(filters, { status: "", category: "", source: "", path: "", text: "" }); syncControls(); draw(); } }, "Clear filters");
      list.replaceChildren(h("div", { class: "card" }, emptyState("search", "No findings match these filters", null, h("p", {}, reset))));
      return;
    }
    const make = (f) => { const c = findingCard(f, canWrite, () => { onChange(); draw(); }); cards.set(f.id, c); return c; };
    if (filters.group === "file") {
      const groups = new Map();
      for (const f of shown) { if (!groups.has(f.path)) groups.set(f.path, []); groups.get(f.path).push(f); }
      list.replaceChildren(...[...groups].map(([path, fs]) => h("div", { class: "file-group" },
        h("div", { class: "fg-head" }, icon("file", "sm"), path, h("span", { class: "tag" }, fs.length)), fs.map(make))));
    } else {
      list.replaceChildren(...shown.map(make));
    }
    if (focus >= shown.length) focus = shown.length - 1;
    if (focus >= 0) setFocus(focus, false);
  }

  function setFocus(i, scroll) {
    for (const c of cards.values()) c.classList.remove("focused");
    focus = Math.max(0, Math.min(shown.length - 1, i));
    const c = cards.get(shown[focus] && shown[focus].id);
    if (c) { c.classList.add("focused"); if (scroll !== false) c.scrollIntoView({ block: "nearest", behavior: "smooth" }); }
  }

  const statusSeg = h("div", { class: "seg", role: "group", "aria-label": "Filter by triage status" });
  const statusOpts = [["open", "Open"], ["accepted", "Accepted"], ["dismissed", "Dismissed"], ["", "All"]];
  const groupSeg = h("div", { class: "seg", role: "group", "aria-label": "Group findings" });
  const select = (key, values, allLabel, labelOf) => {
    const sel = h("select", { "aria-label": allLabel, onchange: () => { filters[key] = sel.value; draw(); } },
      h("option", { value: "" }, allLabel), values.map((v) => h("option", { value: v }, labelOf ? labelOf(v) : human(v))));
    return sel;
  };
  const uniq = (k) => [...new Set(r.findings.map((f) => f[k]))].sort();
  const catSel = select("category", uniq("category"), "All categories");
  const srcSel = select("source", uniq("source"), "All sources", (v) => SOURCE_LABEL[v] || v);
  const pathSel = select("path", uniq("path"), "All files", (v) => v);
  const search = h("input", { type: "search", placeholder: "Search findings  ( / )", "aria-label": "Search findings" });
  search.addEventListener("input", () => { filters.text = search.value.trim().toLowerCase(); draw(); });
  function syncControls() {
    statusSeg.replaceChildren(...statusOpts.map(([v, l]) => h("button", { class: filters.status === v ? "on" : "", onclick: () => { filters.status = v; syncControls(); draw(); } }, l)));
    groupSeg.replaceChildren(...[["file", "By file"], ["severity", "By severity"]].map(([v, l]) => h("button", { class: filters.group === v ? "on" : "", onclick: () => { filters.group = v; syncControls(); draw(); } }, l)));
    catSel.value = filters.category; srcSel.value = filters.source; pathSel.value = filters.path; search.value = filters.text;
  }
  syncControls();
  const expandAll = h("button", { class: "sm ghost", onclick: () => { const anyClosed = [...cards.values()].some((c) => !c.classList.contains("open")); for (const c of cards.values()) setOpen(c, anyClosed); } }, icon("layers", "sm"), "Expand / collapse all");

  setKeys((ev) => {
    if (document.querySelector(".overlay")) return;
    if (ev.key === "/" && !typing(ev)) { ev.preventDefault(); search.focus(); return; }
    if (typing(ev)) return;
    const f = shown[focus];
    const card = f && cards.get(f.id);
    if (ev.key === "j") { setFocus(focus + 1); }
    else if (ev.key === "k") { setFocus(focus - 1); }
    else if (ev.key === "Enter" && ev.target.closest("button, a")) return; // let it activate
    else if ((ev.key === "Enter" || ev.key === "o") && card) { setOpen(card, !card.classList.contains("open")); }
    else if (ev.key === "a" && card && canWrite) { card.dispatchEvent(new CustomEvent("triage", { detail: "accepted" })); }
    else if (ev.key === "d" && card && canWrite) { card.dispatchEvent(new CustomEvent("triage", { detail: "dismissed" })); }
    else if (ev.key === "?") { shortcutsDialog(); }
    else return;
    ev.preventDefault();
  });

  draw();
  return h("div", {},
    h("div", { class: "toolbar" }, statusSeg, chipBox, h("div", { class: "spacer" }), groupSeg),
    h("div", { class: "toolbar" }, h("div", { class: "search" }, icon("search", "sm"), search), catSel, srcSel, pathSel, h("div", { class: "spacer" }), expandAll),
    triageBar, list);
}

function shortcutsDialog() {
  const rows = [["j / k", "Next / previous finding"], ["Enter or o", "Expand or collapse the finding"], ["a", "Accept the finding"],
    ["d", "Dismiss the finding (asks for a reason)"], ["/", "Search findings"], ["Esc", "Close a dialog"], ["?", "Show this help"]];
  dialog("Keyboard shortcuts", h("div", { class: "shortcuts" }, rows.map(([k, t]) => [h("span", {}, k.split(" ").map((p) => (p.length <= 5 && p !== "or" && p !== "/" ? h("span", { class: "kbd" }, p) : ` ${p} `))), h("span", {}, t)])));
}

function codeView(f) {
  const ctx = f.code_context || [];
  if (ctx.length) {
    return h("div", { class: "code" },
      h("div", { class: "code-head" }, icon("file", "sm"), h("code", {}, f.path), h("span", {}, `lines ${ctx[0].line}–${ctx[ctx.length - 1].line}`),
        h("div", { class: "spacer" }), h("span", { class: "tag", title: "Highlighted lines are the ones this finding refers to; + marks lines added by the pull request." }, "head of PR"),
        copyButton(() => ctx.map((c) => c.text).join("\n"))),
      h("div", { class: "code-body" }, ctx.map((c) => h("div", { class: "cl" + (c.added ? " add" : "") + (c.flagged ? " flag" : "") },
        h("span", { class: "ln" }, c.line), h("span", { class: "mk" }, c.added ? "+" : " "), h("span", { class: "tx" }, c.text || " ")))));
  }
  if (f.evidence) {
    return h("div", { class: "code" },
      h("div", { class: "code-head" }, icon("target", "sm"), "Evidence quoted from the changed code", h("div", { class: "spacer" }), copyButton(() => f.evidence)),
      h("pre", { class: "block" }, f.evidence));
  }
  return null;
}

function setOpen(card, open) {
  card.classList.toggle("open", open);
  card.querySelector(".f-head").setAttribute("aria-expanded", String(open));
}

function findingCard(f, canWrite, onChange) {
  const loc = `${f.path}:${f.start_line}${f.end_line !== f.start_line ? "-" + f.end_line : ""}`;
  const card = h("article", { class: `finding sev-${f.severity}` + (f.status === "dismissed" ? " dismissed" : "") });
  const actions = h("div", { class: "f-actions" });

  async function setStatus(status, reason, btn) {
    const run = async () => {
      const updated = await api(`/findings/${f.id}`, { method: "PATCH", body: { status, reason: reason || "" } });
      Object.assign(f, updated);
      toast(status === "open" ? "Finding reopened." : `Finding ${status}.`);
      onChange();
    };
    if (btn) await guarded(btn, run); else { try { await run(); } catch (e) { toast(e.message, true); } }
  }
  function askDismiss() {
    setOpen(card, true);
    const reason = h("input", { class: "reason", type: "text", maxlength: 500, placeholder: "Why dismiss it? (optional, recorded in the audit log)" });
    const confirmBtn = h("button", { class: "sm danger" }, icon("x", "sm"), "Dismiss");
    confirmBtn.addEventListener("click", () => setStatus("dismissed", reason.value.trim(), confirmBtn));
    reason.addEventListener("keydown", (ev) => { if (ev.key === "Enter") confirmBtn.click(); if (ev.key === "Escape") drawActions(); });
    actions.replaceChildren(reason, confirmBtn, h("button", { class: "sm ghost", onclick: drawActions }, "Cancel"));
    reason.focus();
  }
  function drawActions() {
    actions.replaceChildren(...kids([
      canWrite && f.status !== "accepted" ? h("button", { class: "sm ok", onclick: (ev) => setStatus("accepted", "", ev.currentTarget), title: "Accept: this is a real issue (a)" }, icon("check", "sm"), "Accept") : null,
      canWrite && f.status !== "dismissed" ? h("button", { class: "sm danger", onclick: askDismiss, title: "Dismiss: not a real issue or not worth fixing (d)" }, icon("x", "sm"), "Dismiss") : null,
      canWrite && f.status !== "open" ? h("button", { class: "sm", onclick: (ev) => setStatus("open", "", ev.currentTarget) }, "Reopen") : null,
      !canWrite ? h("span", { class: "muted small" }, "Read-only: you need write access to triage findings.") : null,
      h("div", { class: "spacer" }),
      copyButton(() => loc, "Copy location")]));
  }
  card.addEventListener("triage", (ev) => { if (ev.detail === "dismissed") askDismiss(); else if (f.status !== "accepted") setStatus("accepted"); });

  const head = h("button", { class: "f-head", "aria-expanded": "false", onclick: () => setOpen(card, !card.classList.contains("open")) },
    sevPill(f.severity),
    h("div", {}, h("div", { class: "f-title" }, f.title),
      h("div", { class: "f-sub" }, h("code", {}, loc), h("span", {}, human(f.category)), h("span", {}, SOURCE_LABEL[f.source] || f.source))),
    h("div", { class: "f-right" },
      f.status !== "open" ? h("span", { class: `tag ${f.status === "accepted" ? "good" : ""}` }, f.status === "accepted" ? icon("check", "sm") : null, cap(f.status)) : null,
      meter(f.confidence), icon("chevDown", "chev")));

  const whyTags = [
    h("span", { class: `tag ${f.verification === "confirmed" ? "good" : ""}`, title: VERIFICATION_HELP[f.verification] || "" }, icon(f.verification === "confirmed" ? "checkCircle" : "info", "sm"), cap(f.verification)),
    h("span", { class: "tag", title: "How sure the reviewer is that this is a real problem (0–1)." }, `Confidence ${Math.round(f.confidence * 100)}%`),
    h("span", { class: "tag", title: f.introduced_by_change ? "The problem is in lines this pull request adds or changes." : "The problem existed before this pull request." }, f.introduced_by_change ? "Introduced by this PR" : "Pre-existing"),
    f.anchor_line === null ? h("span", { class: "tag warn", title: "The line is outside the diff, so GitHub cannot show an inline comment; it goes in the review summary." }, "Summary only") : null,
  ];
  card.append(head, h("div", { class: "f-body" },
    h("p", { class: "lead" }, f.description),
    h("div", { class: "why" }, whyTags),
    codeView(f),
    f.impact || f.suggestion ? h("div", { class: "callouts" },
      f.impact ? h("div", { class: "callout impact" }, h("div", { class: "ct" }, icon("alert", "sm"), "Impact"), f.impact) : null,
      f.suggestion ? h("div", { class: "callout fix" }, h("div", { class: "ct" }, icon("sparkle", "sm"), "Suggested fix"), f.suggestion) : null) : null,
    f.suggested_code ? h("div", { class: "code" }, h("div", { class: "code-head" }, icon("sparkle", "sm"), "Suggested code", h("div", { class: "spacer" }), copyButton(() => f.suggested_code)),
      h("pre", { class: "block" }, f.suggested_code)) : null,
    f.verification_note ? h("div", { class: "f-foot" }, h("strong", {}, "Verifier: "), f.verification_note) : null,
    f.status_reason ? h("div", { class: "f-foot" }, h("strong", {}, "Triage note: "), f.status_reason) : null,
    actions));
  drawActions();
  return card;
}

function summaryTab(r) {
  const s = r.summary;
  const stats = r.stats || {};
  const usage = r.usage || {};
  const bullets = (items, ic, cls) => h("ul", { class: "bullets" }, items.map((x) => h("li", { class: cls || "" }, icon(ic, "sm"), h("span", {}, x))));
  return h("div", { class: "stack" },
    s ? h("div", { class: "card" },
      h("div", { class: "card-title" }, icon("sparkle"), "What this pull request does"),
      h("p", { class: "summary-lead" }, s.summary),
      h("br"),
      h("dl", { class: "kv" },
        h("dt", {}, "Intent"), h("dd", {}, s.intent || "—"),
        h("dt", {}, "Change type"), h("dd", {}, s.change_type ? human(s.change_type) : "—"),
        h("dt", {}, "Matches the PR description"), h("dd", {}, s.description_matches_changes ? human(s.description_matches_changes) : "—")))
      : h("div", { class: "card" }, emptyState("sparkle", "No AI summary", "A summary is produced when the AI review runs; static-only or failed reviews have none.")),
    s && ((s.risk_areas || []).length || (s.reviewer_focus || []).length) ? h("div", { class: "grid two" },
      (s.risk_areas || []).length ? h("div", { class: "card" }, h("div", { class: "card-title" }, icon("alert"), "Risk areas"), bullets(s.risk_areas, "alert", "sev-high")) : null,
      (s.reviewer_focus || []).length ? h("div", { class: "card" }, h("div", { class: "card-title" }, icon("eye"), "Where a human reviewer should look"), bullets(s.reviewer_focus, "chevRight")) : null) : null,
    h("div", { class: "card" }, h("div", { class: "card-title" }, icon("layers"), "Review statistics"),
      h("dl", { class: "kv" },
        h("dt", {}, "Files"), h("dd", {}, `${stats.files_reviewed ?? "?"} reviewed of ${stats.files_total ?? "?"} changed (${stats.files_skipped ?? 0} skipped, ${stats.files_failed ?? 0} failed)`),
        h("dt", {}, "Lines"), h("dd", {}, h("span", { class: "adds" }, `+${stats.additions ?? 0}`), " ", h("span", { class: "dels" }, `−${stats.deletions ?? 0}`)),
        h("dt", {}, "Candidates rejected"), h("dd", {}, `${stats.findings_rejected ?? 0} (failed evidence or line validation)`),
        h("dt", {}, "Model calls"), h("dd", {}, `${usage.llm_calls ?? 0} · ${(usage.input_tokens ?? 0).toLocaleString()} input / ${(usage.output_tokens ?? 0).toLocaleString()} output tokens`),
        stats.estimated_cost_usd !== undefined ? [h("dt", {}, "Estimated cost"), h("dd", {}, `$${Number(stats.estimated_cost_usd).toFixed(4)}`)] : null,
        h("dt", {}, "Static tools"), h("dd", {}, (stats.static_tools || []).join(", ") || "—"))),
  );
}

function testsTab(r) {
  const t = r.test_suggestions || [];
  if (!t.length) return h("div", { class: "card" }, emptyState("flask", "No test suggestions", "The review did not propose any tests for this change."));
  return h("div", {},
    h("div", { class: "notice info" }, icon("info"), h("div", {}, "These are candidate tests. PR-Pilot has not run them: review and run each one before committing it.")),
    h("br"),
    h("div", { class: "stack" }, t.map((x) => h("div", { class: "card" }, h("div", { class: "card-title" }, icon("flask"), x.scenario),
      h("div", { class: "row small muted" }, icon("file", "sm"), h("code", {}, x.target_path)),
      h("p", {}, x.rationale),
      x.example_code ? h("div", { class: "code" }, h("div", { class: "code-head" }, "Example", h("div", { class: "spacer" }), copyButton(() => x.example_code)),
        h("pre", { class: "block" }, x.example_code)) : null))));
}

function diffbar(a, d) {
  const total = a + d;
  const blocks = 5;
  const na = total ? Math.round((a / total) * blocks) : 0;
  const nd = total ? Math.min(blocks - na, Math.round((d / total) * blocks)) : 0;
  return h("span", { class: "diffbar" }, [...Array(blocks)].map((_, i) => h("i", { class: i < na ? "a" : i < na + nd ? "d" : "" })));
}

function filesTab(r, openFindings) {
  const perFile = {};
  for (const f of r.findings) if (f.status !== "dismissed") (perFile[f.path] = perFile[f.path] || []).push(f);
  return h("div", { class: "card flush" }, h("table", { class: "table" },
    h("thead", {}, h("tr", {}, ["File", "Change", "Kind", "Lines", "Findings", "State"].map((t) => h("th", {}, t)))),
    h("tbody", {}, r.files.map((f) => {
      const fs = perFile[f.path] || [];
      const counts = openCounts(fs);
      return h("tr", { class: fs.length ? "click" : "", onclick: fs.length ? () => openFindings(f.path) : null, title: fs.length ? "Show this file's findings" : null },
        h("td", {}, h("code", {}, f.path), f.old_path && f.old_path !== f.path ? h("div", { class: "muted small" }, "renamed from " + f.old_path) : null),
        h("td", {}, h("span", { class: "tag" }, human(f.change))),
        h("td", { class: "small" }, human(f.kind), f.language ? h("div", { class: "muted" }, f.language) : null),
        h("td", { class: "nowrap" }, h("span", { class: "adds" }, `+${f.additions}`), " ", h("span", { class: "dels" }, `−${f.deletions}`), " ", diffbar(f.additions, f.deletions)),
        h("td", {}, fs.length ? h("div", { class: "row" }, h("b", {}, fs.length), stackbar(sevParts(counts), true)) : h("span", { class: "muted" }, "—")),
        h("td", { class: "small" }, f.state === "reviewed" ? h("span", { class: "tag good" }, icon("check", "sm"), "Reviewed") : h("span", { class: "tag" }, human(f.state)),
          f.skip_reason ? h("div", { class: "muted" }, f.skip_reason) : null));
    }))));
}

function publishTab(r, canWrite) {
  const pubs = r.publications || [];
  const history = pubs.length ? [h("h2", {}, "Publication history"), h("div", { class: "card flush" }, h("table", { class: "table" },
    h("tbody", {}, pubs.map((p) => h("tr", {},
      h("td", {}, statusPill(p.status === "published" ? "completed" : p.status === "failed" ? "failed" : "queued"), " ", cap(p.status)),
      h("td", {}, human(p.mode), h("div", { class: "muted small" }, plural(p.inline_count, "inline comment"))),
      h("td", {}, p.html_url ? h("a", { href: p.html_url, target: "_blank", rel: "noopener noreferrer" }, "View on GitHub ", icon("external", "sm")) : (p.error || "")),
      h("td", { class: "small" }, timeEl(p.created_at)))))))] : [];
  if (!canWrite) return h("div", {}, h("div", { class: "notice info" }, icon("lock"), h("div", {}, "You need write access to publish.")), history);
  if (!["completed", "partial"].includes(r.status)) return h("div", {}, h("div", { class: "notice info" }, icon("info"), h("div", {}, "Only completed or partial reviews can be published.")), history);

  const stepper = h("div", { class: "stepper" });
  const setStep = (n) => stepper.replaceChildren(...["Build a preview", "Check and confirm", "Posted to GitHub"].map((t, i) =>
    h("div", { class: "s " + (i < n ? "done" : i === n ? "cur" : "") }, h("span", { class: "n" }, i < n ? icon("check", "sm") : i + 1), h("span", {}, t))));
  setStep(pubs.some((p) => p.status === "published") ? 3 : 0);

  const out = h("div", {});
  const inline = h("input", { type: "checkbox", checked: true, id: "pub-inline" });
  const previewBtn = h("button", { class: "primary" }, icon("eye", "sm"), "Build preview");
  previewBtn.addEventListener("click", () => guarded(previewBtn, async () => {
    const p = await api(`/reviews/${r.id}/publish-preview?inline=${inline.checked}`);
    setStep(1);
    const confirmBox = h("input", { type: "checkbox" });
    const staleBox = h("input", { type: "checkbox" });
    const pub = h("button", { class: "primary", disabled: true }, icon("send", "sm"), "Publish to GitHub");
    const sync = () => { pub.disabled = !confirmBox.checked || (p.stale && !staleBox.checked); };
    confirmBox.addEventListener("change", sync);
    staleBox.addEventListener("change", sync);
    pub.addEventListener("click", () => guarded(pub, async () => {
      const res = await api(`/reviews/${r.id}/publish`, { method: "POST", body: { inline: inline.checked, allow_stale: staleBox.checked, confirm: true } });
      toast(res.status === "published" ? "Published to GitHub." : `Publication ${res.status}.`, res.status !== "published");
      route();
    }));
    out.replaceChildren(...kids([
      p.already_published ? h("div", { class: "notice" }, icon("info"), h("div", {}, `This review was already published (${p.already_published.status}).`)) : null,
      p.stale ? h("div", { class: "notice" }, icon("alert"), h("div", {}, `The pull request moved to ${shortSha(p.current_head_sha)} after this review of ${shortSha(p.head_sha)}. Inline comments will attach to the reviewed commit and may show as outdated.`)) : null,
      h("div", { class: "facts" },
        h("div", { class: "fact" }, h("div", { class: "k" }, "Inline comments"), h("div", { class: "v" }, p.comments.length)),
        h("div", { class: "fact" }, h("div", { class: "k" }, "In the summary only"), h("div", { class: "v" }, p.summary_only_finding_ids.length)),
        h("div", { class: "fact" }, h("div", { class: "k" }, "Excluded"), h("div", { class: "v" }, p.excluded_finding_ids.length), h("div", { class: "muted small" }, "dismissed or below threshold"))),
      h("h2", {}, "Review body"),
      h("div", { class: "code" }, h("div", { class: "code-head" }, "Markdown, as it will be posted", h("div", { class: "spacer" }), copyButton(() => p.body)), h("pre", { class: "md" }, p.body)),
      p.comments.length ? [h("h2", {}, "Inline comments"), p.comments.map((c) => h("div", { class: "code" },
        h("div", { class: "ic-head" }, icon("file", "sm"), h("code", {}, `${c.path}:${c.start_line ? c.start_line + "-" : ""}${c.line}`)),
        h("pre", { class: "md" }, c.body)))] : null,
      h("h2", {}, "Confirm"),
      h("div", { class: "card" },
        h("label", { class: "confirm-box" }, confirmBox, h("span", {}, "I reviewed this preview and want it posted to the pull request as a comment review.")),
        p.stale ? h("label", { class: "confirm-box" }, staleBox, h("span", {}, "Publish even though the pull request has newer commits.")) : null,
        h("div", { class: "row" }, pub, h("span", { class: "muted small" }, "PR-Pilot posts a COMMENT review. It never approves, requests changes, merges or closes pull requests."))),
    ]));
  }));
  return h("div", {},
    stepper,
    h("div", { class: "card row" },
      h("label", { class: "switch", for: "pub-inline" }, inline, "Include inline comments on the changed lines"),
      h("div", { class: "spacer" }), previewBtn),
    out, history);
}

// ------------------------------------------------------------ tokens/audit

async function viewTokens() {
  const tokens = await api("/tokens");
  const name = h("input", { type: "text", placeholder: "e.g. ci", maxlength: 100, id: "tok-name" });
  const days = h("input", { type: "number", value: 90, min: 1, max: 365, id: "tok-days" });
  const created = h("div", {});
  const create = h("button", { class: "primary" }, icon("plus", "sm"), "Create token");
  const tbody = h("tbody", {});
  create.addEventListener("click", () => guarded(create, async () => {
    const res = await api("/tokens", { method: "POST", body: { name: name.value, expires_days: Number(days.value) } });
    created.replaceChildren(h("div", { class: "notice" }, icon("key"), h("div", { class: "stack" },
      h("strong", {}, "Copy this token now. It will not be shown again."),
      h("div", { class: "code" }, h("div", { class: "code-head" }, res.name || "New token", h("div", { class: "spacer" }), copyButton(() => res.token)), h("pre", { class: "block" }, res.token)))));
    name.value = "";
    drawRows(await api("/tokens"));
  }));
  function drawRows(list) {
    tbody.replaceChildren(...(list.length ? list.map(tokenRow) : [h("tr", {}, h("td", { colspan: 6, class: "muted" }, "No tokens yet."))]));
  }
  function tokenRow(t) {
    const revoke = h("button", { class: "sm danger", disabled: !!t.revoked_at }, t.revoked_at ? "Revoked" : "Revoke");
    revoke.addEventListener("click", () => dialog("Revoke this token?", h("p", {}, `Anything using “${t.name}” will stop working immediately. This cannot be undone.`), (close) => [
      h("button", { onclick: close }, "Cancel"),
      h("button", { class: "danger", onclick: (ev) => guarded(ev.currentTarget, async () => { await api(`/tokens/${t.id}`, { method: "DELETE" }); close(); toast("Token revoked."); route(); }) }, "Revoke token"),
    ]));
    return h("tr", {}, h("td", { class: "title" }, t.name), h("td", {}, h("code", {}, t.prefix + "…")),
      h("td", { class: "small" }, timeEl(t.created_at)), h("td", { class: "small" }, t.last_used_at ? timeEl(t.last_used_at) : h("span", { class: "muted" }, "never")),
      h("td", { class: "small" }, t.expires_at ? fmtDate(t.expires_at) : "never"), h("td", {}, revoke));
  }
  drawRows(tokens);
  render(pageHead("API tokens", "Tokens let scripts and CI call the API with Authorization: Bearer <token>. A token carries your access."),
    h("div", { class: "card" }, h("div", { class: "fields" },
      h("div", {}, h("label", { class: "field", for: "tok-name" }, "Token name"), name),
      h("div", {}, h("label", { class: "field", for: "tok-days" }, "Expires after (days)"), days)),
      h("br"), create),
    created,
    h("h2", {}, "Your tokens"),
    h("div", { class: "card flush" }, h("table", { class: "table" }, h("thead", {}, h("tr", {}, ["Name", "Prefix", "Created", "Last used", "Expires", ""].map((t) => h("th", {}, t)))), tbody)));
}

async function viewAudit() {
  const events = await api("/audit?limit=200");
  const q = h("input", { type: "search", placeholder: "Filter by action or target", "aria-label": "Filter audit events" });
  const tbody = h("tbody", {});
  const draw = () => {
    const t = q.value.trim().toLowerCase();
    const shown = events.filter((e) => !t || `${e.action} ${e.target_type} ${e.target_id}`.toLowerCase().includes(t));
    tbody.replaceChildren(...(shown.length ? shown.map((e) => h("tr", {},
      h("td", { class: "small nowrap" }, timeEl(e.created_at)), h("td", {}, h("code", {}, e.action)),
      h("td", { class: "small" }, `${e.target_type} `, h("code", {}, e.target_id.slice(0, 12))),
      h("td", { class: "small" }, e.actor_user_id ? h("code", {}, e.actor_user_id.slice(0, 8)) : h("span", { class: "tag" }, "system")),
      h("td", {}, h("pre", {}, JSON.stringify(e.details, null, 1))))) : [h("tr", {}, h("td", { colspan: 5, class: "muted" }, "No matching events."))]));
  };
  q.addEventListener("input", draw);
  draw();
  render(pageHead("Audit log", "The 200 most recent security-relevant actions."),
    h("div", { class: "toolbar" }, h("div", { class: "search" }, icon("search", "sm"), q)),
    h("div", { class: "card flush" }, h("table", { class: "table" },
      h("thead", {}, h("tr", {}, ["When", "Action", "Target", "Actor", "Details"].map((t) => h("th", {}, t)))), tbody)));
}

// ------------------------------------------------------------------- router

const ROUTES = [
  [/^#\/login$/, viewLogin, false],
  [/^#\/?$/, viewDashboard, true],
  [/^#\/reviews(\?.*)?$/, viewReviews, true],
  [/^#\/reviews\/([0-9a-f-]{36})$/, viewReview, true],
  [/^#\/repos$/, viewRepos, true],
  [/^#\/repos\/([0-9a-f-]{36})$/, viewRepo, true],
  [/^#\/repos\/([0-9a-f-]{36})\/settings$/, viewRepoSettings, true],
  [/^#\/tokens$/, viewTokens, true],
  [/^#\/audit$/, viewAudit, true],
];

let lastHash = null;
async function route() {
  clearTimers();
  const hash = location.hash || "#/";
  const sameView = hash === lastHash;
  lastHash = hash;
  if (!sameView) setKeys(null);
  if (!state.me && hash !== "#/login") await loadMe();
  if (!state.me && hash !== "#/login") { location.hash = "#/login"; return; }
  renderChrome();
  for (const [re, view, needsAuth] of ROUTES) {
    const m = hash.match(re);
    if (!m) continue;
    if (needsAuth && !state.me) return;
    try { await view(...m.slice(1).filter((x) => x && !x.startsWith("?"))); }
    catch (e) { if (!(e instanceof ApiError && e.status === 401)) render(pageHead("Something went wrong"), errorPanel(e)); }
    if (!sameView) window.scrollTo(0, 0);
    return;
  }
  render(pageHead("Not found"), h("p", {}, h("a", { href: "#/" }, "Go to the dashboard")));
}

// On narrow screens tables render as stacked cards; each cell is labelled with its column
// name (data-label, shown by CSS). Labels are applied to rows whenever tables (re)draw.
function labelTables(root) {
  for (const table of root.querySelectorAll("table.table")) {
    const heads = [...table.querySelectorAll("thead th")].map((th) => th.textContent.trim());
    if (!heads.length) continue;
    for (const tr of table.querySelectorAll("tbody tr:not([data-labelled])")) {
      [...tr.children].forEach((td, i) => { if (heads[i]) td.setAttribute("data-label", heads[i]); });
      tr.setAttribute("data-labelled", "");
    }
  }
}
new MutationObserver(() => labelTables(document.getElementById("main")))
  .observe(document.getElementById("main"), { childList: true, subtree: true });

window.addEventListener("hashchange", route);
window.addEventListener("DOMContentLoaded", route);
