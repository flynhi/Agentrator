"""Bridge herdr-managed agents to the hub.

Two herdr products exist and the bridge speaks to either:

- **Herdr App / herdr-core** (CLI ``hc``): the desktop app. Terminals are
  addressed ``t7``; ``hc ls --json`` / ``hc get <t> --json`` describe them,
  programs report a status ``{state: idle|working|done|blocked|error}`` (or
  none), and ``turn`` increases each time a program leaves ``working``.
- **herdr TUI** (CLI ``herdr``): the terminal multiplexer. ``herdr agent list``
  returns ``{"result": {"agents": [...]}}`` with ``agent_status`` and
  ``completion_seq``.

Each backend normalizes its agents to :class:`HerdrAgent`; the bridge registers
one hub agent per herdr agent and turns hub commands into CLI calls:

- dispatch / prompt / join_team -> send text to the terminal
- cancel                        -> interrupt the terminal
- pause / resume                -> handled by the connector (new work is refused)
- restart                       -> not supported yet (rejected)
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import platform
import shutil
from dataclasses import dataclass, field
from collections.abc import AsyncIterator
from typing import Any, Protocol

import nats
from nats.aio.client import Client as NATS

from .connector import AgentConnector, CommandContext
from .protocol import AgentState, CommandType, make_agent_id, quiet_nats_error

log = logging.getLogger(__name__)

_STATE_MAP = {
    "idle": AgentState.IDLE,
    "working": AgentState.WORKING,
    "blocked": AgentState.BLOCKED,
    "done": AgentState.DONE,
    "error": AgentState.ERROR,
    "unknown": AgentState.UNKNOWN,
}

# Executables we treat as coding agents when herdr has no status for a terminal.
AGENT_EXECUTABLES = frozenset(
    {
        "claude", "codex", "opencode", "gemini", "cursor-agent", "copilot", "qwen", "kimi", "grok",
        "goose", "aider", "amp", "droid", "devin", "pi", "kiro-cli", "kiro", "omp", "cline", "hermes",
        "claude-code", "agy", "antigravity",
    }
)


# Agents that don't report status to Herdr but show their state in the window
# title. Gemini CLI: "◇  Ready (<folder>)" when idle (observed); "✦ ..." while
# thinking and "✋ Action Required" when waiting for approval (Gemini CLI title
# conventions, not yet observed under Herdr).
_TITLE_STATES = (("◇", "idle"), ("✦", "working"), ("✋", "blocked"))


def state_from_title(title: str | None) -> tuple[str, str] | None:
    """(kind, state) guessed from a terminal title, or None."""
    t = (title or "").strip()
    for prefix, state in _TITLE_STATES:
        if t.startswith(prefix):
            return "gemini", state
    return None


APP_LABELS = {
    "claude-code": "Claude Code", "claude": "Claude Code", "antigravity": "Antigravity", "agy": "Antigravity",
    "codex": "Codex", "opencode": "OpenCode", "gemini": "Gemini CLI", "copilot": "Copilot", "kiro-cli": "Kiro",
    "cursor-agent": "Cursor", "hermes": "Hermes", "pi": "Pi", "goose": "Goose", "aider": "Aider", "qwen": "Qwen Code",
}


class HerdrError(RuntimeError):
    def __init__(self, message: str, kind: str | None = None) -> None:
        super().__init__(message)
        self.kind = kind


@dataclass
class HerdrAgent:
    key: str  # stable per terminal: name, pane id, or address
    target: str  # what to pass to send/interrupt
    name: str
    kind: str
    status: str  # idle | working | blocked | done | error | unknown
    completion: int | None  # increases when a turn completes
    cwd: str
    metadata: dict[str, Any] = field(default_factory=dict)


async def _exec(argv: list[str]) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    out, err = await proc.communicate()
    return proc.returncode or 0, out.decode(errors="replace").strip(), err.decode(errors="replace").strip()


def _parse_json(text: str) -> dict[str, Any]:
    if not text:
        return {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        # some commands print one JSON object per line; keep the first
        try:
            data = json.loads(text.splitlines()[0])
        except (json.JSONDecodeError, IndexError):
            return {"raw": text}
    return data if isinstance(data, dict) else {"value": data}


def _raise_for(code: int, out: str, err: str) -> dict[str, Any]:
    data = _parse_json(out)
    err_data = _parse_json(err)
    error = data.get("error") or err_data.get("error")
    if code != 0 or error:
        if isinstance(error, dict):
            raise HerdrError(error.get("message") or str(error), error.get("kind") or error.get("code"))
        raise HerdrError(err or out or f"exited {code}")
    return data


def _exe_name(path: str | None) -> str:
    if not path:
        return ""
    base = os.path.basename(path.replace("\\", "/")).lower()
    for ext in (".exe", ".cmd", ".bat", ".ps1"):
        base = base.removesuffix(ext)
    return base


class Backend(Protocol):
    name: str

    async def list_agents(self) -> list[HerdrAgent]: ...
    async def send(self, target: str, text: str) -> None: ...
    async def interrupt(self, target: str) -> None: ...


class HcBackend:
    """Herdr App's core CLI (``hc``)."""

    name = "herdr-app"

    def __init__(self, bin: str = "hc", machine: str | None = None) -> None:
        self.bin = bin
        self.machine = machine  # hc machine prefix, e.g. "build/"

    def _t(self, target: str) -> str:
        return f"{self.machine}/{target}" if self.machine and "/" not in target else target

    async def call(self, *args: str) -> dict[str, Any]:
        return _raise_for(*await _exec([self.bin, *args]))

    async def list_agents(self) -> list[HerdrAgent]:
        listing = await self.call("ls", "--json")
        agents = []
        for t in listing.get("terminals", []):
            if t.get("state", "live") != "live":
                continue
            address = t.get("address")
            if not address:
                continue
            # In `ls`, a terminal whose program reports status has `status` as a plain
            # word and `agent` set to the app name (e.g. "claude-code"); others show
            # the launched executable. Skip plain shells without spawning `hc get`.
            listed_kind = _exe_name(t.get("agent"))
            try:
                detail = await self.call("get", self._t(address), "--json")
            except HerdrError as exc:
                if exc.kind == "not_found":
                    continue
                raise
            status_obj = detail.get("status") if isinstance(detail.get("status"), dict) else None
            if status_obj is None and isinstance(t.get("status"), str):
                status_obj = {"state": t["status"], "app": t.get("agent")}
            fg = detail.get("foreground") or {}
            from_title = None
            if status_obj is None:
                from_title = state_from_title(detail.get("title"))
                if from_title is None and listed_kind not in AGENT_EXECUTABLES:
                    continue  # a plain shell or server, not an agent
            # On Windows the foreground is often the wrapping shell, so trust the
            # reported app first, then the title guess, then the listed agent.
            kind = (status_obj or {}).get("app") or (from_title or ("",))[0] or listed_kind or "agent"
            if from_title:
                status_obj = {"state": from_title[1], "app": kind, "source": "title"}
            # Titles are unreliable names (cmd.exe paths, task summaries), so use the app.
            name = detail.get("name") or f"{APP_LABELS.get(kind, kind)} {address}"
            agents.append(
                HerdrAgent(
                    key=address,
                    target=self._t(address),
                    name=name,
                    kind=kind or "agent",
                    status=(status_obj or {}).get("state") or "unknown",
                    completion=detail.get("turn"),
                    cwd=detail.get("cwd") or fg.get("cwd") or "",
                    metadata={
                        "address": address,
                        "where": detail.get("where"),
                        "status_kind": (status_obj or {}).get("kind"),
                        "status_message": (status_obj or {}).get("msg"),
                        "status_source": (status_obj or {}).get("source", "herdr" if status_obj else None),
                    },
                )
            )
        return agents

    async def send(self, target: str, text: str) -> None:
        await self.call("send", target, text)

    async def interrupt(self, target: str) -> None:
        await self.call("interrupt", target)

    async def events(self) -> AsyncIterator[dict[str, Any]]:
        """Stream ``hc events --json``: a snapshot line, then JSON-RPC ``event`` and
        ``heartbeat`` notifications. Event params are ``{terminal, seq, type, data}``
        with type status, turn, title, labels, created, finished, removed, ..."""
        argv = [self.bin, "events", "--json"]
        proc = await asyncio.create_subprocess_exec(
            *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
        )
        try:
            assert proc.stdout is not None
            while line := await proc.stdout.readline():
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(msg, dict):
                    yield msg
        finally:
            if proc.returncode is None:
                proc.terminate()
                await proc.wait()


class HerdrTuiBackend:
    """The herdr terminal multiplexer (``herdr``)."""

    name = "herdr"

    def __init__(self, bin: str = "herdr", machine: str | None = None) -> None:
        self.bin = bin
        self.machine = machine

    async def call(self, *args: str) -> dict[str, Any]:
        argv = [self.bin]
        if self.machine:
            argv += ["--machine", self.machine]
        return _raise_for(*await _exec([*argv, *args]))

    async def list_agents(self) -> list[HerdrAgent]:
        data = await self.call("agent", "list")
        result = data.get("result", data)
        out = []
        for info in result.get("agents", []):
            key = info.get("name") or info.get("pane_id") or info.get("terminal_id")
            if not key:
                continue
            kind = info.get("display_agent") or info.get("agent") or "agent"
            out.append(
                HerdrAgent(
                    key=key,
                    target=info.get("name") or info.get("pane_id") or key,
                    name=info.get("name") or f"{kind} {info.get('pane_id', key)}",
                    kind=kind,
                    status=str(info.get("agent_status", "unknown")),
                    completion=info.get("completion_seq"),
                    cwd=info.get("foreground_cwd") or info.get("cwd") or "",
                    metadata={"pane_id": info.get("pane_id")},
                )
            )
        return out

    async def send(self, target: str, text: str) -> None:
        await self.call("agent", "prompt", target, text)

    async def interrupt(self, target: str) -> None:
        await self.call("agent", "send-keys", target, "esc")


def find_backend(hc_bin: str = "hc", herdr_bin: str = "herdr") -> Backend | None:
    """Prefer Herdr App (hc), then the herdr TUI."""
    if (p := shutil.which(hc_bin)) is not None:
        return HcBackend(p)
    if (p := shutil.which(herdr_bin)) is not None:
        return HerdrTuiBackend(p)
    return None


@dataclass
class _Tracked:
    connector: AgentConnector
    agent: HerdrAgent
    waiters: list[asyncio.Future] = field(default_factory=list)
    seen_working: bool = False
    turn_advanced: bool = False


class HerdrBridge:
    def __init__(
        self,
        backend: Backend,
        *,
        nats_url: str = "nats://127.0.0.1:4222",
        machine: str | None = None,
        poll_interval: float = 2.0,
        heartbeat_interval: float = 5.0,
        task_timeout: float | None = None,
        use_events: bool = True,
        event_poll_interval: float = 15.0,
    ) -> None:
        self.backend = backend
        # With a live event stream, polling is only a safety net.
        self.use_events = use_events and hasattr(backend, "events")
        self.event_poll_interval = event_poll_interval
        self._wake = asyncio.Event()
        self.last_event_seq: int | None = None
        self.nats_url = nats_url
        self.machine = machine or platform.node()
        self.poll_interval = poll_interval
        self.heartbeat_interval = heartbeat_interval
        self.task_timeout = task_timeout
        self.agents: dict[str, _Tracked] = {}
        self._nc: NATS | None = None
        self._stop = asyncio.Event()

    async def run(self) -> None:
        self._nc = await nats.connect(self.nats_url, name=f"agentrator-{self.backend.name}:{self.machine}", error_cb=quiet_nats_error)
        watcher = asyncio.create_task(self._watch_events()) if self.use_events else None
        try:
            while not self._stop.is_set():
                self._wake.clear()
                try:
                    await self.poll_once()
                except HerdrError as exc:
                    log.warning("%s poll failed: %s", self.backend.name, exc)
                interval = self.event_poll_interval if watcher and not watcher.done() else self.poll_interval
                stop_wait = asyncio.create_task(self._stop.wait())
                wake_wait = asyncio.create_task(self._wake.wait())
                await asyncio.wait({stop_wait, wake_wait}, timeout=interval, return_when=asyncio.FIRST_COMPLETED)
                stop_wait.cancel()
                wake_wait.cancel()
        finally:
            if watcher:
                watcher.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await watcher
            for tracked in list(self.agents.values()):
                await tracked.connector.stop()
            self.agents.clear()
            await self._nc.drain()

    def stop(self) -> None:
        self._stop.set()

    async def _watch_events(self) -> None:
        """Wake the poll loop whenever herdr reports a change; restart the stream if it ends."""
        backoff = 1.0
        while not self._stop.is_set():
            try:
                async for msg in self.backend.events():  # type: ignore[attr-defined]
                    backoff = 1.0
                    if msg.get("method") == "event":
                        params = msg.get("params") or {}
                        seq = params.get("seq")
                        if isinstance(seq, int):
                            if self.last_event_seq is not None and seq > self.last_event_seq + 1:
                                log.debug("missed herdr events %s..%s", self.last_event_seq + 1, seq - 1)
                            self.last_event_seq = seq
                        if params.get("type") != "labels":  # "seen" flips don't change agent state
                            self._wake.set()
                    elif "terminals" in msg:  # snapshot (initial, or after falling behind)
                        self.last_event_seq = msg.get("seq")
                        self._wake.set()
            except (OSError, HerdrError) as exc:
                log.warning("herdr event stream failed: %s", exc)
            if self._stop.is_set():
                return
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 30.0)

    async def poll_once(self) -> None:
        seen: set[str] = set()
        for agent in await self.backend.list_agents():
            seen.add(agent.key)
            tracked = self.agents.get(agent.key)
            if tracked is None:
                tracked = await self._register(agent)
            await self._update(tracked, agent)
        for key in set(self.agents) - seen:
            tracked = self.agents.pop(key)
            for fut in tracked.waiters:
                if not fut.done():
                    fut.set_exception(HerdrError("agent left herdr"))
            await tracked.connector.stop()

    async def _register(self, agent: HerdrAgent) -> _Tracked:
        project = os.path.basename(agent.cwd.replace("\\", "/").rstrip("/")) or None
        conn = AgentConnector(
            make_agent_id(self.machine, agent.key),
            name=agent.name,
            project=project,
            machine=self.machine,
            adapter=self.backend.name,
            nc=self._nc,
            heartbeat_interval=self.heartbeat_interval,
            # status_message/status_kind change over time and travel as the state
            # message; keeping them here would freeze the first value (e.g. "Sign in required").
            metadata={"kind": agent.kind, "cwd": agent.cwd, **{k: v for k, v in agent.metadata.items() if k not in ("status_message", "status_kind")}},
        )
        tracked = _Tracked(connector=conn, agent=agent)
        conn.state = _STATE_MAP.get(agent.status, AgentState.UNKNOWN)
        conn.set_handler(CommandType.DISPATCH, lambda ctx, t=tracked: self._dispatch(t, ctx))
        conn.set_handler(CommandType.PROMPT, lambda ctx, t=tracked: self._prompt(t, ctx))
        conn.set_handler(CommandType.JOIN_TEAM, lambda ctx, t=tracked: self._join_team(t, ctx))
        conn.set_handler(CommandType.CANCEL, lambda ctx, t=tracked: self._cancel(t, ctx))
        self.agents[agent.key] = tracked
        await conn.start()
        return tracked

    async def _update(self, tracked: _Tracked, agent: HerdrAgent) -> None:
        conn = tracked.connector
        prev = tracked.agent
        tracked.agent = agent
        if agent.status == "working":
            tracked.seen_working = True
        if agent.completion is not None and prev.completion is not None and agent.completion > prev.completion:
            tracked.turn_advanced = True
        # A task is finished only when the agent is back at rest. "blocked" (a
        # permission prompt) is not finished, even if the app bumped its turn
        # counter; agents that report no status at all finish on the turn alone.
        at_rest = agent.status in ("idle", "done") or (agent.status in ("unknown", None, "") and tracked.turn_advanced)
        finished = at_rest and (tracked.turn_advanced or tracked.seen_working)
        failed = agent.status == "error" and (tracked.turn_advanced or tracked.seen_working or bool(tracked.waiters))
        if (finished or failed) and tracked.waiters:
            tracked.seen_working = False
            tracked.turn_advanced = False
            for fut in tracked.waiters:
                if not fut.done():
                    if failed:
                        fut.set_exception(RuntimeError(agent.metadata.get("status_message") or "the agent reported an error"))
                    else:
                        fut.set_result(agent.status)
            tracked.waiters = [f for f in tracked.waiters if not f.done()]
        elif finished:
            tracked.seen_working = False
            tracked.turn_advanced = False
        new_state = _STATE_MAP.get(agent.status, AgentState.UNKNOWN)
        if conn.paused and new_state in (AgentState.IDLE, AgentState.DONE, AgentState.UNKNOWN):
            new_state = AgentState.PAUSED
        # While a dispatched task runs the connector owns the state; still surface blocks.
        if conn._running and new_state not in (AgentState.BLOCKED, AgentState.WORKING):
            return
        # Some apps (Antigravity) put the start of their reply in msg when done;
        # only forward msg for blocked/working, where it describes the activity.
        message = agent.metadata.get("status_message") if new_state in (AgentState.BLOCKED, AgentState.WORKING) else None
        if new_state != conn.state or (new_state == AgentState.BLOCKED and message != conn.state_message):
            await conn.set_state(new_state, message)

    async def _dispatch(self, tracked: _Tracked, ctx: CommandContext) -> dict[str, Any]:
        text = ctx.payload.get("instructions") or ctx.payload.get("text") or ""
        if not text:
            raise ValueError("dispatch needs instructions")
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        tracked.waiters.append(fut)
        tracked.seen_working = False
        tracked.turn_advanced = False
        await self.backend.send(tracked.agent.target, text)
        status = await asyncio.wait_for(fut, self.task_timeout)
        return {"herdr_status": status}

    async def _prompt(self, tracked: _Tracked, ctx: CommandContext) -> None:
        await self.backend.send(tracked.agent.target, ctx.payload.get("text", ""))

    async def _join_team(self, tracked: _Tracked, ctx: CommandContext) -> None:
        await self.backend.send(tracked.agent.target, team_message(ctx.payload))

    async def _cancel(self, tracked: _Tracked, ctx: CommandContext) -> None:
        await self.backend.interrupt(tracked.agent.target)
        for t in list(tracked.connector._running.values()):
            t.cancel()


def team_message(payload: dict[str, Any]) -> str:
    """Plain-language notice telling an agent who it now works with."""
    members = payload.get("members") or []
    lines = [f"You are now part of team '{payload.get('team', 'team')}' with these agents:"]
    for m in members:
        where = ", ".join(x for x in (m.get("project"), m.get("machine")) if x)
        lines.append(f"- {m.get('name') or m.get('id')} ({m.get('id')}){f' on {where}' if where else ''}")
    if payload.get("instructions"):
        lines.append(f"Instructions: {payload['instructions']}")
    return "\n".join(lines)
