// Desktop App settings, kept as JSON in the app's user-data folder.
"use strict";

const fs = require("node:fs");
const path = require("node:path");

const DEFAULTS = {
  mode: "local", // "local": run the hub on this PC; "remote": connect to a hub elsewhere
  root: null, // Agentrator folder (local mode)
  port: 8787,
  lan: false, // local mode: let phones and other PCs reach the hub
  remoteUrl: "", // remote mode
  token: "", // hub token, if the hub uses AGENTRATOR_API_TOKEN
  alerts: true, // native notifications for "needs you", "finished", "error"
  closeToTray: true,
  theme: "system", // "system" | "light" | "dark", chosen in the dashboard's top bar
};

function load(file) {
  try {
    return { ...DEFAULTS, ...JSON.parse(fs.readFileSync(file, "utf8")) };
  } catch {
    return { ...DEFAULTS };
  }
}

function save(file, config) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const clean = Object.fromEntries(Object.keys(DEFAULTS).map((k) => [k, config[k] ?? DEFAULTS[k]]));
  fs.writeFileSync(file, JSON.stringify(clean, null, 2));
  return clean;
}

/** Hub URL the window and tray talk to. */
function hubUrl(config) {
  if (config.mode === "remote" && config.remoteUrl) return config.remoteUrl.replace(/\/+$/, "");
  return `http://127.0.0.1:${config.port}`;
}

module.exports = { DEFAULTS, load, save, hubUrl };
