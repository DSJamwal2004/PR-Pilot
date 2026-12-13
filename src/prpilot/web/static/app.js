// PR-Pilot web client. No framework, no inline script/style (strict CSP).
// All server-provided text is inserted with textContent, never innerHTML.
"use strict";

const API = "/api/v1";
const SEVERITIES = ["critical", "high", "medium", "low", "info"];
const state = { me: null, csrf: null, timers: [] };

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
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

function toast(msg, isError) {
  const t = h("div", { class: "t" + (isError ? " error" : "") }, msg);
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

function fmtDate(s) {
  if (!s) return "—";
  const d = new Date(s.endsWith("Z") || s.includes("+") ? s : s + "Z");
  return d.toLocaleString();
}
const shortSha = (s) => (s || "").slice(0, 8);
const sevBadge = (s) => h("span", { class: `badge sev-${s}` }, s);
const statusBadge = (s) => h("span", { class: `badge st-${s}` }, s);
const riskBadge = (r) => (r ? h("span", { class: `badge sev-${r === "unknown" ? "info" : r}` }, `risk: ${r}`) : null);

function clearTimers() { state.timers.forEach(clearInterval); state.timers = []; }

// Children for replaceChildren(): nested arrays flattened, empty values dropped.
const kids = (nodes) => nodes.flat(Infinity).filter((n) => n !== null && n !== undefined && n !== false);

function render(...nodes) {
  const main = document.getElementById("main");
  main.replaceChildren(...kids(nodes));
  main.focus({ preventScroll: true });
}

function errorPanel(err) {
  return h("div", { class: "notice error" }, err.message || String(err));
}

async function guarded(btn, fn) {
  btn.disabled = true;
  try { await fn(); } catch (e) { toast(e.message, true); } finally { btn.disabled = false; }
}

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

function renderChrome() {
  const nav = document.getElementById("nav");
  const user = document.getElementById("user");
  nav.hidden = !state.me;
  document.getElementById("nav-audit").hidden = !(state.me && state.me.is_admin);
  user.replaceChildren();
  if (state.me) {
    if (state.me.avatar_url) user.append(h("img", { src: state.me.avatar_url, alt: "" }));
    user.append(h("span", {}, state.me.login + (state.me.is_admin ? " (admin)" : "")));
    user.append(h("button", { onclick: logout }, "Sign out"));
  }
  const hash = location.hash || "#/";
  for (const a of nav.querySelectorAll("a")) {
    const target = a.getAttribute("href");
    a.classList.toggle("active", target === "#/" ? hash === "#/" : hash.startsWith(target));
  }
}

async function logout() {
  try { await api("/auth/logout", { method: "POST" }); } catch (_) { /* ignore */ }
  state.me = null; state.csrf = null;
  location.hash = "#/login";
}

async function viewLogin() {
  let oauth = false;
  try { oauth = (await api("/auth/config", { allow401: true })).github_oauth_enabled; } catch (_) {}
  const tokenInput = h("input", { type: "password", placeholder: "prp_…", autocomplete: "off", size: 40 });
  const form = h("form", {
    onsubmit: async (ev) => {
      ev.preventDefault();
      try {
        const me = await api("/auth/token-login", { method: "POST", body: { token: tokenInput.value.trim() }, allow401: true });
        state.me = me.user; state.csrf = me.csrf_token;
        tokenInput.value = "";
        location.hash = "#/";
      } catch (e) { toast(e.message, true); }
    },
  },
    h("label", {}, "Sign in with an API token"),
    h("div", { class: "row" }, tokenInput, h("button", { class: "primary", type: "submit" }, "Sign in")),
    h("p", { class: "muted small" }, "Administrators can create a token with: prpilot create-admin --login <github-login>"),
  );
  render(h("div", { class: "login panel" },
    h("h1", {}, "PR-Pilot"),
    h("p", { class: "muted" }, "AI pull request review assistant. Reviews are advisory: PR-Pilot never approves, merges or closes pull requests."),
    oauth ? h("p", {}, h("a", { class: "btn primary", href: "/api/v1/auth/login" }, "Sign in with GitHub")) : h("p", { class: "muted small" }, "GitHub sign-in is not configured on this server."),
    form,
  ));
}

// ---------------------------------------------------------------- dashboard

async function viewDashboard() {
  const [stats, reviews] = await Promise.all([api("/dashboard"), api("/reviews?limit=15")]);
  const byStatus = stats.reviews_by_status || {};
  const bySev = stats.open_findings_by_severity || {};
  const total = Object.values(byStatus).reduce((a, b) => a + b, 0);
  render(
    h("h1", {}, "Dashboard"),
    h("p", { class: "muted" }, "Reviews and findings across repositories you can access."),
    h("div", { class: "grid" },
      stat("Reviews", total),
      stat("In progress", (byStatus.queued || 0) + (byStatus.processing || 0)),
      stat("Failed", byStatus.failed || 0),
      ...SEVERITIES.slice(0, 4).map((s) => stat(`Open ${s}`, bySev[s] || 0, `sev-${s}`)),
    ),
    h("h2", {}, "Recent reviews"),
    reviewTable(reviews),
  );
}

function stat(label, n, cls) {
  return h("div", { class: "stat" }, h("div", { class: "n " + (cls || "") }, n), h("div", { class: "l" }, label));
}

function reviewTable(reviews) {
  if (!reviews.length) return h("p", { class: "muted" }, "No reviews yet. Open a repository and request a review of a pull request.");
  return h("table", {},
    h("thead", {}, h("tr", {}, ["Pull request", "Status", "Risk", "Findings", "Commit", "Requested"].map((t) => h("th", {}, t)))),
    h("tbody", {}, reviews.map((r) => h("tr", {},
      h("td", {}, h("a", { href: `#/reviews/${r.id}` }, `${r.repository} #${r.pr_number}`), h("div", { class: "muted small" }, r.pr_title)),
      h("td", {}, statusBadge(r.status)),
      h("td", {}, r.overall_risk ? sevBadge(r.overall_risk === "unknown" ? "info" : r.overall_risk) : "—"),
      h("td", {}, SEVERITIES.filter((s) => r.finding_counts[s]).map((s) => h("span", { class: `sev-${s} small` }, `${r.finding_counts[s]} ${s} `))),
      h("td", {}, h("code", {}, shortSha(r.head_sha))),
      h("td", { class: "small" }, fmtDate(r.created_at), h("div", { class: "muted" }, r.trigger)),
    ))),
  );
}

async function viewReviews() {
  const status = new URLSearchParams(location.hash.split("?")[1] || "").get("status") || "";
  const reviews = await api("/reviews?limit=100" + (status ? `&status=${encodeURIComponent(status)}` : ""));
  const sel = h("select", { onchange: () => { location.hash = "#/reviews" + (sel.value ? `?status=${sel.value}` : ""); } },
    ["", "queued", "processing", "completed", "partial", "failed", "cancelled"].map((s) => h("option", { value: s, selected: s === status }, s || "All statuses")));
  render(h("h1", {}, "Reviews"), h("div", { class: "filters" }, sel), reviewTable(reviews));
}

// ------------------------------------------------------------- repositories

async function viewRepos() {
  const repos = await api("/repositories");
  const syncBtn = h("button", {}, "Refresh from GitHub");
  syncBtn.addEventListener("click", () => guarded(syncBtn, async () => {
    const res = await api("/auth/sync", { method: "POST" });
    toast(`Access synced: ${res.repositories} repositories.`);
    route();
  }));
  render(
    h("div", { class: "row" }, h("h1", {}, "Repositories"), h("div", { class: "spacer" }), syncBtn),
    h("p", { class: "muted" }, "Repositories where the PR-Pilot GitHub App is installed and you have access."),
    repos.length
      ? h("table", {},
          h("thead", {}, h("tr", {}, ["Repository", "Default branch", "Your access", ""].map((t) => h("th", {}, t)))),
          h("tbody", {}, repos.map((r) => h("tr", {},
            h("td", {}, h("a", { href: `#/repos/${r.id}` }, r.full_name), r.is_active ? null : h("span", { class: "muted small" }, " (app removed)")),
            h("td", {}, h("code", {}, r.default_branch)),
            h("td", {}, r.permission),
            h("td", {}, r.permission === "admin" ? h("a", { href: `#/repos/${r.id}/settings` }, "Settings") : null),
          ))))
      : h("p", { class: "muted" }, "No repositories yet. Install the GitHub App on a repository, then use “Refresh from GitHub”."),
  );
}

async function viewRepo(id) {
  const repo = await api(`/repositories/${id}`);
  const head = [
    h("p", {}, h("a", { href: "#/repos" }, "← Repositories")),
    h("div", { class: "row" }, h("h1", {}, repo.full_name), h("div", { class: "spacer" }),
      repo.permission === "admin" ? h("a", { class: "btn", href: `#/repos/${id}/settings` }, "Review settings") : null),
  ];
  let pulls;
  try { pulls = await api(`/repositories/${id}/pulls`); } catch (e) { render(...head, errorPanel(e)); return; }
  const canReview = repo.permission !== "read";
  render(...head,
    h("h2", {}, "Open pull requests"),
    pulls.length ? h("table", {},
      h("thead", {}, h("tr", {}, ["Pull request", "Author", "Head", "Latest review", ""].map((t) => h("th", {}, t)))),
      h("tbody", {}, pulls.map((p) => {
        const btn = h("button", { class: "primary", disabled: !canReview }, p.latest_review && p.latest_review.head_sha === p.head_sha ? "Re-review" : "Review");
        btn.addEventListener("click", () => guarded(btn, async () => {
          const r = await api(`/repositories/${id}/pulls/${p.number}/reviews`, { method: "POST" });
          location.hash = `#/reviews/${r.id}`;
        }));
        const lr = p.latest_review;
        return h("tr", {},
          h("td", {}, h("a", { href: p.html_url, target: "_blank", rel: "noopener noreferrer" }, `#${p.number}`), " ", p.title, p.draft ? h("span", { class: "muted small" }, " (draft)") : null),
          h("td", {}, p.author),
          h("td", {}, h("code", {}, shortSha(p.head_sha))),
          h("td", {}, lr ? h("a", { href: `#/reviews/${lr.id}` }, statusBadge(lr.status), " ", lr.head_sha === p.head_sha ? "" : h("span", { class: "muted small" }, "(older commit)")) : "—"),
          h("td", {}, btn),
        );
      }))) : h("p", { class: "muted" }, "No open pull requests."),
  );
}

const SETTING_FIELDS = [
  ["preset", "select", ["balanced", "strict", "security", "light"], "Review preset"],
  ["focus", "list", null, "Focus categories (comma separated; empty = all)"],
  ["exclude_paths", "list", null, "Excluded paths (glob patterns, comma separated)"],
  ["min_confidence", "number", null, "Minimum confidence (0–1)"],
  ["review_tests", "bool", null, "Review test files"],
  ["include_generated", "bool", null, "Review generated files"],
  ["guidelines", "text", null, "Team guidelines (plain text, given to the reviewer)"],
  ["auto_review", "bool", null, "Review pull requests automatically (webhook)"],
  ["review_drafts", "bool", null, "Include draft pull requests in automatic reviews"],
  ["publish_mode", "select", ["manual", "auto_summary", "auto_review"], "Publishing to GitHub"],
  ["publish_min_severity", "select", SEVERITIES, "Minimum severity to publish"],
  ["max_inline_comments", "number", null, "Maximum inline comments per review"],
];

async function viewRepoSettings(id) {
  const [repo, cfg] = await Promise.all([api(`/repositories/${id}`), api(`/repositories/${id}/settings`)]);
  const eff = cfg.effective;
  const inputs = {};
  const fields = SETTING_FIELDS.map(([key, type, options, label]) => {
    let input;
    if (type === "select") input = h("select", {}, options.map((o) => h("option", { value: o, selected: eff[key] === o }, o)));
    else if (type === "bool") input = h("input", { type: "checkbox", checked: !!eff[key] });
    else if (type === "number") input = h("input", { type: "number", step: "any", value: eff[key] });
    else if (type === "text") { input = h("textarea", {}); input.value = eff[key] || ""; }
    else { input = h("input", { type: "text", size: 60, value: (eff[key] || []).join(", ") }); }
    inputs[key] = [type, input];
    return h("div", {}, h("label", {}, label), input);
  });
  const rules = h("textarea", {});
  rules.value = JSON.stringify(eff.rules || [], null, 2);
  const save = h("button", { class: "primary" }, "Save settings");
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
    toast("Settings saved.");
  }));
  render(
    h("p", {}, h("a", { href: `#/repos/${id}` }, "← " + repo.full_name)),
    h("h1", {}, "Review settings"),
    h("p", { class: "muted" }, "A repository's .prpilot.yml (read from the base branch) may add excluded paths, rules and guidelines; it cannot change publishing or lower safeguards."),
    h("div", { class: "panel" }, ...fields,
      h("label", {}, "Custom rules (JSON list of {id, description, severity, paths})"), rules,
      h("p", {}, save)),
  );
}

// -------------------------------------------------------------- review view

async function viewReview(id) {
  const r = await api(`/reviews/${id}`);
  const active = r.status === "queued" || r.status === "processing";
  const canWrite = r.permission !== "read";

  const header = h("div", {},
    h("p", {}, h("a", { href: `#/repos/${r.repository_id}` }, "← " + r.repository)),
    h("div", { class: "row" },
      h("h1", {}, `#${r.pr_number} ${r.pr_title || ""}`),
      h("div", { class: "spacer" }),
      statusBadge(r.status), riskBadge(r.overall_risk)),
    h("div", { class: "muted small" },
      "Commit ", h("code", {}, shortSha(r.head_sha)), " · ", r.trigger, " · requested ", fmtDate(r.created_at),
      r.pr_url ? [" · ", h("a", { href: r.pr_url, target: "_blank", rel: "noopener noreferrer" }, "Open on GitHub")] : null),
  );

  if (active) {
    const p = r.progress || {};
    const pct = p.total ? Math.round((100 * (p.done || 0)) / p.total) : 0;
    const cancel = h("button", { class: "danger", disabled: !canWrite }, "Cancel review");
    cancel.addEventListener("click", () => guarded(cancel, async () => { await api(`/reviews/${id}/cancel`, { method: "POST", body: {} }); route(); }));
    const bar = h("div", { class: "progress" }, h("div", {}));
    bar.firstChild.style.width = pct + "%";
    render(header, h("div", { class: "panel" },
      h("div", { class: "row" }, h("strong", {}, `Stage: ${p.stage || r.status}`), h("span", { class: "muted" }, p.total ? `${p.done}/${p.total}` : ""), h("div", { class: "spacer" }), cancel),
      bar));
    state.timers.push(setInterval(() => { if (location.hash === `#/reviews/${id}`) route(); }, 3000));
    return;
  }

  const body = h("div", {});
  const tabs = [
    ["Findings", () => findingsTab(r, canWrite)],
    ["Summary", () => summaryTab(r)],
    ["Tests", () => testsTab(r)],
    ["Files", () => filesTab(r)],
    ["Publish", () => publishTab(r, canWrite)],
  ];
  const tabBar = h("div", { class: "tabs", role: "tablist" });
  tabs.forEach(([name, fn], i) => {
    const b = h("button", { role: "tab" }, name === "Findings" ? `Findings (${r.findings.length})` : name);
    b.addEventListener("click", () => {
      tabBar.querySelectorAll("button").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      body.replaceChildren(fn());
    });
    if (i === 0) b.classList.add("active");
    tabBar.append(b);
  });
  body.append(tabs[0][1]());

  render(header,
    r.error ? h("div", { class: "notice error" }, r.error) : null,
    (r.limitations || []).length ? h("div", { class: "notice" }, h("strong", {}, "Limitations"), h("ul", { class: "plain" }, r.limitations.map((l) => h("li", {}, l)))) : null,
    tabBar, body);
}

function findingsTab(r, canWrite) {
  const filters = { severity: "", category: "", status: "open", source: "" };
  const list = h("div", {});
  const opts = (key, values) => {
    const sel = h("select", { onchange: () => { filters[key] = sel.value; draw(); } },
      h("option", { value: "" }, `All ${{ severity: "severities", category: "categories", status: "statuses", source: "sources" }[key] || key + "s"}`),
      values.map((v) => h("option", { value: v, selected: filters[key] === v }, v)));
    return sel;
  };
  const uniq = (k) => [...new Set(r.findings.map((f) => (k === "source" ? f.source.split(":")[0] : f[k])))].sort();
  function draw() {
    const shown = r.findings.filter((f) =>
      (!filters.severity || f.severity === filters.severity) &&
      (!filters.category || f.category === filters.category) &&
      (!filters.status || f.status === filters.status) &&
      (!filters.source || f.source.split(":")[0] === filters.source));
    list.replaceChildren(...(shown.length ? shown.map((f) => findingCard(f, canWrite, draw)) : [h("p", { class: "muted" }, "No findings match these filters.")]));
  }
  draw();
  return h("div", {},
    h("div", { class: "filters" }, opts("severity", SEVERITIES), opts("category", uniq("category")), opts("status", ["open", "accepted", "dismissed"]), opts("source", uniq("source"))),
    list);
}

function findingCard(f, canWrite, redraw) {
  const setStatus = (status) => async (ev) => {
    const btn = ev.currentTarget;
    let reason = "";
    if (status === "dismissed") {
      reason = prompt("Why is this finding being dismissed? (optional, recorded in the audit log)") ;
      if (reason === null) return;
    }
    await guarded(btn, async () => {
      const updated = await api(`/findings/${f.id}`, { method: "PATCH", body: { status, reason } });
      Object.assign(f, updated);
      redraw();
    });
  };
  return h("div", { class: `finding sev-${f.severity}` + (f.status === "dismissed" ? " dismissed" : "") },
    h("div", { class: "row" }, sevBadge(f.severity), h("strong", {}, f.title), h("div", { class: "spacer" }),
      h("span", { class: "muted small" }, f.status)),
    h("div", { class: "meta" },
      h("code", {}, `${f.path}:${f.start_line}${f.end_line !== f.start_line ? "-" + f.end_line : ""}`),
      ` · ${f.category} · ${f.source} · confidence ${f.confidence.toFixed(2)} · ${f.verification}`,
      f.introduced_by_change ? "" : " · pre-existing",
      f.anchor_line === null ? " · summary only (line not in diff)" : ""),
    h("p", {}, f.description),
    f.impact ? h("p", {}, h("strong", {}, "Impact: "), f.impact) : null,
    f.suggestion ? h("p", {}, h("strong", {}, "Suggestion: "), f.suggestion) : null,
    f.suggested_code ? [h("div", { class: "small muted" }, "Suggested code"), h("pre", {}, f.suggested_code)] : null,
    f.evidence ? [h("div", { class: "small muted" }, "Evidence (from the changed code)"), h("pre", {}, f.evidence)] : null,
    f.verification_note ? h("p", { class: "small muted" }, "Verifier: " + f.verification_note) : null,
    f.status_reason ? h("p", { class: "small muted" }, "Triage note: " + f.status_reason) : null,
    canWrite ? h("div", { class: "row" },
      f.status !== "accepted" ? h("button", { onclick: setStatus("accepted") }, "Accept") : null,
      f.status !== "dismissed" ? h("button", { onclick: setStatus("dismissed") }, "Dismiss") : null,
      f.status !== "open" ? h("button", { onclick: setStatus("open") }, "Reopen") : null) : null,
  );
}

function summaryTab(r) {
  const s = r.summary;
  const stats = r.stats || {};
  const usage = r.usage || {};
  return h("div", {},
    s ? h("div", { class: "panel" },
      h("p", {}, s.summary),
      h("dl", { class: "kv" },
        h("dt", {}, "Intent"), h("dd", {}, s.intent || "—"),
        h("dt", {}, "Change type"), h("dd", {}, s.change_type || "—"),
        h("dt", {}, "Matches PR description"), h("dd", {}, s.description_matches_changes || "—")),
      (s.risk_areas || []).length ? [h("h3", {}, "Risk areas"), h("ul", { class: "plain" }, s.risk_areas.map((x) => h("li", {}, x)))] : null,
      (s.reviewer_focus || []).length ? [h("h3", {}, "Where a human reviewer should look"), h("ul", { class: "plain" }, s.reviewer_focus.map((x) => h("li", {}, x)))] : null,
    ) : h("p", { class: "muted" }, "No AI summary is available for this review."),
    h("h2", {}, "Statistics"),
    h("dl", { class: "kv panel" },
      h("dt", {}, "Files"), h("dd", {}, `${stats.files_reviewed ?? "?"} reviewed / ${stats.files_total ?? "?"} changed (${stats.files_skipped ?? 0} skipped, ${stats.files_failed ?? 0} failed)`),
      h("dt", {}, "Lines"), h("dd", {}, `+${stats.additions ?? 0} −${stats.deletions ?? 0}`),
      h("dt", {}, "Candidates rejected"), h("dd", {}, String(stats.findings_rejected ?? 0)),
      h("dt", {}, "Model calls"), h("dd", {}, `${usage.llm_calls ?? 0} (${usage.input_tokens ?? 0} in / ${usage.output_tokens ?? 0} out tokens)`),
      stats.estimated_cost_usd !== undefined ? [h("dt", {}, "Estimated cost"), h("dd", {}, `$${Number(stats.estimated_cost_usd).toFixed(4)}`)] : null,
      h("dt", {}, "Static tools"), h("dd", {}, (stats.static_tools || []).join(", ") || "—")),
  );
}

function testsTab(r) {
  const t = r.test_suggestions || [];
  if (!t.length) return h("p", { class: "muted" }, "No test suggestions.");
  return h("div", {}, t.map((x) => h("div", { class: "finding" },
    h("strong", {}, x.scenario), h("div", { class: "meta" }, h("code", {}, x.target_path)),
    h("p", {}, x.rationale), x.example_code ? h("pre", {}, x.example_code) : null,
    h("p", { class: "small muted" }, "Candidate test: review and run it before committing; it has not been executed by PR-Pilot."))));
}

function filesTab(r) {
  return h("table", {},
    h("thead", {}, h("tr", {}, ["File", "Change", "Kind", "+/−", "State"].map((t) => h("th", {}, t)))),
    h("tbody", {}, r.files.map((f) => h("tr", {},
      h("td", {}, h("code", {}, f.path), f.old_path ? h("div", { class: "muted small" }, "from " + f.old_path) : null),
      h("td", {}, f.change), h("td", {}, f.kind + (f.language ? ` (${f.language})` : "")),
      h("td", {}, `+${f.additions} −${f.deletions}`),
      h("td", {}, f.state, f.skip_reason ? h("div", { class: "muted small" }, f.skip_reason) : null)))));
}

function publishTab(r, canWrite) {
  const out = h("div", {});
  const pubs = r.publications || [];
  const history = pubs.length ? [h("h2", {}, "Publication history"), h("table", {},
    h("tbody", {}, pubs.map((p) => h("tr", {},
      h("td", {}, statusBadge(p.status === "published" ? "completed" : p.status === "failed" ? "failed" : "queued"), " ", p.status),
      h("td", {}, p.mode, ` · ${p.inline_count} inline`),
      h("td", {}, p.html_url ? h("a", { href: p.html_url, target: "_blank", rel: "noopener noreferrer" }, "View on GitHub") : (p.error || "")),
      h("td", { class: "small" }, fmtDate(p.created_at))))))] : [];
  if (!canWrite) return h("div", {}, h("p", { class: "muted" }, "You need write access to publish."), ...history);
  if (!["completed", "partial"].includes(r.status)) return h("div", {}, h("p", { class: "muted" }, "Only completed or partial reviews can be published."), ...history);

  const inline = h("input", { type: "checkbox", checked: true });
  const previewBtn = h("button", {}, "Preview");
  previewBtn.addEventListener("click", () => guarded(previewBtn, async () => {
    const p = await api(`/reviews/${r.id}/publish-preview?inline=${inline.checked}`);
    const confirmBox = h("input", { type: "checkbox" });
    const staleBox = h("input", { type: "checkbox" });
    const pub = h("button", { class: "primary", disabled: true }, "Publish to GitHub");
    confirmBox.addEventListener("change", () => { pub.disabled = !confirmBox.checked || (p.stale && !staleBox.checked); });
    staleBox.addEventListener("change", () => { pub.disabled = !confirmBox.checked || !staleBox.checked; });
    pub.addEventListener("click", () => guarded(pub, async () => {
      const res = await api(`/reviews/${r.id}/publish`, { method: "POST", body: { inline: inline.checked, allow_stale: staleBox.checked, confirm: true } });
      toast(res.status === "published" ? "Published to GitHub." : `Publication ${res.status}.`);
      route();
    }));
    out.replaceChildren(...kids([
      p.already_published ? h("div", { class: "notice" }, `Already published (${p.already_published.status}).`) : null,
      p.stale ? h("div", { class: "notice" }, `The pull request moved to ${shortSha(p.current_head_sha)} since this review of ${shortSha(p.head_sha)}. Inline comments will be attached to the reviewed commit and may show as outdated.`) : null,
      h("p", {}, `${p.comments.length} inline comment(s), ${p.summary_only_finding_ids.length} finding(s) in the summary only, ${p.excluded_finding_ids.length} excluded (dismissed or below the severity threshold).`),
      h("h3", {}, "Review body (Markdown)"), h("pre", {}, p.body),
      p.comments.length ? [h("h3", {}, "Inline comments"), ...p.comments.map((c) => h("div", { class: "finding" }, h("div", { class: "meta" }, h("code", {}, `${c.path}:${c.start_line ? c.start_line + "-" : ""}${c.line}`)), h("pre", {}, c.body)))] : null,
      h("div", { class: "panel" },
        h("label", {}, confirmBox, " I reviewed this preview and want it posted to the pull request as a comment review"),
        p.stale ? h("label", {}, staleBox, " Publish even though the pull request has newer commits") : null,
        h("p", { class: "small muted" }, "PR-Pilot posts a COMMENT review. It never approves, requests changes, merges or closes pull requests."),
        pub),
    ]));
  }));
  return h("div", {},
    h("div", { class: "row" }, h("label", {}, inline, " Include inline comments"), previewBtn),
    out, ...history);
}

// ------------------------------------------------------------ tokens/audit

async function viewTokens() {
  const tokens = await api("/tokens");
  const name = h("input", { type: "text", placeholder: "Token name (e.g. ci)", maxlength: 100 });
  const days = h("input", { type: "number", value: 90, min: 1, max: 365 });
  const created = h("div", {});
  const create = h("button", { class: "primary" }, "Create token");
  create.addEventListener("click", () => guarded(create, async () => {
    const res = await api("/tokens", { method: "POST", body: { name: name.value, expires_days: Number(days.value) } });
    const code = h("pre", {}, res.token);
    created.replaceChildren(h("div", { class: "notice" }, h("strong", {}, "Copy this token now; it will not be shown again."), code));
    name.value = "";
    const list = await api("/tokens");
    tbody.replaceChildren(...list.map(tokenRow));
  }));
  const tbody = h("tbody", {}, tokens.map(tokenRow));
  function tokenRow(t) {
    const revoke = h("button", { class: "danger", disabled: !!t.revoked_at }, t.revoked_at ? "Revoked" : "Revoke");
    revoke.addEventListener("click", () => guarded(revoke, async () => {
      if (!confirm(`Revoke token “${t.name}”?`)) return;
      await api(`/tokens/${t.id}`, { method: "DELETE" });
      route();
    }));
    return h("tr", {}, h("td", {}, t.name), h("td", {}, h("code", {}, t.prefix + "…")),
      h("td", { class: "small" }, fmtDate(t.created_at)), h("td", { class: "small" }, t.last_used_at ? fmtDate(t.last_used_at) : "never"),
      h("td", { class: "small" }, t.expires_at ? fmtDate(t.expires_at) : "never"), h("td", {}, revoke));
  }
  render(h("h1", {}, "API tokens"),
    h("p", { class: "muted" }, "Tokens authenticate scripts and CI with: Authorization: Bearer <token>. They carry your access."),
    h("div", { class: "row panel" }, name, h("span", { class: "muted" }, "expires in"), days, h("span", { class: "muted" }, "days"), create),
    created,
    h("h2", {}, "Your tokens"),
    h("table", {}, h("thead", {}, h("tr", {}, ["Name", "Prefix", "Created", "Last used", "Expires", ""].map((t) => h("th", {}, t)))), tbody));
}

async function viewAudit() {
  const events = await api("/audit?limit=200");
  render(h("h1", {}, "Audit log"),
    h("table", {}, h("thead", {}, h("tr", {}, ["When", "Action", "Target", "Actor", "Details"].map((t) => h("th", {}, t)))),
      h("tbody", {}, events.map((e) => h("tr", {},
        h("td", { class: "small" }, fmtDate(e.created_at)), h("td", {}, h("code", {}, e.action)),
        h("td", { class: "small" }, `${e.target_type} ${e.target_id.slice(0, 12)}`),
        h("td", { class: "small" }, e.actor_user_id ? e.actor_user_id.slice(0, 8) : "system"),
        h("td", {}, h("pre", {}, JSON.stringify(e.details, null, 1))))))));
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

async function route() {
  clearTimers();
  const hash = location.hash || "#/";
  if (!state.me && hash !== "#/login") await loadMe();
  if (!state.me && hash !== "#/login") { location.hash = "#/login"; return; }
  renderChrome();
  for (const [re, view, needsAuth] of ROUTES) {
    const m = hash.match(re);
    if (!m) continue;
    if (needsAuth && !state.me) return;
    try { await view(...m.slice(1).filter((x) => x && !x.startsWith("?"))); }
    catch (e) { if (!(e instanceof ApiError && e.status === 401)) render(h("h1", {}, "Something went wrong"), errorPanel(e)); }
    return;
  }
  render(h("h1", {}, "Not found"), h("p", {}, h("a", { href: "#/" }, "Go to the dashboard")));
}

window.addEventListener("hashchange", route);
window.addEventListener("DOMContentLoaded", route);
