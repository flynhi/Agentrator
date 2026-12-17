"""herdr bridge, hook reports, and machine inventory reaching the hub."""

import asyncio
import json
import os
import sys
from pathlib import Path

import nats

from agentrator_connector.cli import publish_inventory, send_hook_state
from agentrator_connector.herdr import HerdrBridge
from agentrator_connector.providers import Inventory, Project, Provider, Session
from conftest import eventually

FAKE = Path(__file__).parents[2] / "connector" / "tests" / "fake_herdr.py"


async def test_herdr_bridge_registers_dispatches_and_tracks_state(hub, tmp_path, monkeypatch):
    c = hub["client"]
    state_file = tmp_path / "herdr.json"
    agents = [
        {"terminal_id": "t1", "pane_id": "w1:p1", "name": "reviewer", "agent": "claude", "agent_status": "idle",
         "workspace_id": "w1", "tab_id": "w1:t1", "focused": False, "revision": 1, "completion_seq": 1, "cwd": "/work/shop"},
        {"terminal_id": "t2", "pane_id": "w1:p2", "agent": "codex", "agent_status": "blocked",
         "workspace_id": "w1", "tab_id": "w1:t1", "focused": False, "revision": 1, "cwd": "/work/shop"},
    ]
    state_file.write_text(json.dumps({"agents": agents}))
    monkeypatch.setenv("FAKE_HERDR_STATE", str(state_file))
    wrapper = tmp_path / "herdr"
    wrapper.write_text(f"#!/bin/sh\nexec {sys.executable} {FAKE} \"$@\"\n")
    wrapper.chmod(0o755)

    bridge = HerdrBridge(nats_url=hub["nats_url"], machine="laptop", herdr_bin=str(wrapper), poll_interval=0.1, heartbeat_interval=0.5)
    run = asyncio.create_task(bridge.run())
    try:
        async def registered():
            ids = {a["id"]: a for a in (await c.get("/agents")).json()}
            return {"laptop-reviewer", "laptop-w1-p2"} <= set(ids) and ids["laptop-w1-p2"]["state"] == "blocked"

        await eventually(registered)
        a = (await c.get("/agents/laptop-reviewer")).json()
        assert a["project"] == "shop" and a["adapter"] == "herdr"

        r = await c.post("/agents/laptop-reviewer/commands", json={"type": "dispatch", "payload": {"instructions": "review PR 7"}})
        task_id = r.json()["payload"]["task_id"]

        async def prompted():
            return json.loads(state_file.read_text()).get("prompts") == [["reviewer", "review PR 7"]]

        await eventually(prompted)

        async def working():
            return (await c.get("/agents/laptop-reviewer")).json()["state"] == "working"

        await eventually(working)

        # herdr reports the turn finished.
        st = json.loads(state_file.read_text())
        st["agents"][0].update(agent_status="done", completion_seq=2)
        state_file.write_text(json.dumps(st))

        async def done():
            return (await c.get(f"/tasks/{task_id}")).json()["status"] == "done"

        await eventually(done)

        # Agent closed in herdr -> deregistered -> offline in the hub.
        st = json.loads(state_file.read_text())
        st["agents"] = st["agents"][:1]
        state_file.write_text(json.dumps(st))

        async def gone():
            return (await c.get("/agents/laptop-w1-p2")).json()["state"] == "offline"

        await eventually(gone)
    finally:
        bridge.stop()
        await run


async def test_hook_reports_state_without_heartbeats(hub):
    c = hub["client"]
    await send_hook_state(nats_url=hub["nats_url"], agent_id="box-shop-claude", state="working", project="shop", machine="box", agent_kind="claude")

    async def working():
        r = await c.get("/agents/box-shop-claude")
        return r.status_code == 200 and r.json()["state"] == "working"

    await eventually(working)
    await send_hook_state(nats_url=hub["nats_url"], agent_id="box-shop-claude", state="blocked", message="approve?", project="shop", machine="box")

    async def blocked():
        a = (await c.get("/agents/box-shop-claude")).json()
        return a["state"] == "blocked" and a["state_message"] == "approve?"

    await eventually(blocked)
    await asyncio.sleep(1.5)  # longer than offline_after: hook agents never time out
    assert (await c.get("/agents/box-shop-claude")).json()["state"] == "blocked"


async def test_inventory_is_combined_across_machines(hub):
    c = hub["client"]

    def inv(machine, path, provider):
        s = Session(provider, f"{machine}-s", path, "do things", 1000.0 if machine == "a" else 2000.0, "f")
        return Inventory(machine, "Linux", 0, [Provider(provider, provider, True, "/bin/x", None, True, 1)],
                         [Project(path, Path(path).name, [provider], 1, s.updated_at, [s])], [])

    nc = await nats.connect(hub["nats_url"])
    await publish_inventory(nc, inv("a", "/w/shop", "claude"))
    await publish_inventory(nc, inv("b", "/w/api", "codex"))
    await nc.drain()

    async def both():
        return len((await c.get("/machines")).json()) == 2

    await eventually(both)
    projects = (await c.get("/inventory/projects")).json()
    assert [(p["machine"], p["name"]) for p in projects] == [("b", "api"), ("a", "shop")]
    assert [p["name"] for p in (await c.get("/inventory/projects", params={"provider": "claude"})).json()] == ["shop"]
    assert (await c.get("/machines/a/inventory")).json()["providers"][0]["id"] == "claude"
