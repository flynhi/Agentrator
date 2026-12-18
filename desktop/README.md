# Agentrator Desktop App

A Windows app (Electron) for Agentrator. It:

- starts the NATS broker, the hub and the connector in the background (or uses a
  hub that `scripts\start.ps1` already started), restarts them if they crash, and
  stops what it started when you quit;
- rebuilds the dashboard after `git pull` when its sources changed;
- shows the command center in its own window and keeps running in the tray;
- raises native Windows alerts when an agent needs you, finishes or fails (click
  one to open that agent), with a "needs you" count in the tray and title bar;
- can instead connect to a hub on another machine (Settings → Connect to a hub).

## Requirements (local mode)

The app runs Agentrator from your Agentrator folder (this repository), so you need
that folder plus [uv](https://docs.astral.sh/uv/) and Node.js (for the dashboard
build). On first start it finds the folder it was built from, or asks you to pick it.
`nats-server` is downloaded into `.tools\` if missing.

## Install

Download `Agentrator-Setup-windows` from the latest **Desktop App** run under the
repository's Actions tab, unzip, and run `Agentrator Setup <version>.exe`. The build is
not code-signed yet, so Windows SmartScreen asks you to confirm ("More info" → "Run anyway").

## Develop

```
cd desktop
npm install
npm start          # runs the app from source (downloads Electron on first run)
npm test           # logic tests (alerts, settings, folder detection)
npm run dist:win   # Windows installer into desktop/dist (on Windows)
```

Settings and logs live in `%APPDATA%\Agentrator` (`config.json`, `logs\`).
