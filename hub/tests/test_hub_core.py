"""Stage 01 check: two agents, pause one, dispatch to the other."""

import asyncio
import json

import websockets

from agentrator_connector import AgentConnector, CommandType
from conftest import eventually


async def get_agent(client, agent_id):
    r = await client.get(f"/agents/{agent_id}")
    return r.json() if r.status_code == 200 else None


async def wait_state(client, agent_id, state):
    async def ok():
        a = await get_agent(client, agent_id)
        return bool(a) and a["state"] == state

    await eventually(ok)


async def wait_task(client, task_id, status):
    async def ok():
        r = await client.get(f"/tasks/{task_id}")
        return r.status_code == 200 and r.json()["status"] == status

    await eventually(ok)


def make_agent(nats_url, agent_id, project, log):
    conn = AgentConnector(agent_id, project=project, machine="test-box", nats_url=nats_url, heartbeat_interval=0.2)

    @conn.on(CommandType.DISPATCH)
    async def work(ctx):
        log.append((agent_id, ctx.payload["instructions"]))
        await ctx.progress("halfway", 50)
        return {"echo": ctx.payload["instructions"]}

    return conn


async def test_pause_one_dispatch_other(hub):
    c, url = hub["client"], hub["nats_url"]
    log: list = []
    a = make_agent(url, "agent-a", "project-x", log)
    b = make_agent(url, "agent-b", "project-y", log)
    await a.start()
    await b.start()
    try:
        await wait_state(c, "agent-a", "idle")
        await wait_state(c, "agent-b", "idle")

        r = await c.post("/agents/agent-a/commands", json={"type": "pause"})
        assert r.status_code == 202
        await wait_state(c, "agent-a", "paused")

        r = await c.post("/agents/agent-b/commands", json={"type": "dispatch", "payload": {"instructions": "build it"}})
        task_id = r.json()["payload"]["task_id"]
        await wait_task(c, task_id, "done")
        task = (await c.get(f"/tasks/{task_id}")).json()
        assert task["result"] == {"echo": "build it"}
        assert task["progress"] == {"message": "halfway", "percent": 50}
        await wait_state(c, "agent-b", "done")

        # Work sent to the paused agent is held, then delivered on resume.
        r = await c.post("/agents/agent-a/commands", json={"type": "dispatch", "payload": {"instructions": "later"}})
        held = r.json()
        assert held["status"] == "queued"
        await asyncio.sleep(0.3)
        assert ("agent-a", "later") not in log
        assert (await get_agent(c, "agent-a"))["state"] == "paused"

        await c.post("/agents/agent-a/commands", json={"type": "resume"})
        await wait_task(c, held["payload"]["task_id"], "done")
        assert ("agent-a", "later") in log
        cmd = (await c.get(f"/commands/{held['id']}")).json()
        assert cmd["status"] == "done"

        projects = {p["project"]: p for p in (await c.get("/projects")).json()}
        assert set(projects) == {"project-x", "project-y"}
    finally:
        await a.stop()
        await b.stop()


async def test_offline_detection_and_queue_on_reconnect(hub):
    c, url = hub["client"], hub["nats_url"]
    log: list = []
    a = make_agent(url, "agent-c", "p", log)
    await a.start()
    await wait_state(c, "agent-c", "idle")
    await a.stop(deregister=False)  # crash: no goodbye
    await wait_state(c, "agent-c", "offline")

    r = await c.post("/agents/agent-c/commands", json={"type": "dispatch", "payload": {"instructions": "when back"}})
    assert r.json()["status"] == "queued"

    a2 = make_agent(url, "agent-c", "p", log)
    await a2.start()  # restart re-registers; hub flushes the queue
    try:
        await wait_task(c, r.json()["payload"]["task_id"], "done")
        assert (await get_agent(c, "agent-c"))["state_message"] is None  # "missed heartbeats" cleared
        assert ("agent-c", "when back") in log
    finally:
        await a2.stop()


async def test_unsupported_command_is_rejected_and_unknown_agent_404(hub):
    c, url = hub["client"], hub["nats_url"]
    a = make_agent(url, "agent-d", "p", [])
    await a.start()
    try:
        await wait_state(c, "agent-d", "idle")
        r = await c.post("/agents/agent-d/commands", json={"type": "restart"})

        async def rejected():
            return (await c.get(f"/commands/{r.json()['id']}")).json()["status"] == "rejected"

        await eventually(rejected)
        assert (await c.post("/agents/nope/commands", json={"type": "pause"})).status_code == 404
        assert (await c.post("/agents/agent-d/commands", json={"type": "explode"})).status_code == 422
    finally:
        await a.stop()


async def test_team_and_broadcast(hub):
    c, url = hub["client"], hub["nats_url"]
    got: dict = {}
    agents = []
    for aid in ("t1", "t2", "t3"):
        conn = AgentConnector(aid, project="shared", nats_url=url, heartbeat_interval=0.2)

        async def join(ctx, aid=aid):
            got[aid] = ctx.payload

        conn.set_handler(CommandType.JOIN_TEAM, join)
        await conn.start()
        agents.append(conn)
    try:
        for aid in ("t1", "t2", "t3"):
            await wait_state(c, aid, "idle")
        r = await c.post("/teams", json={"team": "api", "agent_ids": ["t1", "t2"], "instructions": "split the API work"})
        assert r.status_code == 202

        async def joined():
            return {"t1", "t2"} <= set(got)

        await eventually(joined)
        assert "t3" not in got
        assert [m["id"] for m in got["t1"]["members"]] == ["t2"]
        assert got["t2"]["instructions"] == "split the API work"

        r = await c.post("/broadcast/commands", json={"type": "pause", "project": "shared"})
        assert len(r.json()) == 3
        for aid in ("t1", "t2", "t3"):
            await wait_state(c, aid, "paused")
    finally:
        for a in agents:
            await a.stop()


async def test_websocket_streams_snapshot_and_events(hub):
    c, url = hub["client"], hub["nats_url"]
    ws_url = hub["base"].replace("http", "ws") + "/events"
    async with websockets.connect(ws_url) as ws:
        snap = json.loads(await ws.recv())
        assert snap["type"] == "snapshot"
        a = make_agent(url, "agent-ws", "p", [])
        await a.start()
        try:
            msg = json.loads(await asyncio.wait_for(ws.recv(), 5))
            assert msg["type"] == "event"
            assert msg["event"]["type"] == "registered"
            assert msg["agent"]["id"] == "agent-ws"
        finally:
            await a.stop()


async def test_closed_agents_are_forgotten_unless_work_is_queued(hub):
    """A closed terminal (deregistered) disappears after a while; queued work keeps it."""
    c = hub["client"]
    hub["hub"].settings.forget_closed_after = 0.5
    keep = AgentConnector("keep-me", project="p", nats_url=hub["nats_url"], heartbeat_interval=0.2)
    gone = AgentConnector("closed", project="p", nats_url=hub["nats_url"], heartbeat_interval=0.2)
    await keep.start()
    await gone.start()

    async def both():
        return {a["id"] for a in (await c.get("/agents")).json()} >= {"keep-me", "closed"}

    await eventually(both)
    await keep.stop()
    await gone.stop()

    async def offline():
        return all(a["state"] == "offline" for a in (await c.get("/agents")).json())

    await eventually(offline)
    r = await c.post("/agents/keep-me/commands", json={"type": "dispatch", "payload": {"instructions": "later"}})
    assert r.json()["status"] == "queued"

    async def forgotten():
        return [a["id"] for a in (await c.get("/agents")).json()] == ["keep-me"]

    await eventually(forgotten)


async def test_start_after_hands_work_to_another_agent(hub):
    """B's task waits for A's; it starts when A finishes, and is skipped if A fails."""
    c = hub["client"]
    log: list = []
    release = asyncio.Event()
    a = AgentConnector("agent-a", project="p", nats_url=hub["nats_url"], heartbeat_interval=0.2)
    b = make_agent(hub["nats_url"], "agent-b", "p", log)

    @a.on(CommandType.DISPATCH)
    async def slow(ctx):
        await release.wait()
        if ctx.payload["instructions"] == "break":
            raise RuntimeError("broke")
        return {"ok": True}

    await a.start()
    await b.start()

    async def both():
        return len((await c.get("/agents")).json()) == 2

    await eventually(both)
    first = (await c.post("/agents/agent-a/commands", json={"type": "dispatch", "payload": {"instructions": "build"}})).json()
    a_task = first["payload"]["task_id"]
    nxt = (await c.post("/agents/agent-b/commands", json={"type": "dispatch", "payload": {"instructions": "review the build", "after_task": a_task}})).json()
    assert nxt["status"] == "waiting"
    b_task = nxt["payload"]["task_id"]
    assert (await c.get(f"/tasks/{b_task}")).json()["status"] == "waiting"
    await asyncio.sleep(0.3)
    assert log == []  # B has not been told anything yet

    release.set()

    async def b_done():
        return (await c.get(f"/tasks/{b_task}")).json()["status"] == "done"

    await eventually(b_done)
    assert log == [("agent-b", "review the build")]

    # A follow-up of a task that fails is skipped, and so is its own follow-up.
    release.clear()
    broken = (await c.post("/agents/agent-a/commands", json={"type": "dispatch", "payload": {"instructions": "break"}})).json()
    f1 = (await c.post("/agents/agent-b/commands", json={"type": "dispatch", "payload": {"instructions": "x", "after_task": broken["payload"]["task_id"]}})).json()
    f2 = (await c.post("/agents/agent-a/commands", json={"type": "dispatch", "payload": {"instructions": "y", "after_task": f1["payload"]["task_id"]}})).json()
    release.set()

    async def skipped():
        s1 = (await c.get(f"/tasks/{f1['payload']['task_id']}")).json()["status"]
        s2 = (await c.get(f"/tasks/{f2['payload']['task_id']}")).json()["status"]
        return s1 == s2 == "skipped"

    await eventually(skipped)
    assert len(log) == 1
    r = await c.post("/agents/agent-b/commands", json={"type": "dispatch", "payload": {"instructions": "z", "after_task": "nope"}})
    assert r.status_code == 404
    r = await c.post("/agents/agent-b/commands", json={"type": "dispatch", "payload": {"instructions": "z", "after_task": broken["payload"]["task_id"]}})
    assert r.status_code == 409
    await a.stop()
    await b.stop()


async def test_quiet_status_only_agents_expire(hub):
    import nats as _nats

    from agentrator_connector.protocol import Envelope, EventType, events_subject

    c = hub["client"]
    h = hub["hub"]
    h.settings.status_only_ttl = 0.5
    h.settings.forget_closed_after = 0.3
    nc = await _nats.connect(hub["nats_url"])
    env = Envelope(type=EventType.REGISTERED, agent_id="desk-antigravity-x", payload={"name": "Antigravity: x", "state": "idle", "heartbeat_interval": None})
    await nc.publish(events_subject("desk-antigravity-x"), env.encode())
    await nc.drain()

    async def seen():
        return (await c.get("/agents/desk-antigravity-x")).status_code == 200

    await eventually(seen)

    async def gone():
        return (await c.get("/agents/desk-antigravity-x")).status_code == 404

    await eventually(gone)
