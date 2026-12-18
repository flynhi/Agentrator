// Preload for every page in the Desktop App window. Hub pages (the dashboard)
// only use `desktop: true` and `setTheme`; the IPC calls work for the app's own pages only
// (main.cjs checks the sender is a file: page).
"use strict";

const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("agentratorDesktop", {
  desktop: true,
  setTheme: (choice) => ipcRenderer.invoke("theme:set", choice),
  getConfig: () => ipcRenderer.invoke("config:get"),
  getStatus: () => ipcRenderer.invoke("status:get"),
  saveConfig: (patch) => ipcRenderer.invoke("config:save", patch),
  pickFolder: () => ipcRenderer.invoke("folder:pick"),
  retry: () => ipcRenderer.invoke("app:retry"),
  openSettings: () => ipcRenderer.invoke("app:settings"),
  openLogs: () => ipcRenderer.invoke("app:logs"),
  phoneInfo: () => ipcRenderer.invoke("phone:get"),
  onStatus: (cb) => ipcRenderer.on("status", (_e, s) => cb(s)),
});
