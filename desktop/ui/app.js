"use strict";

const api = window.tandem;
const $ = (id) => document.getElementById(id);
const sourceNames = { hf: "Hugging Face", ms: "ModelScope", civitai: "Civitai", ollama: "Ollama", kaggle: "Kaggle" };
const sourceKinds = { civitai: ["model"], ollama: ["model"], kaggle: ["dataset"] };
const historyStates = new Set(["done", "failed"]);
const nodes = {
  query: $("query"), source: $("source"), results: $("results"), status: $("result-status"),
  errors: $("search-errors"), tasks: $("task-rows"),
  discoverDialog: $("discover-dialog"), settingsDialog: $("settings-dialog"),
  dialog: $("resource-dialog"), preview: $("preview-form"), settings: $("settings-form")
};
const state = {
  kind: "", results: [], settings: {}, tasks: null,
  taskFilter: "all", taskSource: "", selectedTask: null,
  searchTicket: 0, previewTicket: 0, preview: null, selected: new Set(), expanded: new Set(), fileLimit: 200
};
let updateInFlight = false, queueSignature = "", taskMarkup = "", toastTimer;

let language = document.documentElement.lang;
let messages;

function t(key, values = {}) {
  return (messages?.[key] ?? key).replace(/\{(\w+)\}/g, (match, name) => values[name] ?? match);
}

async function loadLanguage() {
  const localization = await request("localization");
  language = localization.language;
  messages = localization.messages;
  document.documentElement.lang = language;
  document.querySelectorAll("[data-i18n]").forEach((node) => {
    node.textContent = t(node.dataset.i18n);
  });
  for (const attribute of ["aria-label", "title", "placeholder"]) {
    document.querySelectorAll(`[data-i18n-${attribute}]`).forEach((node) => {
      node.setAttribute(attribute, t(node.getAttribute(`data-i18n-${attribute}`)));
    });
  }
  const selector = nodes.settings.elements.language;
  selector.replaceChildren(...Object.entries(localization.languages).map(([code, label]) => new Option(label, code)));
  selector.value = language;
  $("task-sources").innerHTML = [["", t("all_sources")], ...Object.entries(sourceNames)].map(([key, label]) =>
    `<button class="filter-item" type="button" data-task-source="${key}" aria-pressed="${key === state.taskSource}">${escape(label)}</button>`).join("");
  renderTasks();
  if (state.searched) renderSearch();
  syncProxySwitch();
  showCredentialStatus();
  const connection = document.querySelector(".connection");
  $("connection-label").textContent = t({ online: "service_online", offline: "service_offline" }[connection.dataset.state] || "service_connecting");
  if (!state.tasks) {
    $("task-count").textContent = t("task_count", { count: 0 });
    $("task-transfer").querySelector("span").textContent = t("running_count", { count: 0 });
  }
  $("settings-status").textContent = "";
}

function escape(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char]);
}

function icon(name) {
  return `<i class="ph ph-${name}" aria-hidden="true"></i>`;
}

function bytes(n) {
  if (n == null) return "—";
  let i = 0;
  const units = ["B", "KiB", "MiB", "GiB", "TiB"];
  while (n >= 1024 && i < units.length - 1) {
    n /= 1024;
    i++;
  }
  return `${i ? n.toFixed(1) : n} ${units[i]}`;
}

function progress(received, total) {
  return total > 0 ? Math.min(100, Math.round(received / total * 100)) : null;
}

async function request(method, params = {}) {
  const reply = await api.request(method, params);
  if (reply.error) throw new Error(messages?.[reply.errorKey] ?? reply.error);
  return reply.value;
}

function empty(symbol, title, message) {
  return `<div class="empty"><span class="empty-icon">${icon(symbol)}</span><strong>${escape(title)}</strong><p>${escape(message)}</p></div>`;
}

function openWorkspace(name) {
  if (name === "direct") return openPreview();
  const dialog = nodes[name + "Dialog"];
  if (!dialog || dialog.open) return;
  dialog.showModal();
  if (name === "discover") {
    nodes.query.focus();
  } else {
    void loadSettings();
    void refreshCredentials();
  }
}

function toast(message) {
  const label = $("notification");
  label.hidden = false;
  label.textContent = message;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { label.hidden = true; }, 4200);
}

async function search() {
  const query = nodes.query.value.trim();
  if (!query) return;
  const ticket = ++state.searchTicket;
  nodes.status.textContent = t("searching");
  nodes.errors.hidden = true;
  try {
    const { results, errors } = await request("search", { query, source: nodes.source.value, kind: state.kind });
    if (ticket !== state.searchTicket) return;
    state.results = results;

    const errorsList = Object.entries(errors);
    state.searched = { unavailable: Boolean(nodes.source.value && errorsList.length) };
    renderSearch();
    nodes.errors.open = Boolean(nodes.source.value && errorsList.length);
    nodes.errors.hidden = !errorsList.length;
    nodes.errors.querySelector("ul").innerHTML = errorsList.map(([key, value]) =>
      `<li>${escape(sourceNames[key] || key)} · ${escape(value)}</li>`).join("");
  } catch (error) {
    if (ticket !== state.searchTicket) return;
    state.searched = { error: error.message };
    renderSearch();
  }
}

function renderSearch() {
  const { error, unavailable } = state.searched;
  nodes.status.textContent = error ? "" : t("result_count", { count: state.results.length });
  if (error) {
    nodes.results.innerHTML = empty("globe-simple", t("search_failed"), error);
    return;
  }
  if (!state.results.length) {
    nodes.results.innerHTML = unavailable ?
      empty("globe-simple", t("source_unavailable"), t("search_error_hint")) :
      empty("magnifying-glass", t("no_results"), t("search_other_filters"));
    return;
  }
  const header = `<div class="table-head"><span>${escape(t("resource_name"))}</span><span>${escape(t("source"))}</span><span class="kind-name">${escape(t("kind"))}</span><span class="text-right">${escape(t("actions"))}</span></div>`;
  nodes.results.innerHTML = header + state.results.map((row, index) => {
    const dataset = row.kind === "dataset";
    const title = row.title === row.name ? row.name.split("/").at(-1) : row.title;
    return `<div class="result-row">
      <div class="resource-name">
        <span class="resource-icon ${dataset ? "dataset" : ""}">${icon(dataset ? "database" : "cube")}</span>
        <div class="min-w-0"><strong title="${escape(row.title)}">${escape(title)}</strong><small title="${escape(row.name)}">${escape(row.name)}</small></div>
      </div>
      <span class="source-name">${escape(sourceNames[row.source] || row.source)}</span>
      <span class="kind-name">${escape(t(dataset ? "dataset_single" : "model_single"))}</span>
      <div class="resource-actions">
        <button class="button row-open button-quiet" data-preview="${index}">${escape(t("files"))}</button>
        <button class="button icon-button" data-source-link="${index}" title="${escape(t("open_source"))}" aria-label="${escape(t("open_source"))}">${icon("arrow-up-right")}</button>
      </div>
    </div>`;
  }).join("");
}

async function openPreview(result) {
  const form = nodes.preview;
  form.reset();
  ++state.previewTicket;
  state.preview = null;
  state.selected.clear();
  $("file-results").hidden = true;
  $("download").disabled = true;
  $("file-status").textContent = "";
  $("read-files").disabled = false;
  $("direct-fields").hidden = Boolean(result);
  $("dialog-title").textContent = result?.title || t("direct");
  $("dialog-subtitle").textContent = result ? `${sourceNames[result.source]} · ${result.name}` : t("reference_hint");
  form.elements.reference.value = result?.name || "";
  form.elements.source.value = result?.source || "";
  form.elements.kind.value = result?.kind || "";
  form.elements.destination.value = state.settings.destination || "";
  nodes.dialog.showModal();
  if (result) await readFiles();
  else form.elements.reference.focus();
}

async function readFiles() {
  const fields = nodes.preview.elements;
  const reference = fields.reference.value.trim();
  if (!reference) return;
  const ticket = ++state.previewTicket;
  state.preview = null;
  $("file-results").hidden = true;
  $("download").disabled = true;
  $("file-status").textContent = t("reading_files");
  $("read-files").disabled = true;
  try {
    const value = await request("resolve", {
      reference, source: fields.source.value, kind: fields.kind.value,
      revision: fields.revision.value.trim(), pattern: fields.pattern.value
    });
    if (ticket !== state.previewTicket || !nodes.dialog.open) return;
    state.preview = value;
    state.fileTree = buildFileTree(value.files);
    state.expanded.clear();
    state.selected = new Set(value.files.map((_, index) => index));
    state.fileLimit = 200;
    $("file-status").textContent = "";
    renderFiles();
  } catch (error) {
    if (ticket === state.previewTicket) $("file-status").textContent = error.message;
  } finally {
    if (ticket === state.previewTicket) $("read-files").disabled = false;
  }
}

function updateSelection() {
  const count = state.selected.size;
  const all = $("check-all");
  all.checked = count === state.preview.files.length && count > 0;
  all.indeterminate = count > 0 && !all.checked;
  $("file-count").textContent = t("files_selected", { count, total: state.preview.files.length });
  $("download").disabled = count === 0;
  $("file-list").querySelectorAll("input[data-node]").forEach((checkbox) => {
    const node = state.fileTree.byId.get(Number(checkbox.dataset.node));
    const selected = node.indices.filter((index) => state.selected.has(index)).length;
    checkbox.checked = selected === node.indices.length;
    checkbox.indeterminate = selected > 0 && !checkbox.checked;
  });
}

function renderFiles() {
  let remaining = state.fileLimit;
  let hasMore = false;
  function entries(directory) {
    let html = "";
    for (const node of directory.children.values()) {
      if (remaining-- <= 0) {
        hasMore = true;
        break;
      }
      const expanded = state.expanded.has(node.id);
      const label = escape(node.name);
      const toggle = node.children ?
        `<button type="button" class="tree-expand" data-expand="${node.id}" aria-expanded="${expanded}" aria-label="${escape(t(expanded ? "collapse" : "expand"))} ${label}">${icon("caret-down")}</button>` : "";
      html += `<li><div class="file-row ${node.children ? "folder-row" : ""}">${toggle}
        <label title="${escape(node.file?.path ?? node.name)}"><input type="checkbox" data-node="${node.id}">
        ${icon(node.children ? "folder-open" : "file")}<span>${label}</span></label>
        <small>${node.children ? escape(t("file_count", { count: node.indices.length })) : bytes(node.file.size)}</small>
        </div>${expanded ? `<ul>${entries(node)}</ul>` : ""}</li>`;
    }
    return html;
  }
  $("file-results").hidden = false;
  const tree = entries(state.fileTree.root);
  $("file-list").innerHTML = `<ul class="file-tree">${tree}</ul>` + (hasMore ?
    `<button id="more-files" type="button" class="button button-quiet m-2">${escape(t("more_files"))}</button>` : "");
  updateSelection();
}

async function enqueue() {
  const fields = nodes.preview.elements;
  const button = $("download");
  button.disabled = true;
  $("file-status").textContent = t("adding_queue");
  try {
    const { ids } = await request("enqueue", {
      preview: state.preview.id, indices: [...state.selected],
      destination: fields.destination.value.trim(), flat: fields.flat.checked
    });
    nodes.dialog.close();
    nodes.discoverDialog.close();
    showQueue("queue");
    toast(t("queued_files", { count: ids.length }));
  } catch (error) {
    $("file-status").textContent = error.message;
    button.disabled = false;
  }
}

function remainingTime(eta) {
  if (eta == null) return "—";
  if (eta < 60) return t("seconds", { seconds: eta });
  if (eta < 3600) return t("minutes_seconds", { minutes: Math.floor(eta / 60), seconds: eta % 60 });
  return t("hours_minutes", { hours: Math.floor(eta / 3600), minutes: Math.floor(eta / 60) % 60 });
}

function taskAction(row) {
  if (["running", "queued"].includes(row?.state)) return "pause";
  if (["paused", "failed"].includes(row?.state)) return "resume";
  return "";
}

function rowButton(id, type, action, symbol, title) {
  return `<button class="row-action" type="button" data-${type}-action="${action}" data-task="${id}"
    aria-label="${escape(title)}" title="${escape(title)}">${icon(symbol)}</button>`;
}

function taskRow(row, dateFormat) {
  const complete = historyStates.has(row.state);
  const pct = progress(row.received, row.total);
  const action = taskAction(row);
  const actionLabel = action === "pause" ? "pause" : row.state === "failed" ? "retry" : "resume";
  const time = Date.parse(row.updated?.replace(" ", "T") + "Z");
  return `<tr data-row="${row.id}" class="${row.id === state.selectedTask ? "selected-task" : ""}">
    <td><button class="task-name" type="button" data-task="${row.id}" data-select-task aria-pressed="${row.id === state.selectedTask}" title="${escape(row.path)}">
      <span class="task-file-icon">${icon("file")}</span>
      <span class="task-name-text"><strong>${escape(row.path)}</strong><small title="${escape(row.error || row.repo)}">${escape(row.error || row.repo)}</small></span>
    </button></td>
    <td><span class="task-source" data-source="${escape(row.source)}">${escape(sourceNames[row.source] || row.source)}</span></td>
    <td>${bytes(row.total ?? row.received)}</td>
    <td><span class="task-state" data-status="${escape(row.state)}"><span></span>${escape(t("state_" + row.state))}</span>
      ${!complete && pct !== null ? `<div class="task-progress"><progress max="100" value="${pct}" aria-label="${escape(t("file_progress"))}"></progress><span>${pct}%</span></div>` : ""}</td>
    <td>${remainingTime(row.eta)}</td>
    <td>${row.speed == null ? "—" : bytes(row.speed) + "/s"}</td>
    <td>${Number.isFinite(time) ? escape(dateFormat.format(time)) : "—"}</td>
    <td><div class="task-actions">
      ${complete ? rowButton(row.id, "history", "copy", "copy", t("copy_path")) + rowButton(row.id, "history", "folder", "folder-open", t("open_folder")) : ""}
      ${action ? rowButton(row.id, "task", action, { pause: "pause", resume: "play", retry: "arrow-clockwise" }[actionLabel], t(actionLabel)) : ""}
    </div></td>
  </tr>`;
}

function updateSelectionActions(rows) {
  const selected = rows.find((row) => row.id === state.selectedTask);
  const action = taskAction(selected);
  for (const button of document.querySelectorAll("[data-command]")) {
    const command = button.dataset.command;
    button.disabled = ["copy", "folder"].includes(command) ? !historyStates.has(selected?.state) : command !== action;
    if (command === "resume") {
      (button.querySelector("span") || button).textContent = t(selected?.state === "failed" ? "retry" : "resume");
    }
  }
}

function renderTasks() {
  if (!state.tasks) return;
  const { queue, history } = state.tasks;
  const groups = { all: [...queue, ...history].sort((a, b) => b.id - a.id), queue,
    done: history.filter((row) => row.state === "done"), failed: history.filter((row) => row.state === "failed") };
  const fromSelectedSource = (row) => !state.taskSource || row.source === state.taskSource;
  const rows = groups[state.taskFilter].filter(fromSelectedSource);
  if (!rows.some((row) => row.id === state.selectedTask)) state.selectedTask = null;
  for (const item of document.querySelectorAll("[data-task-filter]")) {
    const key = item.dataset.taskFilter;
    item.setAttribute("aria-pressed", key === state.taskFilter);
    const count = item.querySelector("[data-count]");
    if (count) count.textContent = groups[key].filter(fromSelectedSource).length;
  }
  for (const item of document.querySelectorAll("[data-task-source]")) {
    item.setAttribute("aria-pressed", item.dataset.taskSource === state.taskSource);
  }
  const focus = document.activeElement?.dataset;
  const dateFormat = new Intl.DateTimeFormat(language, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
  const html = rows.map((row) => taskRow(row, dateFormat)).join("");
  if (html !== taskMarkup) {
    taskMarkup = html;
    nodes.tasks.innerHTML = html;
    if (focus?.task && !nodes.dialog.open) {
      const row = nodes.tasks.querySelector(`[data-row="${Number(focus.task)}"]`);
      const action = focus.historyAction ? `[data-history-action="${focus.historyAction}"]` : "[data-task-action]";
      const target = !("selectTask" in focus) && row?.querySelector(action) || row?.querySelector("[data-select-task]");
      (target || nodes.tasks.closest(".task-scroll")).focus({ preventScroll: true });
    }
  }
  $("task-heading").textContent = t("filter_" + state.taskFilter);
  $("task-source-label").hidden = !state.taskSource;
  $("task-source-label").textContent = sourceNames[state.taskSource] || "";
  $("task-empty").hidden = rows.length > 0;
  $("task-empty").innerHTML = groups.all.length
    ? empty("funnel-simple", t("no_matching_tasks"), t("change_task_filters"))
    : empty("tray", t("no_downloads"), t("start_download"));
  $("task-count").textContent = t("task_count", { count: rows.length });
  const running = queue.filter((row) => row.state === "running");
  const speed = running.reduce((total, row) => total + (row.speed || 0), 0);
  $("task-transfer").querySelector("span").textContent = t("running_count", { count: running.length }) + (speed ? ` · ${bytes(speed)}/s` : "");
  updateSelectionActions(rows);
}

async function updateQueue() {
  if (updateInFlight) return;
  updateInFlight = true;
  try {
    if (!messages) await loadLanguage();
    const tasks = await request("tasks", { history: true });
    const signature = JSON.stringify(tasks);
    if (signature !== queueSignature) {
      queueSignature = signature;
      state.tasks = tasks;
      renderTasks();
    }
    document.querySelector(".connection").dataset.state = "online";
    $("connection-label").textContent = t("service_online");
  } catch {
    document.querySelector(".connection").dataset.state = "offline";
    $("connection-label").textContent = messages ? t("service_offline") : $("connection-label").dataset.offline;
  } finally {
    updateInFlight = false;
  }
}

function showQueue(filter = "all") {
  state.taskFilter = filter;
  state.taskSource = "";
  renderTasks();
  void updateQueue();
}

function syncProxySwitch() {
  const { proxy, proxy_enabled } = nodes.settings.elements;
  proxy.disabled = !proxy_enabled.checked;
  proxy.required = proxy_enabled.checked;
  $("proxy-state").textContent = proxy_enabled.checked ? t("enabled") : t("disabled");
}

async function loadSettings() {
  try {
    state.settings = await request("settings");
    if (language !== state.settings.language) await loadLanguage();
    if (nodes.settingsDialog.open) {
      for (const [key, value] of Object.entries(state.settings)) {
        const input = nodes.settings.elements[key];
        if (input?.type === "checkbox") input.checked = Boolean(value);
        else if (input) input.value = value;
      }
      syncProxySwitch();
    }
  } catch (error) {
    $("settings-status").textContent = error.message;
  }
}

async function saveSettings() {
  const settings = Object.fromEntries(new FormData(nodes.settings));
  settings.workers = Number(settings.workers);
  settings.proxy = nodes.settings.elements.proxy.value;
  settings.proxy_enabled = nodes.settings.elements.proxy_enabled.checked;
  try {
    state.settings = await request("configure", { settings });
    if (language !== state.settings.language) await loadLanguage();
    $("settings-status").textContent = t("settings_saved");
  } catch (error) {
    $("settings-status").textContent = error.message;
  }
}

let credentialStates = {};
let credentialRevision = 0;

function showCredentialStatus() {
  const current = credentialStates[$("auth-source").value];
  $("auth-status").textContent = t(current ? "auth_" + current : "auth_hint");
  $("auth-remove").disabled = !["saved", "environment_saved"].includes(current);
}

async function refreshCredentials() {
  const revision = ++credentialRevision;
  try {
    const states = await request("auth_status");
    if (revision !== credentialRevision) return;
    credentialStates = states;
    showCredentialStatus();
  } catch (error) {
    if (revision === credentialRevision) $("auth-status").textContent = error.message;
  }
}

async function updateCredential(method) {
  ++credentialRevision;
  const form = $("auth-form");
  const source = $("auth-source").value;
  const tokenInput = $("auth-token");
  const args = method === "auth_set" ? { source, token: tokenInput.value } : { source };
  if (method === "auth_set") tokenInput.value = "";
  const save = form.querySelector('button[type="submit"]');
  $("auth-source").disabled = true;
  $("auth-remove").disabled = true;
  save.disabled = true;
  try {
    credentialStates[source] = await request(method, args);
    showCredentialStatus();
  } catch (error) {
    showCredentialStatus();
    $("auth-status").textContent = error.message;
  } finally {
    $("auth-source").disabled = false;
    save.disabled = false;
  }
}

$("auth-form").addEventListener("submit", (event) => { event.preventDefault(); void updateCredential("auth_set"); });
$("auth-source").addEventListener("change", () => {
  $("auth-token").value = "";
  showCredentialStatus();
});
$("auth-remove").addEventListener("click", () => void updateCredential("auth_remove"));

$("search-form").addEventListener("submit", (event) => { event.preventDefault(); void search(); });
nodes.preview.addEventListener("submit", (event) => { event.preventDefault(); void readFiles(); });
nodes.settings.addEventListener("submit", (event) => { event.preventDefault(); void saveSettings(); });
nodes.settings.elements.proxy_enabled.addEventListener("change", syncProxySwitch);
nodes.source.addEventListener("change", () => {
  const allowed = sourceKinds[nodes.source.value] ?? ["model", "dataset"];
  if (state.kind && !allowed.includes(state.kind)) state.kind = "";
  document.querySelectorAll("[data-kind]").forEach((button) => {
    button.disabled = Boolean(button.dataset.kind && !allowed.includes(button.dataset.kind));
    button.setAttribute("aria-pressed", button.dataset.kind === state.kind);
  });
  if (nodes.query.value.trim()) void search();
});
nodes.tasks.addEventListener("click", (event) => {
  const row = event.target.closest("[data-row]");
  if (!row) return;
  const previous = nodes.tasks.querySelector(".selected-task");
  previous?.classList.remove("selected-task");
  previous?.querySelector("[data-select-task]").setAttribute("aria-pressed", "false");
  state.selectedTask = Number(row.dataset.row);
  row.classList.add("selected-task");
  row.querySelector("[data-select-task]").setAttribute("aria-pressed", "true");
  updateSelectionActions([...state.tasks.queue, ...state.tasks.history]);
});
$("download").addEventListener("click", () => void enqueue());
nodes.dialog.addEventListener("close", () => { ++state.previewTicket; });
$("check-all").addEventListener("change", (event) => {
  state.selected = new Set(event.target.checked ? state.preview.files.map((_, index) => index) : []);
  updateSelection();
});
$("file-list").addEventListener("change", (event) => {
  if (event.target.type !== "checkbox") return;
  const node = state.fileTree.byId.get(Number(event.target.dataset.node));
  for (const index of node.indices) {
    if (event.target.checked) state.selected.add(index);
    else state.selected.delete(index);
  }
  updateSelection();
});
$("file-list").addEventListener("click", (event) => {
  const toggle = event.target.closest("[data-expand]");
  if (toggle) {
    const id = Number(toggle.dataset.expand);
    if (!state.expanded.delete(id)) state.expanded.add(id);
    renderFiles();
    $("file-list").querySelector(`[data-expand="${id}"]`)?.focus({ preventScroll: true });
  } else if (event.target.id === "more-files") {
    state.fileLimit += 200;
    renderFiles();
    $("more-files")?.focus();
  }
});
const menus = [...document.querySelectorAll(".app-menu")];
document.addEventListener("click", async (event) => {
  const activeMenu = event.target.closest(".app-menu");
  const menuAction = event.target.closest(".menu-items button");
  for (const menu of menus) {
    if (menu !== activeMenu || menuAction) menu.open = false;
  }
  if (menuAction) activeMenu.querySelector("summary").focus();
  const button = event.target.closest("button");
  if (!button) return;
  const item = button.dataset;
  try {
    if (item.open) {
      await openWorkspace(item.open);
      return;
    }
    if ("kind" in item) {
      state.kind = item.kind;
      document.querySelectorAll("[data-kind]").forEach((filter) => filter.setAttribute("aria-pressed", filter === button));
      if (nodes.query.value.trim()) await search();
    }
    if ("preview" in item) await openPreview(state.results[Number(item.preview)]);
    if ("sourceLink" in item) await api.openSource(state.results[Number(item.sourceLink)].url);
    if ("close" in item) button.closest("dialog").close();
    if (item.folder) {
      const value = await api.folder();
      if (value) nodes[item.folder].elements.destination.value = value;
    }
    if ("taskFilter" in item || "taskSource" in item) {
      if ("taskFilter" in item) state.taskFilter = item.taskFilter;
      if ("taskSource" in item) state.taskSource = item.taskSource;
      renderTasks();
    }
    const id = Number(item.task) || state.selectedTask;
    const historyAction = item.historyAction || (["copy", "folder"].includes(item.command) ? item.command : "");
    const control = item.taskAction || (["pause", "resume"].includes(item.command) ? item.command : "");
    if (historyAction && id) {
      const result = await api.historyAction(historyAction, id);
      if (result.error) throw new Error(result.error);
      if (historyAction === "copy") toast(t("path_copied"));
    }
    if (control && id) {
      await request(control, { id });
      await updateQueue();
    }
  } catch (error) {
    toast(error.message);
  }
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    const menu = menus.find((item) => item.open);
    if (menu) {
      menu.open = false;
      menu.querySelector("summary").focus();
      event.preventDefault();
    }
  }
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k" &&
      !nodes.dialog.open && !nodes.settingsDialog.open) {
    event.preventDefault();
    void openWorkspace("discover");
    nodes.query.focus();
  }
});
if (navigator.platform.toLowerCase().includes("mac")) {
  document.querySelector(".search-box kbd").textContent = "⌘ K";
}
api.onQueue(() => showQueue("queue"));
async function initialize() {
  try {
    await loadLanguage();
    await loadSettings();
  } catch (error) {
    toast(error.message);
  }
  void updateQueue();
  setInterval(updateQueue, 1300);
}

void initialize();
