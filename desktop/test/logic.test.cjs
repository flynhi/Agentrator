"use strict";
const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const { AlertTracker, displayName } = require("../src/alerts.cjs");
const config = require("../src/config.cjs");
const { findRoot, dashboardStale } = require("../src/services.cjs");

test("alerts fire on changes only, never on first poll", () => {
  const t = new AlertTracker();
  const first = t.update([{ id: "a", name: "Antigravity t15", state: "blocked", state_message: "Approve Bash?" }]);
  assert.deepEqual(first.alerts, []);
  assert.equal(first.summary.needsYou, 1);
  const second = t.update([{ id: "a", name: "Antigravity t15", state: "done", project: "site" }]);
  assert.deepEqual(second.alerts, [{ id: "a", title: "Antigravity finished", body: "site" }]);
  const third = t.update([
    { id: "a", name: "Antigravity t15", state: "blocked", state_message: "Approve Bash?" },
    { id: "b", name: "Codex", state: "blocked" }, // new agent: no alert
  ]);
  assert.deepEqual(third.alerts.map((a) => [a.title, a.body]), [["Antigravity needs you", "Approve Bash?"]]);
  assert.equal(displayName({ id: "x", name: "Claude Code t14" }), "Claude Code");
});

test("config defaults, save and hub url", () => {
  const file = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "agr-")), "config.json");
  const c = config.load(file);
  assert.equal(c.mode, "local");
  assert.equal(config.hubUrl(c), "http://127.0.0.1:8787");
  const saved = config.save(file, { ...c, mode: "remote", remoteUrl: "http://box:8787/", junk: 1 });
  assert.equal(saved.junk, undefined);
  assert.equal(config.hubUrl(config.load(file)), "http://box:8787");
});

test("finds the Agentrator folder from inside it", () => {
  const repo = path.resolve(__dirname, "..", "..");
  assert.equal(findRoot(null, path.join(repo, "desktop", "src")), repo);
  assert.equal(findRoot(null, os.tmpdir()), null);
});

test("dashboard is stale when sources are newer than the build", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "agr-"));
  const web = path.join(root, "web");
  fs.mkdirSync(path.join(web, "src"), { recursive: true });
  fs.writeFileSync(path.join(web, "package.json"), "{}");
  fs.writeFileSync(path.join(web, "src", "a.ts"), "x");
  assert.equal(dashboardStale(root), true); // never built
  fs.mkdirSync(path.join(web, "dist"));
  fs.writeFileSync(path.join(web, "dist", "index.html"), "x");
  const past = new Date(Date.now() - 60_000);
  fs.utimesSync(path.join(web, "src", "a.ts"), past, past);
  fs.utimesSync(path.join(web, "package.json"), past, past);
  assert.equal(dashboardStale(root), false);
  fs.writeFileSync(path.join(web, "src", "a.ts"), "y"); // edited after the build
  const future = new Date(Date.now() + 60_000);
  fs.utimesSync(path.join(web, "src", "a.ts"), future, future);
  assert.equal(dashboardStale(root), true);
});
