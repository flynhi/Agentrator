# agentrator-connector

Joins agents that already run on a machine to an Agentrator hub.

## Easiest start

```bash
agentrator-connector --nats nats://HUB_HOST:4222 run
```

This one command:
1. Detects agent providers installed on the machine (Claude Code, Codex CLI, OpenCode, Antigravity, Gemini CLI, Cursor Agent, Copilot CLI, Qwen, Kimi, Grok, Goose, Aider, Amp, Droid, Devin, Pi, Kiro, plus herdr, T3 Code and Omnigent) from PATH and their data folders.
2. Reads their session files (Claude Code, Codex, OpenCode, Antigravity, Gemini CLI today) and combines every provider's sessions into one list of projects, then publishes it to the hub and rescans every 5 minutes. Add `--no-titles` to keep first prompts off the hub.
3. If Herdr App (`hc`) or the herdr TUI is installed, bridges every agent it runs (plain shells are skipped), so the hub sees live `working` / `blocked` / `done` states and can send prompts and tasks.

4. Watches Antigravity and OpenCode session stores, which record whether a conversation is running, and shows each recently active conversation in the hub as working or done, even outside Herdr.

5. Lets the hub start agents on this machine in Agentrator's own terminals ("New agent" in the dashboard): each tool runs in a pseudo-terminal (ConPTY on Windows), its screen is read to tell working / needs you / idle, and the terminal is streamed live to the dashboard. `--no-terminals` turns this off.

### Terminal service (agents that outlive the app)

```bash
agentrator-connector --nats URL terminals            # long-lived; steps aside if one already runs
agentrator-connector --nats URL run --terminals-service
agentrator-connector --nats URL terminals --status   # JSON: running, agents, version, current
agentrator-connector --nats URL terminals --stop     # ends the service and its agents
```
The Desktop App starts the service detached, so agents keep running when the app quits or updates.
Accounts (several logins of Claude Code or Codex) are kept in `~/.agentrator/accounts.json`
(`AGENTRATOR_HOME` overrides); each has its own `CLAUDE_CONFIG_DIR` / `CODEX_HOME` folder.

To see what it finds without a hub: `agentrator-connector detect` (or `--json`).

Under Herdr App, start Codex as `codex --no-daemon`. If an agent never reports its status to Herdr App, it shows as `unknown` and finished turns are detected from Herdr's turn counter.

## Agents not running in herdr: hooks

Report state from Claude Code hooks in `~/.claude/settings.json`:

```json
{
  "hooks": {
    "UserPromptSubmit": [{ "hooks": [{ "type": "command", "command": "agentrator-connector hook --state working --stdin-json" }] }],
    "Notification":     [{ "hooks": [{ "type": "command", "command": "agentrator-connector hook --state blocked --stdin-json" }] }],
    "Stop":             [{ "hooks": [{ "type": "command", "command": "agentrator-connector hook --state done --stdin-json" }] }]
  }
}
```

Hook agents show status only; to send them commands, run them inside herdr or use the SDK.

## Python SDK

```python
from agentrator_connector import AgentConnector, CommandType

agent = AgentConnector("builder-1", project="shop", nats_url="nats://HUB_HOST:4222")

@agent.on(CommandType.DISPATCH)
async def build(ctx):
    await ctx.progress("compiling", 40)
    return {"ok": True}          # reported as task_done

async with agent:                # registers, heartbeats, handles pause/resume/cancel
    await asyncio.Event().wait()
```
