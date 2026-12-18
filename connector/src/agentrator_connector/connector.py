"""SDK used by an agent (or a bridge acting for one) to talk to the hub."""

from __future__ import annotations

import asyncio
import logging
import platform
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import nats
from nats.aio.client import Client as NATS
from nats.aio.msg import Msg

from .protocol import (
    quiet_nats_error,
    WORK_COMMANDS,
    AckStatus,
    AgentState,
    CommandType,
    Envelope,
    EventType,
    cmd_subject,
    events_subject,
    is_valid_agent_id,
)

log = logging.getLogger(__name__)

Handler = Callable[["CommandContext"], Awaitable[Any]]


@dataclass
class CommandContext:
    """What a command handler receives."""

    connector: "AgentConnector"
    command: Envelope

    @property
    def type(self) -> str:
        return self.command.type

    @property
    def payload(self) -> dict[str, Any]:
        return self.command.payload

    @property
    def task_id(self) -> str | None:
        return self.command.payload.get("task_id")

    async def progress(self, message: str, percent: float | None = None) -> None:
        if self.task_id:
            await self.connector.task_progress(self.task_id, message, percent)


class AgentConnector:
    """One agent's link to the hub.

    Register handlers with :meth:`on`. ``pause`` and ``resume`` are built in: a
    paused connector rejects work commands (dispatch, prompt, join_team).

    A ``dispatch`` handler runs as a task: the connector reports
    ``task_started``, then ``task_done`` with the handler's return value, or
    ``task_failed`` if it raises, and moves the agent's state between
    ``working`` and ``done``.
    """

    def __init__(
        self,
        agent_id: str,
        *,
        name: str | None = None,
        project: str | None = None,
        machine: str | None = None,
        adapter: str = "sdk",
        nats_url: str = "nats://127.0.0.1:4222",
        nc: NATS | None = None,
        heartbeat_interval: float | None = 5.0,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        if not is_valid_agent_id(agent_id):
            raise ValueError(f"invalid agent id {agent_id!r}")
        self.agent_id = agent_id
        self.name = name or agent_id
        self.project = project
        self.machine = machine or platform.node()
        self.adapter = adapter
        self.nats_url = nats_url
        self.heartbeat_interval = heartbeat_interval
        self.metadata = metadata or {}
        self.state = AgentState.IDLE
        self.state_message: str | None = None
        self.paused = False
        self._nc = nc
        self._owns_nc = nc is None
        self._handlers: dict[str, Handler] = {}
        self._sub = None
        self._hb_task: asyncio.Task | None = None
        self._running: dict[str, asyncio.Task] = {}  # task_id -> running dispatch

    # -- registration ----------------------------------------------------
    def on(self, command_type: CommandType | str) -> Callable[[Handler], Handler]:
        def deco(fn: Handler) -> Handler:
            self._handlers[str(command_type)] = fn
            return fn

        return deco

    def set_handler(self, command_type: CommandType | str, fn: Handler) -> None:
        self._handlers[str(command_type)] = fn

    @property
    def capabilities(self) -> list[str]:
        builtin = {CommandType.PAUSE, CommandType.RESUME}
        if CommandType.DISPATCH in self._handlers:
            builtin.add(CommandType.CANCEL)
        return sorted({*self._handlers, *builtin})

    # -- lifecycle -------------------------------------------------------
    async def start(self) -> None:
        if self._nc is None:
            self._nc = await nats.connect(self.nats_url, name=f"agentrator:{self.agent_id}", error_cb=quiet_nats_error)
        self._sub = await self._nc.subscribe(cmd_subject(self.agent_id), cb=self._on_msg)
        await self.announce()
        if self.heartbeat_interval:
            self._hb_task = asyncio.create_task(self._heartbeat_loop())

    async def announce(self) -> None:
        """(Re-)register with the hub, e.g. after the hub or the broker restarted."""
        await self._publish(
            EventType.REGISTERED,
            {
                "name": self.name,
                "project": self.project,
                "machine": self.machine,
                "adapter": self.adapter,
                "state": self.state,
                "paused": self.paused,
                "capabilities": self.capabilities,
                "heartbeat_interval": self.heartbeat_interval,
                "metadata": self.metadata,
                "state_message": self.state_message,
            },
        )

    async def stop(self, *, deregister: bool = True) -> None:
        if self._hb_task:
            self._hb_task.cancel()
            self._hb_task = None
        for t in list(self._running.values()):
            t.cancel()
        if self._sub is not None:
            await self._sub.unsubscribe()
            self._sub = None
        if self._nc is not None and self._nc.is_connected:
            if deregister:
                await self._publish(EventType.DEREGISTERED, {})
            await self._nc.flush()
            if self._owns_nc:
                await self._nc.drain()
        if self._owns_nc:
            self._nc = None

    async def __aenter__(self) -> "AgentConnector":
        await self.start()
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.stop()

    # -- reporting -------------------------------------------------------
    async def set_state(self, state: AgentState | str, message: str | None = None) -> None:
        self.state = AgentState(state)
        self.state_message = message
        await self._publish(EventType.STATE_CHANGED, {"state": self.state, "message": message})

    async def task_started(self, task_id: str) -> None:
        await self._publish(EventType.TASK_STARTED, {"task_id": task_id})

    async def task_progress(self, task_id: str, message: str, percent: float | None = None) -> None:
        await self._publish(
            EventType.TASK_PROGRESS, {"task_id": task_id, "message": message, "percent": percent}
        )

    async def task_done(self, task_id: str, result: Any = None) -> None:
        await self._publish(EventType.TASK_DONE, {"task_id": task_id, "result": result})

    async def task_failed(self, task_id: str, error: str) -> None:
        await self._publish(EventType.TASK_FAILED, {"task_id": task_id, "error": error})

    # -- internals -------------------------------------------------------
    async def _publish(
        self, type_: EventType | str, payload: dict[str, Any], command_id: str | None = None
    ) -> None:
        if self._nc is None:
            raise RuntimeError("connector not started")
        env = Envelope(type=str(type_), agent_id=self.agent_id, payload=payload, command_id=command_id)
        await self._nc.publish(events_subject(self.agent_id), env.encode())

    async def _ack(self, cmd: Envelope, status: AckStatus, detail: Any = None) -> None:
        await self._publish(
            EventType.COMMAND_ACK, {"status": status, "detail": detail, "type": cmd.type}, cmd.id
        )

    async def _heartbeat_loop(self) -> None:
        assert self.heartbeat_interval
        while True:
            await asyncio.sleep(self.heartbeat_interval)
            try:
                await self._publish(
                    EventType.HEARTBEAT, {"state": self.state, "paused": self.paused}
                )
            except Exception:  # keep beating through transient broker errors
                log.exception("heartbeat failed for %s", self.agent_id)

    async def _on_msg(self, msg: Msg) -> None:
        try:
            cmd = Envelope.decode(msg.data)
        except Exception:
            log.warning("dropping malformed command on %s", msg.subject)
            return
        # Handle each command concurrently so a long dispatch never blocks pause/cancel.
        asyncio.create_task(self._handle(cmd))

    async def _handle(self, cmd: Envelope) -> None:
        ctype = cmd.type
        try:
            if ctype == CommandType.PAUSE:
                self.paused = True
                await self._ack(cmd, AckStatus.ACCEPTED)
                await self._run_optional(cmd)
                if self.state != AgentState.WORKING:
                    await self.set_state(AgentState.PAUSED)
                await self._ack(cmd, AckStatus.DONE)
                return
            if ctype == CommandType.RESUME:
                self.paused = False
                await self._ack(cmd, AckStatus.ACCEPTED)
                await self._run_optional(cmd)
                if self.state == AgentState.PAUSED:
                    await self.set_state(AgentState.IDLE)
                await self._ack(cmd, AckStatus.DONE)
                return
            if ctype == CommandType.CANCEL and CommandType.CANCEL not in self._handlers:
                task_id = cmd.payload.get("task_id")
                targets = [task_id] if task_id else list(self._running)
                cancelled = [t for t in targets if t in self._running]
                for t in cancelled:
                    self._running[t].cancel()
                await self._ack(cmd, AckStatus.DONE, {"cancelled": cancelled})
                return
            if self.paused and ctype in WORK_COMMANDS:
                await self._ack(cmd, AckStatus.REJECTED, "agent is paused")
                return
            handler = self._handlers.get(ctype)
            if handler is None:
                await self._ack(cmd, AckStatus.REJECTED, f"unsupported command {ctype!r}")
                return
            await self._ack(cmd, AckStatus.ACCEPTED)
            if ctype == CommandType.DISPATCH:
                await self._run_dispatch(cmd, handler)
            else:
                result = await handler(CommandContext(self, cmd))
                await self._ack(cmd, AckStatus.DONE, result)
        except Exception as exc:  # report, never crash the subscription
            log.exception("command %s failed", ctype)
            await self._ack(cmd, AckStatus.FAILED, str(exc))

    async def _run_optional(self, cmd: Envelope) -> None:
        handler = self._handlers.get(cmd.type)
        if handler is not None:
            await handler(CommandContext(self, cmd))

    async def _run_dispatch(self, cmd: Envelope, handler: Handler) -> None:
        task_id = cmd.payload.get("task_id") or cmd.id
        cmd.payload.setdefault("task_id", task_id)
        await self.task_started(task_id)
        await self.set_state(AgentState.WORKING)
        job = asyncio.create_task(handler(CommandContext(self, cmd)))
        self._running[task_id] = job
        try:
            result = await job
        except asyncio.CancelledError:
            await self.task_failed(task_id, "cancelled")
            await self._ack(cmd, AckStatus.FAILED, "cancelled")
            next_state = AgentState.IDLE
        except Exception as exc:
            await self.task_failed(task_id, str(exc))
            await self._ack(cmd, AckStatus.FAILED, str(exc))
            await self.set_state(AgentState.ERROR, str(exc))
            return
        else:
            await self.task_done(task_id, result)
            await self._ack(cmd, AckStatus.DONE, result)
            next_state = AgentState.DONE
        finally:
            self._running.pop(task_id, None)
        await self.set_state(AgentState.PAUSED if self.paused else next_state)
