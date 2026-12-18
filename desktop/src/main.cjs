// Agentrator Desktop App: runs the local stack (NATS, hub, connector) in the
// background, shows the command center in its own window, lives in the tray,
// and raises native alerts when an agent needs you or finishes.
"use strict";

const path = require("node:path");
const { app, BrowserWindow, Menu, Notification, Tray, dialog, ipcMain, nativeImage, nativeTheme, shell } = require("electron");

const config = require("./config.cjs");
const { AlertTracker } = require("./alerts.cjs");
const crypto = require("node:crypto");
const QRCode = require("qrcode");
const { ServiceManager, findRoot, lanAddresses } = require("./services.cjs");

const APP_ID = "dev.agentrator.desktop";
const THEMES = ["system", "light", "dark"];
const ICON = path.join(__dirname, "tray-32.png");

let settings;
let configFile;
let win = null;
let settingsWin = null;
let tray = null;
let services = null;
let status = { phase: "starting", message: "Starting…", services: {} };
let summary = null;
let pollTimer = null;
let quitting = false;
const tracker = new AlertTracker();

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => showWindow());
  app.whenReady().then(boot);
}

function boot() {
  app.setAppUserModelId(APP_ID); // Windows: needed for native notifications
  configFile = path.join(app.getPath("userData"), "config.json");
  settings = config.load(configFile);
  nativeTheme.themeSource = THEMES.includes(settings.theme) ? settings.theme : "system";
  Menu.setApplicationMenu(null);
  createTray();
  createWindow();
  startStack();
}

// After an update, running agents are still in the old terminal service. New
// terminal features need it restarted, which ends those agents: ask first.
async function askRestartTerminals() {
  const n = services?.terminalsOutdated?.agents ?? 0;
  const { response } = await dialog.showMessageBox({
    type: "question",
    buttons: ["Restart now", "Later"],
    defaultId: 1,
    cancelId: 1,
    title: "Agentrator was updated",
    message: `${n} agent${n === 1 ? " is" : "s are"} still running on the previous version.`,
    detail:
      "New agent features start working after the agents' terminal service restarts. Restarting ends those agents and closes their terminals. " +
      "Choose Later to keep them; you can apply it from the tray menu any time.",
  });
  if (response === 0 && services) services.restartTerminals();
  updateTray();
}

// Agents started in Agentrator keep running when the app quits or restarts (they
// live in the terminal service). This ends them all, after asking.
async function endAllAgents() {
  const { response } = await dialog.showMessageBox({
    type: "warning",
    buttons: ["End all agents", "Cancel"],
    defaultId: 1,
    cancelId: 1,
    title: "End all agents",
    message: "End every agent started in Agentrator on this PC?",
    detail: "Their terminals close, and anything they are doing stops. Agents in Herdr or other windows are not affected.",
  });
  if (response !== 0) return;
  const ok = services && services.stopTerminals();
  if (!ok) dialog.showErrorBox("Agentrator", "No agents' terminal service is running.");
}

// ---- window ---------------------------------------------------------------

function createWindow() {
  win = new BrowserWindow({
    width: 1320,
    height: 840,
    minWidth: 900,
    minHeight: 560,
    title: "Agentrator",
    icon: path.join(__dirname, "app-icon.png"),
    backgroundColor: nativeTheme.shouldUseDarkColors ? "#16181f" : "#f8f9fb",
    show: false,
    webPreferences: {
      preload: path.join(__dirname, "preload-app.cjs"),
      contextIsolation: true,
      sandbox: true,
      backgroundThrottling: false,
    },
  });
  win.loadFile(path.join(__dirname, "splash.html"));
  win.once("ready-to-show", () => {
    if (!process.argv.includes("--hidden")) win.show();
  });
  win.on("close", (e) => {
    if (!quitting && settings.closeToTray) {
      e.preventDefault();
      win.hide();
    }
  });
  // Links to other sites open in the normal browser.
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:/.test(url)) shell.openExternal(url);
    return { action: "deny" };
  });
  win.webContents.on("will-navigate", (e, url) => {
    if (!url.startsWith(config.hubUrl(settings)) && !url.startsWith("file:")) {
      e.preventDefault();
      shell.openExternal(url);
    }
  });
  win.webContents.on("did-finish-load", syncToken);
}

function showWindow() {
  if (!win || win.isDestroyed()) createWindow();
  if (win.isMinimized()) win.restore();
  win.show();
  win.focus();
}

function loadDashboard() {
  if (!win || win.isDestroyed()) return;
  // Hub pages see only the "desktop" flag; the IPC handlers below answer file: pages only.
  win.loadURL(`${config.hubUrl(settings)}/ui/`);
}

/** The Web App keeps its hub token in localStorage; copy the configured one in. */
async function syncToken() {
  const url = win.webContents.getURL();
  if (!url.startsWith(config.hubUrl(settings))) return;
  const token = settings.token || "";
  const changed = await win.webContents.executeJavaScript(
    `(() => { const t = ${JSON.stringify(token)}; const cur = localStorage.getItem("agentrator.token") || "";
      if (cur === t) return false; if (t) localStorage.setItem("agentrator.token", t); else localStorage.removeItem("agentrator.token"); return true; })()`,
  );
  if (changed) win.webContents.reload();
}

function sendStatus() {
  if (win && !win.isDestroyed() && win.webContents.getURL().startsWith("file:")) win.webContents.send("status", status);
  updateTray();
}

// ---- background services -----------------------------------------------------

async function startStack() {
  stopPolling();
  if (settings.mode === "remote") {
    status = { phase: "ready", message: `Connected to ${settings.remoteUrl}`, services: {} };
    sendStatus();
    loadDashboard();
    startPolling();
    return;
  }
  const root = findRoot(settings.root, path.resolve(__dirname, "..", ".."));
  if (!root) {
    status = { phase: "setup", message: "Choose your Agentrator folder (the one with hub\\ and connector\\ in it).", services: {} };
    sendStatus();
    return;
  }
  if (root !== settings.root) settings = config.save(configFile, { ...settings, root });
  // Reachable from the network: require a secret (made once, kept in settings).
  if (settings.lan && !settings.token) settings = config.save(configFile, { ...settings, token: crypto.randomBytes(18).toString("base64url") });
  services = new ServiceManager({
    root,
    port: settings.port,
    lan: settings.lan,
    secret: settings.lan ? settings.token : null,
    logDir: path.join(app.getPath("userData"), "logs"),
  });
  services.on("status", (s) => {
    status = s;
    sendStatus();
  });
  // Ask after the window is up, so the question has context.
  services.on("terminals-outdated", () => setTimeout(askRestartTerminals, 1500));
  try {
    await services.start();
    loadDashboard();
    startPolling();
  } catch (err) {
    status = { phase: "error", message: String(err.message || err), services: services.state };
    sendStatus();
  }
}

async function stopStack() {
  stopPolling();
  if (services) await services.stop();
  services = null;
}

// ---- polling: tray summary + native alerts -----------------------------------

function startPolling() {
  stopPolling();
  const tick = async () => {
    try {
      const res = await fetch(`${config.hubUrl(settings)}/agents`, {
        headers: settings.token ? { authorization: `Bearer ${settings.token}` } : {},
        signal: AbortSignal.timeout(3000),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const agents = await res.json();
      const { alerts, summary: s } = tracker.update(agents);
      summary = s;
      if (settings.alerts && Notification.isSupported()) {
        for (const a of alerts) {
          const n = new Notification({ title: a.title, body: a.body || "", icon: ICON });
          n.on("click", () => {
            showWindow();
            selectAgent(a.id);
          });
          n.show();
        }
      }
    } catch {
      summary = null;
    }
    updateTray();
  };
  tick();
  pollTimer = setInterval(tick, 4000);
}

function stopPolling() {
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = null;
}

/** Open an agent in the dashboard (the Web App listens for this event). */
function selectAgent(id) {
  if (!win || win.isDestroyed()) return;
  win.webContents
    .executeJavaScript(`window.dispatchEvent(new CustomEvent("agentrator:select", { detail: ${JSON.stringify(id)} }))`)
    .catch(() => {});
}

// ---- tray ----------------------------------------------------------------------

function createTray() {
  tray = new Tray(nativeImage.createFromPath(ICON));
  tray.on("click", showWindow);
  updateTray();
}

function updateTray() {
  if (!tray) return;
  const s = summary;
  const head = s
    ? s.needsYou
      ? `${s.needsYou} need${s.needsYou === 1 ? "s" : ""} you · ${s.working} working`
      : `${s.total} agents · ${s.working} working`
    : status.message;
  tray.setToolTip(`Agentrator\n${head}`);
  if (win && !win.isDestroyed()) win.setTitle(s && s.needsYou ? `(${s.needsYou}) Agentrator` : "Agentrator");
  const local = settings.mode === "local";
  const svc = status.services || {};
  tray.setContextMenu(
    Menu.buildFromTemplate([
      { label: "Open Agentrator", click: showWindow },
      { label: "Open in browser", click: () => shell.openExternal(`${config.hubUrl(settings)}/ui/`) },
      { type: "separator" },
      { label: head, enabled: false },
      ...(local
        ? [
            {
              label: services?.attached ? "Hub: started outside the app" : `Hub: ${svc.hub || "stopped"} · Connector: ${svc.connector || "stopped"}`,
              enabled: false,
            },
            { label: "Restart services", click: restartStack, enabled: !services?.attached },
            { label: "End all agents started here…", click: endAllAgents, enabled: !!services && !services.attached },
            ...(services?.terminalsOutdated
              ? [{ label: `Apply update to agent terminals (ends ${services.terminalsOutdated.agents})…`, click: askRestartTerminals }]
              : []),
          ]
        : [{ label: `Remote hub: ${settings.remoteUrl}`, enabled: false }]),
      { type: "separator" },
      { label: "Alerts", type: "checkbox", checked: settings.alerts, click: (m) => saveSettings({ alerts: m.checked }) },
      {
        label: "Start with Windows",
        type: "checkbox",
        checked: app.getLoginItemSettings().openAtLogin,
        click: (m) => app.setLoginItemSettings({ openAtLogin: m.checked, args: ["--hidden"] }),
      },
      ...(local && settings.lan ? [{ label: "Phone access…", click: openPhone }] : []),
      { label: "Settings…", click: openSettings },
      { label: "Show logs", click: () => shell.openPath(path.join(app.getPath("userData"), "logs")) },
      { type: "separator" },
      { label: "Quit Agentrator", click: () => app.quit() },
    ]),
  );
}

async function restartStack() {
  await stopStack();
  if (win && !win.isDestroyed()) win.loadFile(path.join(__dirname, "splash.html"));
  await startStack();
}

// ---- settings ------------------------------------------------------------------

function openSettings() {
  if (settingsWin && !settingsWin.isDestroyed()) return settingsWin.focus();
  settingsWin = new BrowserWindow({
    width: 520,
    height: 600,
    resizable: false,
    title: "Agentrator settings",
    parent: win && win.isVisible() ? win : undefined,
    icon: path.join(__dirname, "app-icon.png"),
    webPreferences: { preload: path.join(__dirname, "preload-app.cjs"), contextIsolation: true, sandbox: true },
  });
  settingsWin.loadFile(path.join(__dirname, "settings.html"));
}

let phoneWin = null;
function openPhone() {
  if (phoneWin && !phoneWin.isDestroyed()) return phoneWin.focus();
  phoneWin = new BrowserWindow({
    width: 460,
    height: 640,
    resizable: false,
    title: "Phone access",
    icon: path.join(__dirname, "app-icon.png"),
    webPreferences: { preload: path.join(__dirname, "preload-app.cjs"), contextIsolation: true, sandbox: true },
  });
  phoneWin.loadFile(path.join(__dirname, "phone.html"));
}

async function phoneInfo() {
  const ips = lanAddresses();
  const links = ips.map((ip) => `http://${ip}:${settings.port}/ui/#token=${encodeURIComponent(settings.token)}`);
  return {
    lan: settings.mode === "local" && settings.lan,
    links,
    qr: links[0] ? await QRCode.toDataURL(links[0], { margin: 1, width: 280 }) : null,
    connector: ips[0] ? `scripts\\start.ps1 -ConnectorOnly -Nats nats://${settings.token}@${ips[0]}:4222` : null,
  };
}

function saveSettings(patch) {
  settings = config.save(configFile, { ...settings, ...patch });
  updateTray();
  return settings;
}

// IPC from the app's own pages (splash, settings). Hub pages have no preload.
function fromAppPage(e) {
  return e.senderFrame && e.senderFrame.url.startsWith("file:");
}
// Theme: the only call hub pages may make. It takes one of three words, so a page
// can do nothing with it but pick light, dark or system for the app's windows.
ipcMain.handle("theme:set", (_e, choice) => {
  if (!THEMES.includes(choice)) return false;
  nativeTheme.themeSource = choice; // title bar, settings, splash and the dashboard's "system" follow
  if (settings.theme !== choice) settings = config.save(configFile, { ...settings, theme: choice });
  return true;
});
ipcMain.handle("config:get", (e) => (fromAppPage(e) ? settings : null));
ipcMain.handle("status:get", (e) => (fromAppPage(e) ? status : null));
ipcMain.handle("config:save", async (e, patch) => {
  if (!fromAppPage(e)) return null;
  const before = JSON.stringify([settings.mode, settings.root, settings.port, settings.lan, settings.remoteUrl, settings.token]);
  const saved = saveSettings(patch);
  const after = JSON.stringify([saved.mode, saved.root, saved.port, saved.lan, saved.remoteUrl, saved.token]);
  if (before !== after) restartStack();
  return saved;
});
ipcMain.handle("folder:pick", async (e) => {
  if (!fromAppPage(e)) return null;
  const r = await dialog.showOpenDialog({ title: "Choose your Agentrator folder", properties: ["openDirectory"] });
  return r.canceled ? null : r.filePaths[0];
});
ipcMain.handle("phone:get", (e) => (fromAppPage(e) ? phoneInfo() : null));
ipcMain.handle("app:retry", (e) => fromAppPage(e) && restartStack());
ipcMain.handle("app:settings", (e) => fromAppPage(e) && openSettings());
ipcMain.handle("app:logs", (e) => fromAppPage(e) && shell.openPath(path.join(app.getPath("userData"), "logs")));

// ---- lifecycle -----------------------------------------------------------------

app.on("before-quit", async (e) => {
  if (quitting) return;
  quitting = true;
  if (services && !services.attached) {
    e.preventDefault();
    await stopStack();
    app.quit();
  }
});
app.on("window-all-closed", () => {
  // Stay in the tray.
});

