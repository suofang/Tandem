const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("tandem", {
  request: (method, params) => ipcRenderer.invoke("tandem:request", method, params),
  folder: () => ipcRenderer.invoke("tandem:folder"),
  taskTargets: (action, ids) => ipcRenderer.invoke("tandem:task-targets", action, ids),
  openSource: (url) => ipcRenderer.invoke("tandem:source", url),
  info: () => ipcRenderer.invoke("tandem:info"),
  sourceSite: (source) => ipcRenderer.invoke("tandem:source-site", source),
  openProject: () => ipcRenderer.invoke("tandem:project"),
  copyShare: (text) => ipcRenderer.invoke("tandem:share-copy", text),
  update: (action) => ipcRenderer.invoke("tandem:update", action),
  onQueue: (callback) => ipcRenderer.on("tandem:queue", () => callback())
});
