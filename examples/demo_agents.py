"""Start a few simulated agents and a machine inventory, for trying the dashboard.

    uv run python examples/demo_agents.py --nats nats://127.0.0.1:4222
"""

from __future__ import annotations

import argparse
import asyncio
import random
import time

import nats

from agentrator_connector import AgentConnector, AgentState, CommandType
from agentrator_connector.cli import publish_inventory
from agentrator_connector.providers import Inventory, Project, Provider, Session

AGENTS = [
    ("laptop-claude-shop", "Claude Code t9", "shop", "laptop", "herdr-app"),
    ("laptop-codex-shop", "Codex t11", "shop", "laptop", "herdr-app"),
    ("laptop-claude-shop-2", "Claude Code t14", "shop", "laptop", "herdr-app"),
    ("laptop-gemini-site", "Gemini CLI t10", "landing-site", "laptop", "herdr-app"),
    ("laptop-agy-site", "Antigravity t12", "landing-site", "laptop", "herdr-app"),
    ("build-box-opencode-api", "OpenCode api", "payments-api", "build-box", "sdk"),
    ("build-box-claude-api", "Claude Code reviewer", "payments-api", "build-box", "sdk"),
    ("build-box-kiro-api", "Kiro t20", "payments-api", "build-box", "herdr-app"),
    ("build-box-hermes-api", "Hermes t21", "payments-api", "build-box", "herdr-app"),
]


async def main(url: str) -> None:
    agents = []
    for aid, name, project, machine, adapter in AGENTS:
        conn = AgentConnector(aid, name=name, project=project, machine=machine, adapter=adapter, nats_url=url, heartbeat_interval=3)

        async def work(ctx, conn=conn):
            for pct in (20, 50, 80):
                await asyncio.sleep(random.uniform(1.5, 3))
                await ctx.progress(random.choice(["Reading files", "Editing code", "Running tests"]), pct)
            return {"summary": "done"}

        async def prompt(ctx):
            return None

        conn.set_handler(CommandType.DISPATCH, work)
        conn.set_handler(CommandType.PROMPT, prompt)
        conn.set_handler(CommandType.JOIN_TEAM, prompt)
        await conn.start()
        agents.append(conn)
    await agents[2].set_state(AgentState.BLOCKED, "Approve Bash: npm install --save stripe")
    await agents[1].set_state(AgentState.WORKING, "Writing tests for cart")
    await agents[3].set_state(AgentState.DONE)

    now = time.time()
    def sess(provider, path, title, ago):
        return Session(provider, f"{provider}-{abs(hash(title)) % 10**8}", path, title, now - ago, "")
    projects = [
        Project("C:\\work\\shop", "shop", ["claude", "codex"], 14, now - 60, [sess("claude", "C:\\work\\shop", "Fix checkout rounding bug", 60), sess("codex", "C:\\work\\shop", "Write tests for cart", 300)]),
        Project("C:\\work\\landing-site", "landing-site", ["antigravity"], 6, now - 900, [sess("antigravity", "C:\\work\\landing-site", "Build the pricing section", 900)]),
        Project("C:\\Users\\me\\notes", "notes", ["gemini", "claude"], 3, now - 86400 * 2, [sess("gemini", "C:\\Users\\me\\notes", "Summarize meeting notes", 86400 * 2)]),
    ]
    inv = Inventory("laptop", "Windows", now, [
        Provider("claude", "Claude Code", True, "claude.exe", None, True, 287),
        Provider("codex", "Codex CLI", True, "codex.exe", None, True, 9),
        Provider("antigravity", "Antigravity", True, "agy.exe", None, True, 64),
        Provider("herdr-app", "Herdr App", True, "hc.exe", None, False, 0),
    ], projects, [])
    nc = await nats.connect(url)
    await publish_inventory(nc, inv)
    print("demo agents running; Ctrl+C to stop")
    try:
        await asyncio.Event().wait()
    finally:
        await nc.drain()
        for a in agents:
            await a.stop()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--nats", default="nats://127.0.0.1:4222")
    asyncio.run(main(p.parse_args().nats))
