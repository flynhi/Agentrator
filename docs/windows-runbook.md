# Windows runbook (the owner's PC)

How to update, build, install, run and test Agentrator on the owner's Windows PC, and
what to watch out for. Written by the session that runs Agentrator on that PC, from
what actually happened there. Code and design live elsewhere: start at
[AGENTS.md](../AGENTS.md) and [STATUS.md](../STATUS.md).

## The machine

| | |
|---|---|
| PC | `DELL-7480`, Windows 10 Pro (Herdr's own core calls it `desktop-17bcdnn`; ignore that name) |
| Checkout | `C:\Projects\Agentrator-run`, branch `claude/project-thread-5pqgx1` (`C:\Projects\Agentrator` is a different, non-git folder) |
| Tools | `uv`, Node.js 26 / npm 12, Rust, WebView2, Microsoft Edge |
| Herdr App | `C:\Users\Deltamas\AppData\Local\Programs\herdr-core\hc.EXE` |
| Installed Desktop App | `%LOCALAPPDATA%\Programs\Agentrator\Agentrator.exe`, shortcuts on the Desktop and in the Start menu |
| Desktop App settings and logs | `%APPDATA%\Agentrator\config.json`, `%APPDATA%\Agentrator\logs\` (`setup.log`, `hub.log`, `connector.log`, `nats.log`) |
| Accounts | `~\.agentrator\accounts\`, list in `~\.agentrator\accounts.json` |
| Dashboard | http://127.0.0.1:8787/ui/ (hub API docs at `/docs`) |

**Disk space on C: runs low.** It has dropped from about 6 GB to under 1 GB within an
hour because of other programs. Check it before every build:
`(Get-PSDrive C).Free/1GB`. `start.ps1` refuses to start below 1 GB, and an installer
build needs about 1 GB free.

## Rules (from the owner)

- **Never type into an agent's terminal** (Herdr or Agentrator's own) without the
  owner's go-ahead for that exact step: no `hc send`, no `hc keys`, no dispatch, prompt,
  join_team or cancel. Pause/resume through the hub is fine.
- **Never answer a permission or trust prompt** ("Run this command?", "Do you trust this
  folder?"). Report it; the owner answers.
- Reading is fine: `hc ls`, `hc get <t>`, `hc read <t>` (screen only; `--lines N` adds history).
- Before sending a test task: read the agent's screen first. Send only if it shows the
  normal input (no menu, prompt or dialog) **and** the hub lists it idle/done. Use
  read-only wording ("Do not edit, create or run anything").
- Install, push or delete only when the owner's message asks for it.

## Update to the latest commit (Desktop App)

```powershell
# 1. Quit the app and the services it started (the agents' terminal service keeps running)
Get-Process Agentrator -ErrorAction SilentlyContinue | Stop-Process -Force
Get-CimInstance Win32_Process | Where-Object { ($_.CommandLine -match 'agentrator-hub|nats-server' -or ($_.CommandLine -match 'agentrator-connector' -and $_.CommandLine -match ' run')) -and $_.Name -notmatch 'powershell|pwsh' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }

# 2. Pull and sync
cd C:\Projects\Agentrator-run
git pull --ff-only
uv sync

# 3. Rebuild the installer and install it for this Windows user (no admin)
cd desktop
npm install
npm test
npm run dist:win                                  # about 3 min -> dist\Agentrator Setup <version>.exe
Start-Process 'dist\Agentrator Setup 0.1.0.exe' -ArgumentList '/S','/currentuser' -Wait

# 4. Start it the way the owner does, and wait for the hub
Start-Process "$env:USERPROFILE\Desktop\Agentrator.lnk"
# healthy when this returns ok=true (60-100 s when the dashboard rebuilds)
Invoke-RestMethod http://127.0.0.1:8787/health
```

The app rebuilds the dashboard (`web\dist`) itself when `web\src` changed.

### When the update touches the connector's terminal code

The agents' terminal service (`agentrator-connector ... terminals`) is detached and
**survives app restarts and updates**. Since c9d826c the service reports a code
fingerprint. After an update, the app replaces an outdated service quietly when it has
no agents. Otherwise it asks the owner: restart now, or later from the tray.
Restarting **ends every agent started in Agentrator's own terminals**, so leave that
choice to the owner, and tell them which agents would end.

Only if that doesn't work (the app fails to notice), stop the service by hand, after
asking the owner, then start the app again:

```powershell
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'agentrator-connector.* terminals' -and $_.Name -notmatch 'powershell|pwsh' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
```

## Running without the Desktop App (scripts)

```powershell
cd C:\Projects\Agentrator-run
powershell -ExecutionPolicy Bypass -File scripts\start.ps1      # NATS + hub + dashboard + connector; blocks
powershell -ExecutionPolicy Bypass -File scripts\stop.ps1       # stops hub and NATS
```

Run `start.ps1` as a background job and log it (`*> .logs\start.log`). Don't run it
while the Desktop App runs: both want port 8787 and 4222.

## Running the Desktop App from source

```powershell
cd C:\Projects\Agentrator-run\desktop
npm install
node node_modules\electron\install.js   # Electron 45 does not download its binary during npm install
npm start
```

npm 12 blocks install scripts that `allowScripts` does not cover (it reports
`electron-winstaller`); that is harmless for the NSIS build.

## Tests on Windows

```powershell
cd C:\Projects\Agentrator-run
$env:PATH = "C:\Projects\Agentrator-run\.tools;$env:PATH"   # nats-server, or 21 tests skip
uv run pytest -q
cd desktop; npm test
```

At `ed73ec0`: **33 passed, 5 skipped, 5 failed.** The 5 failures are all in
`hub/tests/test_adapters.py` (`test_herdr_bridge_registers_dispatches_and_tracks_state`,
`test_herdr_app_hc_backend`, `test_hc_errors_are_reported`,
`test_hc_events_make_updates_instant`, `test_permission_prompt_is_not_done_and_error_fails`).
They write a `#!/bin/sh` wrapper for a fake `hc`, which Windows cannot execute
(`WinError 193`). It is a test-harness gap, not a product bug: those tests should skip
on Windows like `hub/tests/test_terminals.py` does, or use a `.cmd` wrapper. Desktop
logic tests: 4/4.

## Checking the hub

```powershell
$hub = 'http://127.0.0.1:8787'
Invoke-RestMethod "$hub/health"
(Invoke-RestMethod "$hub/agents") | ForEach-Object { "$($_.id) | $($_.name) | $($_.adapter) | $($_.state) | $($_.state_message)" }
(Invoke-RestMethod "$hub/machines") | ConvertTo-Json -Depth 5
@((Invoke-RestMethod "$hub/inventory/projects") | ForEach-Object { $_ }).Count
```

- Print results with `ConvertTo-Json`, not table formatting.
- Wrap array results as `@(... | ForEach-Object { $_ })` before `.Count` or `Sort-Object`.
  PowerShell 7 passes a JSON array down the pipeline as one object.
- **PowerShell variable names are case-insensitive.** `$B` overwrites `$b`. This once
  replaced the hub URL with a request body halfway through a test.
- Agent ids: Herdr agents are `DELL-7480-t<N>`, agents in Agentrator's own terminals are
  `DELL-7480-<provider>-<hex>`, watcher (status-only) agents are
  `DELL-7480-<provider>-<session>`.

## Screenshots

Use headless Edge driven over the DevTools protocol (Node's built-in WebSocket), with a
throwaway profile in `%TEMP%`. Always send `Browser.close` before killing the process,
or about 15 hidden `msedge.exe` processes are left behind. If that happens, stop only
the ones whose command line contains your temporary profile name, never the owner's
Edge. To capture the Desktop App window itself, use `PrintWindow` on the `Agentrator`
process's main window. Save screenshots to `.logs\` and send them to the owner.

## What has been verified on this PC (2026-12-18)

| Check | Result |
|---|---|
| Provider detection | Claude Code, Codex, OpenCode, Antigravity, Gemini CLI, Copilot, Kiro, Herdr App, T3 Code; 38 projects after the scratch/tool-folder filter |
| Herdr agents | appear as `herdr-app` with the tool's name and icon; closed terminals removed after 10 min |
| Pause/resume | state changes within 3 s; nothing typed into the terminal |
| Dispatch to Antigravity (Herdr) | working in 0.3 s, done in 19 s, task done |
| Hand-off (`after_task`) | follower waits; originally released early on a permission prompt (fixed in f59eefb, not re-run since) |
| Desktop App | installer builds; installs per-user with Desktop + Start menu shortcuts; starts NATS, hub, connector; hub healthy in 59-98 s when the dashboard rebuilds, 11-19 s otherwise (b81791f) |
| Own terminals | "New agent" starts Claude Code in about 1 s; trust prompt shows "Needs you" within 7 s; live Terminal tab |
| Restart survival | two agents kept running and came back with the same ids after the app was quit and reopened |
| Terminal layouts | one at a time, tiles, side by side, stacked, free windows |
| Themes | Light, Dark, System |
| Accounts | the New agent dialog shows the Account choice and "+ Add account"; adding and logging in an account is left to the owner |

## Known issues seen on this PC

- **Gemini CLI:** fails with `401 API key not valid` (owner's auth). A dispatch would
  also hit any open Gemini menu.
- **Antigravity:** runs in Auto mode by default and asks permission even for read-only
  commands (`Get-ChildItem`). Esc sent through `hc keys` did not cancel its prompt.
- **Claude Code in Herdr t14:** showed `API Error: Connection refused (ECONNREFUSED)`
  once. That is a network/proxy issue on the PC.
- **Startup flash:** watcher duplicates of Antigravity sessions appear for about 5 s at
  startup, then are withdrawn.
- **Outdated terminal service:** c9d826c adds detection, but only for services that
  report a version. The service started at ed73ec0 reported none, so the app kept it and
  the new service stepped aside. On 2026-12-18 it had no agents, so it was replaced by
  hand. Since then the running service reports its version, so the next update is the
  first real test of the automatic detection.
- **Bundle size:** the dashboard JS bundle is about 612 KB (xterm.js); vite warns about it.

## Hand-off checklist for the next session on this PC

1. `cd C:\Projects\Agentrator-run; git status -sb; git log --oneline -3`, then
   `git fetch` and compare with `origin/claude/project-thread-5pqgx1`.
2. Check disk space on C: and whether Agentrator is running: `Get-Process Agentrator`
   and `/health`.
3. Read the bottom of [STATUS.md](../STATUS.md) for what changed since this file was written.
4. If the owner says "update": follow "Update to the latest commit". If the app offers
   to restart the terminal service, let the owner decide, and tell them which agents
   would end.
5. Verify what the commit claims, with screenshots. Report results, timings and any
   failure with log lines. Leave Agentrator running, and say how to stop it: tray icon,
   then "Quit Agentrator". Closing the window only hides it to the tray.
