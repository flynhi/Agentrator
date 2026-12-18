"""Wire protocol shared by the hub and every connector.

Subjects
--------
- ``agentrator.agents.<agent_id>.cmd``    hub -> agent commands
- ``agentrator.agents.<agent_id>.events`` agent -> hub events
- ``agentrator.machines.<machine_id>.inventory`` connector -> hub: detected
  providers, projects and sessions on one machine

Every message is a JSON :class:`Envelope`.
"""

from __future__ import annotations

import logging
import re
import time
import uuid
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

SUBJECT_PREFIX = "agentrator.agents"
EVENTS_WILDCARD = f"{SUBJECT_PREFIX}.*.events"
INVENTORY_WILDCARD = "agentrator.machines.*.inventory"
# The hub publishes here when it starts so connectors resend their inventory.
RESCAN_SUBJECT = "agentrator.machines.rescan"

_AGENT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_UNSAFE = re.compile(r"[^A-Za-z0-9_-]+")


class AgentState(StrEnum):
    WORKING = "working"  # actively running a turn or task
    BLOCKED = "blocked"  # needs a person's input or decision
    DONE = "done"  # finished, result not yet seen
    IDLE = "idle"  # ready for work
    PAUSED = "paused"  # refuses new work until resumed
    OFFLINE = "offline"  # hub lost contact (set by the hub only)
    ERROR = "error"
    UNKNOWN = "unknown"


class CommandType(StrEnum):
    DISPATCH = "dispatch"  # start a task: payload {task_id, instructions}
    PROMPT = "prompt"  # send text to a running agent: payload {text}
    PAUSE = "pause"
    RESUME = "resume"
    RESTART = "restart"
    CANCEL = "cancel"  # payload {task_id?}
    JOIN_TEAM = "join_team"  # payload {team, members: [...], instructions}
    CLOSE = "close"  # end an agent Agentrator started (closes its terminal)


# Commands that start new work and are therefore held while an agent is paused.
WORK_COMMANDS = frozenset({CommandType.DISPATCH, CommandType.PROMPT, CommandType.JOIN_TEAM})


class EventType(StrEnum):
    REGISTERED = "registered"
    DEREGISTERED = "deregistered"
    HEARTBEAT = "heartbeat"
    STATE_CHANGED = "state_changed"
    COMMAND_ACK = "command_ack"
    TASK_STARTED = "task_started"
    TASK_PROGRESS = "task_progress"
    TASK_DONE = "task_done"
    TASK_FAILED = "task_failed"


class AckStatus(StrEnum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    DONE = "done"
    FAILED = "failed"


class Envelope(BaseModel):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    type: str
    agent_id: str
    ts: float = Field(default_factory=time.time)
    command_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)

    def encode(self) -> bytes:
        return self.model_dump_json().encode()

    @classmethod
    def decode(cls, data: bytes) -> "Envelope":
        return cls.model_validate_json(data)


def is_valid_agent_id(agent_id: str) -> bool:
    return bool(_AGENT_ID_RE.match(agent_id))


def make_agent_id(*parts: str) -> str:
    """Build a subject-safe agent id from free-form parts (machine, project, name)."""
    raw = "-".join(p for p in parts if p)
    cleaned = _UNSAFE.sub("-", raw).strip("-")[:64]
    return cleaned or "agent"


def terminal_subject(agent_id: str, kind: str) -> str:
    """Terminal stream of an agent Agentrator runs: out, in, resize, snapshot."""
    _check(agent_id)
    return f"agentrator.terminals.{agent_id}.{kind}"


def launch_subject(machine_id: str) -> str:
    """Request/reply: start an agent in a new terminal on that machine."""
    _check(machine_id)
    return f"agentrator.machines.{machine_id}.launch"


def cmd_subject(agent_id: str) -> str:
    _check(agent_id)
    return f"{SUBJECT_PREFIX}.{agent_id}.cmd"


def events_subject(agent_id: str) -> str:
    _check(agent_id)
    return f"{SUBJECT_PREFIX}.{agent_id}.events"


def _check(agent_id: str) -> None:
    if not is_valid_agent_id(agent_id):
        raise ValueError(f"invalid agent id {agent_id!r}: use 1-64 of A-Z a-z 0-9 _ -")


def inventory_subject(machine_id: str) -> str:
    _check(machine_id)
    return f"agentrator.machines.{machine_id}.inventory"


def redact_url(url: str) -> str:
    """Hide a secret in a broker URL (nats://TOKEN@host) before logging it."""
    return re.sub(r"//[^/@]+@", "//***@", url)


async def quiet_nats_error(exc: Exception) -> None:
    """NATS error callback: one log line instead of nats-py's default traceback."""
    logging.getLogger("agentrator.nats").info("NATS: %s", exc or "connection problem")
