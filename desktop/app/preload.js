const { contextBridge, ipcRenderer } = require("electron");
if (location.protocol === "file:") contextBridge.exposeInMainWorld("portage", { on: (f) => { ipcRenderer.on("state", (_, m) => f(m)); ipcRenderer.send("page-ready"); }, admin: (x) => ipcRenderer.send("admin", { email: String(x.email), password: String(x.password) }) });
