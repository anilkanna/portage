// The window of the desktop version. Starts the engine (Python with its own PostgreSQL) and the page server, and stops both at the end.
const { app, BrowserWindow, Menu, dialog, ipcMain, powerSaveBlocker, session, shell, utilityProcess } = require("electron");
const { spawn } = require("child_process"), fs = require("fs"), net = require("net"), path = require("path"), proxy = require("./proxy");
const win32 = process.platform === "win32", mac = process.platform === "darwin";
const parts = process.env.PORTAGE_PARTS || path.join(process.resourcesPath, "parts");
const base = process.env.PORTAGE_DATA || (win32 ? path.join(process.env.LOCALAPPDATA || app.getPath("appData"), "Portage") : mac ? path.join(app.getPath("appData"), "Portage") : path.join(process.env.XDG_DATA_HOME || path.join(app.getPath("home"), ".local", "share"), "Portage"));
app.setPath("userData", path.join(base, "window"));
if (!app.requestSingleInstanceLock()) app.exit(0);

let win, engine, web, server, url, last = { state: "database" }, busy = false, quitting = false, blocker = null, onPage = false;
const send = (m) => { last = m; if (win && !win.isDestroyed() && !onPage) win.webContents.send("state", m); };
const free = () => new Promise((ok, no) => { const s = net.createServer(); s.once("error", no); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => ok(p)); }); });
const isFree = (p) => new Promise((ok) => { const s = net.createServer(); s.once("error", () => ok(false)); s.listen(p, "127.0.0.1", () => s.close(() => ok(true))); });
const outside = (u) => { if (/^https:\/\//.test(u)) shell.openExternal(u); };

function window_() {
  win = new BrowserWindow({ width: 1320, height: 860, minWidth: 380, minHeight: 500, title: "Portage", show: false, icon: mac ? undefined : path.join(__dirname, "icon.png"), autoHideMenuBar: true, webPreferences: { preload: path.join(__dirname, "preload.js"), contextIsolation: true, sandbox: true, nodeIntegration: false, spellcheck: false } });
  win.once("ready-to-show", () => win.show());
  const own = (u) => (url && u.startsWith(url + "/")) || u.startsWith("file:");
  win.webContents.on("will-navigate", (e, u) => { if (!own(u)) { e.preventDefault(); outside(u); } });
  win.webContents.setWindowOpenHandler(({ url: u }) => { if (own(u)) return { action: "allow", overrideBrowserWindowOptions: { autoHideMenuBar: true } }; outside(u); return { action: "deny" }; });
  win.on("close", (e) => {
    if (quitting || !busy) return;
    if (dialog.showMessageBoxSync(win, { type: "question", buttons: ["Keep running", "Close"], defaultId: 0, cancelId: 0, title: "Portage", message: "A migration is running.", detail: "It stops when you close Portage. It goes on at the same place when you open Portage again. Nothing is lost or copied twice." }) === 0) e.preventDefault();
  });
  win.loadFile(path.join(__dirname, "start.html"));
}

async function start() {
  fs.mkdirSync(base, { recursive: true });
  let port = Number(process.env.PORTAGE_PORT) || 8097; for (let i = 0; i < 20 && !(await isFree(port)); i++) port++;
  const api = await free(), pages = await free(); url = `http://localhost:${port}`;
  const own = ["PATH", "HOME", "USER", "USERNAME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "PROGRAMDATA", "TEMP", "TMP", "TMPDIR", "LANG", "HTTPS_PROXY", "NO_PROXY", "SSL_CERT_FILE"];
  const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => own.includes(k.toUpperCase()) ||      /* Windows writes Path and ComSpec */ k.startsWith("PORTAGE_")));
  Object.assign(env, { PYTHONDONTWRITEBYTECODE: "1", PYTHONUTF8: "1", PYTHONNOUSERSITE: "1" });
  engine = spawn(path.join(parts, "python", win32 ? "python.exe" : "bin/python3"), ["-m", "app.desktop", "--data", base, "--pg", path.join(parts, "pg", "bin"), "--port", String(api), "--public", url], { cwd: path.join(parts, "engine"), env, stdio: ["pipe", "pipe", "ignore"], windowsHide: true });
  engine.stdin.on("error", () => {});
  engine.on("error", (e) => failed(e.message));
  engine.on("exit", () => { engine = null; if (!quitting) failed("The engine stopped."); });
  let rest = "";
  engine.stdout.on("data", (d) => {
    const l = (rest + d).split("\n"); rest = l.pop();
    for (const x of l) if (x.startsWith("@@")) {
      const m = JSON.parse(x.slice(2));
      if ("busy" in m) { busy = m.busy; if (busy && blocker === null) blocker = powerSaveBlocker.start("prevent-app-suspension"); else if (!busy && blocker !== null) { powerSaveBlocker.stop(blocker); blocker = null; } }
      else if (m.state === "failed") failed(m.text); else if (m.state === "ready") open(port, api, pages).catch((e) => failed(e.message)); else send(m);
    }
  });
  web = utilityProcess.fork(path.join(parts, "web", "server.js"), [], { cwd: path.join(parts, "web"), env: { ...env, NODE_ENV: "production", HOSTNAME: "127.0.0.1", PORT: String(pages), NEXT_TELEMETRY_DISABLED: "1" }, stdio: "ignore", serviceName: "Portage pages" });
}

async function open(port, api, pages) {
  for (let i = 0; i < 200 && (await isFree(pages)); i++) await new Promise((r) => setTimeout(r, 100));
  server = await proxy({ port, api, web: pages, cookieForConsent: async () => (await session.defaultSession.cookies.get({ url, name: "portage_session" }))[0]?.value, onConsent: () => { win?.loadURL(url + "/connections"); win?.show(); win?.focus(); } });
  onPage = true; await win.loadURL(url + "/");
}

function failed(text) {
  if (quitting) return; quitting = true;
  dialog.showErrorBox("Portage could not start", `${text}\n\nYour data is safe. The folder with the logs:\n${path.join(base, "logs")}`); app.quit();
}

ipcMain.on("page-ready", () => send(last));
ipcMain.on("admin", (_, x) => engine?.stdin.write(JSON.stringify(x) + "\n"));
app.on("second-instance", () => { if (win) { if (win.isMinimized()) win.restore(); win.show(); win.focus(); } });
app.on("window-all-closed", () => app.quit());
let done = false;
app.on("will-quit", (e) => {      // let the database close in order
  quitting = true; if (done || !engine) return; e.preventDefault();
  const end = () => { if (!done) { done = true; app.quit(); } };
  engine.once("exit", end); engine.stdin.end(); server?.close(); setTimeout(() => { engine?.kill(); end(); }, 40000);
});
app.whenReady().then(() => {
  session.defaultSession.setPermissionRequestHandler((_, p, ok) => ok(p === "clipboard-sanitized-write"));
  const help = { label: "Help", submenu: [{ label: "Open data folder", click: () => shell.openPath(base) }, { label: "Open logs", click: () => shell.openPath(path.join(base, "logs")) }, { label: "About Portage", click: () => dialog.showMessageBox(win, { title: "Portage", message: `Portage ${app.getVersion()}`, detail: `Data folder: ${base}\nAddress on this computer: ${url}` }) }] };
  Menu.setApplicationMenu(Menu.buildFromTemplate([...(mac ? [{ role: "appMenu" }] : [{ label: "File", submenu: [{ role: "quit" }] }]), { role: "editMenu" }, { label: "View", submenu: [{ role: "reload" }, { role: "zoomIn" }, { role: "zoomOut" }, { role: "resetZoom" }, { role: "togglefullscreen" }] }, { role: "windowMenu" }, help]));
  window_(); start().catch((e) => failed(e.message));
});
