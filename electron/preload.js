// Minimal, context-isolated bridge between the sandboxed UI and Electron.

const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("lumonitorAPI", {
  isDesktop: true,
  platform: process.platform,
  minimize: () => ipcRenderer.send("window:minimize"),
  toggleMaximize: () => ipcRenderer.send("window:toggle-maximize"),
  close: () => ipcRenderer.send("window:close"),
  setCloseToTray: (value) => ipcRenderer.send("settings:close-to-tray", Boolean(value)),
  captureScreenForPicker: () => ipcRenderer.invoke("color:capture-screen"),
  onMaximized: (callback) => {
    const listener = (_event, value) => callback(Boolean(value));
    ipcRenderer.on("window:maximized", listener);
    return () => ipcRenderer.removeListener("window:maximized", listener);
  },
  onNavigate: (callback) => {
    const listener = (_event, route) => callback(String(route));
    ipcRenderer.on("navigate", listener);
    return () => ipcRenderer.removeListener("navigate", listener);
  },
});
