const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("tandem", {
  request: (method, params) => ipcRenderer.invoke("tandem:request", method, params),
  folder: () => ipcRenderer.invoke("tandem:folder"),
  taskTargets: (action, ids) => ipcRenderer.invoke("tandem:task-targets", action, ids),
  openSource: (url) => ipcRenderer.invoke("tandem:source", url),
  onQueue: (callback) => ipcRenderer.on("tandem:queue", () => callback())
});
