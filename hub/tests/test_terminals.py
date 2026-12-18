"""Agentrator's own terminals: start an agent, track its state, stream it."""

from __future__ import annotations

import asyncio
import json
import os
import stat
import sys
from pathlib import Path

import nats
import pytest
import websockets

from agentrator_connector import terminals
from agentrator_connector.terminals import TerminalHost

from conftest import eventually

FAKE = Path(__file__).with_name("fake_agent.py")
pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="test uses a POSIX shell wrapper")


@pytest.fixture
def fake_claude(tmp_path, monkeypatch):
    exe = tmp_path / "bin" / "claude"
    exe.parent.mkdir()
    exe.write_text(f"#!/bin/sh\nexec {sys.executable} -u {FAKE} \"$@\"\n")
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setitem(terminals.PROVIDERS, "claude", ("Claude Code", str(exe)))
    return exe


async def _agent(c, agent_id):
    r = await c.get(f"/agents/{agent_id}")
    return r.json() if r.status_code == 200 else None


async def test_start_agent_in_terminal_dispatch_and_watch(hub, tmp_path, fake_claude):
    c = hub["client"]
    nc = await nats.connect(hub["nats_url"])
    host = TerminalHost(nc, "desk", detect_interval=0.1, settle=0.4, heartbeat_interval=0.5)
    await host.start()
    project = tmp_path / "shop-site"
    project.mkdir()
    try:
        bad = await c.post("/machines/desk/agents", json={"provider": "claude", "cwd": str(tmp_path / "nope")})
        assert bad.status_code == 400 and "folder not found" in bad.json()["detail"]
        assert (await c.post("/machines/other/agents", json={"provider": "claude", "cwd": str(project)})).status_code == 503

        r = await c.post("/machines/desk/agents", json={"provider": "claude", "cwd": str(project), "cols": 100, "rows": 60})
        assert r.status_code == 201, r.text
        agent_id = r.json()["agent_id"]

        async def idle():
            a = await _agent(c, agent_id)
            return a is not None and a["state"] == "idle"

        await eventually(idle)
        a = await _agent(c, agent_id)
        assert a["project"] == "shop-site" and a["name"] == "Claude Code" and a["adapter"] == "agentrator"
        assert a["metadata"]["terminal"] is True

        # Live terminal: history first, then new output; typing reaches the agent.
        ws_url = hub["base"].replace("http", "ws") + f"/agents/{agent_id}/terminal"
        async with websockets.connect(ws_url) as ws:
            hello = json.loads(await ws.recv())
            assert hello["type"] == "hello" and hello["cols"] == 100
            history = await ws.recv()
            assert b"Welcome to the fake agent" in history

            # A task: the agent works, then returns to its prompt -> task done.
            cmd = (await c.post(f"/agents/{agent_id}/commands", json={"type": "dispatch", "payload": {"instructions": "fix the header"}})).json()
            tid = cmd["payload"]["task_id"]

            async def task_done():
                return (await c.get(f"/tasks/{tid}")).json()["status"] == "done"

            await eventually(task_done, timeout=10)
            assert (await _agent(c, agent_id))["state"] == "done"
            seen = b""
            while b"finished fix the header" not in seen:
                seen += await asyncio.wait_for(ws.recv(), 5)

            # A permission question shows as "blocked" and does not finish the task.
            cmd = (await c.post(f"/agents/{agent_id}/commands", json={"type": "dispatch", "payload": {"instructions": "ask"}})).json()
            tid = cmd["payload"]["task_id"]

            async def blocked():
                return (await _agent(c, agent_id))["state"] == "blocked"

            await eventually(blocked, timeout=10)
            await asyncio.sleep(0.8)
            assert (await c.get(f"/tasks/{tid}")).json()["status"] == "running"
            # The person answers in the live terminal.
            await ws.send(json.dumps({"type": "input", "data": "1\r"}))
            await eventually(task_done, timeout=10)
            await ws.send(json.dumps({"type": "resize", "cols": 90, "rows": 25}))
            await eventually(lambda: _true(host.agents[agent_id].session.cols == 90))

        # Close: the terminal ends and the agent leaves.
        await c.post(f"/agents/{agent_id}/commands", json={"type": "close"})

        async def gone():
            a = await _agent(c, agent_id)
            return a is None or a["state"] == "offline"

        await eventually(gone, timeout=10)
        assert agent_id not in host.agents
    finally:
        await host.stop()
        await nc.drain()


async def test_terminal_socket_for_agent_without_terminal(hub):
    ws_url = hub["base"].replace("http", "ws") + "/agents/desk-t1/terminal"
    async with websockets.connect(ws_url) as ws:
        msg = json.loads(await ws.recv())
        assert msg["type"] == "error"


async def _true(v):
    return v


def test_shrinking_keeps_what_the_agent_drew_at_the_top():
    from agentrator_connector.terminals import TerminalSession

    s = TerminalSession("desk-x", "claude", "/", cols=100, rows=40)
    s.feed("\x1b[2J\x1b[HBash command: ls\r\n> \r\nDo you want to proceed?\r\n❯ 1. Yes\r\n  2. No\r\nEnter to confirm · Esc to cancel\r\n".encode())
    s.resize(100, 30)
    assert s.screen_text().startswith("Bash command: ls")
    assert s.detect().state == "blocked"
    s.feed(b"\r\n" * 40 + b"bottom")
    s.resize(100, 20)
    assert s.screen_text().endswith("bottom")
