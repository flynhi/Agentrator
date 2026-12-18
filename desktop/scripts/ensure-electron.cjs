// `npm start` helper: newer Electron versions may skip downloading their binary
// during `npm install`; fetch it now if it's missing.
"use strict";
const fs = require("node:fs");
const path = require("node:path");
const { execFileSync } = require("node:child_process");

const dir = path.join(__dirname, "..", "node_modules", "electron");
if (!fs.existsSync(path.join(dir, "path.txt"))) {
  console.log("Downloading Electron…");
  execFileSync(process.execPath, [path.join(dir, "install.js")], { stdio: "inherit" });
}
