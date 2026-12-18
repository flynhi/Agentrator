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
    monkeypatch.setenv("AGENTRATOR_HOME", str(tmp_path / "agentrator-home"))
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
        assert a["project"] == "shop-site" and a["name"] == "Claude Code #1" and a["adapter"] == "agentrator"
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


async def test_terminal_service_outlives_hub_and_broker_restarts(tmp_path, fake_claude):
    """The Desktop App runs terminals in their own service so agents survive restarts."""
    import shutil
    import subprocess

    from agentrator_connector.terminals import control_subject, serve_terminals
    from conftest import free_port

    binary = os.environ.get("NATS_SERVER_BIN") or shutil.which("nats-server")
    if not binary:
        pytest.skip("nats-server not installed")
    port = free_port()
    url = f"nats://127.0.0.1:{port}"

    def broker():
        return subprocess.Popen([binary, "-a", "127.0.0.1", "-p", str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    proc = broker()
    await asyncio.sleep(0.4)
    stop = asyncio.Event()
    service = asyncio.create_task(serve_terminals(url, "desk", stop))
    nc = await nats.connect(url, max_reconnect_attempts=-1, reconnect_time_wait=0.2)
    registered: list[str] = []

    async def on_event(msg):
        if b'"registered"' in msg.data:
            registered.append(msg.subject)

    await nc.subscribe("agentrator.agents.*.events", cb=on_event)
    try:
        async def answering():
            try:
                await nc.request(control_subject("desk"), b'{"op":"ping"}', timeout=0.5)
                return True
            except Exception:
                return False

        await eventually(answering)
        # A second service on the same machine steps aside.
        assert await asyncio.wait_for(serve_terminals(url, "desk", asyncio.Event()), 5) == 0

        project = tmp_path / "app"
        project.mkdir()
        r = json.loads((await nc.request("agentrator.machines.desk.launch", json.dumps({"provider": "claude", "cwd": str(project)}).encode(), timeout=5)).data)
        assert r["ok"]
        await eventually(lambda: _true(len(registered) == 1))

        # Hub restarted: it asks for a rescan, the agent registers again.
        await nc.publish("agentrator.machines.rescan", b"")
        await eventually(lambda: _true(len(registered) == 2))

        # Broker restarted: the service reconnects and registers its agents again.
        proc.terminate()
        proc.wait(5)
        await asyncio.sleep(0.5)
        proc = broker()
        await eventually(lambda: _true(len(registered) >= 3), timeout=15)
        snap = await nc.request(f"agentrator.terminals.{r['agent_id']}.snapshot", b"", timeout=5)
        assert b"Welcome to the fake agent" in snap.data  # the same terminal, still running

        from agentrator_connector.terminals import code_version

        ping = json.loads((await nc.request(control_subject("desk"), b'{"op":"ping"}', timeout=3)).data)
        assert ping["version"] == code_version() and len(ping["version"]) == 12
        reply = json.loads((await nc.request(control_subject("desk"), b'{"op":"stop"}', timeout=3)).data)
        assert reply["agents"] == 1
        assert await asyncio.wait_for(service, 10) == 0
    finally:
        stop.set()
        if not service.done():
            await asyncio.wait_for(service, 10)
        await nc.close()
        proc.terminate()
        proc.wait(5)


async def test_two_claude_accounts(hub, tmp_path, fake_claude):
    c = hub["client"]
    nc = await nats.connect(hub["nats_url"])
    host = TerminalHost(nc, "desk", detect_interval=0.1, heartbeat_interval=0.5)
    await host.start()
    project = tmp_path / "app"
    project.mkdir()
    try:
        r = await c.post("/machines/desk/accounts", json={"provider": "claude", "name": "Claude Work"})
        assert r.status_code == 201, r.text
        work = r.json()["accounts"][0]
        assert work["id"] == "claude-claude-work" and work["dir"].endswith("claude-claude-work")
        assert (await c.post("/machines/desk/accounts", json={"provider": "claude", "name": "claude work"})).status_code == 400
        assert (await c.post("/machines/desk/accounts", json={"provider": "gemini", "name": "G"})).status_code == 400
        personal = (await c.post("/machines/desk/accounts", json={"provider": "claude", "name": "Claude Personal"})).json()["accounts"][1]

        async def start(account=None):
            body = {"provider": "claude", "cwd": str(project), **({"account": account} if account else {})}
            r = await c.post("/machines/desk/agents", json=body)
            assert r.status_code == 201, r.text
            aid = r.json()["agent_id"]
            await eventually(lambda: _registered(c, aid))
            return (await c.get(f"/agents/{aid}")).json()

        w1, w2, p1, d1 = await start(work["id"]), await start(work["id"]), await start(personal["id"]), await start()
        assert [w1["name"], w2["name"], p1["name"], d1["name"]] == ["Claude Work #1", "Claude Work #2", "Claude Personal #1", "Claude Code #1"]
        assert w1["metadata"]["account"] == "Claude Work"
        # Each account's agent runs with that account's own settings folder.
        snap = await nc.request(f"agentrator.terminals.{w1['id']}.snapshot", b"", timeout=5)
        await eventually(lambda: _true(work["dir"] in host.agents[w1["id"]].session.screen_text()))
        assert "config:" not in host.agents[d1["id"]].session.screen_text()
        assert snap.data
        # A closed number is reused.
        await c.post(f"/agents/{w1['id']}/commands", json={"type": "close"})
        await eventually(lambda: _true(w1["id"] not in host.agents), timeout=10)
        assert (await start(work["id"]))["name"] == "Claude Work #1"
        assert (await c.post("/machines/desk/agents", json={"provider": "claude", "cwd": str(project), "account": "nope"})).status_code == 400
        removed = (await c.delete(f"/machines/desk/accounts/{personal['id']}")).json()["accounts"]
        assert [a["name"] for a in removed] == ["Claude Work"]
    finally:
        await host.stop()
        await nc.drain()


async def _registered(c, aid):
    return (await c.get(f"/agents/{aid}")).status_code == 200
