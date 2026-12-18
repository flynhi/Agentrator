"""herdr bridge, hook reports, and machine inventory reaching the hub."""

import asyncio
import json
import os
import sys
from pathlib import Path

import nats

from agentrator_connector.cli import publish_inventory, send_hook_state
from agentrator_connector.herdr import HcBackend, HerdrBridge, HerdrTuiBackend
from agentrator_connector.providers import Inventory, Project, Provider, Session
from conftest import eventually

FAKE = Path(__file__).parents[2] / "connector" / "tests" / "fake_herdr.py"
FAKE_HC = Path(__file__).parents[2] / "connector" / "tests" / "fake_hc.py"


def wrap(tmp_path, name, script):
    """An executable that runs `script` with this Python (a .cmd file on Windows)."""
    if sys.platform == "win32":
        w = tmp_path / f"{name}.cmd"
        w.write_text(f'@"{sys.executable}" "{script}" %*\r\n')
        return str(w)
    w = tmp_path / name
    w.write_text(f"#!/bin/sh\nexec {sys.executable} {script} \"$@\"\n")
    w.chmod(0o755)
    return str(w)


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

    bridge = HerdrBridge(HerdrTuiBackend(str(wrapper)), nats_url=hub["nats_url"], machine="laptop", poll_interval=0.1, heartbeat_interval=0.5)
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


async def test_herdr_app_hc_backend(hub, tmp_path, monkeypatch):
    """Herdr App's hc CLI: bare JSON, status object or null, turn counter, shells ignored."""
    c = hub["client"]
    state_file = tmp_path / "hc.json"
    terminals = [
        {"address": "t7", "agent": "C:\\Program Files\\PowerShell\\7\\pwsh.exe", "cwd": "C:\\Users\\me", "state": "live", "turn": 0,
         "name": None, "status": None, "foreground": {"name": "pwsh.exe", "cwd": "C:\\Users\\me"}},
        {"address": "t8", "agent": "C:\\Users\\me\\.local\\bin\\claude.exe", "cwd": "C:\\work\\shop", "state": "live", "turn": 3,
         "name": None, "status": None, "foreground": {"name": "claude.exe", "cwd": "C:\\work\\shop"}},
        {"address": "t9", "agent": "C:\\Program Files\\PowerShell\\7\\pwsh.exe", "cwd": "C:\\work\\api", "state": "live", "turn": 1,
         "name": None, "title": "Claude Code",
         "status": {"state": "blocked", "app": "claude-code", "msg": "Allow npm install?", "kind": "permission"},
         "foreground": {"name": "pwsh.exe", "cwd": "C:\\Users\\me"}},
        {"address": "t11", "agent": "C:\\Program Files\\PowerShell\\7\\pwsh.exe", "cwd": "C:\\work\\docs", "state": "live", "turn": 1,
         "name": None, "title": "◇  Ready (docs)" + " " * 60, "status": None, "foreground": {"name": "pwsh.exe"}},
    ]
    state_file.write_text(json.dumps({"terminals": terminals}))
    monkeypatch.setenv("FAKE_HC_STATE", str(state_file))
    hc = wrap(tmp_path, "hc", FAKE_HC)

    bridge = HerdrBridge(HcBackend(hc), nats_url=hub["nats_url"], machine="desk", poll_interval=0.1, use_events=False, heartbeat_interval=0.5)
    run = asyncio.create_task(bridge.run())
    try:
        async def registered():
            ids = {a["id"]: a for a in (await c.get("/agents")).json()}
            return {"desk-t8", "desk-t9"} <= set(ids)

        await eventually(registered)
        ids = {a["id"]: a for a in (await c.get("/agents")).json()}
        assert "desk-t7" not in ids  # plain shell
        assert ids["desk-t8"]["project"] == "shop" and ids["desk-t8"]["adapter"] == "herdr-app"
        assert ids["desk-t8"]["state"] == "unknown"  # claude never reported a status
        assert ids["desk-t9"]["state"] == "blocked" and ids["desk-t9"]["state_message"] == "Allow npm install?"
        assert ids["desk-t9"]["name"] == "Claude Code t9"
        assert "status_message" not in ids["desk-t9"]["metadata"]  # only the live state_message
        assert ids["desk-t9"]["project"] == "api"  # launch folder, not the wrapping shell's
        # Gemini CLI reports nothing to Herdr; its window title gives the state.
        assert ids["desk-t11"]["state"] == "idle" and ids["desk-t11"]["name"] == "Gemini CLI t11"
        st = json.loads(state_file.read_text())
        st["terminals"][3]["title"] = "✦  Thinking about docs"
        state_file.write_text(json.dumps(st))

        async def gemini_working():
            return (await c.get("/agents/desk-t11")).json()["state"] == "working"

        await eventually(gemini_working)

        r = await c.post("/agents/desk-t8/commands", json={"type": "dispatch", "payload": {"text": "fix checkout"}})
        task_id = r.json()["payload"]["task_id"]
        assert (await c.get(f"/tasks/{task_id}")).json()["instructions"] == "fix checkout"

        async def sent():
            return json.loads(state_file.read_text()).get("sent") == [["t8", "fix checkout"]]

        await eventually(sent)
        # No status reporting: completion is detected from the turn counter.
        st = json.loads(state_file.read_text())
        st["terminals"][1]["turn"] = 4
        state_file.write_text(json.dumps(st))

        async def done():
            return (await c.get(f"/tasks/{task_id}")).json()["status"] == "done"

        await eventually(done)

        await c.post("/agents/desk-t9/commands", json={"type": "cancel"})

        async def interrupted():
            return json.loads(state_file.read_text()).get("interrupted") == ["t9"]

        await eventually(interrupted)

        # Terminal finishes -> agent goes offline.
        st = json.loads(state_file.read_text())
        st["terminals"][2]["state"] = "finished"
        state_file.write_text(json.dumps(st))

        async def gone():
            return (await c.get("/agents/desk-t9")).json()["state"] == "offline"

        await eventually(gone)
    finally:
        bridge.stop()
        await run


async def test_hc_errors_are_reported(tmp_path, monkeypatch):
    from agentrator_connector.herdr import HerdrError

    state_file = tmp_path / "hc.json"
    state_file.write_text(json.dumps({"terminals": []}))
    monkeypatch.setenv("FAKE_HC_STATE", str(state_file))
    backend = HcBackend(wrap(tmp_path, "hc", FAKE_HC))
    try:
        await backend.send("t999", "hi")
    except HerdrError as exc:
        assert exc.kind == "not_found"
    else:
        raise AssertionError("expected HerdrError")


async def test_hc_events_make_updates_instant(hub, tmp_path, monkeypatch):
    """With the event stream, a status change shows up long before the next poll."""
    c = hub["client"]
    state_file = tmp_path / "hc.json"
    t = {"address": "t9", "agent": "pwsh.exe", "cwd": "C:\\work\\api", "state": "live", "turn": 0, "name": None,
         "title": "Claude Code", "status": {"state": "idle", "app": "claude-code"}, "foreground": {"name": "pwsh.exe"}}
    state_file.write_text(json.dumps({"terminals": [t]}))
    monkeypatch.setenv("FAKE_HC_STATE", str(state_file))
    backend = HcBackend(wrap(tmp_path, "hc", FAKE_HC))
    bridge = HerdrBridge(backend, nats_url=hub["nats_url"], machine="desk", event_poll_interval=60, heartbeat_interval=0.5)
    run = asyncio.create_task(bridge.run())
    try:
        async def state(s):
            r = await c.get("/agents/desk-t9")
            return r.status_code == 200 and r.json()["state"] == s

        await eventually(lambda: state("idle"))
        await asyncio.sleep(0.3)  # let the event stream start
        t["status"] = {"state": "working", "app": "claude-code", "msg": "Reading files"}
        state_file.write_text(json.dumps({"terminals": [t]}))
        await eventually(lambda: state("working"), timeout=3)  # poll interval is 60 s
        t["status"], t["turn"] = {"state": "done", "app": "antigravity", "msg": "Here is my private reply"}, 1
        state_file.write_text(json.dumps({"terminals": [t]}))
        await eventually(lambda: state("done"), timeout=3)
        assert (await c.get("/agents/desk-t9")).json()["state_message"] is None  # reply text not forwarded
        assert bridge.last_event_seq and bridge.last_event_seq >= 3
    finally:
        bridge.stop()
        await run


async def test_antigravity_watcher_reports_working_then_done(hub, tmp_path):
    import time as _t

    from agentrator_connector.providers import ProviderSpec, scan_antigravity
    from agentrator_connector.watchers import SessionStateWatcher
    sys.path.insert(0, str(Path(__file__).parents[2] / "connector" / "tests"))
    from test_providers import make_agy_db

    c = hub["client"]
    db = tmp_path / ".gemini/antigravity/conversation_summaries.db"
    recent = _t.strftime("%Y-%m-%dT%H:%M:%SZ", _t.gmtime())
    make_agy_db(db, [
        ("conv-1234567890ab", "", "Build the landing page", recent, '["file:///C:/work/site"]', "CASCADE_RUN_STATUS_RUNNING", 0),
        ("old", "Ancient", "", "2020-01-01T00:00:00Z", "[]", "CASCADE_RUN_STATUS_IDLE", 0),
    ])
    catalog = (ProviderSpec("antigravity", "Antigravity", ("agy",), lambda: tmp_path / ".gemini/antigravity", scan_antigravity),)
    nc = await nats.connect(hub["nats_url"])
    w = SessionStateWatcher(nc, "desk", catalog=catalog)
    try:
        await w.scan_once()
        aid = "desk-antigravity-conv-1234567"

        async def state(s):
            r = await c.get(f"/agents/{aid}")
            return r.status_code == 200 and r.json()["state"] == s

        await eventually(lambda: state("working"))
        a = (await c.get(f"/agents/{aid}")).json()
        assert a["project"] == "site" and a["name"] == "Antigravity: Build the landing page"
        assert len((await c.get("/agents")).json()) == 1  # old idle conversation skipped

        make_agy_db(db, [("conv-1234567890ab", "", "Build the landing page", recent, '["file:///C:/work/site"]', "CASCADE_RUN_STATUS_IDLE", 0)])
        await w.scan_once()
        await eventually(lambda: state("done"))

        # Once Herdr tracks Antigravity, the watcher's copy is withdrawn.
        w.skip_provider = lambda provider: provider == "antigravity"
        await w.scan_once()

        async def withdrawn():
            r = await c.get(f"/agents/{aid}")
            return r.json()["state"] == "offline" and r.json()["state_message"] == "deregistered"

        await eventually(withdrawn)
        assert aid not in w.known
    finally:
        await nc.drain()


async def test_connector_resends_inventory_when_hub_asks(hub, tmp_path):
    """A hub that starts after the connector asks for a rescan instead of waiting minutes."""
    import os
    import subprocess
    import sys

    from agentrator_connector.protocol import RESCAN_SUBJECT

    c = hub["client"]
    env = {**os.environ, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path), "PATH": os.path.dirname(sys.executable)}
    proc = subprocess.Popen(
        [sys.executable, "-m", "agentrator_connector.cli", "--nats", hub["nats_url"], "run", "--machine", "box",
         "--no-herdr", "--rescan-interval", "600"],
        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        async def first():
            return [m["machine_id"] for m in (await c.get("/machines")).json()] == ["box"]

        await eventually(first, timeout=15)
        before = (await c.get("/machines")).json()[0]["received_at"]
        nc = await nats.connect(hub["nats_url"])
        await nc.publish(RESCAN_SUBJECT, b"")
        await nc.drain()

        async def resent():
            return (await c.get("/machines")).json()[0]["received_at"] > before

        await eventually(resent, timeout=10)
    finally:
        proc.terminate()
        proc.wait(timeout=10)


async def test_permission_prompt_is_not_done_and_error_fails(hub, tmp_path, monkeypatch):
    """Regression (2026-12-18, real PC): Antigravity asking permission bumped its turn
    and the task counted as done, releasing a hand-off too early."""
    c = hub["client"]
    state_file = tmp_path / "hc.json"
    agy = {"address": "t15", "agent": "C:\\agy.exe", "cwd": "C:\\work\\site", "state": "live", "turn": 1,
           "name": None, "status": {"state": "done", "app": "antigravity", "msg": None, "kind": None},
           "foreground": {"name": "pwsh.exe"}}
    state_file.write_text(json.dumps({"terminals": [agy]}))
    monkeypatch.setenv("FAKE_HC_STATE", str(state_file))
    bridge = HerdrBridge(HcBackend(wrap(tmp_path, "hc", FAKE_HC)), nats_url=hub["nats_url"], machine="desk",
                         poll_interval=0.1, use_events=False, heartbeat_interval=0.5)
    run = asyncio.create_task(bridge.run())

    def set_status(state, msg=None, turn=None):
        st = json.loads(state_file.read_text())
        t = st["terminals"][0]
        t["status"] = {"state": state, "app": "antigravity", "msg": msg, "kind": None}
        if turn is not None:
            t["turn"] = turn
        state_file.write_text(json.dumps(st))

    async def task_status(tid):
        return (await c.get(f"/tasks/{tid}")).json()["status"]

    try:
        async def registered():
            return (await c.get("/agents/desk-t15")).status_code == 200

        await eventually(registered)
        a = (await c.post("/agents/desk-t15/commands", json={"type": "dispatch", "payload": {"instructions": "list folders"}})).json()
        a_id = a["payload"]["task_id"]
        b = (await c.post("/agents/desk-t15/commands", json={"type": "dispatch", "payload": {"instructions": "next", "after_task": a_id}})).json()
        await eventually(lambda: _eq(task_status(a_id), "running"))
        set_status("working")
        await asyncio.sleep(0.4)
        set_status("blocked", "Approve Bash: Get-ChildItem", turn=2)  # turn bumps with the prompt

        async def blocked():
            return (await c.get("/agents/desk-t15")).json()["state"] == "blocked"

        await eventually(blocked)
        await asyncio.sleep(0.5)
        assert await task_status(a_id) == "running"
        assert await task_status(b["payload"]["task_id"]) == "waiting"

        set_status("working")
        await asyncio.sleep(0.3)
        set_status("done", turn=3)
        await eventually(lambda: _eq(task_status(a_id), "done"))

        # The released follow-up runs; an error fails it instead of finishing it.
        await eventually(lambda: _eq(task_status(b["payload"]["task_id"]), "running"))
        set_status("working")
        await asyncio.sleep(0.3)
        set_status("error", "API Error: Connection refused")
        await eventually(lambda: _eq(task_status(b["payload"]["task_id"]), "failed"))
    finally:
        bridge.stop()
        await run


async def _eq(coro, value):
    return (await coro) == value
