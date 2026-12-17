"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const STATUS_LABEL = { open: "Open", in_progress: "In progress", resolved: "Resolved" };

const state = {
  me: null,
  projects: [],
  project: null,
  members: [],
  issues: [],
  filters: { status: "", priority: "", assignee: "", q: "" },
  editingIssue: null,
};

/* ---------- API helper ---------- */
async function api(path, { method = "GET", data } = {}) {
  const opts = { method, headers: {}, credentials: "same-origin" };
  if (data !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(data);
  }
  const res = await fetch("/api" + path, opts);
  if (res.status === 401) { window.location = "/login"; throw new Error("Not logged in"); }
  if (res.status === 204) return null;
  const json = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(json.error || "Request failed (" + res.status + ")");
  return json;
}

/* All user-supplied text is inserted with textContent, never innerHTML. */
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  Object.entries(props).forEach(([k, v]) => {
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v);
  });
  children.flat().forEach(c => c != null && node.append(c));
  return node;
}
const pill = (kind, label) => el("span", { class: "pill " + kind, text: label });
const showError = (id, msg) => { const n = $(id); n.textContent = msg; n.hidden = !msg; };
const isPrivileged = () => ["admin", "developer"].includes(state.me.role);

/* ---------- Projects ---------- */
async function loadProjects(selectId) {
  state.projects = await api("/projects");
  renderProjects();
  const target = state.projects.find(p => p.id === (selectId ?? state.project?.id)) || null;
  if (target) await selectProject(target.id); else showWelcome();
}

function renderProjects() {
  const list = $("#project-list");
  list.replaceChildren();
  state.projects.forEach(p => {
    const btn = el("button", { type: "button", "aria-current": String(state.project?.id === p.id), onclick: () => selectProject(p.id) },
      el("span", { text: p.name }), el("span", { class: "count", text: String(p.open_issues) }));
    list.append(el("li", {}, btn));
  });
  $("#no-projects").hidden = state.projects.length > 0;
}

function showWelcome() {
  state.project = null;
  $("#content").hidden = true;
  $("#welcome").hidden = false;
  renderProjects();
}

async function selectProject(id) {
  state.project = state.projects.find(p => p.id === id);
  state.members = await api(`/projects/${id}/members`);
  $("#welcome").hidden = true;
  $("#content").hidden = false;
  $("#project-name").textContent = state.project.name;
  $("#project-desc").textContent = state.project.description || "No description";
  renderProjects();
  await refreshIssues();
}

/* ---------- Issues ---------- */
async function refreshIssues() {
  if (!state.project) return;
  const f = state.filters;
  const qs = new URLSearchParams();
  Object.entries(f).forEach(([k, v]) => v && qs.set(k, v));
  const [issues, stats] = await Promise.all([
    api(`/projects/${state.project.id}/issues?${qs}`),
    api(`/projects/${state.project.id}/stats`),
  ]);
  state.issues = issues;
  renderStats(stats);
  renderIssues();
}

function renderStats(s) {
  const box = $("#stats");
  box.replaceChildren();
  const tile = (cls, n, label) => el("div", { class: "stat " + cls }, el("b", { text: String(n) }), el("span", { text: label }));
  box.append(
    tile("open", s.by_status.open, "Open"),
    tile("in_progress", s.by_status.in_progress, "In progress"),
    tile("resolved", s.by_status.resolved, "Resolved"),
    tile("critical", s.open_by_priority.critical, "Critical (unresolved)"),
  );
}

function renderIssues() {
  const list = $("#issue-list");
  list.replaceChildren();
  state.issues.forEach(i => {
    const meta = `#${i.id} · reported by ${i.reporter_name} · ${i.assignee_name ? "assigned to " + i.assignee_name : "unassigned"} · updated ${i.updated_at}`;
    const card = el("button", { type: "button", class: "issue", onclick: () => openIssue(i) },
      el("div", { class: "issue-top" }, pill(i.priority, i.priority), pill(i.status, STATUS_LABEL[i.status]), el("span", { class: "issue-title", text: i.title })),
      el("div", { class: "issue-meta", text: meta }));
    list.append(el("li", {}, card));
  });
  $("#no-issues").hidden = state.issues.length > 0;
}

/* Fill the assignee dropdown (in the dialog and the filter bar) */
function fillAssigneeOptions(selectedId) {
  const sel = $("#i-assignee");
  sel.replaceChildren(el("option", { value: "", text: "Unassigned" }));
  state.members.forEach(m => sel.append(el("option", { value: String(m.id), text: m.username })));
  sel.value = selectedId ? String(selectedId) : "";
}

function openIssue(issue) {
  state.editingIssue = issue;
  const isNew = !issue;
  const isOwner = issue && issue.reporter_id === state.me.id;
  const canEditContent = isNew || isPrivileged() || isOwner;
  const canEditWorkflow = !isNew && isPrivileged();

  $("#issue-dialog-title").textContent = isNew ? "New issue" : `Issue #${issue.id}`;
  $("#i-title").value = issue?.title ?? "";
  $("#i-desc").value = issue?.description ?? "";
  $("#i-priority").value = issue?.priority ?? "medium";
  $("#i-status").value = issue?.status ?? "open";
  fillAssigneeOptions(issue?.assignee_id);

  ["#i-title", "#i-desc", "#i-priority"].forEach(s => { $(s).disabled = !canEditContent; });
  ["#i-status", "#i-assignee"].forEach(s => { $(s).disabled = !canEditWorkflow; });
  // Status and assignee only make sense once the issue exists
  $("#i-status").closest("label").hidden = isNew;
  $("#i-assignee").closest("label").hidden = isNew;
  $("#i-delete").hidden = isNew || !(state.me.role === "admin" || isOwner);
  showError("#issue-error", "");
  $("#issue-dialog").showModal();
}

$("#issue-form").addEventListener("submit", async e => {
  e.preventDefault();
  const issue = state.editingIssue;
  try {
    if (!issue) {
      await api(`/projects/${state.project.id}/issues`, {
        method: "POST",
        data: { title: $("#i-title").value, description: $("#i-desc").value, priority: $("#i-priority").value },
      });
    } else {
      const data = {};
      const isOwner = issue.reporter_id === state.me.id;
      if (isPrivileged() || isOwner) {
        data.title = $("#i-title").value; data.description = $("#i-desc").value; data.priority = $("#i-priority").value;
      }
      if (isPrivileged()) {
        data.status = $("#i-status").value;
        data.assignee_id = $("#i-assignee").value ? Number($("#i-assignee").value) : null;
      }
      await api(`/issues/${issue.id}`, { method: "PATCH", data });
    }
    $("#issue-dialog").close();
    await loadProjects(state.project.id);
  } catch (err) { showError("#issue-error", err.message); }
});

$("#i-delete").addEventListener("click", async () => {
  if (!confirm("Delete this issue permanently?")) return;
  try {
    await api(`/issues/${state.editingIssue.id}`, { method: "DELETE" });
    $("#issue-dialog").close();
    await loadProjects(state.project.id);
  } catch (err) { showError("#issue-error", err.message); }
});

$("#btn-new-issue").addEventListener("click", () => openIssue(null));

/* ---------- Filters ---------- */
$("#status-tabs").addEventListener("click", e => {
  const tab = e.target.closest(".tab");
  if (!tab) return;
  document.querySelectorAll(".tab").forEach(t => { t.classList.toggle("active", t === tab); t.setAttribute("aria-selected", String(t === tab)); });
  state.filters.status = tab.dataset.status;
  refreshIssues();
});
$("#f-priority").addEventListener("change", e => { state.filters.priority = e.target.value; refreshIssues(); });
$("#f-assignee").addEventListener("change", e => { state.filters.assignee = e.target.value; refreshIssues(); });
let searchTimer;
$("#f-q").addEventListener("input", e => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => { state.filters.q = e.target.value.trim(); refreshIssues(); }, 250);
});

/* ---------- Projects dialog ---------- */
$("#btn-new-project").addEventListener("click", () => {
  $("#p-name").value = ""; $("#p-desc").value = ""; showError("#project-error", "");
  $("#project-dialog").showModal();
});
$("#project-form").addEventListener("submit", async e => {
  e.preventDefault();
  try {
    const p = await api("/projects", { method: "POST", data: { name: $("#p-name").value, description: $("#p-desc").value } });
    $("#project-dialog").close();
    await loadProjects(p.id);
  } catch (err) { showError("#project-error", err.message); }
});

/* ---------- Members dialog ---------- */
async function openMembers() {
  showError("#members-error", "");
  state.members = await api(`/projects/${state.project.id}/members`);
  const list = $("#members-list");
  list.replaceChildren();
  state.members.forEach(m => list.append(el("li", {}, el("span", { text: m.username }), el("span", { class: "muted", text: m.role }))));
  const canAdd = state.me.role === "admin" || state.project.owner_id === state.me.id;
  $("#member-form").hidden = !canAdd;
  $("#members-dialog").showModal();
}
$("#btn-members").addEventListener("click", openMembers);
$("#member-form").addEventListener("submit", async e => {
  e.preventDefault();
  try {
    await api(`/projects/${state.project.id}/members`, { method: "POST", data: { username: $("#m-username").value } });
    $("#m-username").value = "";
    await openMembers();
  } catch (err) { showError("#members-error", err.message); }
});

/* ---------- Users dialog (admin) ---------- */
async function openUsers() {
  const users = await api("/users");
  const body = $("#users-body");
  body.replaceChildren();
  users.forEach(u => {
    const select = el("select", { "aria-label": "Role for " + u.username },
      ...["admin", "developer", "reporter"].map(r => el("option", { value: r, text: r })));
    select.value = u.role;
    select.disabled = u.id === state.me.id;
    select.addEventListener("change", async () => {
      try { await api(`/users/${u.id}`, { method: "PATCH", data: { role: select.value } }); }
      catch (err) { alert(err.message); select.value = u.role; }
    });
    body.append(el("tr", {}, el("td", { text: u.username }), el("td", { text: u.email }), el("td", {}, select)));
  });
  $("#users-dialog").showModal();
}
$("#btn-users").addEventListener("click", openUsers);

/* ---------- Dialog close buttons ---------- */
document.querySelectorAll("[data-close]").forEach(b => b.addEventListener("click", () => b.closest("dialog").close()));

/* ---------- Boot ---------- */
(async function init() {
  state.me = await api("/me");
  $("#who").textContent = `${state.me.username} (${state.me.role})`;
  $("#btn-users").hidden = state.me.role !== "admin";
  $("#btn-new-project").hidden = !isPrivileged();
  await loadProjects();
})();
