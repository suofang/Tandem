const { app, BrowserWindow, clipboard, dialog, ipcMain, Menu, nativeImage, shell, Tray } = require("electron");
const path = require("node:path");
const { mkdir, stat } = require("node:fs/promises");
const { Engine } = require("./engine.cjs");
const { queueSummary } = require("./tray.cjs");

const sourceHosts = new Set(["huggingface.co", "civitai.com", "modelscope.cn", "ollama.com", "www.kaggle.com"]);
const methods = new Set(["settings", "localization", "configure", "tasks", "pause", "resume", "search", "resolve", "enqueue", "auth_status", "auth_set", "auth_remove", "task_batch"]);
const assets = (...parts) => path.join(__dirname, "assets", ...parts);
const bundled = path.join(process.resourcesPath, process.platform === "win32" ? "tdm.exe" : "tdm");
const devCommand = process.env.TDM_PYTHON || (process.platform === "win32" ? "python" : "python3");
const engine = app.isPackaged ? new Engine(bundled, []) : new Engine(devCommand, ["-m", "tandem"], path.dirname(__dirname));
let win, tray, timer, currentMenu, trayBusy;
let quitting = false;
let localization;

function t(key, values = {}) {
  return (localization?.messages[key] ?? "Tandem").replace(/\{(\w+)\}/g, (match, name) => values[name] ?? match);
}

async function loadLocalization() {
  const result = await engine.request("localization");
  if (result.value) localization = result.value;
  return result;
}

async function openSource(value) {
  const url = new URL(value);
  if (url.protocol === "https:" && !url.port && !url.username && !url.password && sourceHosts.has(url.hostname)) {
    await shell.openExternal(url.href);
  }
}

function reveal(queue = false) {
  if (!win) return;
  if (win.isMinimized()) win.restore();
  win.show();
  win.focus();
  if (queue) win.webContents.send("tandem:queue");
}

function createWindow() {
  win = new BrowserWindow({
    width: 1190, height: 800, minWidth: 660, minHeight: 560, show: false,
    title: "Tandem", backgroundColor: "#f5f6f2", icon: assets("icon.png"),
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true, nodeIntegration: false, sandbox: true
    }
  });
  win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  win.webContents.on("will-navigate", (event) => event.preventDefault());
  win.once("ready-to-show", () => reveal());
  win.on("minimize", (event) => {
    if (tray) {
      event.preventDefault();
      win.hide();
    }
  });
  win.on("close", (event) => {
    if (!quitting && tray) {
      event.preventDefault();
      win.hide();
    }
  });
  win.on("closed", () => { win = null; });
  win.loadFile(path.join(__dirname, "ui", "index.html"));
}

function trayDescription(summary) {
  if (!summary.active) return t(summary.paused ? "tray_paused" : "tray_empty");
  const description = t("tray_active", { count: summary.active });
  return summary.progress === null ? description : `${description} · ${summary.progress}%`;
}

function trayMenu(summary, description) {
  const rows = summary.entries.map((row) => ({
    label: `${row.name.length > 63 ? row.name.slice(0, 60) + "…" : row.name}    ${t("state_" + row.state)}${row.status === null ? "" : " · " + row.status + "%"}`,
    click: () => reveal(true)
  }));
  if (summary.more) rows.push({ label: t("tray_more", { count: summary.more }), click: () => reveal(true) });
  return Menu.buildFromTemplate([
    { label: t("tray_open"), click: () => reveal() },
    { label: t("tray_queue"), click: () => reveal(true) },
    { type: "separator" },
    { label: description, enabled: false },
    ...rows,
    { type: "separator" },
    { label: t("tray_quit"), click: () => app.quit() }
  ]);
}

async function refreshTray() {
  if (!tray || trayBusy || quitting) return;
  trayBusy = true;
  try {
    const result = await engine.request("tasks", { language: true });
    if (!localization || result.value?.language && result.value.language !== localization.language) await loadLocalization();
    const summary = queueSummary(result.value?.queue ?? []);
    const description = result.error ? t("tray_unavailable") : trayDescription(summary);
    const key = JSON.stringify([localization?.language, description, summary]);
    if (key !== currentMenu && tray && !quitting) {
      currentMenu = key;
      tray.setToolTip(`Tandem · ${description}`);
      if (process.platform === "darwin") tray.setTitle(summary.progress === null ? "" : `${summary.progress}%`);
      tray.setContextMenu(trayMenu(summary, description));
    }
  } finally {
    trayBusy = false;
  }
}

function createTray() {
  const image = nativeImage.createFromPath(assets(process.platform === "darwin" ? "trayTemplate.png" : "tray.png"));
  if (process.platform === "darwin") image.setTemplateImage(true);
  try {
    tray = new Tray(image);
  } catch (error) {
    console.error("Tandem tray unavailable:", error.message);
    return;
  }
  tray.on("click", () => reveal());
  tray.on("double-click", () => reveal());
  void refreshTray();
  timer = setInterval(refreshTray, 1250);
}

function isDesktopView(event) {
  return win && event.sender.id === win.webContents.id && event.senderFrame === win.webContents.mainFrame;
}

if (process.platform === "linux") app.setDesktopName("tandem.desktop");
if (process.platform === "win32") app.setAppUserModelId("io.tandem.downloads");

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => reveal());
  app.on("activate", () => win ? reveal() : createWindow());
  app.on("window-all-closed", () => app.quit());
  app.on("before-quit", () => {
    quitting = true;
    clearInterval(timer);
    engine.close();
  });
  app.whenReady().then(() => {
    Menu.setApplicationMenu(null);
    ipcMain.handle("tandem:request", (event, method, params) => {
      if (!isDesktopView(event) || !methods.has(method)) return { error: t("invalid_request") };
      return method === "localization" ? loadLocalization() : engine.request(method, params);
    });
    ipcMain.handle("tandem:folder", async (event) => {
      if (!isDesktopView(event)) return null;
      const result = await dialog.showOpenDialog(win, { properties: ["openDirectory", "createDirectory"] });
      return result.filePaths[0] ?? null;
    });
    ipcMain.handle("tandem:task-targets", async (event, action, ids) => {
      if (!isDesktopView(event) || !["copy", "folder", "source"].includes(action)) {
        return { error: t("invalid_record") };
      }
      const field = { copy: "url", folder: "destination", source: "source_page" }[action];
      const result = await engine.request("task_targets", { ids, field });
      if (result.error) return result;
      if (!result.value.length) return { error: t("invalid_record") };
      if (action === "copy") {
        clipboard.writeText(result.value.join("\n"));
        return {};
      }
      const errors = [];
      if (action === "source") {
        for (const url of new Set(result.value)) {
          try {
            await openSource(url);
          } catch (error) {
            errors.push(error.message);
          }
        }
        return { errors };
      }
      const folders = new Set(result.value.map((file) => path.dirname(file)));
      for (const folder of folders) {
        try {
          if (!path.isAbsolute(folder)) throw new Error(t("missing_folder"));
          if (!await stat(folder).then((info) => info.isDirectory(), () => false)) {
            await mkdir(folder, { recursive: true });
          }
          const error = await shell.openPath(folder);
          if (error) errors.push(error);
        } catch (error) {
          errors.push(error.message);
        }
      }
      return { errors };
    });
    ipcMain.handle("tandem:source", (event, value) => {
      if (!isDesktopView(event)) return;
      return openSource(value);
    });
    createWindow();
    createTray();
  });
}
