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

## Confirmed with a live Claude Code tab (Claude Code 2.1.351)
- Claude Code reports status with no hook or setup: `hc get` shows `"status":{"app":"claude-code","state":"idle"}`, `"reported":true`, `"title":"Claude Code"`.
- In `hc ls`, a reporting terminal shows `"status":"idle"` (plain word) and `"agent":"claude-code"`; non-reporting terminals omit `status` and show the executable path.
- On Windows `foreground.name` is the wrapping `pwsh.exe`, not claude, and `foreground.cwd` is the shell's folder. The bridge identifies agents by `status.app` and uses `cwd` (launch folder) for the project.
- `name` is null for tabs opened in the app; the address (`t9`) is the stable id.
- Closed shells stay listed as `state: finished, reason: killed`.

## Live events (captured while Claude Code ran two prompts)
- Every change is `{"jsonrpc":"2.0","method":"event","params":{terminal, seq, type, data}}`; `seq` is global across terminals.
- `status`: `data = {status:{app,state,msg?}, status_ms, reported, records}`. `msg` appears while working.
- `turn`: `data = {state, turn}`, sent right after the status event when work ends.
- `title`: `data = {title}`; `labels`: `data = {labels}` (`herdr.seen` flips 0 → 1 when the tab is viewed).
- Heartbeat `{method:"heartbeat", params:{seq}}` every 15 s.
- A finished turn reports `done`; the app shows idle only after the user looks.
- The bridge runs `hc events --json` and re-reads agents on any non-label event; polling drops to every 15 s as a safety net.

## Blocked and exit (observed)
- Blocked: `{"app":"antigravity","state":"blocked","kind":"permission","msg":"Approve Bash: <command, truncated>"}`; `hc send` refuses it without `--force`. The bridge forwards `msg` so the hub shows what needs approval.
- Agent exits back to the shell: a `status` event with `status: null` (terminal stays `live`); `hc ls` then shows the shell path and no status, so the bridge drops the agent (hub marks it offline).
- The Google Gemini desktop app runs outside Herdr and has no hc terminal; only Gemini CLI could be tracked.

## Gemini CLI 0.74.0 (observed)
- Does **not** report status to Herdr: no `status` or `turn` events, `hc ls` shows the shell path.
- It sets the window title: `◇  Ready (<folder>)` when idle (observed). The bridge maps title prefixes `◇` idle, `✦` working, `✋` blocked (the last two follow Gemini CLI's title convention, not yet observed).
- Sessions: `~/.gemini/tmp/<slug>/chats/session-<time>-<hex>.jsonl`; `tmp/<slug>/.project_root` holds the folder; line 0 `{sessionId, projectHash (sha256 of cwd as typed), startTime, lastUpdated, kind}`, then `{id, timestamp, type, content}` and `{"$set":{"lastUpdated"}}` lines. `~/.gemini/projects.json` maps lowercased cwd to slug.
- The test run ended in an error (Gemini may need sign-in), so a working-to-done title sequence is still unobserved.

## Open questions
- Codex must run as `codex --no-daemon` under hc (from hc's manual).
- Codex, OpenCode and Copilot status reporting not yet verified.
- Switching from polling to `hc events --json` would cut process spawns; event payload fields are not in the schema yet.

## Other agents on the owner's PC (2026-12-17, read-only)
| Tool | Executable | Sessions on disk | Live state on disk | Reports to Herdr |
|---|---|---|---|---|
| Antigravity | `agy` (CLI), `antigravity-ide` | `~/.gemini/antigravity/conversation_summaries.db` (+ CLI copy in `~/.gemini/antigravity-cli/`) | partly: RUNNING appears only in the CLI copy, lags Herdr 1 to 4 s, and can stay stale for hours (ignored after 5 min) | **yes**, `status.app = "antigravity"`; on `done`, `msg` holds the start of the reply (private, not forwarded) |
| Codex | `codex` (run `--no-daemon` under hc) | `~/.codex/sessions/**/rollout-*.jsonl`, titles in `session_index.jsonl` | no | unknown (named as an example status app) |
| OpenCode | `opencode` (npm) | `~/.local/share/opencode/opencode.db`, table `session_v2` | yes: `time_busy` / `time_idle` | unknown |
| Copilot CLI | `copilot` | `~/.copilot/session-state/` (only locks seen) | no | unknown |
| Kiro CLI | `kiro-cli` | `~/.kiro/session-index/` (no stored conversations seen) | no | unknown |

Herdr App answers `OSC 7501;?` with its supported states, so any agent implementing OSC 7501 shows a status without setup.

## Known limit: Gemini CLI menus (2026-12-18)
Gemini CLI reports no status to Herdr App; its state comes from the tab title.
With Gemini's Settings menu open the title still reads "◇ Ready", so Agentrator
shows the agent as idle. A dispatch pastes text and presses Enter, which would act
on the open menu instead of the chat. Check the screen before dispatching to a
Gemini agent until there is a better signal.
