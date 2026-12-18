"""Agentrator's own terminals: start coding agents in pseudo-terminals, read
their screens to know their state, and stream them to the hub.

Each agent runs in a real terminal (ConPTY on Windows via pywinpty, a Unix pty
elsewhere). The screen is kept in a terminal emulator (pyte) and checked against
the agent's detection manifest (see ``detect``) to tell working / blocked / idle.
The agent registers with the hub like any other, with full commands, and its raw
output is published so dashboards can show a live terminal and type into it.

Subjects (see protocol): ``agentrator.machines.<m>.launch`` (request/reply),
``agentrator.terminals.<agent>.out|in|resize|snapshot``.
"""

from __future__ import annotations

import asyncio
import codecs
import contextlib
import json
import logging
import os
import re
import shutil
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pyte

from .connector import AgentConnector, CommandContext
from .detect import detect, manifest_for
from .protocol import RESCAN_SUBJECT, AgentState, CommandType, launch_subject, make_agent_id, terminal_subject

log = logging.getLogger(__name__)
IS_WIN = sys.platform == "win32"

# Provider id -> (label, executable). Executables follow herdr's canonical list.
PROVIDERS: dict[str, tuple[str, str]] = {
    "claude": ("Claude Code", "claude"),
    "codex": ("Codex", "codex"),
    "gemini": ("Gemini CLI", "gemini"),
    "antigravity": ("Antigravity", "agy"),
    "opencode": ("OpenCode", "opencode"),
    "copilot": ("Copilot", "copilot"),
    "kiro": ("Kiro", "kiro-cli"),
    "cursor": ("Cursor", "cursor-agent"),
    "qwen": ("Qwen Code", "qwen"),
    "hermes": ("Hermes", "hermes"),
    "amp": ("Amp", "amp"),
    "droid": ("Droid", "droid"),
    "grok": ("Grok", "grok"),
    "pi": ("Pi", "pi"),
    "kimi": ("Kimi", "kimi"),
    "cline": ("Cline", "cline"),
    "devin": ("Devin", "devin"),
}

# Key that interrupts the current turn without quitting the agent.
_INTERRUPT = {"codex": "\x1b", "claude": "\x1b", "antigravity": "\x1b", "gemini": "\x1b", "opencode": "\x1b"}

SCROLLBACK_BYTES = 256 * 1024
_OSC = re.compile(r"\x1b\](0|2|9);([^\x07\x1b]*)(?:\x07|\x1b\\)")


def code_version() -> str:
    """Fingerprint of this connector's code, so the app can tell a terminal service
    that is still running an older version after an update."""
    import hashlib

    h = hashlib.sha1()
    root = Path(__file__).parent
    for f in sorted([*root.rglob("*.py"), *root.rglob("*.toml")]):
        h.update(f.relative_to(root).as_posix().encode())
        h.update(f.read_bytes())
    return h.hexdigest()[:12]


def control_subject(machine_id: str) -> str:
    """Request/reply to the terminal service: {"op": "ping"} or {"op": "stop"}."""
    return launch_subject(machine_id).rsplit(".", 1)[0] + ".terminals"


# ---- accounts: several logins of one tool on one PC ------------------------------------

# The setting each tool reads to find its login and settings folder.
ACCOUNT_ENV = {"claude": "CLAUDE_CONFIG_DIR", "codex": "CODEX_HOME"}


def agentrator_home() -> Path:
    return Path(os.environ.get("AGENTRATOR_HOME") or Path.home() / ".agentrator")


def accounts_subject(machine_id: str) -> str:
    return launch_subject(machine_id).rsplit(".", 1)[0] + ".accounts"


def load_accounts() -> list[dict[str, str]]:
    """This PC's extra accounts: [{id, provider, name, dir}]. The tool's normal login is not listed."""
    try:
        data = json.loads((agentrator_home() / "accounts.json").read_text("utf-8"))
        return [a for a in data if isinstance(a, dict) and a.get("provider") in ACCOUNT_ENV]
    except (OSError, ValueError):
        return []


def _save_accounts(accounts: list[dict[str, str]]) -> None:
    home = agentrator_home()
    home.mkdir(parents=True, exist_ok=True)
    tmp = home / "accounts.json.tmp"
    tmp.write_text(json.dumps(accounts, indent=2), "utf-8")
    os.replace(tmp, home / "accounts.json")


def add_account(provider: str, name: str) -> dict[str, str]:
    if provider not in ACCOUNT_ENV:
        raise ValueError(f"accounts are supported for {', '.join(PROVIDERS[p][0] for p in ACCOUNT_ENV)}")
    name = " ".join(name.split())[:60]
    if not name:
        raise ValueError("give the account a name, for example Claude Work")
    accounts = load_accounts()
    if any(a["name"].lower() == name.lower() for a in accounts):
        raise ValueError(f"there is already an account named {name}")
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "account"
    base, n = f"{provider}-{slug}", 2
    acct_id = base
    while any(a["id"] == acct_id for a in accounts):
        acct_id, n = f"{base}-{n}", n + 1
    acct = {"id": acct_id, "provider": provider, "name": name, "dir": str(agentrator_home() / "accounts" / acct_id)}
    Path(acct["dir"]).mkdir(parents=True, exist_ok=True)
    _save_accounts([*accounts, acct])
    return acct


def remove_account(acct_id: str) -> None:
    """Forget an account. Its folder (login and history) stays on disk."""
    _save_accounts([a for a in load_accounts() if a["id"] != acct_id])


def installed_providers() -> list[dict[str, str]]:
    """Agents this machine can start (their executable is on PATH)."""
    return [{"id": pid, "name": label} for pid, (label, exe) in PROVIDERS.items() if shutil.which(exe)]


def _command(provider: str, extra: list[str] | None = None) -> list[str]:
    label, exe = PROVIDERS[provider]
    path = shutil.which(exe)
    if not path:
        raise FileNotFoundError(f"{label} is not installed here ({exe} not found on PATH)")
    argv = [path, *(extra or [])]
    if IS_WIN and path.lower().endswith((".cmd", ".bat")):
        argv = ["cmd.exe", "/c", *argv]  # npm shims are batch files
    return argv


# ---- pseudo-terminal backends ----------------------------------------------------------


class _Pty:
    """Small common surface over ptyprocess (Unix) and pywinpty (Windows)."""

    def __init__(self, argv: list[str], cwd: str, env: dict[str, str], cols: int, rows: int) -> None:
        if IS_WIN:
            from winpty import PtyProcess  # type: ignore[import-not-found]

            self.proc = PtyProcess.spawn(subprocess_list2cmdline(argv), cwd=cwd, env=env, dimensions=(rows, cols))
        else:
            from ptyprocess import PtyProcess

            self.proc = PtyProcess.spawn(argv, cwd=cwd, env=env, dimensions=(rows, cols))

    def read(self) -> bytes:
        data = self.proc.read(65536)
        return data.encode("utf-8", "surrogateescape") if isinstance(data, str) else data

    def write(self, text: str) -> None:
        if IS_WIN:
            self.proc.write(text)
        else:
            self.proc.write(text.encode("utf-8"))

    def resize(self, cols: int, rows: int) -> None:
        self.proc.setwinsize(rows, cols)

    def alive(self) -> bool:
        return self.proc.isalive()

    def kill(self) -> None:
        try:
            self.proc.terminate(force=True)
        except Exception:  # already gone
            pass

    @property
    def exit_code(self) -> int | None:
        return getattr(self.proc, "exitstatus", None)


def subprocess_list2cmdline(argv: list[str]) -> str:
    import subprocess

    return subprocess.list2cmdline(argv)


# ---- one terminal ------------------------------------------------------------------------


@dataclass
class TerminalSession:
    id: str
    provider: str
    cwd: str
    cols: int = 120
    rows: int = 36
    title: str = ""
    osc_progress: str = ""
    started_at: float = field(default_factory=time.time)
    exited: bool = False

    def __post_init__(self) -> None:
        self.screen = pyte.Screen(self.cols, self.rows)
        self.stream = pyte.Stream(self.screen)
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.scrollback = bytearray()
        self._osc_tail = ""
        self.pty: _Pty | None = None
        self.on_output: list = []  # callbacks(bytes) on the event loop
        self.on_exit: list = []

    def start(self, argv: list[str], env: dict[str, str], loop: asyncio.AbstractEventLoop) -> None:
        self.pty = _Pty(argv, self.cwd, env, self.cols, self.rows)
        threading.Thread(target=self._reader, args=(loop,), name=f"pty-{self.id}", daemon=True).start()

    def _reader(self, loop: asyncio.AbstractEventLoop) -> None:
        assert self.pty is not None
        while True:
            try:
                data = self.pty.read()
            except (EOFError, OSError):
                break
            if not data:
                if not self.pty.alive():
                    break
                continue
            loop.call_soon_threadsafe(self.feed, data)
        loop.call_soon_threadsafe(self._exited)

    def feed(self, data: bytes) -> None:
        """Bytes from the agent: update screen, title, progress, scrollback; notify."""
        text = self.decoder.decode(data)
        self.stream.feed(text)
        scan = self._osc_tail + text
        for m in _OSC.finditer(scan):
            code, value = m.group(1), m.group(2)
            if code in ("0", "2"):
                self.title = value
            elif value.startswith("4;"):
                self.osc_progress = value
        self._osc_tail = scan[-512:] if "\x1b]" in scan[-512:] else ""
        self.scrollback += data
        if len(self.scrollback) > SCROLLBACK_BYTES:
            del self.scrollback[: len(self.scrollback) - SCROLLBACK_BYTES]
        for cb in list(self.on_output):
            cb(data)

    def _exited(self) -> None:
        if self.exited:
            return
        self.exited = True
        for cb in list(self.on_exit):
            cb()

    def write(self, text: str) -> None:
        if self.pty and not self.exited:
            self.pty.write(text)

    def resize(self, cols: int, rows: int) -> None:
        if cols < 20 or rows < 5:
            return  # a hidden or collapsed viewer; shrinking would cut the agent's screen
        cols, rows = min(cols, 500), min(rows, 200)
        if (cols, rows) == (self.cols, self.rows):
            return
        self.cols, self.rows = cols, rows
        scr = self.screen
        if rows < scr.lines:
            # Like a real terminal, keep the rows around the cursor: pyte would drop
            # the top rows, cutting off agents that draw from the top of the screen.
            trim = max(0, scr.cursor.y + 1 - rows)
            kept = [scr.buffer[y] for y in range(trim, trim + rows)]
            scr.buffer.clear()
            for y, line in enumerate(kept):
                scr.buffer[y] = line
            scr.cursor.y -= trim
            scr.lines = rows
        scr.resize(rows, cols)
        if self.pty:
            self.pty.resize(cols, rows)

    def kill(self) -> None:
        if self.pty:
            self.pty.kill()

    def screen_text(self) -> str:
        # Trailing blank rows would push the agent's prompt out of the "bottom lines" regions.
        return "\n".join(line.rstrip() for line in self.screen.display).rstrip("\n")

    def detect(self):
        return detect(self.provider, self.screen_text(), self.title, self.osc_progress)


# ---- the host: launches terminals and wires each to the hub ------------------------------


@dataclass
class _Agent:
    session: TerminalSession
    connector: AgentConnector
    waiters: list[asyncio.Future] = field(default_factory=list)
    seen_working: bool = False
    pending: list[bytes] = field(default_factory=list)
    flush_scheduled: bool = False
    last_state: str = "unknown"
    idle_since: float | None = None
    subs: list = field(default_factory=list)


class TerminalHost:
    """Starts agents in terminals on this machine when the hub asks."""

    def __init__(
        self,
        nc,
        machine: str,
        *,
        detect_interval: float = 0.5,
        settle: float = 1.5,
        heartbeat_interval: float = 5.0,
        task_timeout: float = 6 * 3600,
    ) -> None:
        self.nc = nc
        self.machine = machine
        self.machine_id = make_agent_id(machine)
        self.detect_interval = detect_interval
        self.settle = settle  # idle must hold this long before a turn counts as finished
        self.heartbeat_interval = heartbeat_interval
        self.task_timeout = task_timeout
        self.agents: dict[str, _Agent] = {}
        self._subs: list = []
        self._loop_task: asyncio.Task | None = None

    async def start(self) -> None:
        self._subs.append(await self.nc.subscribe(launch_subject(self.machine_id), cb=self._on_launch))
        self._subs.append(await self.nc.subscribe(RESCAN_SUBJECT, cb=self._on_rescan))
        self._subs.append(await self.nc.subscribe(accounts_subject(self.machine_id), cb=self._on_accounts))
        self._loop_task = asyncio.create_task(self._detect_loop())

    async def announce_all(self) -> None:
        """Register every running agent again: the hub or the broker restarted."""
        for a in list(self.agents.values()):
            with contextlib.suppress(Exception):
                await a.connector.announce()

    async def _on_rescan(self, _msg) -> None:
        await self.announce_all()

    async def stop(self) -> None:
        if self._loop_task:
            self._loop_task.cancel()
        for sub in self._subs:
            await sub.unsubscribe()
        for a in list(self.agents.values()):
            a.session.kill()
            for sub in a.subs:
                with contextlib.suppress(Exception):
                    await sub.unsubscribe()
            await a.connector.stop()
        self.agents.clear()

    # -- launching ------------------------------------------------------------------
    async def _on_launch(self, msg) -> None:
        try:
            req = json.loads(msg.data or b"{}")
            agent_id = await self.launch(
                req.get("provider", ""), req.get("cwd") or str(Path.home()), int(req.get("cols") or 120), int(req.get("rows") or 36),
                account=req.get("account") or None,
            )
            reply = {"ok": True, "agent_id": agent_id}
        except Exception as exc:
            reply = {"ok": False, "error": str(exc)}
        if msg.reply:
            await self.nc.publish(msg.reply, json.dumps(reply).encode())

    async def _on_accounts(self, msg) -> None:
        """Request/reply: {"op": "list"} | {"op": "add", provider, name} | {"op": "remove", id}."""
        try:
            req = json.loads(msg.data or b"{}")
            op = req.get("op", "list")
            if op == "add":
                add_account(str(req.get("provider", "")), str(req.get("name", "")))
            elif op == "remove":
                remove_account(str(req.get("id", "")))
            reply: dict[str, Any] = {"ok": True, "accounts": load_accounts()}
        except Exception as exc:
            reply = {"ok": False, "error": str(exc)}
        if msg.reply:
            await self.nc.publish(msg.reply, json.dumps(reply).encode())

    def _next_name(self, label: str) -> str:
        """"Claude Work #1", "#2", …: the lowest number not used by a running agent."""
        used = set()
        for a in self.agents.values():
            m = re.fullmatch(re.escape(label) + r" #(\d+)", a.connector.name)
            if m:
                used.add(int(m.group(1)))
        n = 1
        while n in used:
            n += 1
        return f"{label} #{n}"

    async def launch(self, provider: str, cwd: str, cols: int = 120, rows: int = 36, account: str | None = None) -> str:
        if provider not in PROVIDERS:
            raise ValueError(f"unknown agent tool {provider!r}")
        if not Path(cwd).is_dir():
            raise FileNotFoundError(f"folder not found: {cwd}")
        argv = _command(provider)
        label = PROVIDERS[provider][0]
        agent_id = make_agent_id(self.machine, provider, uuid.uuid4().hex[:6])
        env = {**os.environ, "TERM": "xterm-256color", "COLORTERM": "truecolor", "AGENTRATOR_AGENT_ID": agent_id}
        acct = None
        if account:
            acct = next((a for a in load_accounts() if a["id"] == account), None)
            if acct is None:
                raise ValueError(f"unknown account {account!r}")
            if acct["provider"] != provider:
                raise ValueError(f"{acct['name']} is an account for {PROVIDERS[acct['provider']][0]}, not {label}")
            Path(acct["dir"]).mkdir(parents=True, exist_ok=True)
            env[ACCOUNT_ENV[provider]] = acct["dir"]  # its own login and settings
            label = acct["name"]
        session = TerminalSession(agent_id, provider, cwd, cols, rows)
        project = Path(cwd).name or cwd
        conn = AgentConnector(
            agent_id,
            name=self._next_name(label),
            project=project,
            machine=self.machine,
            adapter="agentrator",
            nc=self.nc,
            heartbeat_interval=self.heartbeat_interval,
            metadata={
                "kind": provider, "cwd": cwd, "terminal": True, "argv": argv[-1:],
                **({"account": acct["name"], "account_id": acct["id"]} if acct else {}),
            },
        )
        agent = _Agent(session, conn)
        conn.set_handler(CommandType.DISPATCH, lambda ctx, a=agent: self._dispatch(a, ctx))
        conn.set_handler(CommandType.PROMPT, lambda ctx, a=agent: self._prompt(a, ctx))
        conn.set_handler(CommandType.CANCEL, lambda ctx, a=agent: self._interrupt(a, ctx))
        conn.set_handler(CommandType.CLOSE, lambda ctx, a=agent: self._close(a))
        conn.set_handler(CommandType.JOIN_TEAM, lambda ctx, a=agent: self._join_team(a, ctx))
        conn.state = AgentState.IDLE
        session.on_output.append(lambda data, a=agent: self._queue_output(a, data))
        session.on_exit.append(lambda a=agent: asyncio.ensure_future(self._on_exit(a)))
        async def on_input(m) -> None:
            await self._on_input(agent, m)

        async def on_resize(m) -> None:
            await self._on_resize(agent, m)

        async def on_snapshot(m) -> None:
            await self._on_snapshot(agent, m)

        session.start(argv, env, asyncio.get_running_loop())
        self.agents[agent_id] = agent
        try:
            for kind, cb in (("in", on_input), ("resize", on_resize), ("snapshot", on_snapshot)):
                agent.subs.append(await self.nc.subscribe(terminal_subject(agent_id, kind), cb=cb))
            await conn.start()
        except Exception:
            session.kill()
            raise
        log.info("started %s in %s as %s", label, cwd, agent_id)
        return agent_id

    # -- terminal stream ------------------------------------------------------------
    def _queue_output(self, agent: _Agent, data: bytes) -> None:
        agent.pending.append(data)
        if not agent.flush_scheduled:
            agent.flush_scheduled = True
            asyncio.get_running_loop().call_later(0.03, lambda: asyncio.ensure_future(self._flush(agent)))

    async def _flush(self, agent: _Agent) -> None:
        agent.flush_scheduled = False
        data, agent.pending = b"".join(agent.pending), []
        if data and self.nc.is_connected:  # while the broker is away, viewers catch up from the snapshot
            with contextlib.suppress(Exception):
                await self.nc.publish(terminal_subject(agent.session.id, "out"), data)

    async def _on_input(self, agent: _Agent, msg) -> None:
        agent.session.write(msg.data.decode("utf-8", "replace"))

    async def _on_resize(self, agent: _Agent, msg) -> None:
        try:
            size = json.loads(msg.data)
            agent.session.resize(int(size["cols"]), int(size["rows"]))
        except Exception:
            log.debug("bad resize request", exc_info=True)

    async def _on_snapshot(self, agent: _Agent, msg) -> None:
        if msg.reply:
            s = agent.session
            head = json.dumps({"cols": s.cols, "rows": s.rows, "exited": s.exited}).encode()
            await self.nc.publish(msg.reply, head + b"\n" + bytes(s.scrollback))

    # -- commands -------------------------------------------------------------------
    async def _type(self, agent: _Agent, text: str) -> None:
        """Paste text and press Enter, the way a person would."""
        s = agent.session
        if "\n" in text:
            s.write(f"\x1b[200~{text}\x1b[201~")  # bracketed paste keeps lines together
        else:
            s.write(text)
        await asyncio.sleep(0.15)
        s.write("\r")

    async def _dispatch(self, agent: _Agent, ctx: CommandContext) -> dict[str, Any]:
        text = ctx.payload.get("instructions") or ctx.payload.get("text") or ""
        if not text:
            raise ValueError("dispatch needs instructions")
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        agent.waiters.append(fut)
        agent.seen_working = False
        await self._type(agent, text)
        state = await asyncio.wait_for(fut, self.task_timeout)
        return {"terminal_state": state}

    async def _prompt(self, agent: _Agent, ctx: CommandContext) -> None:
        await self._type(agent, ctx.payload.get("text", ""))

    async def _join_team(self, agent: _Agent, ctx: CommandContext) -> None:
        from .herdr import team_message

        await self._type(agent, team_message(ctx.payload))

    async def _interrupt(self, agent: _Agent, ctx: CommandContext) -> dict[str, Any]:
        """Stop the current turn (Esc / Ctrl+C) and cancel the running task."""
        agent.session.write(_INTERRUPT.get(agent.session.provider, "\x03"))
        running = agent.connector._running
        task_id = ctx.payload.get("task_id")
        cancelled = [t for t in ([task_id] if task_id else list(running)) if t in running]
        for t in cancelled:
            running[t].cancel()
        return {"cancelled": cancelled}

    async def _close(self, agent: _Agent) -> None:
        agent.session.kill()

    async def _on_exit(self, agent: _Agent) -> None:
        for fut in agent.waiters:
            if not fut.done():
                fut.set_exception(RuntimeError("the agent's terminal closed"))
        agent.waiters.clear()
        await asyncio.sleep(0.2)
        await self._flush(agent)
        self.agents.pop(agent.session.id, None)
        for sub in agent.subs:
            with contextlib.suppress(Exception):
                await sub.unsubscribe()
        await agent.connector.stop()  # deregisters: the hub removes it after a while
        log.info("%s exited", agent.session.id)

    # -- state ------------------------------------------------------------------------
    async def _detect_loop(self) -> None:
        while True:
            await asyncio.sleep(self.detect_interval)
            for agent in list(self.agents.values()):
                try:
                    await self._update_state(agent)
                except Exception:
                    log.exception("state check failed for %s", agent.session.id)

    async def _update_state(self, agent: _Agent) -> None:
        if agent.session.exited or not self.nc.is_connected:
            return  # state is re-read once the broker is back
        d = agent.session.detect()
        if d.skip_state_update or d.state == "unknown":
            return
        now = time.monotonic()
        conn = agent.connector
        if d.state == "working":
            agent.seen_working = True
            agent.idle_since = None
        elif d.state == "idle":
            agent.idle_since = agent.idle_since or now
        else:
            agent.idle_since = None
        # A turn is finished when the agent is back at its prompt (idle) after
        # working, and stays there briefly. A permission prompt is not finished.
        finished = d.state == "idle" and agent.seen_working and now - (agent.idle_since or now) >= self.settle
        if finished:
            agent.seen_working = False
            for fut in agent.waiters:
                if not fut.done():
                    fut.set_result("idle")
            agent.waiters = [f for f in agent.waiters if not f.done()]
            new_state = AgentState.DONE
        elif d.state == "idle":
            if agent.seen_working:
                new_state = AgentState.WORKING  # back at the prompt, waiting for it to settle
            elif conn.state == AgentState.DONE:
                new_state = AgentState.DONE  # keep "done" until the next turn
            else:
                new_state = AgentState.IDLE
        else:
            new_state = AgentState.WORKING if d.state == "working" else AgentState.BLOCKED
        if conn.paused and new_state in (AgentState.IDLE, AgentState.DONE):
            new_state = AgentState.PAUSED
        if conn._running and new_state not in (AgentState.BLOCKED, AgentState.WORKING):
            return  # the dispatch owns the state until it finishes
        message = _blocked_message(agent.session.screen_text()) if new_state == AgentState.BLOCKED else None
        if new_state != conn.state or (new_state == AgentState.BLOCKED and message != conn.state_message):
            log.debug("%s: %s -> %s (screen rule %s)", agent.session.id, conn.state, new_state, d.rule)
            await conn.set_state(new_state, message)


def _blocked_message(screen: str) -> str | None:
    """A short line saying what the agent is asking, for the dashboard banner."""
    lines = [line.strip(" │║|") .strip() for line in screen.split("\n") if line.strip()]
    for line in reversed(lines[-14:]):
        low = line.lower()
        if any(k in low for k in ("?", "allow", "approve", "run this", "permission", "proceed")) and len(line) > 3:
            return line[:200]
    return None


def manifest_known(provider: str) -> bool:
    return manifest_for(provider) is not None


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if IS_WIN:
        import ctypes

        k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        ok = k32.GetExitCodeProcess(handle, ctypes.byref(code))
        k32.CloseHandle(handle)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except OSError:
        return False


def _pidfile(machine: str) -> Path:
    return agentrator_home() / f"terminals-{make_agent_id(machine)}.pid"


def service_maybe_running(machine: str) -> bool:
    """A terminal service process for this machine seems alive (it may be reconnecting)."""
    try:
        return _pid_alive(int(_pidfile(machine).read_text().strip()))
    except (OSError, ValueError):
        return False


async def ping_service(nc, subject: str, wait: float = 7.0) -> dict | None:
    """Ask the running terminal service to answer. Keep asking for a few seconds:
    after the broker restarts, a running service needs a moment to reconnect."""
    deadline = time.monotonic() + wait
    while True:
        try:
            return json.loads((await nc.request(subject, b'{"op":"ping"}', timeout=1.5)).data)
        except Exception:
            if time.monotonic() > deadline:
                return None
            await asyncio.sleep(0.5)


async def serve_terminals(nats_url: str, machine: str, stop: asyncio.Event) -> int:
    """The terminal service: owns the agents' terminals and outlives the app, so
    agents keep running when the Desktop App (or the hub, or the broker) restarts.
    Exits at once if this machine already has one running."""
    import nats

    from .protocol import quiet_nats_error

    host_box: list[TerminalHost] = []

    async def reconnected() -> None:
        log.info("broker is back; registering agents again")
        if host_box:
            await host_box[0].announce_all()

    nc = None
    delay = 0.5
    while nc is None and not stop.is_set():
        try:
            nc = await nats.connect(
                nats_url, name=f"agentrator-terminals:{machine}", max_reconnect_attempts=-1,
                reconnect_time_wait=2, connect_timeout=3, error_cb=quiet_nats_error, reconnected_cb=reconnected,
            )
        except Exception:
            await asyncio.sleep(delay)
            delay = min(delay * 2, 5)
    if nc is None:
        return 0
    subject = control_subject(make_agent_id(machine))
    reply = await ping_service(nc, subject, wait=7.0 if service_maybe_running(machine) else 0.0)
    if reply is not None:
        log.info("a terminal service is already running here: %s", json.dumps(reply))
        await nc.drain()
        return 0

    host = TerminalHost(nc, machine)
    host_box.append(host)
    version = code_version()

    async def on_control(msg) -> None:
        try:
            op = json.loads(msg.data or b"{}").get("op")
        except Exception:
            op = None
        if msg.reply:
            body = {"ok": True, "pid": os.getpid(), "agents": len(host.agents), "version": version}
            await nc.publish(msg.reply, json.dumps(body).encode())
        if op == "stop":
            stop.set()

    await nc.subscribe(subject, cb=on_control)
    await host.start()
    pidfile = _pidfile(machine)
    with contextlib.suppress(OSError):
        pidfile.parent.mkdir(parents=True, exist_ok=True)
        pidfile.write_text(str(os.getpid()))
    log.info("terminal service running for %s (pid %d)", machine, os.getpid())
    await stop.wait()
    await host.stop()  # ends the agents
    with contextlib.suppress(OSError):
        if pidfile.read_text().strip() == str(os.getpid()):
            pidfile.unlink()
    await nc.drain()
    return 0
