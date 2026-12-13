const { app, BrowserWindow, clipboard, dialog, ipcMain, Menu, nativeImage, shell, Tray } = require("electron");
const path = require("node:path");
const { stat } = require("node:fs/promises");
const { Engine } = require("./engine.cjs");
const { queueSummary } = require("./tray.cjs");

const sourceHosts = new Set(["huggingface.co", "civitai.com", "modelscope.cn", "ollama.com", "www.kaggle.com"]);
const methods = new Set(["settings", "configure", "tasks", "pause", "resume", "search", "resolve", "enqueue", "auth_status", "auth_set", "auth_remove"]);
const assets = (...parts) => path.join(__dirname, "assets", ...parts);
const bundled = path.join(process.resourcesPath, process.platform === "win32" ? "tdm.exe" : "tdm");
const devCommand = process.env.TDM_PYTHON || (process.platform === "win32" ? "python" : "python3");
const engine = app.isPackaged ? new Engine(bundled, []) : new Engine(devCommand, ["-m", "tandem"], path.dirname(__dirname));
let win, tray, timer, currentMenu, trayBusy;
let quitting = false;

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

function trayMenu(summary) {
  const rows = summary.entries.map((row) => ({
    label: `${row.name.length > 63 ? row.name.slice(0, 60) + "…" : row.name}    ${row.state}${row.status === null ? "" : " · " + row.status + "%"}`,
    click: () => reveal(true)
  }));
  if (summary.more) rows.push({ label: `还有 ${summary.more} 个任务`, click: () => reveal(true) });
  return Menu.buildFromTemplate([
    { label: "打开 Tandem", click: () => reveal() },
    { label: "查看下载队列", click: () => reveal(true) },
    { type: "separator" },
    { label: summary.description, enabled: false },
    ...rows,
    { type: "separator" },
    { label: "退出 Tandem", click: () => app.quit() }
  ]);
}

async function refreshTray() {
  if (!tray || trayBusy || quitting) return;
  trayBusy = true;
  try {
    const result = await engine.request("tasks");
    const summary = queueSummary(result.value?.queue ?? []);
    if (result.error) summary.description = "下载状态暂不可用";
    const key = JSON.stringify(summary);
    if (key !== currentMenu && tray && !quitting) {
      currentMenu = key;
      tray.setToolTip(`Tandem · ${summary.description}`);
      if (process.platform === "darwin") tray.setTitle(summary.progress === null ? "" : `${summary.progress}%`);
      tray.setContextMenu(trayMenu(summary));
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
  tray.setContextMenu(trayMenu(queueSummary([])));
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
      if (!isDesktopView(event) || !methods.has(method)) return { error: "不支持的请求。" };
      return engine.request(method, params);
    });
    ipcMain.handle("tandem:folder", async (event) => {
      if (!isDesktopView(event)) return null;
      const result = await dialog.showOpenDialog(win, { properties: ["openDirectory", "createDirectory"] });
      return result.filePaths[0] ?? null;
    });
    ipcMain.handle("tandem:history", async (event, action, id) => {
      if (!isDesktopView(event) || !["copy", "folder"].includes(action) || !Number.isSafeInteger(id) || id < 1) {
        return { error: "无法识别下载记录。" };
      }
      const result = await engine.request("history_path", { id });
      if (result.error) return result;
      if (action === "copy") {
        clipboard.writeText(result.value);
        return {};
      }
      const folder = path.dirname(result.value);
      if (!path.isAbsolute(folder) || !await stat(folder).then((info) => info.isDirectory(), () => false)) {
        return { error: "下载目录不存在。" };
      }
      const error = await shell.openPath(folder);
      return error ? { error } : {};
    });
    ipcMain.handle("tandem:source", (event, value) => {
      if (!isDesktopView(event)) return;
      const url = new URL(value);
      if (url.protocol === "https:" && !url.port && !url.username && !url.password && sourceHosts.has(url.hostname)) {
        return shell.openExternal(url.href);
      }
    });
    createWindow();
    createTray();
  });
}
