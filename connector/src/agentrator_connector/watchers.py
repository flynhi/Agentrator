"""Track agents whose apps store live state on disk (Antigravity, OpenCode).

These agents may not run inside Herdr, so the connector watches their local
session stores and reports each recently active conversation to the hub as a
status-only agent: ``working`` while it runs, ``done`` when it stops.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any

from nats.aio.client import Client as NATS

from .protocol import AgentState, Envelope, EventType, events_subject, make_agent_id
from .providers import CATALOG, ProviderSpec, Session

log = logging.getLogger(__name__)

STATEFUL_PROVIDERS = ("antigravity", "opencode")
_NAMES = {"antigravity": "Antigravity", "opencode": "OpenCode"}


class SessionStateWatcher:
    def __init__(
        self,
        nc: NATS,
        machine: str,
        *,
        catalog: tuple[ProviderSpec, ...] = CATALOG,
        providers: tuple[str, ...] = STATEFUL_PROVIDERS,
        interval: float = 5.0,
        active_window: float = 2 * 3600,
        clock: Callable[[], float] = time.time,
        skip_provider: Callable[[str], bool] | None = None,
    ) -> None:
        self.skip_provider = skip_provider
        self.nc = nc
        self.machine = machine
        self.specs = [s for s in catalog if s.id in providers and s.scanner and s.data_dir]
        self.interval = interval
        self.active_window = active_window
        self.clock = clock
        self.known: dict[str, str] = {}  # agent id -> last reported state
        self._stop = asyncio.Event()

    def stop(self) -> None:
        self._stop.set()

    async def run(self) -> None:
        while not self._stop.is_set():
            try:
                await self.scan_once()
            except Exception:
                log.exception("session watcher scan failed")
            try:
                await asyncio.wait_for(self._stop.wait(), self.interval)
            except asyncio.TimeoutError:
                pass

    def _sessions(self) -> list[Session]:
        out: list[Session] = []
        for spec in self.specs:
            ddir = spec.data_dir()  # type: ignore[misc]
            if ddir.is_dir():
                out.extend(spec.scanner(ddir))  # type: ignore[misc]
        return out

    async def scan_once(self) -> None:
        now = self.clock()
        sessions = await asyncio.to_thread(self._sessions)
        for s in sessions:
            if s.state is None:
                continue
            aid = make_agent_id(self.machine, s.provider, s.id[:12])
            if self.skip_provider and self.skip_provider(s.provider):
                if aid in self.known:
                    # Herdr started tracking this provider after we reported the
                    # session (e.g. right after startup): withdraw the duplicate.
                    await self._publish(aid, EventType.DEREGISTERED, {})
                    del self.known[aid]
                continue
            prev = self.known.get(aid)
            if prev is None and s.state != "working" and now - s.updated_at > self.active_window:
                continue  # old, quiet conversation: don't clutter the hub
            state = AgentState.WORKING if s.state == "working" else (
                AgentState.DONE if prev == AgentState.WORKING else AgentState.IDLE
            )
            if prev is None:
                await self._publish(aid, EventType.REGISTERED, self._registration(s, state))
            if state != prev:
                await self._publish(aid, EventType.STATE_CHANGED, {"state": state, "message": None})
                self.known[aid] = state
        await self.nc.flush()

    def _registration(self, s: Session, state: str) -> dict[str, Any]:
        project = None
        if s.project_path:
            project = s.project_path.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1] or None
        label = _NAMES.get(s.provider, s.provider)
        return {
            "name": f"{label}: {s.title}" if s.title else f"{label} {s.id[:8]}",
            "project": project,
            "machine": self.machine,
            "adapter": s.provider,
            "state": state,
            "capabilities": [],
            "heartbeat_interval": None,  # status-only: the hub never times these out
            "metadata": {"session_id": s.id, "project_path": s.project_path},
        }

    async def _publish(self, agent_id: str, type_: str, payload: dict[str, Any]) -> None:
        env = Envelope(type=type_, agent_id=agent_id, payload=payload)
        await self.nc.publish(events_subject(agent_id), env.encode())
