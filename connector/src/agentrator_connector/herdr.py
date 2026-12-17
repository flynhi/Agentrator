"""Bridge herdr-managed agents to the hub.

herdr (https://github.com/herdrdev/herdr) runs coding agents in terminal panes
and detects whether each is idle, working, blocked or done. This bridge polls
``herdr agent list`` and registers one hub agent per herdr agent, then turns hub
commands into herdr CLI calls:

- dispatch / prompt / join_team -> ``herdr agent prompt <target> <text>``
- cancel                        -> ``herdr agent send-keys <target> esc``
- pause / resume                -> handled by the connector (new work is refused)
- restart                       -> not supported yet (rejected)
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import platform
from dataclasses import dataclass, field
from typing import Any

import nats
from nats.aio.client import Client as NATS

from .connector import AgentConnector, CommandContext
from .protocol import AgentState, CommandType, make_agent_id

log = logging.getLogger(__name__)

_STATE_MAP = {
    "idle": AgentState.IDLE,
    "working": AgentState.WORKING,
    "blocked": AgentState.BLOCKED,
    "done": AgentState.DONE,
    "unknown": AgentState.UNKNOWN,
}


class HerdrError(RuntimeError):
    pass


@dataclass
class _Tracked:
    connector: AgentConnector
    target: str
    status: str
    completion_seq: int | None
    waiters: list[tuple[int | None, asyncio.Future]] = field(default_factory=list)


class HerdrBridge:
    def __init__(
        self,
        *,
        nats_url: str = "nats://127.0.0.1:4222",
        machine: str | None = None,
        herdr_bin: str = "herdr",
        herdr_machine: str | None = None,
        poll_interval: float = 2.0,
        heartbeat_interval: float = 5.0,
        task_timeout: float | None = None,
    ) -> None:
        self.nats_url = nats_url
        self.machine = machine or platform.node()
        self.herdr_bin = herdr_bin
        self.herdr_machine = herdr_machine
        self.poll_interval = poll_interval
        self.heartbeat_interval = heartbeat_interval
        self.task_timeout = task_timeout
        self.agents: dict[str, _Tracked] = {}  # herdr key -> tracked
        self._nc: NATS | None = None
        self._stop = asyncio.Event()

    # -- herdr CLI -------------------------------------------------------
    async def herdr(self, *args: str) -> dict[str, Any]:
        argv = [self.herdr_bin]
        if self.herdr_machine:
            argv += ["--machine", self.herdr_machine]
        argv += list(args)
        proc = await asyncio.create_subprocess_exec(
            *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        out, err = await proc.communicate()
        text = out.decode().strip()
        data: dict[str, Any] = {}
        if text:
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                data = {"raw": text}
        if proc.returncode != 0 or "error" in data:
            msg = (data.get("error") or {}).get("message") if isinstance(data.get("error"), dict) else None
            raise HerdrError(msg or err.decode().strip() or f"herdr exited {proc.returncode}")
        return data

    async def list_agents(self) -> list[dict[str, Any]]:
        data = await self.herdr("agent", "list")
        result = data.get("result", data)
        return list(result.get("agents", []))

    # -- lifecycle -------------------------------------------------------
    async def run(self) -> None:
        self._nc = await nats.connect(self.nats_url, name=f"agentrator-herdr:{self.machine}")
        try:
            while not self._stop.is_set():
                try:
                    await self.poll_once()
                except HerdrError as exc:
                    log.warning("herdr poll failed: %s", exc)
                try:
                    await asyncio.wait_for(self._stop.wait(), self.poll_interval)
                except asyncio.TimeoutError:
                    pass
        finally:
            for tracked in list(self.agents.values()):
                await tracked.connector.stop()
            self.agents.clear()
            await self._nc.drain()

    def stop(self) -> None:
        self._stop.set()

    async def poll_once(self) -> None:
        seen: set[str] = set()
        for info in await self.list_agents():
            key = info.get("name") or info.get("pane_id") or info.get("terminal_id")
            if not key:
                continue
            seen.add(key)
            status = str(info.get("agent_status", "unknown"))
            completion = info.get("completion_seq")
            tracked = self.agents.get(key)
            if tracked is None:
                tracked = await self._register(key, info)
            else:
                tracked.target = info.get("name") or info.get("pane_id") or tracked.target
            await self._update(tracked, status, completion)
        for key in set(self.agents) - seen:
            tracked = self.agents.pop(key)
            for _, fut in tracked.waiters:
                if not fut.done():
                    fut.set_exception(HerdrError("agent left herdr"))
            await tracked.connector.stop()

    # -- per-agent -------------------------------------------------------
    async def _register(self, key: str, info: dict[str, Any]) -> _Tracked:
        cwd = info.get("foreground_cwd") or info.get("cwd") or ""
        project = os.path.basename(cwd.rstrip("/\\")) or None
        kind = info.get("display_agent") or info.get("agent") or "agent"
        conn = AgentConnector(
            make_agent_id(self.machine, key),
            name=info.get("name") or f"{kind} {info.get('pane_id', key)}",
            project=project,
            machine=self.machine,
            adapter="herdr",
            nc=self._nc,
            heartbeat_interval=self.heartbeat_interval,
            metadata={"herdr_kind": kind, "pane_id": info.get("pane_id"), "cwd": cwd},
        )
        tracked = _Tracked(
            connector=conn,
            target=info.get("name") or info.get("pane_id") or key,
            status=str(info.get("agent_status", "unknown")),
            completion_seq=info.get("completion_seq"),
        )
        conn.state = _STATE_MAP.get(tracked.status, AgentState.UNKNOWN)
        conn.set_handler(CommandType.DISPATCH, lambda ctx, t=tracked: self._dispatch(t, ctx))
        conn.set_handler(CommandType.PROMPT, lambda ctx, t=tracked: self._prompt(t, ctx))
        conn.set_handler(CommandType.JOIN_TEAM, lambda ctx, t=tracked: self._join_team(t, ctx))
        conn.set_handler(CommandType.CANCEL, lambda ctx, t=tracked: self._cancel(t, ctx))
        self.agents[key] = tracked
        await conn.start()
        return tracked

    async def _update(self, tracked: _Tracked, status: str, completion: int | None) -> None:
        conn = tracked.connector
        finished = completion is not None and completion != tracked.completion_seq
        tracked.status = status
        tracked.completion_seq = completion
        if finished or status in ("idle", "done"):
            for want, fut in list(tracked.waiters):
                if not fut.done() and (finished or want is None):
                    fut.set_result(status)
            tracked.waiters = [(w, f) for w, f in tracked.waiters if not f.done()]
        new_state = _STATE_MAP.get(status, AgentState.UNKNOWN)
        if conn.paused and new_state in (AgentState.IDLE, AgentState.DONE):
            new_state = AgentState.PAUSED
        # While a dispatched task runs the connector owns the state; still surface blocks.
        if conn._running and new_state not in (AgentState.BLOCKED, AgentState.WORKING):
            return
        if new_state != conn.state:
            await conn.set_state(new_state)

    async def _send(self, tracked: _Tracked, text: str) -> None:
        await self.herdr("agent", "prompt", tracked.target, text)

    async def _dispatch(self, tracked: _Tracked, ctx: CommandContext) -> dict[str, Any]:
        text = ctx.payload.get("instructions") or ctx.payload.get("text") or ""
        if not text:
            raise ValueError("dispatch needs instructions")
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        tracked.waiters.append((tracked.completion_seq, fut))
        await self._send(tracked, text)
        status = await asyncio.wait_for(fut, self.task_timeout)
        return {"herdr_status": status}

    async def _prompt(self, tracked: _Tracked, ctx: CommandContext) -> None:
        await self._send(tracked, ctx.payload.get("text", ""))

    async def _join_team(self, tracked: _Tracked, ctx: CommandContext) -> None:
        await self._send(tracked, team_message(ctx.payload))

    async def _cancel(self, tracked: _Tracked, ctx: CommandContext) -> None:
        await self.herdr("agent", "send-keys", tracked.target, "esc")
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
