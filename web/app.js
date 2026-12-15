// Jakartify web UI. Plain ES2020, no build step, no dependencies.
// Security: all server data is inserted with textContent / DOM nodes (never innerHTML), and nothing
// here needs inline scripts or styles, so the page runs under a strict Content-Security-Policy.
"use strict";

// ====================================================================== constants

const POLL_MS = 1500;
const SVG_NS = "http://www.w3.org/2000/svg";

const AGENTS = [
  { key: "analyze", label: "Analyze", icon: "search", llm: false, desc: "tree-sitter parses every file, finds 12 kinds of legacy patterns and orders files by dependency." },
  { key: "plan", label: "Plan", icon: "list", llm: true, desc: "Decides which files need judgement work. JSON output is schema-validated." },
  { key: "scaffold", label: "Scaffold", icon: "box", llm: false, desc: "Spring Boot 3 pom.xml from a template and an application entry point." },
  { key: "translate", label: "Translate", icon: "translate", llm: true, desc: "Rules first, then the LLM file by file. Every reply is checked before use." },
  { key: "tests", label: "Write tests", icon: "flask", llm: true, desc: "JUnit 5 tests for classes that had none. Failing ones are quarantined." },
  { key: "verify", label: "Verify", icon: "shield", llm: false, desc: "mvn test in a sandbox. Tests run with no network and resource limits." },
  { key: "repair", label: "Repair", icon: "wrench", llm: true, desc: "Build errors go back to the agent. Original tests are the specification.", loop: true },
  { key: "report", label: "Report", icon: "chart", llm: false, desc: "Compile status, original tests passing, patterns removed, tokens and time." },
];

const CATEGORY_LABELS = {
  jakarta_namespace: "javax → jakarta",
  junit4: "JUnit 4",
  legacy_date_time: "Date / Calendar",
  legacy_collections: "Vector / Hashtable",
  raw_jdbc: "Raw JDBC",
  servlet: "HttpServlet",
  anonymous_class: "Anonymous classes",
  boxed_constructor: "Boxed constructors",
  string_buffer: "StringBuffer",
  finalize: "finalize()",
};

const OUTCOMES = {
  success: { cls: "ok", icon: "check", title: "Migration verified", text: (r) => `Compiles on Spring Boot ${r.target.spring_boot} / Java ${r.target.java} and every original test class passes.` },
  partial: { cls: "warn", icon: "alert", title: "Compiles, some original tests fail", text: (r) => `${r.original_tests.classes_passing}/${r.original_tests.classes} original test classes pass. See Build output for the failing tests.` },
  failed: { cls: "bad", icon: "x", title: "Does not compile yet", text: (r) => `The repair budget was used (${r.repair_attempts} round(s)). Compiler errors are listed under Build output.` },
  error: { cls: "bad", icon: "alert", title: "The build could not run", text: () => "An infrastructure problem (for example Docker or Maven missing, or a timeout). The migration itself is in the download." },
  unverified: { cls: "info", icon: "info", title: "Migrated, not verified", text: (r) => `Verification was skipped (sandbox: ${r.sandbox}). Enable Docker or local Maven to prove the result with the project's tests.` },
};

const JAVA_KEYWORDS = "abstract assert boolean break byte case catch char class const continue default do double else enum extends final finally float for goto if implements import instanceof int interface long native new package private protected public record return sealed short static strictfp super switch synchronized this throw throws transient try var void volatile while yield true false null permits non-sealed";
const TOKEN_RE = new RegExp(
  String.raw`(\/\/.*$)|(\/\*)|("(?:\\.|[^"\\])*"?)|('(?:\\.|[^'\\])*'?)|(@[A-Za-z_]\w*)|(\b\d[\d_]*(?:\.\d+)?[lLfFdD]?\b)|(\b(?:${JAVA_KEYWORDS.split(" ").join("|")})\b)|(\b[A-Z][A-Za-z0-9_]*\b)`,
  "g"
);

// ====================================================================== icons

const circ = (cx, cy, r) => `M${cx - r} ${cy}a${r} ${r} 0 1 0 ${2 * r} 0a${r} ${r} 0 1 0 ${-2 * r} 0`;
const ICONS = {
  box: ["M21 8l-9-5-9 5v8l9 5 9-5z", "M3 8l9 5 9-5", "M12 13v8"],
  upload: ["M12 16V4", "M7 9l5-5 5 5", "M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3"],
  download: ["M12 4v12", "M7 11l5 5 5-5", "M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3"],
  git: ["M6 3v12", circ(18, 6, 3), circ(6, 18, 3), "M18 9a9 9 0 0 1-9 9"],
  code: ["M16 18l6-6-6-6", "M8 6l-6 6 6 6"],
  moon: ["M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"],
  sun: [circ(12, 12, 4), "M12 2v2", "M12 20v2", "M4.9 4.9l1.4 1.4", "M17.7 17.7l1.4 1.4", "M2 12h2", "M20 12h2", "M4.9 19.1l1.4-1.4", "M17.7 6.3l1.4-1.4"],
  sliders: ["M4 21v-7", "M4 10V3", "M12 21v-9", "M12 8V3", "M20 21v-5", "M20 12V3", "M1 14h6", "M9 8h6", "M17 16h6"],
  refresh: ["M21 12a9 9 0 1 1-2.6-6.4", "M21 3v6h-6"],
  search: [circ(11, 11, 7), "M21 21l-4.3-4.3"],
  link: ["M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7", "M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7"],
  copy: ["M9 9h11v11H9z", "M5 15H4V4h11v1"],
  bolt: ["M13 2L3 14h9l-1 8 10-12h-9l1-8z"],
  shield: ["M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z", "M9 12l2 2 4-4"],
  flask: ["M9 3h6", "M10 3v6L4 20a1 1 0 0 0 .9 1.5h14.2a1 1 0 0 0 .9-1.5L14 9V3", "M7 15h10"],
  diff: ["M12 3v14", "M5 10h14", "M5 21h14"],
  check: ["M20 6L9 17l-5-5"],
  x: ["M18 6L6 18", "M6 6l12 12"],
  alert: ["M12 9v4", "M12 17h.01", "M10.3 3.9L1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"],
  info: [circ(12, 12, 10), "M12 16v-4", "M12 8h.01"],
  file: ["M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z", "M14 2v6h6"],
  loader: ["M21 12a9 9 0 1 1-6.2-8.6"],
  clock: [circ(12, 12, 9), "M12 7v5l3 2"],
  list: ["M8 6h13", "M8 12h13", "M8 18h13", "M3 6h.01", "M3 12h.01", "M3 18h.01"],
  translate: ["M5 8l6 6", "M4 14l6-6 2-3", "M2 5h12", "M7 2h1", "M22 22l-5-10-5 10", "M14 18h6"],
  wrench: ["M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.8-3.8a6 6 0 0 1-7.9 7.9l-6.9 6.9a2.1 2.1 0 0 1-3-3l6.9-6.9a6 6 0 0 1 7.9-7.9z"],
  chart: ["M3 3v18h18", "M7 15l4-4 3 3 5-6"],
  sparkle: ["M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z"],
};

function icon(name, cls = "icon") {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", cls);
  svg.setAttribute("aria-hidden", "true");
  for (const d of ICONS[name] || []) {
    const p = document.createElementNS(SVG_NS, "path");
    p.setAttribute("d", d);
    svg.append(p);
  }
  return svg;
}

function hydrateIcons(root = document) {
  root.querySelectorAll("[data-icon]").forEach((node) => {
    if (node.querySelector(":scope > svg.icon")) return;
    const name = node.dataset.icon === "theme" ? (currentTheme() === "dark" ? "sun" : "moon") : node.dataset.icon;
    node.prepend(icon(name));
  });
}

// ====================================================================== helpers

const $ = (id) => document.getElementById(id);
const state = {
  tab: "sample", sample: null, provider: "rules", providers: [], samples: [], jobs: [],
  jobId: null, job: null, lastEvent: 0, events: [], files: [], poll: null, timer: null,
  view: "overview", fileFilter: "changed", selectedFile: null, diff: null, diffLayout: "split", logLevel: "all",
};

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) if (c !== null && c !== undefined && c !== false) node.append(c);
  return node;
}

async function api(path, options = {}) {
  const res = await fetch(path, options);
  const body = res.headers.get("content-type")?.includes("json") ? await res.json() : null;
  if (!res.ok) {
    const detail = body?.detail;
    const msg = Array.isArray(detail) ? detail.map((d) => d.msg).join("; ") : detail || `Request failed (${res.status})`;
    const err = new Error(msg);
    err.status = res.status;
    throw err;
  }
  return body;
}

function relTime(iso) {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 45) return "just now";
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  return new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

function fmtDuration(sec) {
  sec = Math.max(0, Math.round(sec));
  const m = Math.floor(sec / 60), s = sec % 60;
  return m ? `${m}m ${String(s).padStart(2, "0")}s` : `${s}s`;
}

const fmtInt = (n) => Number(n || 0).toLocaleString();

function toast(message, kind = "info", ms = 4200) {
  const node = el("div", { class: `toast ${kind}`, role: kind === "bad" ? "alert" : "status" },
    icon(kind === "ok" ? "check" : kind === "bad" ? "alert" : "info"), el("span", {}, message));
  $("toasts").append(node);
  setTimeout(() => { node.classList.add("out"); setTimeout(() => node.remove(), 260); }, ms);
}

async function copyText(text, what) {
  try {
    await navigator.clipboard.writeText(text);
    toast(`${what} copied to clipboard`, "ok", 2400);
  } catch {
    toast(`Could not copy ${what.toLowerCase()}`, "bad");
  }
}

function jobTone(job) {
  if (job.status === "running" || job.status === "queued") return "run";
  if (job.status === "failed") return "bad";
  return { success: "ok", partial: "warn", unverified: "warn", failed: "bad", error: "bad" }[job.outcome] || "";
}
const jobLabel = (job) => (job.status === "completed" ? job.outcome || "completed" : job.status);

// ====================================================================== theme

const currentTheme = () => document.documentElement.getAttribute("data-theme") || "dark";
function toggleTheme() {
  const next = currentTheme() === "dark" ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", next);
  try { localStorage.setItem("jk-theme", next); } catch { /* ignore */ }
  const btn = $("theme-toggle");
  btn.querySelector("svg")?.remove();
  btn.prepend(icon(next === "dark" ? "sun" : "moon"));
}

// ====================================================================== form: source + choices

function setSourceTab(tab) {
  state.tab = tab;
  document.querySelectorAll("#job-form .seg-btn[data-tab]").forEach((b) => {
    const on = b.dataset.tab === tab;
    b.classList.toggle("active", on);
    b.setAttribute("aria-selected", String(on));
  });
  document.querySelectorAll(".tab-panel").forEach((p) => (p.hidden = p.dataset.panel !== tab));
  $("form-error").textContent = "";
}

function choiceGroup(container, items, selected, onSelect) {
  container.replaceChildren(
    ...items.map((it) => {
      const node = el("button", {
        type: "button", class: "choice", role: "radio", "aria-checked": String(it.value === selected),
        "aria-disabled": it.disabled ? "true" : null, tabindex: it.value === selected ? "0" : "-1", "data-value": it.value,
      },
      el("span", { class: "choice-radio" }),
      el("span", { class: "choice-body" },
        el("span", { class: "choice-title" }, el("span", {}, it.title), it.badge || null),
        it.sub ? el("span", { class: "choice-sub" }, it.sub) : null,
        it.tags?.length ? el("span", { class: "choice-tags" }, it.tags.map((t) => el("span", { class: "chip mono" }, t))) : null));
      node.addEventListener("click", () => {
        if (it.disabled) { if (it.disabledHint) toast(it.disabledHint, "info"); return; }
        select(it.value);
      });
      return node;
    })
  );
  function select(value) {
    container.querySelectorAll(".choice").forEach((c) => {
      const on = c.dataset.value === value;
      c.setAttribute("aria-checked", String(on));
      c.tabIndex = on ? 0 : -1;
    });
    onSelect(value);
  }
  container.onkeydown = (e) => {
    if (!["ArrowDown", "ArrowUp", "ArrowLeft", "ArrowRight"].includes(e.key)) return;
    e.preventDefault();
    const enabled = items.filter((i) => !i.disabled);
    const idx = enabled.findIndex((i) => i.value === container.querySelector('[aria-checked="true"]')?.dataset.value);
    const next = enabled[(idx + (e.key === "ArrowDown" || e.key === "ArrowRight" ? 1 : enabled.length - 1)) % enabled.length];
    select(next.value);
    container.querySelector(`[data-value="${CSS.escape(next.value)}"]`)?.focus();
  };
}

function renderSamples() {
  const items = state.samples.map((s) => {
    const rest = s.description.includes(":") ? s.description.split(/:(.*)/s)[1] : s.description;
    return { value: s.name, title: s.name, sub: null, tags: (rest || "").split(",").map((t) => t.trim()).filter(Boolean).slice(0, 4) };
  });
  choiceGroup($("sample-list"), items, state.sample, (v) => (state.sample = v));
}

function renderProviders() {
  const items = state.providers.map((p) => ({
    value: p.id,
    title: p.id === "rules" ? "Rules only" : p.id === "anthropic" ? "Anthropic Claude" : "OpenAI-compatible",
    sub: p.id === "rules" ? "Offline, free, deterministic baseline" : p.available ? p.label : "Add an API key in .env to enable",
    badge: p.id === "rules" ? el("span", { class: "chip ghost-chip" }, "free") : el("span", { class: `chip ${p.available ? "llm-chip" : ""}` }, p.available ? "LLM" : "not configured"),
    disabled: !p.available,
    disabledHint: `Set ${p.id === "anthropic" ? "ANTHROPIC_API_KEY" : "OPENAI_API_KEY or OPENAI_BASE_URL"} on the server to use this translator.`,
  }));
  choiceGroup($("provider-list"), items, state.provider, (v) => (state.provider = v));
}

function setFile(file) {
  const drop = $("drop");
  if (!file) {
    drop.classList.remove("has-file");
    $("drop-title").textContent = "Drop a Maven project .zip";
    $("drop-sub").textContent = "or click to browse · max 20 MB · must contain pom.xml";
    return;
  }
  drop.classList.add("has-file");
  $("drop-title").textContent = file.name;
  $("drop-sub").textContent = `${(file.size / 1024 / 1024).toFixed(2)} MB · click to choose another file`;
}

const GIT_RE = /^https:\/\/(github\.com|gitlab\.com)\/[\w.-]+\/[\w.-]+?(\.git)?\/?$/;
function checkGitUrl() {
  const v = $("git_url").value.trim();
  const node = $("git-check");
  node.replaceChildren();
  node.className = "input-state";
  if (!v) return;
  const ok = GIT_RE.test(v);
  node.classList.add(ok ? "ok" : "bad");
  node.append(icon(ok ? "check" : "x"));
}

function validateForm() {
  if (state.tab === "upload") {
    const f = $("file").files[0];
    if (!f) return "Choose a .zip file to upload.";
    if (!f.name.toLowerCase().endsWith(".zip")) return "The upload must be a .zip of a Maven project.";
    if (f.size > 20 * 1024 * 1024) return "The upload is larger than 20 MB.";
  }
  if (state.tab === "git" && !GIT_RE.test($("git_url").value.trim())) {
    return "Enter a public https://github.com/owner/repo or https://gitlab.com/owner/repo URL.";
  }
  if (state.tab === "sample" && !state.sample) return "Choose a sample project.";
  if (!state.provider) return "Choose a translator.";
  return null;
}

function setSubmitting(on) {
  const btn = $("submit");
  btn.disabled = on;
  btn.classList.toggle("loading", on);
  btn.querySelector(".btn-label").textContent = on ? "Starting…" : "Start migration";
}

async function createJob(fields) {
  const data = new FormData();
  for (const [k, v] of Object.entries(fields)) data.append(k, v);
  const headers = {};
  if ($("api_key").value) headers["X-API-Key"] = $("api_key").value;
  return api("/api/jobs", { method: "POST", body: data, headers });
}

async function submitJob(ev) {
  ev?.preventDefault();
  const problem = validateForm();
  $("form-error").textContent = problem || "";
  if (problem) return;
  const fields = { provider: state.provider, max_repairs: $("max_repairs").value, generate_tests: String($("generate_tests").checked) };
  if (state.tab === "upload") fields.file = $("file").files[0];
  if (state.tab === "git") fields.git_url = $("git_url").value.trim();
  if (state.tab === "sample") fields.sample = state.sample;

  setSubmitting(true);
  try {
    const job = await createJob(fields);
    toast("Migration started. Agents are on it.", "ok", 2600);
    await loadJobs();
    navigate(`#/jobs/${job.id}`);
  } catch (e) {
    if (e.status === 401) {
      $("api-key-wrap").hidden = false;
      document.querySelector(".advanced").open = true;
      $("api_key").focus();
    }
    $("form-error").textContent = e.message;
  } finally {
    setSubmitting(false);
  }
}

// ====================================================================== meta + jobs list

async function loadMeta() {
  try {
    const h = await api("/api/health");
    $("health").className = "health ok";
    $("health").querySelector(".health-text").textContent = `v${h.version} · sandbox: ${h.sandbox}`;
    $("health").title = `API healthy. Builds are verified with sandbox "${h.sandbox}".`;
  } catch {
    $("health").className = "health bad";
    $("health").querySelector(".health-text").textContent = "API unreachable";
  }
  const [samples, providers] = await Promise.all([api("/api/samples"), api("/api/providers")]);
  state.samples = samples;
  state.providers = providers;
  state.sample = samples[0]?.name || null;
  state.provider = (providers.find((p) => p.available && p.id !== "rules") || providers[0]).id;
  renderSamples();
  renderProviders();
  $("stat-providers").textContent = `${providers.filter((p) => p.available).length}/${providers.length}`;
}

async function loadJobs() {
  try {
    state.jobs = await api("/api/jobs?limit=50");
  } catch {
    return;
  }
  renderJobs();
  const jobs = state.jobs;
  $("stat-jobs").textContent = fmtInt(jobs.length);
  $("stat-success").textContent = fmtInt(jobs.filter((j) => j.status === "completed").length);
  $("stat-running").textContent = fmtInt(jobs.filter((j) => j.status === "running" || j.status === "queued").length);
}

function renderJobs() {
  const q = $("job-search").value.trim().toLowerCase();
  const jobs = state.jobs.filter((j) => !q || `${j.source_name} ${j.provider} ${jobLabel(j)}`.toLowerCase().includes(q));
  const list = $("jobs");
  if (!jobs.length) {
    list.replaceChildren(el("li", { class: "empty-note" }, state.jobs.length ? "No migrations match this filter." : "No migrations yet. Start one above."));
    return;
  }
  list.replaceChildren(
    ...jobs.map((j) => {
      const tone = jobTone(j);
      return el("li", {
        class: `job-item${j.id === state.jobId ? " selected" : ""}`, tabindex: "0", role: "button",
        "aria-label": `${j.source_name}, ${jobLabel(j)}`,
        onclick: () => navigate(`#/jobs/${j.id}`),
        onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); navigate(`#/jobs/${j.id}`); } },
      },
      el("span", { class: `job-dot ${tone}` }),
      el("span", { class: "job-text" }, el("div", { class: "job-name", title: j.source_name }, j.source_name),
        el("div", { class: "job-sub" }, `${j.provider} · ${relTime(j.created_at)}`)),
      el("span", { class: "job-outcome" }, jobLabel(j)));
    })
  );
}

// ====================================================================== routing

function navigate(hash) {
  if (location.hash === hash) route();
  else location.hash = hash;
}

function route() {
  const m = location.hash.match(/^#\/jobs\/([0-9a-f-]{36})(?:\/(\w+))?/i);
  if (!m) {
    stopPolling();
    state.jobId = null;
    $("welcome").hidden = false;
    $("job").hidden = true;
    document.title = "Jakartify · Java 8 to Spring Boot 3, verified";
    renderJobs();
    return;
  }
  const [, id, view] = m;
  if (id !== state.jobId) openJob(id);
  setView(view || state.view || "overview", false);
}

// ====================================================================== job detail

function stopPolling() {
  clearTimeout(state.poll);
  clearInterval(state.timer);
  state.poll = state.timer = null;
}

function openJob(id) {
  stopPolling();
  Object.assign(state, { jobId: id, job: null, lastEvent: 0, events: [], files: [], selectedFile: null, diff: null, view: "overview" });
  $("welcome").hidden = true;
  $("job").hidden = false;
  $("events").replaceChildren();
  $("files").replaceChildren();
  $("report").hidden = true;
  $("report-pending").hidden = false;
  $("job-error").textContent = "";
  ["count-files", "count-events", "count-problems"].forEach((c) => ($(c).textContent = ""));
  $("build-log").textContent = "No build output yet.";
  $("problems").hidden = true;
  resetDiff();
  renderJobs();
  window.scrollTo({ top: 0, behavior: "smooth" });
  refreshJob();
}

async function refreshJob() {
  const id = state.jobId;
  if (!id) return;
  try {
    const [job, events] = await Promise.all([api(`/api/jobs/${id}`), api(`/api/jobs/${id}/events?after=${state.lastEvent}`)]);
    if (id !== state.jobId) return; // user switched jobs meanwhile
    const wasRunning = state.job && (state.job.status === "running" || state.job.status === "queued");
    state.job = job;
    renderHeader(job);
    appendEvents(events);
    renderStepper(job);
    renderLive(job);
    if (job.status === "completed") {
      stopPolling();
      renderReport(job);
      state.files = await api(`/api/jobs/${id}/files`);
      renderFiles();
      if (wasRunning) toast(`Migration finished: ${jobLabel(job)}`, jobTone(job) === "ok" ? "ok" : "info");
      loadJobs();
    } else if (job.status === "failed") {
      stopPolling();
      renderFailed(job);
      if (wasRunning) toast("Migration failed. See the agent log for details.", "bad");
      loadJobs();
    } else {
      if (!state.timer) state.timer = setInterval(() => renderLive(state.job), 1000);
      state.poll = setTimeout(refreshJob, POLL_MS);
    }
  } catch (e) {
    if (e.status === 404) {
      toast("That migration does not exist (anymore).", "bad");
      navigate("#/");
      return;
    }
    $("job-error").textContent = e.message;
    state.poll = setTimeout(refreshJob, POLL_MS * 2);
  }
}

function renderHeader(job) {
  document.title = `${job.source_name} · Jakartify`;
  $("job-title").textContent = job.source_name;
  $("job-kind").textContent = { sample: "Sample", upload: "Upload", git: "Git repository" }[job.source_kind] || job.source_kind;
  const r = job.report;
  const chips = [
    el("span", { class: "chip" }, icon(job.provider === "rules" ? "bolt" : "sparkle"), job.provider === "rules" ? "rules only" : r?.provider || job.provider),
    el("span", { class: "chip" }, icon("wrench"), `max ${job.options.max_repairs} repairs`),
    el("span", { class: "chip" }, icon("clock"), new Date(job.created_at).toLocaleString()),
  ];
  if (r) chips.splice(1, 0, el("span", { class: "chip" }, icon("shield"), `sandbox: ${r.sandbox}`), el("span", { class: "chip mono" }, `Boot ${r.target.spring_boot} · Java ${r.target.java}`));
  $("job-chips").replaceChildren(...chips);

  const badge = $("job-status");
  badge.className = `badge ${jobTone(job)}`;
  badge.textContent = jobLabel(job);
  $("job-error").textContent = job.error || "";
  const dl = $("download");
  dl.hidden = job.status !== "completed";
  dl.href = `/api/jobs/${job.id}/download`;
  const providerReady = state.providers.some((p) => p.id === job.provider && p.available);
  $("rerun").hidden = !(providerReady && job.source_kind === "sample" && (job.status === "completed" || job.status === "failed"));
}

function appendEvents(events) {
  if (!events.length) return;
  const fresh = state.events.length > 0;
  state.lastEvent = events[events.length - 1].id;
  state.events.push(...events);
  $("count-events").textContent = String(state.events.length);
  const box = $("events");
  const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
  for (const e of events) box.append(eventRow(e, fresh));
  applyLogFilter();
  if (atBottom) box.scrollTop = box.scrollHeight;
}

function eventRow(e, fresh) {
  const t = new Date(e.ts);
  return el("li", { class: `ev ${e.level}${fresh ? " fresh" : ""}`, "data-level": e.level },
    el("span", { class: "ev-time" }, isNaN(t) ? "" : t.toLocaleTimeString(undefined, { hour12: false })),
    el("span", { class: "ev-stage" }, e.stage),
    el("span", { class: "ev-msg" }, e.message));
}

function applyLogFilter() {
  document.querySelectorAll("#events .ev").forEach((n) => {
    n.hidden = state.logLevel !== "all" && n.dataset.level !== state.logLevel;
  });
}

function renderStepper(job) {
  const seen = new Set(state.events.map((e) => e.stage));
  const warned = new Set(state.events.filter((e) => e.level !== "info").map((e) => e.stage));
  const last = [...state.events].reverse().find((e) => AGENTS.some((a) => a.key === e.stage))?.stage;
  const running = job.status === "running" || job.status === "queued";
  const failed = job.status === "failed";
  $("stages").replaceChildren(
    ...AGENTS.map((a) => {
      let cls = "step", glyph = a.icon;
      if (seen.has(a.key)) { cls += warned.has(a.key) ? " warn" : " done"; glyph = warned.has(a.key) ? "alert" : "check"; }
      if (running && a.key === last) { cls = "step active"; glyph = a.icon; }
      if (failed && a.key === last) { cls = "step error"; glyph = "x"; }
      if (!running && !seen.has(a.key) && job.status === "completed") cls += " skipped";
      return el("li", { class: cls, title: a.desc },
        el("span", { class: "step-dot" }, icon(glyph)),
        el("span", { class: "step-label" }, a.label));
    })
  );
}

function renderLive(job) {
  if (!job) return;
  const running = job.status === "running" || job.status === "queued";
  const lastMsg = state.events.length ? state.events[state.events.length - 1].message : job.status === "queued" ? "Waiting for a free worker…" : "Starting…";
  const ic = $("live-icon");
  ic.className = `live-icon${running ? " run" : ""}`;
  ic.replaceChildren(icon(running ? "loader" : job.status === "failed" ? "alert" : "check"));
  $("live-msg").textContent = lastMsg;
  const started = new Date(job.created_at).getTime();
  const secs = job.report?.duration_s ?? ((running ? Date.now() : new Date(job.updated_at).getTime()) - started) / 1000;
  $("elapsed").textContent = fmtDuration(secs);
}

function renderFailed(job) {
  $("report-pending").hidden = true;
  $("report").hidden = false;
  $("outcome").className = "outcome bad";
  $("outcome").replaceChildren(
    el("span", { class: "outcome-icon" }, icon("alert")),
    el("div", {}, el("h3", {}, "The migration could not run"), el("p", {}, job.error || "See the agent log for details.")));
  $("kpis").replaceChildren();
  $("categories").replaceChildren(el("p", { class: "muted" }, "No analysis results."));
  $("attempts").replaceChildren();
  $("agents-usage").replaceChildren();
}

// ---------------------------------------------------------------------- report

function ring(pct, tone) {
  const r = 26, c = 2 * Math.PI * r;
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 64 64");
  svg.setAttribute("class", `ring ${tone || ""}`);
  svg.setAttribute("aria-hidden", "true");
  const bg = document.createElementNS(SVG_NS, "circle");
  const fg = document.createElementNS(SVG_NS, "circle");
  for (const n of [bg, fg]) { n.setAttribute("cx", "32"); n.setAttribute("cy", "32"); n.setAttribute("r", String(r)); }
  bg.setAttribute("class", "ring-bg");
  fg.setAttribute("class", "ring-fg");
  fg.setAttribute("stroke-dasharray", String(c));
  fg.style.strokeDashoffset = String(c);
  svg.append(bg, fg);
  requestAnimationFrame(() => requestAnimationFrame(() => (fg.style.strokeDashoffset = String(c * (1 - Math.max(0, Math.min(100, pct)) / 100)))));
  return svg;
}

function kpi(label, main, sub, extra) {
  return el("div", { class: "kpi" }, el("span", { class: "kpi-label" }, label), main, sub ? el("span", { class: "kpi-sub" }, sub) : null, extra || null);
}

function grow(node, pct) {
  requestAnimationFrame(() => requestAnimationFrame(() => (node.style.width = `${Math.max(0, Math.min(100, pct))}%`)));
  return node;
}

function renderReport(job) {
  const r = job.report;
  $("report-pending").hidden = true;
  $("report").hidden = false;

  const o = OUTCOMES[r.outcome] || OUTCOMES.unverified;
  $("outcome").className = `outcome ${o.cls}`;
  $("outcome").replaceChildren(el("span", { class: "outcome-icon" }, icon(o.icon)), el("div", {}, el("h3", {}, o.title), el("p", {}, o.text(r))));

  const m = r.modernization, t = r.original_tests, f = r.files, u = r.llm_usage;
  const removedTone = m.removed_pct >= 70 ? "ok" : m.removed_pct >= 40 ? "" : "warn";
  const testsPct = t.pass_rate === null ? 0 : t.pass_rate * 100;
  const testsTone = t.pass_rate === null ? "" : t.pass_rate === 1 ? "ok" : t.pass_rate > 0 ? "warn" : "bad";
  const changed = f.changed_by_rules + f.changed_by_llm;
  const stack = el("div", { class: "stack" });
  const total = Math.max(1, f.changed_by_rules + f.changed_by_llm + f.repaired);
  for (const [cls, n] of [["s-rules", f.changed_by_rules], ["s-llm", f.changed_by_llm], ["s-repair", f.repaired]]) stack.append(grow(el("span", { class: cls }), (100 * n) / total));
  const tokens = u.input_tokens + u.output_tokens;

  $("kpis").replaceChildren(
    kpi("Legacy patterns removed", el("div", { class: "kpi-main" }, ring(m.removed_pct, removedTone), el("span", { class: "kpi-value" }, `${m.removed_pct}%`)), `${m.total_before} → ${m.total_after} findings`),
    kpi("Original tests passing", el("div", { class: "kpi-main" }, ring(testsPct, testsTone), el("span", { class: "kpi-value" }, t.pass_rate === null ? "n/a" : `${t.classes_passing}/${t.classes}`)),
      t.pass_rate === null ? `${t.methods} test methods · not verified` : `${t.classes} classes · ${t.methods} test methods`),
    kpi("Files changed", el("span", { class: "kpi-value" }, `${changed}`), `of ${f.total} Java files · ${r.generated_tests.kept} tests generated`,
      el("div", {}, stack, el("div", { class: "stack-legend" }, el("span", {}, el("i", { class: "s-rules" }), `rules ${f.changed_by_rules}`), el("span", {}, el("i", { class: "s-llm" }), `LLM ${f.changed_by_llm}`), el("span", {}, el("i", { class: "s-repair" }), `repaired ${f.repaired}`)))),
    kpi("Time & cost", el("span", { class: "kpi-value" }, fmtDuration(r.duration_s)), `${fmtInt(u.calls)} LLM calls · ${fmtInt(tokens)} tokens · ${r.repair_attempts} repair round(s)`)
  );

  // categories: before vs after
  const cats = Object.keys({ ...m.findings_before, ...m.findings_after }).sort((a, b) => (m.findings_before[b] || 0) - (m.findings_before[a] || 0));
  const max = Math.max(1, ...cats.map((c) => m.findings_before[c] || 0));
  $("categories").replaceChildren(
    ...(cats.length ? cats.map((c) => {
      const before = m.findings_before[c] || 0, after = m.findings_after[c] || 0;
      return el("div", { class: "cat-row" },
        el("span", { class: "cat-name", title: c }, CATEGORY_LABELS[c] || c.replace(/_/g, " ")),
        el("span", { class: "cat-bars" }, grow(el("span", { class: "cat-bar before" }), (100 * before) / max), grow(el("span", { class: "cat-bar after" }), (100 * after) / max)),
        el("span", { class: `cat-num${after === 0 ? " cleared" : ""}` }, after === 0 ? `${before} → 0 ✓` : `${before} → ${after}`));
    }) : [el("p", { class: "muted" }, "No legacy patterns were detected.")])
  );

  // verification attempts
  const statusChip = { passed: "ok", skipped: "", tests_failed: "warn", compile_failed: "bad", error: "bad" };
  $("attempts").replaceChildren(
    ...r.history.map((h) => el("li", { class: "attempt" },
      el("span", { class: "attempt-n" }, String(h.attempt + 1)),
      el("div", {}, el("div", {}, h.attempt === 0 ? "Initial build" : `After repair round ${h.attempt}`),
        el("div", { class: "attempt-sub" }, h.status === "skipped" ? "sandbox disabled" : `${h.tests_passed}/${h.tests_run} tests · ${h.compile_errors} compile errors`)),
      el("span", { class: `chip ${statusChip[h.status] || ""}` }, h.status.replace("_", " "))))
  );

  // LLM calls by agent
  const byAgent = Object.entries(u.by_agent || {}).sort((a, b) => b[1] - a[1]);
  const maxCalls = Math.max(1, ...byAgent.map(([, n]) => n));
  $("agents-usage").replaceChildren(
    ...(byAgent.length ? byAgent.map(([agent, n]) => el("div", { class: "bar-row" },
      el("span", {}, agent), el("span", { class: "bar-track" }, grow(el("span", { class: "bar-fill" }), (100 * n) / maxCalls)), el("span", { class: "bar-num" }, String(n))))
      : [el("p", { class: "muted" }, r.provider === "rules" ? "Rules-only run: no LLM calls, no cost." : "No successful LLM calls in this run.")])
  );

  // build output
  const problems = [
    ...r.build.compile_errors.map((c) => ({ loc: `${c.file}:${c.line}`, msg: c.message })),
    ...r.build.failed_tests.map((ft) => ({ loc: `${ft.class_name}.${ft.test_name}`, msg: ft.message })),
  ];
  $("problems").hidden = !problems.length;
  $("count-problems").textContent = problems.length ? String(problems.length) : "";
  $("problem-list").replaceChildren(...problems.slice(0, 60).map((p) => el("li", { class: "problem" }, icon("alert"), el("div", {}, el("div", { class: "problem-loc" }, p.loc), el("div", { class: "problem-msg" }, p.msg)))));
  $("build-log").textContent = r.build.log_tail || "No build output.";
}

// ---------------------------------------------------------------------- views (tabs)

function setView(view, push = true) {
  if (!["overview", "files", "log", "build"].includes(view)) view = "overview";
  state.view = view;
  document.querySelectorAll(".tabs .tab").forEach((t) => {
    const on = t.dataset.view === view;
    t.classList.toggle("active", on);
    t.setAttribute("aria-selected", String(on));
  });
  document.querySelectorAll(".tab-view").forEach((v) => (v.hidden = v.dataset.view !== view));
  if (view === "files" && !state.selectedFile) {
    const files = filteredFiles();
    const first = files.find((f) => f.kind === "main" && f.status !== "unchanged") || files[0];
    if (first) showDiff(first.path);
  }
  if (view === "log") { const box = $("events"); box.scrollTop = box.scrollHeight; }
  if (push && state.jobId) history.replaceState(null, "", `#/jobs/${state.jobId}${view === "overview" ? "" : `/${view}`}`);
}

// ---------------------------------------------------------------------- files

function filteredFiles() {
  const q = $("file-search").value.trim().toLowerCase();
  return state.files.filter((f) => {
    if (q && !f.path.toLowerCase().includes(q)) return false;
    if (state.fileFilter === "changed") return f.status !== "unchanged";
    if (state.fileFilter === "llm") return f.llm_used;
    if (state.fileFilter === "attention") return ["fallback", "quarantined"].includes(f.status);
    return true;
  });
}

const STATUS_TONE = { migrated: "ok", repaired: "ok", added: "", unchanged: "", fallback: "bad", quarantined: "bad" };

function renderFiles() {
  $("count-files").textContent = String(state.files.filter((f) => f.status !== "unchanged").length || "");
  const files = filteredFiles();
  if (!files.length) {
    $("files").replaceChildren(el("li", { class: "empty-note" }, "No files match this filter."));
    return;
  }
  $("files").replaceChildren(
    ...files.map((f) => {
      const i = f.path.lastIndexOf("/");
      return el("li", {
        class: `file-item${f.path === state.selectedFile ? " selected" : ""}`, tabindex: "0", role: "button", title: f.path,
        onclick: () => showDiff(f.path),
        onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); showDiff(f.path); } },
      },
      el("span", { class: "file-name" }, icon("file"), el("span", {}, f.path.slice(i + 1))),
      el("span", { class: "file-dir" }, f.path.slice(0, i + 1)),
      el("span", { class: "file-tags" },
        el("span", { class: `chip ${STATUS_TONE[f.status] || ""}` }, f.status),
        f.kind !== "main" ? el("span", { class: "chip" }, f.kind.replace("_", " ")) : null,
        f.rules.length ? el("span", { class: "chip ghost-chip", title: f.rules.join(", ") }, `${f.rules.length} rule${f.rules.length > 1 ? "s" : ""}`) : null,
        f.llm_used ? el("span", { class: "chip llm-chip" }, "LLM") : null));
    })
  );
}

function resetDiff() {
  $("diff-title").textContent = "Select a file to see what changed";
  $("diff-stats").replaceChildren();
  $("diff-notes").hidden = true;
  $("diff").replaceChildren(el("div", { class: "diff-empty" }, icon("diff"), el("p", {}, "Pick a file on the left. Rule rewrites, LLM edits and repairs are shown line by line.")));
}

async function showDiff(path) {
  state.selectedFile = path;
  renderFiles();
  $("diff-title").textContent = path;
  $("diff").replaceChildren(el("div", { class: "diff-empty" }, el("div", { class: "skeleton h56" })));
  try {
    const d = await api(`/api/jobs/${state.jobId}/diff?path=${encodeURIComponent(path)}`);
    if (state.selectedFile !== path) return;
    state.diff = d;
    const meta = state.files.find((f) => f.path === path);
    const notes = [...(meta?.rules.length ? [`Rules applied: ${meta.rules.join(", ")}`] : []), ...(meta?.notes || [])];
    $("diff-notes").hidden = !notes.length;
    $("diff-notes").replaceChildren(...notes.map((n) => el("div", { class: "note" }, icon("info"), el("span", {}, n))));
    drawDiff();
  } catch (e) {
    $("diff").replaceChildren(el("div", { class: "diff-empty" }, icon("alert"), el("p", {}, e.message)));
  }
}

function parseRows(d) {
  const strip = (s) => s.replace(/\r$/, "");
  if (d.original === null || d.original === undefined) {
    return (d.migrated || "").split("\n").map((t, i) => ({ type: "add", newNo: i + 1, text: strip(t) }));
  }
  if (!d.diff) {
    return (d.migrated ?? d.original).split("\n").map((t, i) => ({ type: "ctx", oldNo: i + 1, newNo: i + 1, text: strip(t) }));
  }
  const rows = [];
  let oldNo = 0, newNo = 0, inHunk = false;
  for (const raw of d.diff.split("\n")) {
    const line = strip(raw);
    const h = line.match(/^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)/);
    if (h) { oldNo = +h[1]; newNo = +h[2]; inHunk = true; rows.push({ type: "hunk", text: line }); continue; }
    if (!inHunk || line.startsWith("\\")) continue;
    const sign = line[0], text = line.slice(1);
    if (sign === "-") rows.push({ type: "del", oldNo: oldNo++, text });
    else if (sign === "+") rows.push({ type: "add", newNo: newNo++, text });
    else if (sign === " ") rows.push({ type: "ctx", oldNo: oldNo++, newNo: newNo++, text });
  }
  return rows;
}

function highlight(text, st) {
  const frag = document.createDocumentFragment();
  const span = (cls, s) => frag.append(cls ? el("span", { class: cls }, s) : document.createTextNode(s));
  let i = 0;
  if (st.inBlock) {
    const end = text.indexOf("*/");
    if (end < 0) { span("t-com", text); return frag; }
    span("t-com", text.slice(0, end + 2));
    st.inBlock = false;
    i = end + 2;
  }
  TOKEN_RE.lastIndex = i;
  let m;
  while ((m = TOKEN_RE.exec(text))) {
    if (m.index > i) span(null, text.slice(i, m.index));
    if (m[2]) {
      const end = text.indexOf("*/", m.index + 2);
      if (end < 0) { span("t-com", text.slice(m.index)); st.inBlock = true; return frag; }
      span("t-com", text.slice(m.index, end + 2));
      i = TOKEN_RE.lastIndex = end + 2;
      continue;
    }
    const cls = m[1] ? "t-com" : m[3] || m[4] ? "t-str" : m[5] ? "t-ann" : m[6] ? "t-num" : m[7] ? "t-kw" : "t-type";
    span(cls, m[0]);
    i = TOKEN_RE.lastIndex;
    if (m[0].length === 0) TOKEN_RE.lastIndex++;
  }
  if (i < text.length) span(null, text.slice(i));
  return frag;
}

const cols = (names) => el("colgroup", {}, names.map((n) => el("col", { class: n })));

function drawDiff() {
  const d = state.diff;
  if (!d) return;
  const rows = parseRows(d);
  const adds = rows.filter((r) => r.type === "add").length, dels = rows.filter((r) => r.type === "del").length;
  $("diff-stats").replaceChildren(el("span", { class: "plus" }, `+${adds}`), el("span", { class: "minus" }, `−${dels}`));
  const oldSt = { inBlock: false }, newSt = { inBlock: false };
  const code = (row, st, cls = "") => el("td", { class: `code ${cls}` }, highlight(row.text, st));
  const ln = (n, cls = "") => el("td", { class: `ln ${cls}` }, n === undefined ? "" : String(n));
  const body = el("tbody");

  if (state.diffLayout === "unified" || d.original === null || d.original === undefined) {
    for (const r of rows) {
      if (r.type === "hunk") { body.append(el("tr", { class: "hunk" }, el("td", { colspan: "4" }, r.text))); continue; }
      const st = r.type === "del" ? oldSt : newSt;
      if (r.type === "ctx") highlight(r.text, oldSt); // keep both block-comment states in step
      body.append(el("tr", { class: r.type }, ln(r.oldNo), ln(r.newNo), el("td", { class: "sign" }, r.type === "add" ? "+" : r.type === "del" ? "−" : ""), code(r, st)));
    }
    $("diff").replaceChildren(el("table", { class: "dtable unified" }, cols(["c-ln", "c-ln", "c-sign", "c-code"]), body));
  } else {
    for (let i = 0; i < rows.length; ) {
      const r = rows[i];
      if (r.type === "hunk") { body.append(el("tr", { class: "hunk" }, el("td", { colspan: "4" }, r.text))); i++; continue; }
      if (r.type === "ctx") {
        body.append(el("tr", {}, ln(r.oldNo), code(r, oldSt), ln(r.newNo), code({ text: r.text }, newSt)));
        i++;
        continue;
      }
      const dl = [], ad = [];
      while (i < rows.length && rows[i].type === "del") dl.push(rows[i++]);
      while (i < rows.length && rows[i].type === "add") ad.push(rows[i++]);
      for (let k = 0; k < Math.max(dl.length, ad.length); k++) {
        const a = dl[k], b = ad[k];
        body.append(el("tr", {},
          a ? ln(a.oldNo, "del") : ln(undefined, "empty"), a ? code(a, oldSt, "del") : el("td", { class: "code empty" }),
          b ? ln(b.newNo, "add") : ln(undefined, "empty"), b ? code(b, newSt, "add") : el("td", { class: "code empty" })));
      }
    }
    $("diff").replaceChildren(el("table", { class: "dtable split" }, cols(["c-ln", "c-code", "c-ln", "c-code"]), body));
  }
}

// ====================================================================== welcome

function renderPipeline() {
  $("hero-pipeline").replaceChildren(
    ...AGENTS.map((a) => el("li", { class: `pipe-node${a.llm ? " llm" : ""}${a.loop ? " loop" : ""}` },
      el("div", { class: "pipe-head" }, el("span", { class: "pipe-icon" }, icon(a.icon)), el("span", { class: `chip ${a.llm ? "llm-chip" : "ghost-chip"}` }, a.llm ? "LLM" : "deterministic")),
      el("h3", {}, a.label), el("p", {}, a.desc)))
  );
}

// ====================================================================== boot

function bind() {
  document.querySelectorAll("#job-form .seg-btn[data-tab]").forEach((b) => b.addEventListener("click", () => setSourceTab(b.dataset.tab)));
  $("job-form").addEventListener("submit", submitJob);
  $("theme-toggle").addEventListener("click", toggleTheme);

  const repairs = $("max_repairs");
  repairs.addEventListener("input", () => ($("repairs-out").textContent = repairs.value));

  const file = $("file"), drop = $("drop");
  file.addEventListener("change", () => setFile(file.files[0]));
  ["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", (e) => {
    const f = e.dataTransfer?.files?.[0];
    if (!f) return;
    const dt = new DataTransfer();
    dt.items.add(f);
    file.files = dt.files;
    setFile(f);
  });
  $("git_url").addEventListener("input", checkGitUrl);

  $("refresh").addEventListener("click", async () => {
    const b = $("refresh");
    b.classList.add("spin");
    await loadJobs();
    setTimeout(() => b.classList.remove("spin"), 600);
  });
  $("job-search").addEventListener("input", renderJobs);
  $("cta-start").addEventListener("click", () => { setSourceTab("sample"); submitJob(); });

  document.querySelectorAll(".tabs .tab").forEach((t) => t.addEventListener("click", () => setView(t.dataset.view)));
  $("copy-link").addEventListener("click", () => copyText(location.href, "Link"));
  $("copy-log").addEventListener("click", () => copyText($("build-log").textContent, "Build log"));
  $("rerun").addEventListener("click", async () => {
    const j = state.job;
    if (!j) return;
    try {
      const job = await createJob({ sample: j.source_name, provider: j.provider, max_repairs: String(j.options.max_repairs), generate_tests: String(j.options.generate_tests) });
      toast("Started a new run with the same settings.", "ok", 2600);
      await loadJobs();
      navigate(`#/jobs/${job.id}`);
    } catch (e) {
      toast(e.message, "bad");
    }
  });

  document.querySelectorAll(".file-pane .fchip").forEach((c) => c.addEventListener("click", () => {
    state.fileFilter = c.dataset.filter;
    document.querySelectorAll(".file-pane .fchip").forEach((x) => x.classList.toggle("active", x === c));
    renderFiles();
  }));
  $("file-search").addEventListener("input", renderFiles);
  document.querySelectorAll(".diff-toolbar .seg-btn").forEach((b) => b.addEventListener("click", () => {
    state.diffLayout = b.dataset.layout;
    document.querySelectorAll(".diff-toolbar .seg-btn").forEach((x) => x.classList.toggle("active", x === b));
    drawDiff();
  }));
  document.querySelectorAll("[data-level]").forEach((c) => c.addEventListener("click", () => {
    state.logLevel = c.dataset.level;
    document.querySelectorAll("[data-level]").forEach((x) => x.classList.toggle("active", x === c));
    applyLogFilter();
  }));

  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); submitJob(); return; }
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName);
    if (e.key === "/" && !typing) {
      e.preventDefault();
      (state.jobId && state.view === "files" ? $("file-search") : $("job-search")).focus();
    }
    if (e.key === "Escape" && typing) document.activeElement.blur();
  });
  window.addEventListener("hashchange", route);
  setInterval(() => { if (!document.hidden) renderJobs(); }, 30000); // keep relative times fresh
}

document.addEventListener("DOMContentLoaded", () => {
  hydrateIcons();
  renderPipeline();
  bind();
  loadMeta().catch((e) => toast(e.message, "bad"));
  loadJobs().then(route);
});
