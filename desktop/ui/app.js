"use strict";

const api = window.tandem;
const $ = (id) => document.getElementById(id);
const sourceNames = { hf: "Hugging Face", ms: "ModelScope", civitai: "Civitai", ollama: "Ollama", kaggle: "Kaggle" };
const sourceKinds = { civitai: ["model"], ollama: ["model"], kaggle: ["dataset"] };
const states = { queued: "等待下载", running: "下载中", pausing: "正在暂停", paused: "已暂停", done: "已完成", failed: "失败" };
const pages = {
  discover: ["资源库", "跨平台搜索模型与数据集。"],
  queue: ["下载队列", "查看实时进度，暂停或恢复下载。"],
  history: ["下载历史", "查看已完成和失败的任务。"],
  settings: ["设置", "管理保存目录、并发与网络选项。"]
};
const nodes = {
  query: $("query"), source: $("source"), results: $("results"), status: $("result-status"),
  errors: $("search-errors"), queue: $("queue-list"), history: $("history-list"),
  dialog: $("resource-dialog"), preview: $("preview-form"), settings: $("settings-form")
};
const state = {
  page: "discover", kind: "", results: [], settings: {}, queue: [],
  searchTicket: 0, previewTicket: 0, preview: null, selected: new Set(), expanded: new Set(), fileLimit: 200
};
let updateInFlight = false, queueSignature = "", toastTimer;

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
  if (reply.error) throw new Error(reply.error);
  return reply.value;
}

function empty(symbol, title, message) {
  return `<div class="empty"><span class="empty-icon">${icon(symbol)}</span><strong>${escape(title)}</strong><p>${escape(message)}</p></div>`;
}

function setPage(page) {
  if (!pages[page]) return;
  state.page = page;
  [$("page-title").textContent, $("page-description").textContent] = pages[page];
  document.querySelectorAll("[data-page]").forEach((button) => {
    if (button.dataset.page === page) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  });
  for (const key of Object.keys(pages)) $(`${key}-page`).hidden = key !== page;
  if (page === "settings") {
    void loadSettings();
    void refreshCredentials();
  }
  if (page === "queue" || page === "history") void updateQueue();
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
  nodes.status.textContent = "正在搜索…";
  nodes.errors.hidden = true;
  try {
    const { results, errors } = await request("search", { query, source: nodes.source.value, kind: state.kind });
    if (ticket !== state.searchTicket) return;
    state.results = results;
    nodes.status.textContent = `${results.length} 条结果`;
    const errorsList = Object.entries(errors);
    renderResults(Boolean(nodes.source.value && errorsList.length));
    nodes.errors.open = Boolean(nodes.source.value && errorsList.length);
    nodes.errors.hidden = !errorsList.length;
    nodes.errors.querySelector("ul").innerHTML = errorsList.map(([key, value]) =>
      `<li>${escape(sourceNames[key] || key)} · ${escape(value)}</li>`).join("");
  } catch (error) {
    if (ticket !== state.searchTicket) return;
    nodes.status.textContent = "";
    nodes.results.innerHTML = empty("globe-simple", "搜索失败", error.message);
  }
}

function renderResults(unavailable) {
  if (!state.results.length) {
    nodes.results.innerHTML = unavailable ?
      empty("globe-simple", "该来源暂不可用", "请查看上方的错误详情。") :
      empty("magnifying-glass", "没有匹配结果", "试试其他关键词、资源类型或来源。");
    return;
  }
  const header = `<div class="table-head"><span>资源名称</span><span>来源</span><span class="kind-name">类型</span><span class="text-right">操作</span></div>`;
  nodes.results.innerHTML = header + state.results.map((row, index) => {
    const dataset = row.kind === "dataset";
    const title = row.title === row.name ? row.name.split("/").at(-1) : row.title;
    return `<div class="result-row">
      <div class="resource-name">
        <span class="resource-icon ${dataset ? "dataset" : ""}">${icon(dataset ? "database" : "cube")}</span>
        <div class="min-w-0"><strong title="${escape(row.title)}">${escape(title)}</strong><small title="${escape(row.name)}">${escape(row.name)}</small></div>
      </div>
      <span class="source-name">${escape(sourceNames[row.source] || row.source)}</span>
      <span class="kind-name">${dataset ? "数据集" : "模型"}</span>
      <div class="resource-actions">
        <button class="button row-open button-quiet" data-preview="${index}">文件</button>
        <button class="button icon-button" data-source-link="${index}" title="打开来源页面" aria-label="打开来源页面">${icon("arrow-up-right")}</button>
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
  $("dialog-title").textContent = result?.title || "直接下载";
  $("dialog-subtitle").textContent = result ? `${sourceNames[result.source]} · ${result.name}` : "粘贴仓库 ID、来源链接或 Ollama 标签。";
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
  $("file-status").textContent = "正在读取文件列表…";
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
  $("file-count").textContent = `已选 ${count} / ${state.preview.files.length}`;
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
        `<button type="button" class="tree-expand" data-expand="${node.id}" aria-expanded="${expanded}" aria-label="${expanded ? "折叠" : "展开"} ${label}">${icon("caret-down")}</button>` : "";
      html += `<li><div class="file-row ${node.children ? "folder-row" : ""}">${toggle}
        <label title="${escape(node.file?.path ?? node.name)}"><input type="checkbox" data-node="${node.id}">
        ${icon(node.children ? "folder-open" : "file")}<span>${label}</span></label>
        <small>${node.children ? `${node.indices.length} 个文件` : bytes(node.file.size)}</small>
        </div>${expanded ? `<ul>${entries(node)}</ul>` : ""}</li>`;
    }
    return html;
  }
  $("file-results").hidden = false;
  const tree = entries(state.fileTree.root);
  $("file-list").innerHTML = `<ul class="file-tree">${tree}</ul>` + (hasMore ?
    '<button id="more-files" type="button" class="button button-quiet m-2">显示更多文件</button>' : "");
  updateSelection();
}

async function enqueue() {
  const fields = nodes.preview.elements;
  const button = $("download");
  button.disabled = true;
  $("file-status").textContent = "正在加入队列…";
  try {
    const { ids } = await request("enqueue", {
      preview: state.preview.id, indices: [...state.selected],
      destination: fields.destination.value.trim(), flat: fields.flat.checked
    });
    nodes.dialog.close();
    setPage("queue");
    toast(`已加入 ${ids.length} 个下载任务`);
  } catch (error) {
    $("file-status").textContent = error.message;
    button.disabled = false;
  }
}

function remainingTime(eta) {
  if (eta == null) return "—";
  if (eta < 60) return `${eta} 秒`;
  if (eta < 3600) return `${Math.floor(eta / 60)} 分 ${eta % 60} 秒`;
  return `${Math.floor(eta / 3600)} 小时 ${Math.floor(eta / 60) % 60} 分`;
}

function renderTasks(rows, history) {
  if (!rows.length) return empty(history ? "clock-counter-clockwise" : "tray",
    history ? "暂无下载历史" : "队列为空",
    history ? "完成和失败的任务会保存在这里。" : "在资源库选择文件开始下载。");
  return rows.map((row) => {
    const pct = progress(row.received, row.total);
    const action = row.state === "running" || row.state === "queued" ? "pause"
      : ["paused", "failed"].includes(row.state) ? "resume" : "";
    const actionText = action === "pause" ? "暂停" : row.state === "failed" ? "重试" : "恢复";
    const symbol = action === "pause" ? "pause" : row.state === "failed" ? "arrow-clockwise" : "play";
    return `<article class="task">
      <span class="resource-icon">${icon("file")}</span>
      <div class="task-info"><strong title="${escape(row.path)}">${escape(row.path)}</strong>
        <small title="${escape(row.error || row.destination)}">${escape(row.error || row.repo)}</small>
        ${!history && pct !== null ? `<progress max="100" value="${pct}" aria-label="文件下载进度"></progress>` : ""}
        ${history ? "" : `<small class="task-metrics">速度 ${row.speed == null ? "—" : bytes(row.speed) + "/s"} · 预计剩余 ${remainingTime(row.eta)}</small>` }
      </div>
      <div class="task-state" data-status="${escape(row.state)}">${escape(states[row.state] || row.state)}
        <small>${pct === null ? bytes(row.received) : bytes(row.received) + " / " + bytes(row.total)}</small>
      </div>
      <div class="task-actions">
        ${history ? `<button class="button button-quiet" type="button" data-history-action="copy" data-task="${row.id}">复制路径</button>
          <button class="button button-quiet" type="button" data-history-action="folder" data-task="${row.id}">打开目录</button>` : ""}
        ${action ? `<button class="button button-quiet icon-button" data-task-action="${action}" data-task="${row.id}" aria-label="${actionText}" title="${actionText}">${icon(symbol)}</button>` : ""}
      </div>
    </article>`;
  }).join("");
}

function updateOverview(queue) {
  const active = queue.filter((row) => ["running", "queued", "pausing"].includes(row.state));
  const paused = queue.length - active.length;
  const total = active.every((row) => row.total > 0) ? active.reduce((n, row) => n + row.total, 0) : 0;
  const percent = progress(active.reduce((n, row) => n + row.received, 0), total);
  $("nav-count").hidden = !queue.length;
  $("nav-count").textContent = queue.length;
  $("queue-count").textContent = `${queue.length} 个文件`;
  $("overview-title").textContent = active.length ? `${active.length} 个进行中的任务` : paused ? "下载队列已暂停" : "暂无下载任务";
  $("overview-detail").textContent = queue.length ? `${queue.filter(row => row.state === "running").length} 个下载中 · ${paused} 个暂停` : "选中资源文件后，下载进度会显示在这里。";
  $("overview-percent").textContent = percent === null ? "" : `${percent}%`;
  $("overview-progress").hidden = percent === null;
  $("overview-progress").value = percent ?? 0;
}

async function updateQueue() {
  if (updateInFlight) return;
  updateInFlight = true;
  try {
    const page = state.page;
    const { queue, history } = await request("tasks", { history: page === "history" });
    state.queue = queue;
    document.querySelector(".connection").dataset.state = "online";
    $("connection-label").textContent = "本地下载服务";
    const signature = JSON.stringify([page, queue, history]);
    if (signature !== queueSignature) {
      queueSignature = signature;
      updateOverview(queue);
      const focused = document.activeElement?.dataset;
      const action = focused?.historyAction ? `[data-history-action="${focused.historyAction}"]` : '[data-task-action]';
      nodes.queue.innerHTML = renderTasks(queue, false);
      if (page === "history") nodes.history.innerHTML = renderTasks(history, true);
      if (focused?.task && !nodes.dialog.open) document.querySelector(`#${page}-page [data-task="${Number(focused.task)}"]${action}`)?.focus({ preventScroll: true });
    }
  } catch {
    document.querySelector(".connection").dataset.state = "offline";
    $("connection-label").textContent = "下载服务暂不可用";
  } finally {
    updateInFlight = false;
  }
}

function syncProxySwitch() {
  const { proxy, proxy_enabled } = nodes.settings.elements;
  proxy.disabled = !proxy_enabled.checked;
  proxy.required = proxy_enabled.checked;
  $("proxy-state").textContent = proxy_enabled.checked ? "已启用" : "已停用";
}

async function loadSettings() {
  try {
    state.settings = await request("settings");
    if (state.page === "settings") {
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
    $("settings-status").textContent = "设置已保存";
  } catch (error) {
    $("settings-status").textContent = error.message;
  }
}

const authStatusLabels = {
  saved: "已保存令牌", environment: "正在使用环境变量中的令牌",
  environment_saved: "环境变量中的令牌优先使用，另有已保存令牌",
  missing: "尚未配置令牌", unavailable: "系统凭据库不可用，也可使用环境变量"
};
let credentialStates = {};
let credentialRevision = 0;

function showCredentialStatus() {
  const current = credentialStates[$("auth-source").value];
  $("auth-status").textContent = authStatusLabels[current] ?? "令牌保存在系统凭据库";
  $("auth-remove").disabled = !["saved", "environment_saved"].includes(current);
}

async function refreshCredentials() {
  const revision = ++credentialRevision;
  try {
    const sourceKinds = { civitai: ["model"], ollama: ["model"], kaggle: ["dataset"] };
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
showCredentialStatus();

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
$("direct").addEventListener("click", () => void openPreview());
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
document.addEventListener("click", async (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  const item = button.dataset;
  try {
    if (item.page) setPage(item.page);
    if ("kind" in item) {
      state.kind = item.kind;
      document.querySelectorAll("[data-kind]").forEach((filter) => filter.setAttribute("aria-pressed", filter === button));
      if (nodes.query.value.trim()) await search();
    }
    if ("preview" in item) await openPreview(state.results[Number(item.preview)]);
    if ("sourceLink" in item) await api.openSource(state.results[Number(item.sourceLink)].url);
    if ("close" in item) nodes.dialog.close();
    if (item.folder) {
      const value = await api.folder();
      if (value) nodes[item.folder].elements.destination.value = value;
    }
    if (item.historyAction) {
      const result = await api.historyAction(item.historyAction, Number(item.task));
      if (result.error) throw new Error(result.error);
      if (item.historyAction === "copy") toast("已复制路径");
    }
    if (item.taskAction) {
      await request(item.taskAction, { id: Number(item.task) });
      await updateQueue();
    }
  } catch (error) {
    toast(error.message);
  }
});
document.addEventListener("keydown", (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k" && !nodes.dialog.open) {
    event.preventDefault();
    setPage("discover");
    nodes.query.focus();
  }
});
if (navigator.platform.toLowerCase().includes("mac")) {
  document.querySelector(".search-box kbd").textContent = "⌘ K";
}
api.onQueue(() => setPage("queue"));
syncProxySwitch();
void loadSettings();
void updateQueue();
setInterval(updateQueue, 1300);
