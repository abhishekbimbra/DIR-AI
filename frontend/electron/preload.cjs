const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("dirAi", {
  platform: process.platform,
  selectWorkspace: () => ipcRenderer.invoke("dialog:select-workspace"),
  getAppInfo: () => ipcRenderer.invoke("app:info"),
  getBackendConnection: () => ipcRenderer.invoke("backend:connection"),
});
