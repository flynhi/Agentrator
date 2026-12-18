"""SQLite state store: agents, commands, tasks, and the event log."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS agents (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    project TEXT,
    machine TEXT,
    adapter TEXT,
    state TEXT NOT NULL,
    state_message TEXT,
    paused INTEGER NOT NULL DEFAULT 0,
    capabilities TEXT NOT NULL DEFAULT '[]',
    heartbeat_interval REAL,
    metadata TEXT NOT NULL DEFAULT '{}',
    registered_at REAL NOT NULL,
    last_seen REAL NOT NULL,
    state_changed_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS commands (
    id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL,
    type TEXT NOT NULL,
    payload TEXT NOT NULL,
    status TEXT NOT NULL,
    detail TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS commands_agent ON commands(agent_id, status);
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL,
    command_id TEXT,
    instructions TEXT,
    status TEXT NOT NULL,
    progress TEXT,
    result TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS tasks_agent ON tasks(agent_id, created_at);
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    type TEXT NOT NULL,
    ts REAL NOT NULL,
    command_id TEXT,
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS events_agent ON events(agent_id, seq);
CREATE TABLE IF NOT EXISTS inventories (
    machine_id TEXT PRIMARY KEY,
    machine TEXT NOT NULL,
    data TEXT NOT NULL,
    received_at REAL NOT NULL
);
"""

_AGENT_JSON = ("capabilities", "metadata")


class Store:
    def __init__(self, path: str = ":memory:") -> None:
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            if path != ":memory:":
                self._db.execute("PRAGMA journal_mode=WAL")
            self._db.executescript(SCHEMA)
            cols = {r[1] for r in self._db.execute("PRAGMA table_info(tasks)")}
            if "after_task" not in cols:  # added 2026-12-18; older databases lack it
                self._db.execute("ALTER TABLE tasks ADD COLUMN after_task TEXT")

    def close(self) -> None:
        self._db.close()

    def _q(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def _x(self, sql: str, args: tuple = ()) -> int:
        with self._lock:
            return self._db.execute(sql, args).rowcount

    # -- agents ----------------------------------------------------------
    @staticmethod
    def _agent(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        d = dict(row)
        for k in _AGENT_JSON:
            d[k] = json.loads(d[k])
        d["paused"] = bool(d["paused"])
        return d

    def upsert_agent(self, agent_id: str, info: dict[str, Any], state: str, now: float | None = None) -> dict:
        now = now or time.time()
        existing = self.get_agent(agent_id)
        paused = bool(info.get("paused")) or bool(existing and existing["paused"])
        if existing is None:
            self._x(
                """INSERT INTO agents (id, name, project, machine, adapter, state, paused,
                   capabilities, heartbeat_interval, metadata, registered_at, last_seen, state_changed_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    agent_id, info.get("name") or agent_id, info.get("project"), info.get("machine"),
                    info.get("adapter"), state, int(paused), json.dumps(info.get("capabilities") or []),
                    info.get("heartbeat_interval"), json.dumps(info.get("metadata") or {}), now, now, now,
                ),
            )
        else:
            changed = existing["state"] != state
            self._x(
                """UPDATE agents SET name=?, project=?, machine=?, adapter=?, state=?, state_message=?, paused=?,
                   capabilities=?, heartbeat_interval=?, metadata=?, last_seen=?,
                   state_changed_at=CASE WHEN ? THEN ? ELSE state_changed_at END WHERE id=?""",
                (
                    info.get("name") or agent_id, info.get("project"), info.get("machine"),
                    info.get("adapter"), state, info.get("state_message"), int(paused), json.dumps(info.get("capabilities") or []),
                    info.get("heartbeat_interval"), json.dumps(info.get("metadata") or {}), now,
                    int(changed), now, agent_id,
                ),
            )
        return self.get_agent(agent_id)  # type: ignore[return-value]

    def get_agent(self, agent_id: str) -> dict[str, Any] | None:
        rows = self._q("SELECT * FROM agents WHERE id=?", (agent_id,))
        return self._agent(rows[0] if rows else None)

    def list_agents(self, project: str | None = None, machine: str | None = None) -> list[dict]:
        sql, args = "SELECT * FROM agents WHERE 1=1", []
        if project is not None:
            sql += " AND project=?"
            args.append(project)
        if machine is not None:
            sql += " AND machine=?"
            args.append(machine)
        sql += " ORDER BY project, name"
        return [self._agent(r) for r in self._q(sql, tuple(args))]  # type: ignore[misc]

    def set_state(self, agent_id: str, state: str, message: str | None = None, now: float | None = None) -> bool:
        """Set state; returns True if it changed."""
        now = now or time.time()
        agent = self.get_agent(agent_id)
        if agent is None:
            return False
        changed = agent["state"] != state or agent["state_message"] != message
        self._x(
            """UPDATE agents SET state=?, state_message=?, last_seen=?,
               state_changed_at=CASE WHEN state!=? THEN ? ELSE state_changed_at END WHERE id=?""",
            (state, message, now, state, now, agent_id),
        )
        return changed

    def set_paused(self, agent_id: str, paused: bool) -> None:
        self._x("UPDATE agents SET paused=? WHERE id=?", (int(paused), agent_id))

    def touch(self, agent_id: str, now: float | None = None) -> None:
        self._x("UPDATE agents SET last_seen=? WHERE id=?", (now or time.time(), agent_id))

    def stale_agents(self, timeout: float, now: float | None = None) -> list[dict]:
        """Heartbeating agents not heard from within ``timeout`` (or 3 of their own intervals)."""
        now = now or time.time()
        rows = self._q(
            """SELECT * FROM agents WHERE state != 'offline' AND heartbeat_interval IS NOT NULL
               AND last_seen < ? - MAX(?, heartbeat_interval * 3)""",
            (now, timeout),
        )
        return [self._agent(r) for r in rows]  # type: ignore[misc]

    def quiet_status_only_agents(self, older_than: float, now: float | None = None) -> list[str]:
        """Status-only agents (no heartbeat, e.g. session watchers) not heard from in a long time."""
        now = now or time.time()
        rows = self._q(
            "SELECT id FROM agents WHERE state != 'offline' AND heartbeat_interval IS NULL AND last_seen < ?",
            (now - older_than,),
        )
        return [r["id"] for r in rows]

    def closed_agents(self, older_than: float, now: float | None = None) -> list[str]:
        """Agents that left on purpose (deregistered) long enough ago, with nothing queued."""
        now = now or time.time()
        rows = self._q(
            """SELECT id FROM agents a WHERE state = 'offline' AND state_message = 'deregistered'
               AND state_changed_at < ? AND NOT EXISTS (
                   SELECT 1 FROM commands c WHERE c.agent_id = a.id AND c.status IN ('queued', 'waiting'))""",
            (now - older_than,),
        )
        return [r["id"] for r in rows]

    def delete_agent(self, agent_id: str) -> None:
        self._x("DELETE FROM agents WHERE id=?", (agent_id,))

    def projects(self) -> list[dict[str, Any]]:
        rows = self._q(
            "SELECT COALESCE(project,'') AS project, state, COUNT(*) AS n FROM agents GROUP BY 1, 2"
        )
        out: dict[str, dict[str, Any]] = {}
        for r in rows:
            p = out.setdefault(r["project"], {"project": r["project"] or None, "agents": 0, "states": {}})
            p["agents"] += r["n"]
            p["states"][r["state"]] = r["n"]
        for p in out.values():
            s = p["states"]
            p["needs_attention"] = bool(s.get("blocked") or s.get("error") or s.get("done"))
        return sorted(out.values(), key=lambda p: p["project"] or "")

    # -- commands --------------------------------------------------------
    @staticmethod
    def _cmd(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["payload"] = json.loads(d["payload"])
        d["detail"] = json.loads(d["detail"]) if d["detail"] else None
        return d

    def add_command(self, cmd_id: str, agent_id: str, type_: str, payload: dict, status: str) -> dict:
        now = time.time()
        self._x(
            "INSERT INTO commands VALUES (?,?,?,?,?,?,?,?)",
            (cmd_id, agent_id, type_, json.dumps(payload), status, None, now, now),
        )
        return self.get_command(cmd_id)  # type: ignore[return-value]

    def get_command(self, cmd_id: str) -> dict[str, Any] | None:
        rows = self._q("SELECT * FROM commands WHERE id=?", (cmd_id,))
        return self._cmd(rows[0]) if rows else None

    def set_command_status(self, cmd_id: str, status: str, detail: Any = None) -> None:
        self._x(
            "UPDATE commands SET status=?, detail=?, updated_at=? WHERE id=?",
            (status, json.dumps(detail) if detail is not None else None, time.time(), cmd_id),
        )

    def pending_commands(self, agent_id: str) -> list[dict]:
        rows = self._q(
            "SELECT * FROM commands WHERE agent_id=? AND status='queued' ORDER BY created_at", (agent_id,)
        )
        return [self._cmd(r) for r in rows]

    def commands_waiting_on(self, task_id: str) -> list[dict]:
        """Dispatches held until ``task_id`` finishes (payload.after_task)."""
        rows = self._q(
            "SELECT * FROM commands WHERE status='waiting' AND json_extract(payload, '$.after_task')=? ORDER BY created_at",
            (task_id,),
        )
        return [self._cmd(r) for r in rows]

    def list_commands(self, agent_id: str, limit: int = 100) -> list[dict]:
        rows = self._q(
            "SELECT * FROM commands WHERE agent_id=? ORDER BY created_at DESC LIMIT ?", (agent_id, limit)
        )
        return [self._cmd(r) for r in rows]

    # -- tasks -----------------------------------------------------------
    @staticmethod
    def _task(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        for k in ("progress", "result"):
            d[k] = json.loads(d[k]) if d[k] else None
        return d

    def add_task(self, task_id: str, agent_id: str, command_id: str, instructions: str | None, after_task: str | None = None) -> dict:
        now = time.time()
        self._x(
            """INSERT INTO tasks (id, agent_id, command_id, instructions, status, progress, result, created_at, updated_at, after_task)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (task_id, agent_id, command_id, instructions, "queued", None, None, now, now, after_task),
        )
        return self.get_task(task_id)  # type: ignore[return-value]

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        rows = self._q("SELECT * FROM tasks WHERE id=?", (task_id,))
        return self._task(rows[0]) if rows else None

    def update_task(self, task_id: str, *, status: str | None = None, progress: Any = None, result: Any = None) -> None:
        sets, args = ["updated_at=?"], [time.time()]
        if status is not None:
            sets.append("status=?")
            args.append(status)
        if progress is not None:
            sets.append("progress=?")
            args.append(json.dumps(progress))
        if result is not None:
            sets.append("result=?")
            args.append(json.dumps(result))
        args.append(task_id)
        self._x(f"UPDATE tasks SET {', '.join(sets)} WHERE id=?", tuple(args))

    def list_tasks(self, agent_id: str | None = None, limit: int = 100) -> list[dict]:
        if agent_id:
            rows = self._q(
                "SELECT * FROM tasks WHERE agent_id=? ORDER BY created_at DESC LIMIT ?", (agent_id, limit)
            )
        else:
            rows = self._q("SELECT * FROM tasks ORDER BY created_at DESC LIMIT ?", (limit,))
        return [self._task(r) for r in rows]

    # -- events ----------------------------------------------------------
    def add_event(self, env: dict[str, Any]) -> int:
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO events (id, agent_id, type, ts, command_id, payload) VALUES (?,?,?,?,?,?)",
                (env["id"], env["agent_id"], env["type"], env["ts"], env.get("command_id"), json.dumps(env.get("payload") or {})),
            )
            return int(cur.lastrowid or 0)

    def recent_events(self, limit: int = 100) -> list[dict]:
        return self.list_events(None, limit)

    def list_events(self, agent_id: str | None = None, limit: int = 200, after: int = 0) -> list[dict]:
        sql, args = "SELECT * FROM events WHERE seq > ?", [after]
        if agent_id:
            sql += " AND agent_id=?"
            args.append(agent_id)
        sql += " ORDER BY seq DESC LIMIT ?"
        args.append(limit)
        out = []
        for r in self._q(sql, tuple(args)):
            d = dict(r)
            d["payload"] = json.loads(d["payload"])
            out.append(d)
        return out

    # -- machine inventories --------------------------------------------
    def put_inventory(self, machine_id: str, data: dict[str, Any]) -> None:
        self._x(
            "INSERT OR REPLACE INTO inventories VALUES (?,?,?,?)",
            (machine_id, data.get("machine") or machine_id, json.dumps(data), time.time()),
        )

    def get_inventory(self, machine_id: str) -> dict[str, Any] | None:
        rows = self._q("SELECT * FROM inventories WHERE machine_id=?", (machine_id,))
        if not rows:
            return None
        d = json.loads(rows[0]["data"])
        d["machine_id"], d["received_at"] = machine_id, rows[0]["received_at"]
        return d

    def list_inventories(self) -> list[dict[str, Any]]:
        out = []
        for r in self._q("SELECT * FROM inventories ORDER BY machine"):
            d = json.loads(r["data"])
            d["machine_id"], d["received_at"] = r["machine_id"], r["received_at"]
            out.append(d)
        return out
