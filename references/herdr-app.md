# Herdr App and herdr-core (`hc`): observed behavior

Observed read-only on the owner's Windows PC, 2026-12-17: Herdr App 0.1.21, herdr-core 0.1.23. The older `herdr` TUI was not installed. Bridge code: `connector/src/agentrator_connector/herdr.py` (`HcBackend`).

## Install and transport
- Per-user installs in `%LOCALAPPDATA%\Programs\herdr-app` (`herdr-app.exe`) and `%LOCALAPPDATA%\Programs\herdr-core` (`hc.exe` = `herdr-core.exe`), both on PATH.
- Processes: `herdr-app.exe` → `herdr-core connect` → `herdr-core serve` → `herdr-core hold`.
- API: JSON-RPC 2.0 (OpenRPC 1.3.2) over named pipe `\\.\pipe\herdr-core-<user>-<session>.sock`; `HC_SESSION` picks the session. `hc connect` speaks it over stdio. `hc schema` prints the full schema.
- State: `%LOCALAPPDATA%\herdr-core\default\` (core.json, terminals.json, screens\, ...). Config: `%APPDATA%\herdr-core\config.toml`.
- `hc` works from any shell; no environment variables needed.

## CLI used by the bridge
| Need | Command | Output |
|---|---|---|
| List | `hc ls --json` | `{"hidden_finished":N,"terminals":[{address,agent,cwd,state,turn,where}]}` (no status) |
| Detail | `hc get <t> --json` | Terminal: address, name, argv, cwd (launch), foreground{pid,name,argv,cwd}, state live/finished, status, status_ms, turn, title, labels |
| Send text | `hc send <t> <text>` | `{turn,status,started}`; refuses a blocked program without `--force` (exit 9) |
| Interrupt | `hc interrupt <t>` | `{outcome: stopped/exited/still_working/unknown, key}` |
| Events | `hc events --json` | snapshot line, then JSON-RPC `event` notifications and 15 s heartbeats |
| Health | `hc server status --json` | never auto-starts the core on Windows |

Status object: `{state: idle|working|done|blocked|error, app, msg, title, kind: permission|question|auth, progress}`, reported by programs via OSC 7501; `null` if the program never reports. `turn` rises each time a program leaves `working`.

Errors: stderr `{"error":{"kind","message","hint"}}`. Exit codes: 3 not_found, 5 unavailable, 7 needs_target, 9 blocked, 10 status_mismatch, 11 finished.

Pane ids live only in `herdr-app ls` (spaces → tabs → terminals).

## Open questions
- Whether Claude Code and Codex report OSC 7501 status under Herdr App. If not, `status` stays null and the bridge shows `unknown`, detecting finished turns from `turn`. Check by launching one agent in Herdr App and running `hc get <t> --json`.
- Codex must run as `codex --no-daemon` under hc (from hc's manual).
- Switching from polling to `hc events --json` would cut process spawns; event payload fields are not in the schema yet.
