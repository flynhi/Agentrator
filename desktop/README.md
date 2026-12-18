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

## Desktop shortcut

The installer puts an **Agentrator** shortcut on the desktop and in the Start menu.
Running from source instead? `powershell -ExecutionPolicy Bypass -File scripts\desktop-shortcut.ps1`
makes the same shortcut (it opens the installed app if there is one, otherwise the app in `desktop\`).

## Theme

Light, Dark or "same as Windows" from the switch in the dashboard's top bar. The Desktop App's
title bar, settings and splash screens follow the same choice, and it is remembered.

## Agents keep running

Agents you start with **New agent** live in a small background service, not in the app window.
Quitting, restarting or updating the Desktop App leaves them running, and the app reconnects to
them. To end them all, use the tray menu: **End all agents started here…**. (Before turning
network/LAN mode on or off, end them first: the broker's secret changes.)

## After an update

Agents that were running keep the previous version of the terminal service. When you open the
updated app it asks: **Restart now** (applies the update, ends those agents) or **Later** (keep
them; the tray menu then shows "Apply update to agent terminals…"). With no agents running it
updates quietly.
