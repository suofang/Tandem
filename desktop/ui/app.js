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
  shareDialog: $("share-dialog"), aboutDialog: $("about-dialog"),
  dialog: $("resource-dialog"), preview: $("preview-form"), downloadSettings: $("download-settings")
};
const state = {
  kind: "", results: [], settings: {}, tasks: null,
  taskFilter: "all", taskSource: "", visibleTasks: [], selectedTasks: new Set(), selectionAnchor: null,
  searchTicket: 0, previewTicket: 0, preview: null, selected: new Set(), expanded: new Set(), fileLimit: 200
};
let updateInFlight = false, queueSignature = "", taskMarkup = "", toastTimer;

let language = document.documentElement.lang;
let messages;
let updateState;
let appInfo;
const settingsForms = nodes.settingsDialog.querySelectorAll("form[data-panel]:not(#auth-form)");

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
  for (const attribute of ["aria-label", "title", "placeholder", "alt"]) {
    document.querySelectorAll(`[data-i18n-${attribute}]`).forEach((node) => {
      node.setAttribute(attribute, t(node.getAttribute(`data-i18n-${attribute}`)));
    });
  }
  const selector = $("appearance-settings").elements.language;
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
  renderUpdate();
  renderAppInfo();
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

async function openWorkspace(name) {
  if (name === "direct") return openPreview();
  const dialog = nodes[name + "Dialog"];
  if (!dialog || dialog.open) return;
  if (name === "share" || name === "about") {
    appInfo ??= await api.info();
    renderAppInfo();
  }
  if (dialog.open) return;
  dialog.showModal();
  if (name === "discover") {
    nodes.query.focus();
  } else if (name === "settings") {
    $("auth-token").value = "";
    void loadSettings(true);
    void refreshCredentials();
  }
}

function renderAppInfo() {
  if (!appInfo) return;
  $("share-text").textContent = t("share_text");
  $("share-download-url").textContent = appInfo.downloadUrl;
  $("about-version").textContent = appInfo.version;
  $("about-hash").textContent = appInfo.hash || t("unavailable_value");
  $("about-project").textContent = appInfo.projectUrl;
  $("share-status").textContent = "";
}

function renderUpdate() {
  const key = updateState === undefined ? "update_checking"
    : !updateState ? "update_failed" : updateState.available ? "update_available" : "update_current";
  $("update-status").textContent = t(key, { version: updateState?.version });
  $("update-open").hidden = !updateState?.available;
  $("update-retry").hidden = updateState !== null;
}

async function refreshUpdate(action) {
  if (action === "retry") {
    updateState = undefined;
    renderUpdate();
  }
  try {
    updateState = await api.update(action);
  } catch {
    updateState = null;
  }
  renderUpdate();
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

const taskActions = {
  pause: { label: "pause", symbol: "pause", states: ["queued", "running"] },
  resume: { label: "resume", symbol: "play", states: ["paused"] },
  restart: { label: "restart_download", symbol: "arrow-clockwise", states: ["failed"] },
  folder: { label: "open_folder", symbol: "folder-open" },
  source: { label: "open_website", symbol: "arrow-up-right" },
  copy: { label: "copy_url", symbol: "copy" },
  delete: { label: "delete_tasks", symbol: "trash" },
};

function eligible(action, row) {
  const states = taskActions[action].states;
  return states ? states.includes(row.state) : action !== "delete" || row.state !== "deleting";
}

function actionButton(action, row) {
  const { label, symbol } = taskActions[action];
  const name = escape(t(label));
  return `<button class="row-action" type="button" data-command="${action}" data-task="${row.id}"
    aria-label="${name}" title="${name}">${icon(symbol)}</button>`;
}

function taskRow(row, dateFormat, createdFormat) {
  const pct = progress(row.received, row.total);
  const selected = state.selectedTasks.has(row.id);
  const time = Date.parse(row.updated?.replace(" ", "T") + "Z");
  const created = row.created == null ? "—" : createdFormat.format(row.created * 1000);
  return `<tr data-row="${row.id}" class="${selected ? "selected-task" : ""}">
    <td><button class="task-name" type="button" data-task="${row.id}" data-select-task aria-pressed="${selected}" title="${escape(row.path)}">
      <span class="task-file-icon">${icon("file")}</span>
      <span class="task-name-text"><strong>${escape(row.path)}</strong><small title="${escape(row.error || row.repo)}">${escape(row.error || row.repo)}</small></span>
    </button></td>
    <td><span class="task-source" data-source="${escape(row.source)}">${escape(sourceNames[row.source] || row.source)}</span></td>
    <td>${bytes(row.total ?? row.received)}</td>
    <td><span class="task-state" data-status="${escape(row.state)}"><span></span>${escape(t("state_" + row.state))}</span>
      ${!historyStates.has(row.state) && pct !== null ? `<div class="task-progress"><progress max="100" value="${pct}" aria-label="${escape(t("file_progress"))}"></progress><span>${pct}%</span></div>` : ""}</td>
    <td>${remainingTime(row.eta)}</td>
    <td>${row.speed == null ? "—" : bytes(row.speed) + "/s"}</td>
    <td>${Number.isFinite(time) ? escape(dateFormat.format(time)) : "—"}</td>
    <td>${escape(remainingTime(row.elapsed))}</td>
    <td title="${escape(created)}">${escape(created)}</td>
    <td><div class="task-actions">${["folder", "copy", "source", "delete", "pause", "resume", "restart"]
      .filter((action) => eligible(action, row)).map((action) => actionButton(action, row)).join("")}</div></td>
  </tr>`;
}

function commandRows(command, scope, id) {
  return state.visibleTasks.filter((row) => eligible(command, row) &&
    (id ? row.id === id : scope === "visible" || state.selectedTasks.has(row.id)));
}

function updateSelectionActions() {
  for (const button of document.querySelectorAll("[data-command]:not([data-task])")) {
    button.disabled = !commandRows(button.dataset.command, button.dataset.scope).length;
  }
  for (const row of nodes.tasks.rows) {
    const selected = state.selectedTasks.has(Number(row.dataset.row));
    row.classList.toggle("selected-task", selected);
    row.querySelector("[data-select-task]").setAttribute("aria-pressed", selected);
  }
  const label = $("task-selection-count");
  label.hidden = !state.selectedTasks.size;
  label.textContent = t("selected_count", { count: state.selectedTasks.size });
}

function selectTask(id, { ctrlKey = false, metaKey = false, shiftKey = false } = {}) {
  const toggle = ctrlKey || metaKey;
  const ids = state.visibleTasks.map((row) => row.id);
  const anchor = ids.indexOf(state.selectionAnchor);
  if (shiftKey && anchor >= 0) {
    const index = ids.indexOf(id);
    if (!toggle) state.selectedTasks.clear();
    ids.slice(Math.min(index, anchor), Math.max(index, anchor) + 1).forEach((key) => state.selectedTasks.add(key));
  } else {
    if (!toggle) state.selectedTasks.clear();
    if (toggle && state.selectedTasks.has(id)) state.selectedTasks.delete(id);
    else state.selectedTasks.add(id);
    state.selectionAnchor = id;
  }
  updateSelectionActions();
}

const taskContext = $("task-context");
let contextAnchor;
function closeTaskMenu(restore = false) {
  if (!taskContext.matches(":popover-open")) return;
  taskContext.hidePopover();
  if (restore) nodes.tasks.querySelector(`[data-row="${contextAnchor}"] [data-select-task]`)?.focus({ preventScroll: true });
}

function openTaskMenu(event) {
  const row = event.target.closest("[data-row]");
  if (!row) return;
  event.preventDefault();
  closeTaskMenu();
  contextAnchor = Number(row.dataset.row);
  if (!state.selectedTasks.has(contextAnchor)) selectTask(contextAnchor);
  taskContext.innerHTML = ["folder", "copy", "source", "pause", "resume", "restart", "delete"]
    .filter((action) => commandRows(action).length)
    .map((action) => `<button type="button" role="menuitem" data-command="${action}">${icon(taskActions[action].symbol)}
      ${escape(t(taskActions[action].label))}</button>`).join("");
  taskContext.showPopover();
  const anchor = row.getBoundingClientRect();
  const x = event.clientX || anchor.left + 12;
  const y = event.clientY || anchor.bottom;
  taskContext.style.left = `${Math.max(5, Math.min(x, innerWidth - taskContext.offsetWidth - 5))}px`;
  taskContext.style.top = `${Math.max(5, Math.min(y, innerHeight - taskContext.offsetHeight - 5))}px`;
  taskContext.querySelector("button")?.focus();
}

const deleteDialog = $("delete-dialog");
const deleteForm = $("delete-form");
let deletionIds = [];

async function executeTaskAction(action, ids, deleteFiles = false) {
  try {
    if (["copy", "folder", "source"].includes(action)) {
      const result = await api.taskTargets(action, ids);
      if (result.error) throw new Error(result.error);
      if (result.errors?.length) throw new Error(result.errors.join("\n"));
      if (action === "copy") toast(t("url_copied", { count: ids.length }));
      return;
    }
    const result = await request("task_batch", { action, ids, delete_files: deleteFiles });
    await updateQueue();
    if (result.errors.length) toast(result.errors.map((error) => error.message).join("\n"));
  } catch (error) {
    toast(error.message);
  }
}

function runTaskCommand(button) {
  const { command, scope, task } = button.dataset;
  const ids = commandRows(command, scope, Number(task)).map((row) => row.id);
  if (!ids.length) return;
  if (command === "delete") {
    deletionIds = ids;
    deleteForm.reset();
    $("delete-message").textContent = t(scope === "visible" ? "confirm_delete_visible" : "confirm_delete_selected", { count: ids.length });
    deleteDialog.showModal();
  } else {
    void executeTaskAction(command, ids);
  }
}

deleteForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const ids = deletionIds;
  const deleteFiles = deleteForm.elements.delete_files.checked;
  deleteDialog.close();
  void executeTaskAction("delete", ids, deleteFiles);
});

function renderTasks() {
  if (!state.tasks) return;
  const { queue, history } = state.tasks;
  const groups = { all: [...queue, ...history].sort((a, b) => b.id - a.id), queue,
    done: history.filter((row) => row.state === "done"), failed: history.filter((row) => row.state === "failed") };
  const fromSelectedSource = (row) => !state.taskSource || row.source === state.taskSource;
  const rows = groups[state.taskFilter].filter(fromSelectedSource);
  state.visibleTasks = rows;
  const visibleIds = new Set(rows.map((row) => row.id));
  state.selectedTasks = new Set([...state.selectedTasks].filter((id) => visibleIds.has(id)));
  if (!visibleIds.has(state.selectionAnchor)) state.selectionAnchor = null;
  for (const item of document.querySelectorAll("[data-task-filter]")) {
    const key = item.dataset.taskFilter;
    item.setAttribute("aria-pressed", key === state.taskFilter);
    const count = item.querySelector("[data-count]");
    if (count) count.textContent = groups[key].filter(fromSelectedSource).length;
  }
  for (const item of document.querySelectorAll("[data-task-source]")) {
    item.setAttribute("aria-pressed", item.dataset.taskSource === state.taskSource);
  }
  const focused = document.activeElement;
  const focus = focused?.dataset;
  const dateFormat = new Intl.DateTimeFormat(language, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
  const createdFormat = new Intl.DateTimeFormat(language, { year: "numeric", month: "numeric", day: "numeric",
    hour: "numeric", minute: "2-digit" });
  const html = rows.map((row) => taskRow(row, dateFormat, createdFormat)).join("");
  if (html !== taskMarkup) {
    taskMarkup = html;
    const incoming = document.createElement("tbody");
    incoming.innerHTML = html;
    const displayed = new Map([...nodes.tasks.rows].map((row) => [row.dataset.row, row]));
    for (const [index, row] of [...incoming.rows].entries()) {
      const existing = displayed.get(row.dataset.row);
      if (existing) {
        displayed.delete(row.dataset.row);
        for (const [cellIndex, cell] of [...row.cells].entries()) {
          if (existing.cells[cellIndex].outerHTML !== cell.outerHTML) existing.cells[cellIndex].replaceWith(cell);
        }
      }
      const target = existing || row;
      if (nodes.tasks.rows[index] !== target) nodes.tasks.insertBefore(target, nodes.tasks.rows[index] || null);
    }
    for (const stale of displayed.values()) stale.remove();
    if (focus?.task && !focused.isConnected && !nodes.dialog.open && !deleteDialog.open) {
      const row = nodes.tasks.querySelector(`[data-row="${Number(focus.task)}"]`);
      const action = focus.command && taskActions[focus.command] ? row?.querySelector(`[data-command="${focus.command}"]`) : null;
      const target = action || row?.querySelector("[data-select-task]");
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
  if (!visibleIds.has(contextAnchor)) closeTaskMenu();
  updateSelectionActions();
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
  const { proxy, proxy_enabled } = $("proxy-settings").elements;
  proxy.required = proxy_enabled.checked;
  proxy.disabled = !proxy_enabled.checked;
  $("proxy-state").textContent = proxy_enabled.checked ? t("enabled") : t("disabled");
}

function applyTheme(theme = "lively") {
  document.body.dataset.theme = theme;
}

function fillSettings(form, settings) {
  for (const field of form.elements) {
    if (!Object.hasOwn(settings, field.name)) continue;
    if (field.type === "checkbox") field.checked = settings[field.name];
    else if (field.type === "radio") field.checked = field.value === settings[field.name];
    else field.value = settings[field.name];
  }
  if (form.id === "proxy-settings") syncProxySwitch();
}

function selectSettingsCategory(category) {
  for (const button of nodes.settingsDialog.querySelectorAll("[data-category]")) {
    button.setAttribute("aria-pressed", button.dataset.category === category);
  }
  for (const panel of nodes.settingsDialog.querySelectorAll("[data-panel]")) {
    panel.hidden = panel.dataset.panel !== category;
  }
}

async function loadSettings(opened = false) {
  try {
    state.settings = await request("settings");
    applyTheme(state.settings.desktop_theme);
    if (language !== state.settings.language) await loadLanguage();
    if (opened && nodes.settingsDialog.open) {
      for (const form of settingsForms) {
        fillSettings(form, state.settings);
        form.querySelector(".settings-status").textContent = "";
      }
    }
  } catch (error) {
    const status = nodes.settingsDialog.querySelector("[data-panel]:not([hidden]) [role=status]");
    status.textContent = error.message;
  }
}

async function saveSettings(form) {
  const status = form.querySelector(".settings-status");
  const save = form.querySelector('button[type="submit"]');
  const settings = Object.fromEntries(new FormData(form));
  if (form.id === "proxy-settings") settings.proxy = form.elements.proxy.value;
  for (const field of form.elements) {
    if (field.name && field.type === "checkbox") settings[field.name] = field.checked;
  }
  save.disabled = true;
  try {
    state.settings = await request("configure", { settings });
    if (Object.hasOwn(settings, "desktop_theme") || !nodes.settingsDialog.open) applyTheme(state.settings.desktop_theme);
    if (language !== state.settings.language) await loadLanguage();
    fillSettings(form, state.settings);
    status.textContent = t("settings_saved");
  } catch (error) {
    status.textContent = error.message;
  } finally {
    save.disabled = false;
  }
}

async function resetSettings(form) {
  const status = form.querySelector(".settings-status");
  try {
    const defaults = await request("settings_defaults");
    if (!nodes.settingsDialog.open) return;
    fillSettings(form, defaults);
    if (form.id === "appearance-settings") applyTheme(defaults.desktop_theme);
    status.textContent = t("settings_reset_pending");
  } catch (error) {
    status.textContent = error.message;
  }
}

let credentialStates = {};
let credentialRevision = 0;

function showCredentialStatus() {
  const current = credentialStates[$("auth-source").value];
  $("auth-status").textContent = t(current ? "auth_" + current : "auth_hint");
  $("auth-remove").disabled = !["saved", "environment_saved"].includes(current) && !$("auth-token").value;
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
    if (method === "auth_remove") tokenInput.value = "";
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
$("auth-token").addEventListener("input", showCredentialStatus);
$("auth-remove").addEventListener("click", () => {
  if (["saved", "environment_saved"].includes(credentialStates[$("auth-source").value])) {
    void updateCredential("auth_remove");
  } else {
    $("auth-token").value = "";
    showCredentialStatus();
  }
});

$("search-form").addEventListener("submit", (event) => { event.preventDefault(); void search(); });
nodes.preview.addEventListener("submit", (event) => { event.preventDefault(); void readFiles(); });
for (const form of settingsForms) {
  form.addEventListener("submit", (event) => { event.preventDefault(); void saveSettings(form); });
}
$("appearance-settings").addEventListener("change", (event) => {
  if (event.target.name === "desktop_theme") applyTheme(event.target.value);
});
nodes.settingsDialog.addEventListener("close", () => applyTheme(state.settings.desktop_theme));
$("proxy-settings").elements.proxy_enabled.addEventListener("change", syncProxySwitch);
nodes.source.addEventListener("change", () => {
  const allowed = sourceKinds[nodes.source.value] ?? ["model", "dataset"];
  if (state.kind && !allowed.includes(state.kind)) state.kind = "";
  document.querySelectorAll("[data-kind]").forEach((button) => {
    button.disabled = Boolean(button.dataset.kind && !allowed.includes(button.dataset.kind));
    button.setAttribute("aria-pressed", button.dataset.kind === state.kind);
  });
  if (nodes.query.value.trim()) void search();
});
nodes.tasks.addEventListener("mousedown", (event) => {
  if ((event.shiftKey || event.ctrlKey || event.metaKey) && !event.target.closest("[data-command]")) event.preventDefault();
});
nodes.tasks.addEventListener("click", (event) => {
  const row = event.target.closest("[data-row]");
  if (!row || event.target.closest("[data-command]")) return;
  selectTask(Number(row.dataset.row), event);
  row.querySelector("[data-select-task]").focus({ preventScroll: true });
});
nodes.tasks.addEventListener("contextmenu", openTaskMenu);
taskContext.addEventListener("keydown", (event) => {
  if (!["ArrowUp", "ArrowDown", "Home", "End"].includes(event.key)) return;
  event.preventDefault();
  const buttons = [...taskContext.querySelectorAll("button:not(:disabled)")];
  if (!buttons.length) return;
  const current = buttons.indexOf(document.activeElement);
  const index = { Home: 0, End: buttons.length - 1, ArrowUp: current - 1, ArrowDown: current + 1 }[event.key];
  buttons[(index + buttons.length) % buttons.length].focus();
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
  closeTaskMenu(taskContext.contains(event.target));
  const activeMenu = event.target.closest(".app-menu");
  const menuAction = event.target.closest(".menu-items button:not([data-update=retry])");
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
    if (item.category) selectSettingsCategory(item.category);
    if ("settingsReset" in item) await resetSettings(button.form);
    if (item.site) await api.sourceSite(item.site);
    if (item.update === "retry") await refreshUpdate("retry");
    if (item.update === "open") await api.update("open");
    if ("project" in item) await api.openProject();
    if ("shareCopy" in item) {
      await api.copyShare(t("share_text") + "\n" + appInfo.downloadUrl);
      $("share-status").textContent = t("share_copied");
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
    if (item.command) runTaskCommand(button);
  } catch (error) {
    toast(error.message);
  }
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    if (taskContext.matches(":popover-open")) {
      closeTaskMenu(true);
      event.preventDefault();
      return;
    }
    const menu = menus.find((item) => item.open);
    if (menu) {
      menu.open = false;
      menu.querySelector("summary").focus();
      event.preventDefault();
    }
  }
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k" &&
      !document.querySelector("dialog[open]:not(#discover-dialog)")) {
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
  void refreshUpdate();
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
