// Background services for the Desktop App: NATS broker, hub (+ dashboard) and
// connector, run from the Agentrator folder with uv. Plain Node, no Electron
// imports, so it can be tested on its own.
"use strict";

const { spawn, spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const net = require("node:net");
const { EventEmitter } = require("node:events");

const IS_WIN = process.platform === "win32";
const NATS_VERSION = "2.10.24";

/** True if `dir` is an Agentrator checkout (has the hub and connector packages). */
function isAgentratorRoot(dir) {
  try {
    return (
      fs.existsSync(path.join(dir, "pyproject.toml")) &&
      fs.existsSync(path.join(dir, "hub", "src", "agentrator_hub")) &&
      fs.existsSync(path.join(dir, "connector", "src", "agentrator_connector"))
    );
  } catch {
    return false;
  }
}

/** Look for the Agentrator folder: configured path, then parents of `start`. */
function findRoot(configured, start) {
  if (configured && isAgentratorRoot(configured)) return configured;
  let dir = start;
  for (let i = 0; i < 6 && dir; i++) {
    if (isAgentratorRoot(dir)) return dir;
    const up = path.dirname(dir);
    if (up === dir) break;
    dir = up;
  }
  return null;
}

/** Full path of a command on PATH, or null. */
function which(cmd) {
  const r = spawnSync(IS_WIN ? "where" : "which", [cmd], { encoding: "utf8", windowsHide: true });
  if (r.status !== 0) return null;
  return r.stdout.split(/\r?\n/).find(Boolean) || null;
}

function portOpen(port, host = "127.0.0.1", timeout = 500) {
  return new Promise((resolve) => {
    const s = net.connect({ port, host });
    const done = (ok) => {
      s.destroy();
      resolve(ok);
    };
    s.setTimeout(timeout, () => done(false));
    s.once("connect", () => done(true));
    s.once("error", () => done(false));
  });
}

async function hubHealthy(url, token) {
  try {
    const res = await fetch(`${url}/health`, {
      headers: token ? { authorization: `Bearer ${token}` } : {},
      signal: AbortSignal.timeout(1500),
    });
    return res.ok;
  } catch {
    return false;
  }
}

/** Newest modification time of files under `dir` (skips node_modules and dist). */
function newestMtime(dir) {
  let newest = 0;
  const walk = (d) => {
    for (const e of fs.readdirSync(d, { withFileTypes: true })) {
      if (e.name === "node_modules" || e.name === "dist" || e.name.startsWith(".")) continue;
      const p = path.join(d, e.name);
      if (e.isDirectory()) walk(p);
      else newest = Math.max(newest, fs.statSync(p).mtimeMs);
    }
  };
  walk(dir);
  return newest;
}

/** The dashboard needs (re)building when web/dist is missing or older than its sources. */
function dashboardStale(root) {
  const web = path.join(root, "web");
  const built = path.join(web, "dist", "index.html");
  if (!fs.existsSync(path.join(web, "package.json"))) return false;
  if (!fs.existsSync(built)) return true;
  const sources = Math.max(
    newestMtime(path.join(web, "src")),
    ...["index.html", "package.json", "vite.config.ts"].map((f) => {
      const p = path.join(web, f);
      return fs.existsSync(p) ? fs.statSync(p).mtimeMs : 0;
    }),
  );
  return sources > fs.statSync(built).mtimeMs;
}

/** Stop a process and its children (uv starts Python as a child). */
function killTree(child) {
  if (!child || child.exitCode !== null || child.killed) return;
  if (IS_WIN) spawnSync("taskkill", ["/pid", String(child.pid), "/T", "/F"], { windowsHide: true });
  else {
    try {
      process.kill(-child.pid, "SIGTERM");
    } catch {
      child.kill("SIGTERM");
    }
  }
}

/**
 * Runs the local stack and keeps it running. Emits "status" with
 * { phase, message, services: {nats, hub, connector} } whenever something changes.
 */
class ServiceManager extends EventEmitter {
  constructor({ root, port = 8787, natsPort = 4222, logDir, lan = false, secret = null, env = {} }) {
    super();
    this.root = root;
    this.port = port;
    this.natsPort = natsPort;
    this.logDir = logDir || path.join(os.tmpdir(), "agentrator-logs");
    this.host = lan ? "0.0.0.0" : "127.0.0.1";
    this.env = env;
    // On the network (LAN mode) the broker and hub require this secret, so other
    // devices can't send commands to your agents without it.
    this.secret = secret;
    this.children = {}; // name -> ChildProcess
    this.state = { nats: "stopped", hub: "stopped", connector: "stopped" };
    this.attached = false; // a hub was already running (started by start.ps1)
    this.stopping = false;
    this.restarts = {};
    fs.mkdirSync(this.logDir, { recursive: true });
  }

  get hubUrl() {
    return `http://127.0.0.1:${this.port}`;
  }

  _status(phase, message) {
    this.phase = phase;
    this.message = message;
    this.emit("status", { phase, message, services: { ...this.state }, attached: this.attached });
  }

  _set(name, state) {
    this.state[name] = state;
    this._status(this.phase, this.message);
  }

  _log(name) {
    return fs.openSync(path.join(this.logDir, `${name}.log`), "a");
  }

  _run(cmd, args, opts = {}) {
    // Synchronous helper for one-off setup steps (uv sync, npm build).
    const out = this._log("setup");
    const common = { cwd: opts.cwd || this.root, stdio: ["ignore", out, out], windowsHide: true, env: { ...process.env, ...this.env } };
    // With a shell, pass one command line (passing an args array to a shell is deprecated, DEP0190).
    const r = opts.shell ? spawnSync([cmd, ...args].join(" "), { ...common, shell: true }) : spawnSync(cmd, args, common);
    fs.closeSync(out);
    if (r.status !== 0) throw new Error(`${path.basename(cmd)} ${args.join(" ")} failed (exit ${r.status}); see ${path.join(this.logDir, "setup.log")}`);
  }

  _spawn(name, cmd, args, env = {}) {
    const out = this._log(name);
    const child = spawn(cmd, args, {
      cwd: this.root,
      env: { ...process.env, ...this.env, ...env },
      stdio: ["ignore", out, out],
      windowsHide: true,
      detached: !IS_WIN, // own process group, so killTree reaches Python under uv
    });
    fs.closeSync(out);
    this.children[name] = child;
    this._set(name, "running");
    child.on("exit", (code) => {
      if (this.children[name] !== child) return;
      delete this.children[name];
      if (this.stopping) return this._set(name, "stopped");
      // Crashed: restart with backoff, give up after 5 tries in a minute.
      const now = Date.now();
      const recent = (this.restarts[name] || []).filter((t) => now - t < 60_000);
      if (recent.length >= 5) return this._set(name, `failed (exit ${code})`);
      this.restarts[name] = [...recent, now];
      this._set(name, "restarting");
      setTimeout(() => !this.stopping && this._spawn(name, cmd, args, env), 1000 * 2 ** recent.length);
    });
    return child;
  }

  async _natsBinary() {
    const local = path.join(this.root, ".tools", IS_WIN ? "nats-server.exe" : "nats-server");
    if (fs.existsSync(local)) return local;
    const onPath = which("nats-server");
    if (onPath) return onPath;
    if (!IS_WIN) throw new Error("nats-server not found: install it or put it in .tools/");
    // Download once into .tools\ (Windows 10+ tar.exe can unpack zip files).
    this._status("starting", `Downloading nats-server ${NATS_VERSION}…`);
    const tools = path.dirname(local);
    fs.mkdirSync(tools, { recursive: true });
    const zip = path.join(tools, "nats.zip");
    const url = `https://github.com/nats-io/nats-server/releases/download/v${NATS_VERSION}/nats-server-v${NATS_VERSION}-windows-amd64.zip`;
    const res = await fetch(url);
    if (!res.ok) throw new Error(`nats-server download failed: HTTP ${res.status}`);
    fs.writeFileSync(zip, Buffer.from(await res.arrayBuffer()));
    this._run("tar", ["-xf", zip, "-C", tools]);
    const found = fs
      .readdirSync(tools, { recursive: true })
      .map((f) => path.join(tools, String(f)))
      .find((f) => path.basename(f) === "nats-server.exe" && f !== local);
    if (!found) throw new Error("nats-server.exe not found in the download");
    fs.copyFileSync(found, local);
    fs.rmSync(zip, { force: true });
    return local;
  }

  /** Start everything (or attach to a hub that is already running). */
  async start() {
    this.stopping = false;
    if (await hubHealthy(this.hubUrl)) {
      this.attached = true;
      this._status("ready", "Using the Agentrator hub that is already running on this PC.");
      return;
    }
    this.attached = false;
    const uv = which("uv");
    if (!uv) throw new Error('uv not found. Install it: powershell -c "irm https://astral.sh/uv/install.ps1 | iex"');

    this._status("starting", "Preparing Python environment…");
    const stamp = path.join(this.root, ".venv", ".agentrator-synced");
    const inputs = ["uv.lock", "pyproject.toml", "hub/pyproject.toml", "connector/pyproject.toml"].map((f) => path.join(this.root, f));
    const newestInput = Math.max(...inputs.map((f) => (fs.existsSync(f) ? fs.statSync(f).mtimeMs : 0)));
    const upToDate = fs.existsSync(stamp) && fs.statSync(stamp).mtimeMs >= newestInput;
    try {
      // Skip when nothing changed since the last sync: starts are much faster.
      if (!upToDate) {
        this._run(uv, ["sync", "--quiet"]);
        fs.writeFileSync(stamp, new Date().toISOString());
      }
    } catch (err) {
      // The agents' terminal service keeps running across restarts and may hold
      // files uv wants to replace. Carry on with the environment we have.
      if (!fs.existsSync(path.join(this.root, ".venv"))) throw err;
    }

    if (dashboardStale(this.root)) {
      const npm = which("npm");
      if (npm) {
        this._status("starting", "Building the dashboard (first run or after an update)…");
        const web = path.join(this.root, "web");
        // npm is a .cmd script on Windows, which needs a shell.
        this._run("npm", ["ci", "--include=dev", "--no-audit", "--no-fund"], { cwd: web, shell: IS_WIN });
        this._run("npm", ["run", "build"], { cwd: web, shell: IS_WIN });
      }
    }

    if (!(await portOpen(this.natsPort))) {
      this._status("starting", "Starting the message broker…");
      const nats = await this._natsBinary();
      const auth = this.secret ? ["--auth", this.secret] : [];
      this._spawn("nats", nats, ["-a", this.host, "-p", String(this.natsPort), ...auth]);
      for (let i = 0; i < 40 && !(await portOpen(this.natsPort)); i++) await sleep(250);
    } else this.state.nats = "external";

    const natsUrl = this.secret ? `nats://${this.secret}@127.0.0.1:${this.natsPort}` : `nats://127.0.0.1:${this.natsPort}`;
    this._status("starting", "Starting the hub…");
    this._spawn("hub", uv, ["run", "--no-sync", "agentrator-hub", "--host", this.host, "--port", String(this.port)], {
      AGENTRATOR_NATS_URL: natsUrl,
      AGENTRATOR_DB: path.join(this.root, "agentrator.db"),
      ...(this.secret ? { AGENTRATOR_API_TOKEN: this.secret } : {}),
    });
    for (let i = 0; i < 120 && !(await hubHealthy(this.hubUrl)); i++) await sleep(250);
    if (!(await hubHealthy(this.hubUrl))) throw new Error(`The hub did not start; see ${path.join(this.logDir, "hub.log")}`);

    this._status("starting", "Finding your agents…");
    this.natsUrl = natsUrl;
    this._startTerminals(uv, natsUrl);
    this._spawn("connector", uv, ["run", "--no-sync", "agentrator-connector", "--nats", natsUrl, "run", "--terminals-service"]);
    this._status("ready", "Running");
  }

  /**
   * The agents' terminals run in their own service, started detached and never
   * stopped with the app, so agents keep running when the app quits, restarts or
   * updates. It steps aside if one is already running; it reconnects by itself.
   */
  _startTerminals(uv, natsUrl) {
    // After an update, a service from before keeps the old code. With no agents in
    // it, replace it quietly; otherwise tell the app, which asks the person.
    const st = this.terminalsStatus();
    this.terminalsOutdated = null;
    if (st && st.running && st.version && st.version !== st.current) {
      if (st.agents === 0) this.stopTerminals();
      else {
        this.terminalsOutdated = { agents: st.agents };
        this.emit("terminals-outdated", this.terminalsOutdated);
        return;
      }
    }
    const out = this._log("terminals");
    const child = spawn(uv, ["run", "--no-sync", "agentrator-connector", "--nats", natsUrl, "terminals"], {
      cwd: this.root,
      env: { ...process.env, ...this.env },
      stdio: ["ignore", out, out],
      windowsHide: true,
      detached: true,
    });
    fs.closeSync(out);
    child.on("error", () => {});
    child.unref();
  }

  /** { running, agents, version, current } of the terminal service, or null. */
  terminalsStatus() {
    const uv = which("uv");
    if (!uv || !this.natsUrl) return null;
    const r = spawnSync(uv, ["run", "--no-sync", "agentrator-connector", "--nats", this.natsUrl, "terminals", "--status"], {
      cwd: this.root,
      env: { ...process.env, ...this.env },
      windowsHide: true,
      encoding: "utf8",
      timeout: 30_000,
    });
    try {
      return JSON.parse(String(r.stdout).trim().split("\n").pop());
    } catch {
      return null;
    }
  }

  /** End the old terminal service (and its agents) and start the current one. */
  restartTerminals() {
    const uv = which("uv");
    if (!uv || !this.natsUrl) return false;
    this.stopTerminals();
    spawnSync(process.platform === "win32" ? "timeout" : "sleep", process.platform === "win32" ? ["/t", "2", "/nobreak"] : ["2"], { windowsHide: true, shell: process.platform === "win32" });
    this.terminalsOutdated = null;
    this._startTerminals(uv, this.natsUrl);
    return true;
  }

  /** End the terminal service and every agent running in it. */
  stopTerminals() {
    const uv = which("uv");
    if (!uv || !this.natsUrl) return false;
    try {
      this._run(uv, ["run", "--no-sync", "agentrator-connector", "--nats", this.natsUrl, "terminals", "--stop"]);
      return true;
    } catch {
      return false;
    }
  }

  /** Stop what this app started (never a hub it attached to). */
  async stop() {
    this.stopping = true;
    // In order, so the hub and connector can let go of the broker cleanly.
    for (const name of ["connector", "hub", "nats"]) {
      const child = this.children[name];
      if (!child) continue;
      killTree(child);
      for (let i = 0; i < 30 && child.exitCode === null && child.signalCode === null; i++) await sleep(100);
    }
    this._status("stopped", "Stopped");
  }

  async restart() {
    await this.stop();
    this.restarts = {};
    await this.start();
  }
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** This PC's private network addresses (what a phone on the same Wi-Fi can reach). */
function lanAddresses() {
  const out = [];
  for (const list of Object.values(os.networkInterfaces())) {
    for (const a of list || []) {
      if (a.family === "IPv4" && !a.internal && /^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/.test(a.address)) out.push(a.address);
    }
  }
  return out.sort((x, y) => Number(y.startsWith("192.168.")) - Number(x.startsWith("192.168.")));
}

module.exports = { ServiceManager, findRoot, isAgentratorRoot, dashboardStale, hubHealthy, which, lanAddresses };
