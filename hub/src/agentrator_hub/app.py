"""Hub: ingests agent events from NATS, dispatches commands, serves the API."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

import nats
from fastapi import Depends, FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from nats.aio.client import Client as NATS
from pydantic import BaseModel, Field

from agentrator_connector.protocol import (
    EVENTS_WILDCARD,
    INVENTORY_WILDCARD,
    RESCAN_SUBJECT,
    quiet_nats_error,
    WORK_COMMANDS,
    AckStatus,
    AgentState,
    CommandType,
    Envelope,
    EventType,
    cmd_subject,
    launch_subject,
    terminal_subject,
)

from .notifier import Notifier
from .store import Store

log = logging.getLogger(__name__)


def _default_web_dir() -> str | None:
    """The built dashboard (web/dist) when running from a source checkout."""
    from pathlib import Path

    candidate = Path(__file__).resolve().parents[3] / "web" / "dist"
    return str(candidate) if (candidate / "index.html").is_file() else None


@dataclass
class Settings:
    nats_url: str = field(default_factory=lambda: os.environ.get("AGENTRATOR_NATS_URL", "nats://127.0.0.1:4222"))
    db_path: str = field(default_factory=lambda: os.environ.get("AGENTRATOR_DB", "agentrator.db"))
    offline_after: float = field(default_factory=lambda: float(os.environ.get("AGENTRATOR_OFFLINE_AFTER", "15")))
    # Agents that left on purpose (a closed Herdr terminal) are removed after this
    # many seconds; 0 keeps them. Agents with queued commands are kept.
    forget_closed_after: float = field(default_factory=lambda: float(os.environ.get("AGENTRATOR_FORGET_CLOSED_AFTER", "600")))
    # Status-only agents (session watchers send no heartbeat) quiet this long are
    # treated as closed; the watcher re-reports a conversation when it becomes active.
    status_only_ttl: float = field(default_factory=lambda: float(os.environ.get("AGENTRATOR_STATUS_ONLY_TTL", "7200")))
    sweep_interval: float = 1.0
    api_token: str | None = field(default_factory=lambda: os.environ.get("AGENTRATOR_API_TOKEN") or None)
    ntfy_url: str | None = field(default_factory=lambda: os.environ.get("AGENTRATOR_NTFY_URL") or None)
    ntfy_token: str | None = field(default_factory=lambda: os.environ.get("AGENTRATOR_NTFY_TOKEN") or None)
    web_dir: str | None = field(default_factory=lambda: os.environ.get("AGENTRATOR_WEB_DIR") or _default_web_dir())
    cors_origins: list[str] = field(
        default_factory=lambda: [o for o in os.environ.get("AGENTRATOR_CORS_ORIGINS", "*").split(",") if o]
    )


class TaskNotFound(LookupError):
    pass


class Hub:
    """Orchestration core. Owns no agent work; only commands and state."""

    def __init__(self, settings: Settings, notifier: Notifier | None = None) -> None:
        self.settings = settings
        self.store = Store(settings.db_path)
        self.notifier = notifier or Notifier(settings.ntfy_url, settings.ntfy_token)
        self.nc: NATS | None = None
        self._subscribers: set[asyncio.Queue] = set()
        self._sweeper: asyncio.Task | None = None

    # -- lifecycle -------------------------------------------------------
    async def start(self) -> None:
        self.nc = await nats.connect(self.settings.nats_url, name="agentrator-hub", max_reconnect_attempts=-1, error_cb=quiet_nats_error)
        await self.nc.subscribe(EVENTS_WILDCARD, cb=self._on_event_msg)
        await self.nc.subscribe(INVENTORY_WILDCARD, cb=self._on_inventory_msg)
        self._sweeper = asyncio.create_task(self._sweep_loop())
        # Inventories sent while the hub was down are lost (core NATS); ask again.
        await self.nc.publish(RESCAN_SUBJECT, b"")

    async def stop(self) -> None:
        if self._sweeper:
            self._sweeper.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._sweeper
        if self.nc is not None:
            await self.nc.drain()
        await self.notifier.close()
        self.store.close()

    # -- live stream -----------------------------------------------------
    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subscribers.discard(q)

    def _fanout(self, message: dict[str, Any]) -> None:
        for q in list(self._subscribers):
            try:
                q.put_nowait(message)
            except asyncio.QueueFull:  # slow client: drop it rather than stall the hub
                self._subscribers.discard(q)

    def _emit(self, env: dict[str, Any]) -> None:
        seq = self.store.add_event(env)
        self._fanout({"type": "event", "seq": seq, "event": env, "agent": self.store.get_agent(env["agent_id"])})

    # -- event ingestion -------------------------------------------------
    async def _on_event_msg(self, msg: Any) -> None:
        try:
            env = Envelope.decode(msg.data)
        except Exception:
            log.warning("dropping malformed event on %s", msg.subject)
            return
        if msg.subject.split(".")[2] != env.agent_id:
            log.warning("agent id mismatch on %s", msg.subject)
            return
        try:
            await self.handle_event(env)
        except Exception:
            log.exception("failed to handle %s from %s", env.type, env.agent_id)

    async def _on_inventory_msg(self, msg: Any) -> None:
        machine_id = msg.subject.split(".")[2]
        try:
            data = json.loads(msg.data)
            assert isinstance(data, dict)
        except Exception:
            log.warning("dropping malformed inventory from %s", machine_id)
            return
        self.store.put_inventory(machine_id, data)
        self._fanout({"type": "inventory", "machine_id": machine_id, "summary": inventory_summary(data)})

    def update_accounts(self, machine_id: str, accounts: list) -> None:
        inv = self.store.get_inventory(machine_id)
        if inv is None:
            return
        inv.pop("machine_id", None)
        inv.pop("received_at", None)
        inv["accounts"] = accounts
        self.store.put_inventory(machine_id, inv)
        self._fanout({"type": "inventory", "machine_id": machine_id, "summary": inventory_summary(inv)})

    async def handle_event(self, env: Envelope) -> None:
        aid, p, t = env.agent_id, env.payload, env.type
        before = self.store.get_agent(aid)
        if before is None and t not in (EventType.REGISTERED, EventType.DEREGISTERED):
            return  # unknown agent; it must register first
        if t == EventType.REGISTERED:
            state = p.get("state") or AgentState.IDLE
            agent = self.store.upsert_agent(aid, p, state)
            if agent["paused"] and state in (AgentState.IDLE, AgentState.DONE):
                # Hub-side pause survives agent restarts: re-pause the agent.
                await self._publish_cmd(aid, uuid.uuid4().hex, CommandType.PAUSE, {})
            await self.flush_queue(aid)
        elif t == EventType.DEREGISTERED:
            if before is not None:
                self.store.set_state(aid, AgentState.OFFLINE, "deregistered")
        elif t == EventType.HEARTBEAT:
            self.store.touch(aid)
            if before and before["state"] == AgentState.OFFLINE:
                self.store.set_state(aid, p.get("state") or AgentState.IDLE)
                self._emit(env.model_dump())
                await self.flush_queue(aid)
            return  # heartbeats are not logged
        elif t == EventType.STATE_CHANGED:
            state = p.get("state") or AgentState.UNKNOWN
            changed = self.store.set_state(aid, state, p.get("message"))
            if changed and before and before["state"] != state:
                await self.notifier.on_state(self.store.get_agent(aid) or before, state, p.get("message"))
        elif t == EventType.COMMAND_ACK and env.command_id:
            status = p.get("status")
            cmd = self.store.get_command(env.command_id)
            if cmd:
                self.store.set_command_status(env.command_id, status, p.get("detail"))
                task_id = cmd["payload"].get("task_id")
                if status == AckStatus.REJECTED and task_id and p.get("detail") != "agent is paused":
                    self.store.update_task(task_id, status="rejected", result={"error": p.get("detail")})
                    await self._release_followers(task_id, ok=False)
                if status == AckStatus.REJECTED and p.get("detail") == "agent is paused" and cmd["type"] in WORK_COMMANDS:
                    # Raced with a pause: hold the command until resume.
                    self.store.set_command_status(env.command_id, "queued")
                    if task_id:
                        self.store.update_task(task_id, status="queued")
        elif t == EventType.TASK_STARTED:
            self._ensure_task(aid, p["task_id"], env.command_id)
            self.store.update_task(p["task_id"], status="running")
        elif t == EventType.TASK_PROGRESS:
            self._ensure_task(aid, p["task_id"], env.command_id)
            self.store.update_task(p["task_id"], progress={"message": p.get("message"), "percent": p.get("percent")})
        elif t == EventType.TASK_DONE:
            self._ensure_task(aid, p["task_id"], env.command_id)
            self.store.update_task(p["task_id"], status="done", result=p.get("result") if p.get("result") is not None else {})
            await self._release_followers(p["task_id"], ok=True)
        elif t == EventType.TASK_FAILED:
            self._ensure_task(aid, p["task_id"], env.command_id)
            self.store.update_task(p["task_id"], status="failed", result={"error": p.get("error")})
            await self._release_followers(p["task_id"], ok=False)
        self.store.touch(aid)
        self._emit(env.model_dump())

    def _ensure_task(self, agent_id: str, task_id: str, command_id: str | None) -> None:
        if self.store.get_task(task_id) is None:  # task started by the agent itself
            self.store.add_task(task_id, agent_id, command_id or "", None)

    # -- offline detection ----------------------------------------------
    async def _sweep_loop(self) -> None:
        while True:
            await asyncio.sleep(self.settings.sweep_interval)
            try:
                await self.sweep()
            except Exception:
                log.exception("sweep failed")

    def forget(self, agent_id: str) -> None:
        self.store.delete_agent(agent_id)
        self._fanout({"type": "agent_removed", "agent_id": agent_id})

    async def sweep(self) -> None:
        if self.settings.status_only_ttl > 0:
            for agent_id in self.store.quiet_status_only_agents(self.settings.status_only_ttl):
                self.store.set_state(agent_id, AgentState.OFFLINE, "deregistered")
                self._emit(
                    Envelope(
                        type=EventType.STATE_CHANGED,
                        agent_id=agent_id,
                        payload={"state": AgentState.OFFLINE, "message": "no recent activity", "source": "hub"},
                    ).model_dump()
                )
        if self.settings.forget_closed_after > 0:
            for agent_id in self.store.closed_agents(self.settings.forget_closed_after):
                self.forget(agent_id)
        for agent in self.store.stale_agents(self.settings.offline_after):
            self.store.set_state(agent["id"], AgentState.OFFLINE, "missed heartbeats")
            self._emit(
                Envelope(
                    type=EventType.STATE_CHANGED,
                    agent_id=agent["id"],
                    payload={"state": AgentState.OFFLINE, "message": "missed heartbeats", "source": "hub"},
                ).model_dump()
            )

    # -- commands --------------------------------------------------------
    async def _publish_cmd(self, agent_id: str, cmd_id: str, type_: str, payload: dict) -> None:
        assert self.nc is not None
        env = Envelope(id=cmd_id, type=str(type_), agent_id=agent_id, payload=payload)
        await self.nc.publish(cmd_subject(agent_id), env.encode())

    def _deliverable(self, agent: dict, type_: str) -> bool:
        if agent["state"] == AgentState.OFFLINE:
            return False
        if agent["paused"] and type_ in WORK_COMMANDS:
            return False
        return True

    async def send_command(self, agent_id: str, type_: str, payload: dict[str, Any]) -> dict[str, Any]:
        agent = self.store.get_agent(agent_id)
        if agent is None:
            raise KeyError(agent_id)
        type_ = str(CommandType(type_))
        payload = dict(payload)
        cmd_id = uuid.uuid4().hex
        after = payload.get("after_task") if type_ == CommandType.DISPATCH else None
        prev = None
        if after:
            prev = self.store.get_task(after)
            if prev is None:
                raise TaskNotFound(after)
            if prev["status"] in ("failed", "rejected", "cancelled", "skipped"):
                raise ValueError(f"task {after} already {prev['status']}")
        if type_ == CommandType.DISPATCH:
            payload.setdefault("task_id", uuid.uuid4().hex)
            self.store.add_task(payload["task_id"], agent_id, cmd_id, payload.get("instructions") or payload.get("text"), after)
        if type_ == CommandType.PAUSE:
            self.store.set_paused(agent_id, True)
        elif type_ == CommandType.RESUME:
            self.store.set_paused(agent_id, False)
        agent = self.store.get_agent(agent_id)
        assert agent is not None
        if after and prev is not None and prev["status"] != "done":
                # Hold it until the earlier task finishes (see _release_followers).
                self.store.update_task(payload["task_id"], status="waiting")
                cmd = self.store.add_command(cmd_id, agent_id, type_, payload, "waiting")
                self._fanout({"type": "command", "command": cmd})
                return cmd
        deliver = self._deliverable(agent, type_)
        cmd = self.store.add_command(cmd_id, agent_id, type_, payload, "sent" if deliver else "queued")
        if deliver:
            await self._publish_cmd(agent_id, cmd_id, type_, payload)
        self._fanout({"type": "command", "command": cmd})
        if type_ == CommandType.RESUME:
            await self.flush_queue(agent_id)
        return cmd

    async def _release_followers(self, task_id: str, *, ok: bool) -> None:
        """Start (or skip) dispatches that were waiting for ``task_id``."""
        for cmd in self.store.commands_waiting_on(task_id):
            follower = cmd["payload"].get("task_id")
            if ok:
                self.store.set_command_status(cmd["id"], "queued")
                if follower:
                    self.store.update_task(follower, status="queued")
                await self.flush_queue(cmd["agent_id"])
            else:
                self.store.set_command_status(cmd["id"], "skipped", "earlier task did not finish")
                if follower:
                    self.store.update_task(follower, status="skipped", result={"error": "earlier task did not finish"})
                    await self._release_followers(follower, ok=False)
            self._fanout({"type": "command", "command": self.store.get_command(cmd["id"])})

    async def flush_queue(self, agent_id: str) -> None:
        agent = self.store.get_agent(agent_id)
        if agent is None:
            return
        for cmd in self.store.pending_commands(agent_id):
            if not self._deliverable(agent, cmd["type"]):
                continue
            self.store.set_command_status(cmd["id"], "sent")
            await self._publish_cmd(agent_id, cmd["id"], cmd["type"], cmd["payload"])

    def select_agents(self, *, agent_ids: list[str] | None, project: str | None, machine: str | None) -> list[dict]:
        if agent_ids:
            agents = [a for a in (self.store.get_agent(i) for i in agent_ids) if a]
            missing = set(agent_ids) - {a["id"] for a in agents}
            if missing:
                raise KeyError(", ".join(sorted(missing)))
            return agents
        return self.store.list_agents(project=project, machine=machine)


def inventory_summary(inv: dict[str, Any]) -> dict[str, Any]:
    return {
        "machine": inv.get("machine"),
        "os": inv.get("os"),
        "scanned_at": inv.get("scanned_at"),
        "providers": [{k: p.get(k) for k in ("id", "name", "installed", "session_count")} for p in inv.get("providers", [])],
        "project_count": len(inv.get("projects", [])),
        "launchable": inv.get("launchable"),  # None: this connector can't start agents
        "accounts": inv.get("accounts") or [],
    }


def combined_projects(inventories: list[dict[str, Any]], agents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every project seen on any machine, with its sessions per provider and its live agents."""
    out = []
    for inv in inventories:
        for p in inv.get("projects", []):
            name = p.get("name")
            live = [a["id"] for a in agents if a.get("machine") == inv.get("machine") and a.get("project") == name]
            out.append({**p, "machine": inv.get("machine"), "machine_id": inv.get("machine_id"), "live_agents": live})
    out.sort(key=lambda p: p.get("last_active") or 0, reverse=True)
    return out


# ---------------------------------------------------------------------------
# HTTP API
# ---------------------------------------------------------------------------


class CommandIn(BaseModel):
    type: CommandType
    payload: dict[str, Any] = Field(default_factory=dict)


class BroadcastIn(CommandIn):
    agent_ids: list[str] | None = None
    project: str | None = None
    machine: str | None = None


class TeamIn(BaseModel):
    team: str
    agent_ids: list[str] = Field(min_length=2)
    instructions: str | None = None


class LaunchIn(BaseModel):
    provider: str
    cwd: str
    cols: int = 120
    rows: int = 36
    account: str | None = None


class AccountIn(BaseModel):
    provider: str
    name: str


def create_app(settings: Settings | None = None, notifier: Notifier | None = None) -> FastAPI:
    settings = settings or Settings()
    hub = Hub(settings, notifier)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await hub.start()
        try:
            yield
        finally:
            await hub.stop()

    app = FastAPI(title="Agentrator Hub", version="0.1.0", lifespan=lifespan)
    app.state.hub = hub
    app.add_middleware(
        CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"]
    )

    def auth(request: Request) -> None:
        if settings.api_token and request.headers.get("authorization") != f"Bearer {settings.api_token}":
            raise HTTPException(401, "invalid or missing bearer token")

    def agent_or_404(agent_id: str) -> dict:
        agent = hub.store.get_agent(agent_id)
        if agent is None:
            raise HTTPException(404, f"unknown agent {agent_id}")
        return agent

    @app.get("/health")
    async def health() -> dict:
        return {"ok": True, "nats": bool(hub.nc and hub.nc.is_connected), "time": time.time()}

    @app.get("/agents", dependencies=[Depends(auth)])
    async def list_agents(project: str | None = None, machine: str | None = None) -> list[dict]:
        return hub.store.list_agents(project=project, machine=machine)

    @app.get("/agents/{agent_id}", dependencies=[Depends(auth)])
    async def get_agent(agent_id: str) -> dict:
        return agent_or_404(agent_id)

    @app.delete("/agents/{agent_id}", dependencies=[Depends(auth)], status_code=204)
    async def forget_agent(agent_id: str) -> None:
        agent_or_404(agent_id)
        hub.forget(agent_id)

    @app.get("/agents/{agent_id}/tasks", dependencies=[Depends(auth)])
    async def agent_tasks(agent_id: str, limit: int = Query(100, le=1000)) -> list[dict]:
        agent_or_404(agent_id)
        return hub.store.list_tasks(agent_id, limit)

    @app.get("/agents/{agent_id}/commands", dependencies=[Depends(auth)])
    async def agent_commands(agent_id: str, limit: int = Query(100, le=1000)) -> list[dict]:
        agent_or_404(agent_id)
        return hub.store.list_commands(agent_id, limit)

    @app.get("/agents/{agent_id}/events", dependencies=[Depends(auth)])
    async def agent_events(agent_id: str, limit: int = Query(200, le=2000), after: int = 0) -> list[dict]:
        agent_or_404(agent_id)
        return hub.store.list_events(agent_id, limit, after)

    @app.post("/agents/{agent_id}/commands", dependencies=[Depends(auth)], status_code=202)
    async def post_command(agent_id: str, body: CommandIn) -> dict:
        agent_or_404(agent_id)
        try:
            return await hub.send_command(agent_id, body.type, body.payload)
        except TaskNotFound as exc:
            raise HTTPException(404, f"no task {exc}") from None
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None

    @app.post("/broadcast/commands", dependencies=[Depends(auth)], status_code=202)
    async def broadcast(body: BroadcastIn) -> list[dict]:
        if body.type == CommandType.DISPATCH and body.payload.get("task_id"):
            raise HTTPException(422, "broadcast dispatch gets one task id per agent; omit task_id")
        try:
            agents = hub.select_agents(agent_ids=body.agent_ids, project=body.project, machine=body.machine)
        except KeyError as exc:
            raise HTTPException(404, f"unknown agents: {exc}") from None
        return [await hub.send_command(a["id"], body.type, body.payload) for a in agents]

    @app.post("/teams", dependencies=[Depends(auth)], status_code=202)
    async def form_team(body: TeamIn) -> list[dict]:
        try:
            agents = hub.select_agents(agent_ids=body.agent_ids, project=None, machine=None)
        except KeyError as exc:
            raise HTTPException(404, f"unknown agents: {exc}") from None
        members = [
            {"id": a["id"], "name": a["name"], "project": a["project"], "machine": a["machine"]} for a in agents
        ]
        out = []
        for a in agents:
            payload = {
                "team": body.team,
                "members": [m for m in members if m["id"] != a["id"]],
                "instructions": body.instructions,
            }
            out.append(await hub.send_command(a["id"], CommandType.JOIN_TEAM, payload))
        return out

    @app.get("/activity", dependencies=[Depends(auth)])
    async def activity(limit: int = Query(100, le=1000)) -> list[dict]:
        return hub.store.recent_events(limit)

    @app.get("/tasks", dependencies=[Depends(auth)])
    async def tasks(limit: int = Query(100, le=1000)) -> list[dict]:
        return hub.store.list_tasks(None, limit)

    @app.get("/tasks/{task_id}", dependencies=[Depends(auth)])
    async def task(task_id: str) -> dict:
        t = hub.store.get_task(task_id)
        if t is None:
            raise HTTPException(404, "unknown task")
        return t

    @app.get("/commands/{command_id}", dependencies=[Depends(auth)])
    async def command(command_id: str) -> dict:
        c = hub.store.get_command(command_id)
        if c is None:
            raise HTTPException(404, "unknown command")
        return c

    @app.get("/projects", dependencies=[Depends(auth)])
    async def projects() -> list[dict]:
        return hub.store.projects()

    @app.get("/machines", dependencies=[Depends(auth)])
    async def machines() -> list[dict]:
        return [{"machine_id": i["machine_id"], "received_at": i["received_at"], **inventory_summary(i)} for i in hub.store.list_inventories()]

    @app.get("/machines/{machine_id}/inventory", dependencies=[Depends(auth)])
    async def machine_inventory(machine_id: str) -> dict:
        inv = hub.store.get_inventory(machine_id)
        if inv is None:
            raise HTTPException(404, "no inventory from that machine yet")
        return inv

    @app.get("/inventory/projects", dependencies=[Depends(auth)])
    async def inventory_projects(provider: str | None = None, limit: int = Query(500, le=5000)) -> list[dict]:
        projects = combined_projects(hub.store.list_inventories(), hub.store.list_agents())
        if provider:
            projects = [p for p in projects if provider in p.get("providers", [])]
        return projects[:limit]

    @app.post("/machines/{machine_id}/agents", dependencies=[Depends(auth)], status_code=201)
    async def launch_agent(machine_id: str, body: LaunchIn) -> dict:
        """Start an agent tool in a new terminal on that machine (its connector runs it)."""
        assert hub.nc is not None
        try:
            subject = launch_subject(machine_id)
        except ValueError:
            raise HTTPException(404, "unknown machine") from None
        try:
            msg = await hub.nc.request(subject, body.model_dump_json().encode(), timeout=20)
        except Exception:
            raise HTTPException(503, "that machine's connector didn't answer (is it running, with terminals on?)") from None
        reply = json.loads(msg.data)
        if not reply.get("ok"):
            raise HTTPException(400, reply.get("error") or "could not start the agent")
        return reply

    async def accounts_request(machine_id: str, body: dict) -> dict:
        assert hub.nc is not None
        try:
            subject = launch_subject(machine_id).rsplit(".", 1)[0] + ".accounts"
        except ValueError:
            raise HTTPException(404, "unknown machine") from None
        try:
            msg = await hub.nc.request(subject, json.dumps(body).encode(), timeout=10)
        except Exception:
            raise HTTPException(503, "that machine's connector didn't answer") from None
        reply = json.loads(msg.data)
        if not reply.get("ok"):
            raise HTTPException(400, reply.get("error") or "failed")
        hub.update_accounts(machine_id, reply.get("accounts") or [])
        return reply

    @app.post("/machines/{machine_id}/accounts", dependencies=[Depends(auth)], status_code=201)
    async def add_account(machine_id: str, body: AccountIn) -> dict:
        """Add a login (e.g. a second Claude account) on that machine; it gets its own settings folder."""
        return await accounts_request(machine_id, {"op": "add", "provider": body.provider, "name": body.name})

    @app.delete("/machines/{machine_id}/accounts/{account_id}", dependencies=[Depends(auth)])
    async def remove_account(machine_id: str, account_id: str) -> dict:
        """Forget an account (its folder, with the login, stays on that machine)."""
        return await accounts_request(machine_id, {"op": "remove", "id": account_id})

    @app.websocket("/agents/{agent_id}/terminal")
    async def terminal(ws: WebSocket, agent_id: str) -> None:
        """Live terminal: binary frames carry the agent's output; text frames carry
        JSON {type: input, data} or {type: resize, cols, rows} from the viewer."""
        await ws.accept()
        if settings.api_token and ws.query_params.get("token") != settings.api_token:
            await ws.close(code=4401)
            return
        assert hub.nc is not None
        try:
            out_subject = terminal_subject(agent_id, "out")
        except ValueError:
            await ws.close(code=4404)
            return
        out: asyncio.Queue[bytes] = asyncio.Queue(maxsize=2000)

        async def on_out(msg) -> None:
            with contextlib.suppress(asyncio.QueueFull):
                out.put_nowait(msg.data)

        sub = await hub.nc.subscribe(out_subject, cb=on_out)
        try:
            snap = await hub.nc.request(terminal_subject(agent_id, "snapshot"), b"", timeout=5)
        except Exception:
            await sub.unsubscribe()
            await ws.send_json({"type": "error", "message": "this agent has no live terminal (it isn't running in Agentrator)"})
            await ws.close(code=4404)
            return
        head, _, history = snap.data.partition(b"\n")
        await ws.send_json({"type": "hello", **json.loads(head)})
        if history:
            await ws.send_bytes(history)

        async def pump_out() -> None:
            while True:
                data = await out.get()
                await ws.send_bytes(data)

        async def pump_in() -> None:
            while True:
                msg = json.loads(await ws.receive_text())
                if msg.get("type") == "input" and isinstance(msg.get("data"), str):
                    await hub.nc.publish(terminal_subject(agent_id, "in"), msg["data"].encode())
                elif msg.get("type") == "resize":
                    size = {"cols": int(msg.get("cols", 0)), "rows": int(msg.get("rows", 0))}
                    await hub.nc.publish(terminal_subject(agent_id, "resize"), json.dumps(size).encode())

        tasks = [asyncio.create_task(pump_out()), asyncio.create_task(pump_in())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for t in tasks:
                t.cancel()
            with contextlib.suppress(Exception):
                await sub.unsubscribe()
            with contextlib.suppress(Exception):
                await ws.close()

    if settings.web_dir:
        app.mount("/ui", StaticFiles(directory=settings.web_dir, html=True), name="ui")

        @app.get("/", include_in_schema=False)
        async def root() -> RedirectResponse:
            return RedirectResponse("/ui/")

    @app.websocket("/events")
    async def events(ws: WebSocket) -> None:
        if settings.api_token and ws.query_params.get("token") != settings.api_token:
            # Accept first: a close before accept reaches browsers as a bare 1006,
            # and the Web App needs 4401 to show its sign-in screen.
            await ws.accept()
            await ws.close(code=4401)
            return
        await ws.accept()
        q = hub.subscribe()

        async def watch_disconnect() -> None:
            # Clients only listen; reading is how we learn they left.
            with contextlib.suppress(WebSocketDisconnect):
                while True:
                    await ws.receive_text()

        watcher = asyncio.create_task(watch_disconnect())
        try:
            await ws.send_json({
                "type": "snapshot",
                "agents": hub.store.list_agents(),
                "projects": hub.store.projects(),
                "recent": hub.store.recent_events(100),
            })
            while not watcher.done():
                getter = asyncio.create_task(q.get())
                done, _ = await asyncio.wait({getter, watcher}, return_when=asyncio.FIRST_COMPLETED)
                if getter not in done:
                    getter.cancel()
                    break
                await ws.send_json(getter.result())
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            watcher.cancel()
            hub.unsubscribe(q)

    return app
