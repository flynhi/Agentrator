"""Command line entry points.

agentrator-connector run     Easiest start: detect providers, publish them to the hub,
                             and bridge herdr agents if herdr is installed.
agentrator-connector detect  Show installed providers and their projects and sessions.
agentrator-connector herdr   Bridge every herdr agent (Herdr App `hc` or herdr TUI) to the hub.
agentrator-connector hook    One-shot state report, for agent hooks (e.g. Claude Code).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import platform
import shutil
import signal
import sys
from typing import Any

import nats

from .protocol import RESCAN_SUBJECT, quiet_nats_error, redact_url, AgentState, Envelope, EventType, events_subject, inventory_subject, make_agent_id
from .providers import Inventory, inventory

DEFAULT_NATS = os.environ.get("AGENTRATOR_NATS_URL", "nats://127.0.0.1:4222")


async def send_hook_state(
    *,
    nats_url: str,
    agent_id: str,
    state: str,
    name: str | None = None,
    project: str | None = None,
    machine: str | None = None,
    message: str | None = None,
    agent_kind: str | None = None,
) -> None:
    """Register (idempotent) and report a state for an agent without a long-lived process.

    Hook agents send no heartbeats, so the hub never marks them offline on its own.
    """
    nc = await nats.connect(nats_url, name=f"agentrator-hook:{agent_id}", error_cb=quiet_nats_error)
    try:
        subject = events_subject(agent_id)
        reg = Envelope(
            type=EventType.REGISTERED,
            agent_id=agent_id,
            payload={
                "name": name or agent_id,
                "project": project,
                "machine": machine or platform.node(),
                "adapter": "hooks",
                "state": state,
                "capabilities": [],
                "heartbeat_interval": None,
                "metadata": {"agent_kind": agent_kind} if agent_kind else {},
            },
        )
        await nc.publish(subject, reg.encode())
        ev = Envelope(
            type=EventType.STATE_CHANGED,
            agent_id=agent_id,
            payload={"state": state, "message": message},
        )
        await nc.publish(subject, ev.encode())
        await nc.flush()
    finally:
        await nc.drain()


def _read_hook_stdin() -> dict[str, Any]:
    if sys.stdin is None or sys.stdin.isatty():
        return {}
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _hook(args: argparse.Namespace) -> int:
    hook_input = _read_hook_stdin() if args.stdin_json else {}
    cwd = hook_input.get("cwd") or os.getcwd()
    project = args.project or os.path.basename(cwd.rstrip("/\\")) or None
    machine = args.machine or platform.node()
    agent_id = args.agent_id or make_agent_id(machine, project or "", args.kind)
    message = args.message or hook_input.get("message")
    try:
        asyncio.run(
            send_hook_state(
                nats_url=args.nats,
                agent_id=agent_id,
                state=args.state,
                name=args.name or f"{args.kind} · {project}" if project else args.name,
                project=project,
                machine=machine,
                message=message,
                agent_kind=args.kind,
            )
        )
    except Exception as exc:  # a hook must never break the agent it runs in
        print(f"agentrator hook: {exc}", file=sys.stderr)
        return 0
    return 0


async def connect_with_retry(url: str, name: str, wait: float = 60.0):
    """Connect to NATS, retrying quietly while the broker starts."""
    deadline = asyncio.get_running_loop().time() + wait
    delay = 0.5
    while True:
        try:
            return await nats.connect(url, name=name, max_reconnect_attempts=-1, connect_timeout=3, error_cb=quiet_nats_error)
        except Exception as exc:
            if asyncio.get_running_loop().time() > deadline:
                raise RuntimeError(f"can't reach NATS at {redact_url(url)}: {exc}") from None
            logging.info("waiting for NATS at %s ...", redact_url(url))
            await asyncio.sleep(delay)
            delay = min(delay * 2, 5)


async def publish_inventory(nc, inv: Inventory, launchable: list[dict] | None = None) -> None:
    data = inv.to_dict()
    if launchable is not None:
        from .terminals import load_accounts

        data["launchable"] = launchable  # agent tools this machine can start in its own terminals
        data["accounts"] = load_accounts()
    await nc.publish(inventory_subject(make_agent_id(inv.machine)), json.dumps(data).encode())
    await nc.flush()


def _print_inventory(inv: Inventory) -> None:
    from datetime import datetime

    def when(ts: float) -> str:
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")

    print(f"Machine: {inv.machine} ({inv.os})\n")
    if not inv.providers:
        print("No agent providers found on PATH or in their usual folders.")
        return
    print("Providers")
    for p in inv.providers:
        status = "installed" if p.installed else "data only"
        sessions = f"{p.session_count} sessions" if p.sessions_supported else "sessions not read yet"
        print(f"  {p.name:<20} {status:<10} {sessions:<22} {p.executable or p.data_dir or ''}")
    print(f"\nProjects ({len(inv.projects)})")
    for proj in inv.projects:
        print(f"  {proj.name:<28} {', '.join(proj.providers):<22} {proj.session_count:>4} sessions  last {when(proj.last_active)}  {proj.path}")
        for s in proj.sessions[:3]:
            print(f"      - [{s.provider}] {when(s.updated_at)}  {s.title or s.id}")
    if inv.unassigned_sessions:
        print(f"\n{len(inv.unassigned_sessions)} sessions without a known project folder (e.g. Gemini CLI)")


def _detect(args: argparse.Namespace) -> int:
    inv = inventory(args.machine, include_titles=not args.no_titles)
    if args.json:
        print(json.dumps(inv.to_dict(), indent=2))
    else:
        _print_inventory(inv)
    if args.publish:

        async def pub() -> None:
            nc = await nats.connect(args.nats, error_cb=quiet_nats_error)
            try:
                await publish_inventory(nc, inv)
            finally:
                await nc.drain()

        asyncio.run(pub())
        print(f"\nPublished to hub via {redact_url(args.nats)}", file=sys.stderr)
    return 0


def _run(args: argparse.Namespace) -> int:
    """Detect, publish on an interval, and bridge herdr when present."""
    from .herdr import HerdrBridge, find_backend

    machine = args.machine or platform.node()

    async def main() -> None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop.set)
            except NotImplementedError:  # Windows
                pass
        nc = await connect_with_retry(args.nats, f"agentrator-run:{machine}")
        host = None
        launchable = None
        if args.terminals_service and not args.no_terminals:
            from .terminals import installed_providers

            launchable = installed_providers()  # the terminal service starts them
        elif not args.no_terminals:
            from .terminals import TerminalHost, installed_providers

            host = TerminalHost(nc, machine)
            await host.start()
            launchable = installed_providers()
            logging.info("can start agents here: %s", ", ".join(p["name"] for p in launchable) or "none")
        inv = await asyncio.to_thread(inventory, machine, include_titles=not args.no_titles)
        await publish_inventory(nc, inv, launchable)
        names = ", ".join(p.name for p in inv.providers) or "none"
        logging.info("found providers: %s; %d projects", names, len(inv.projects))
        bridge_task = None
        backend = None if args.no_herdr else find_backend(args.hc_bin, args.herdr_bin)
        if backend is not None:
            bridge = HerdrBridge(backend, nats_url=args.nats, machine=machine)
            bridge_task = asyncio.create_task(bridge.run())
            logging.info("bridging %s agents via %s", backend.name, backend.bin)
        else:
            logging.info("herdr not found: agents report through hooks or the SDK")
        from .watchers import SessionStateWatcher

        def tracked_by_herdr(provider: str) -> bool:
            # Herdr's live status is better than the session store; avoid showing twice.
            if bridge_task is None:
                return False
            return any(provider in (t.agent.kind or "") for t in bridge.agents.values())

        watcher = SessionStateWatcher(nc, machine, skip_provider=tracked_by_herdr)
        watcher_task = asyncio.create_task(watcher.run())
        rescan_now = asyncio.Event()

        async def on_rescan(_msg) -> None:
            rescan_now.set()

        await nc.subscribe(RESCAN_SUBJECT, cb=on_rescan)
        try:
            while not stop.is_set():
                waiter = asyncio.create_task(rescan_now.wait())
                stopper = asyncio.create_task(stop.wait())
                await asyncio.wait({waiter, stopper}, timeout=args.rescan_interval, return_when=asyncio.FIRST_COMPLETED)
                waiter.cancel()
                stopper.cancel()
                if stop.is_set():
                    break
                if rescan_now.is_set():
                    logging.info("hub asked for a rescan")
                rescan_now.clear()
                inv = await asyncio.to_thread(inventory, machine, include_titles=not args.no_titles)
                if launchable is not None:
                    from .terminals import installed_providers

                    launchable = installed_providers()
                await publish_inventory(nc, inv, launchable)
        finally:
            if host is not None:
                await host.stop()
            watcher.stop()
            await watcher_task
            if bridge_task:
                bridge.stop()
                await bridge_task
            await nc.drain()

    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    return 0


def _terminals(args: argparse.Namespace) -> int:
    from .terminals import control_subject, serve_terminals

    machine = args.machine or platform.node()
    if args.status:
        from .terminals import code_version, ping_service, service_maybe_running

        async def status() -> int:
            out = {"running": False, "agents": 0, "version": None, "current": code_version()}
            try:
                nc = await nats.connect(args.nats, connect_timeout=3, max_reconnect_attempts=0, error_cb=quiet_nats_error)
            except Exception:
                print(json.dumps(out))
                return 0
            try:
                reply = await ping_service(nc, control_subject(make_agent_id(machine)), wait=7.0 if service_maybe_running(machine) else 0.0)
                if reply:
                    out.update(running=True, agents=reply.get("agents", 0), version=reply.get("version"))
            finally:
                await nc.drain()
            print(json.dumps(out))
            return 0

        return asyncio.run(status())
    if args.stop:
        async def stop_it() -> int:
            nc = await nats.connect(args.nats, connect_timeout=3, max_reconnect_attempts=0, error_cb=quiet_nats_error)
            try:
                reply = await nc.request(control_subject(make_agent_id(machine)), b'{"op":"stop"}', timeout=3)
                print(f"stopping terminal service: {reply.data.decode()}")
                return 0
            except Exception:
                print("no terminal service is running here")
                return 1
            finally:
                await nc.drain()

        return asyncio.run(stop_it())

    async def main() -> int:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop.set)
            except NotImplementedError:  # Windows
                pass
        return await serve_terminals(args.nats, machine, stop)

    try:
        return asyncio.run(main())
    except KeyboardInterrupt:
        return 0


def _herdr(args: argparse.Namespace) -> int:
    from .herdr import HcBackend, HerdrBridge, HerdrTuiBackend, find_backend

    if args.backend == "hc":
        backend = HcBackend(args.hc_bin, args.herdr_machine)
    elif args.backend == "herdr":
        backend = HerdrTuiBackend(args.herdr_bin, args.herdr_machine)
    else:
        backend = find_backend(args.hc_bin, args.herdr_bin)
        if backend is None:
            print("Neither hc (Herdr App) nor herdr found on PATH", file=sys.stderr)
            return 1
        backend.machine = args.herdr_machine
    bridge = HerdrBridge(backend, nats_url=args.nats, machine=args.machine, poll_interval=args.poll_interval)

    async def main() -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, bridge.stop)
            except NotImplementedError:  # Windows
                pass
        await bridge.run()

    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agentrator-connector")
    parser.add_argument("--nats", default=DEFAULT_NATS, help="NATS URL (env AGENTRATOR_NATS_URL)")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="detect providers, publish them, and bridge herdr (recommended)")
    r.add_argument("--machine", help="machine label shown in the hub (default: hostname)")
    r.add_argument("--rescan-interval", type=float, default=300.0, help="seconds between provider rescans")
    r.add_argument("--herdr-bin", default=os.environ.get("HERDR_BIN_PATH", "herdr"))
    r.add_argument("--hc-bin", default="hc", help="Herdr App core CLI")
    r.add_argument("--no-herdr", action="store_true", help="don't bridge herdr agents")
    r.add_argument("--no-titles", action="store_true", help="don't send session titles (first prompt) to the hub")
    r.add_argument("--no-terminals", action="store_true", help="don't let the hub start agents in terminals on this machine")
    r.add_argument(
        "--terminals-service", action="store_true",
        help="agents' terminals are run by `agentrator-connector terminals` (survives restarts), not by this process",
    )
    r.set_defaults(func=_run)

    t = sub.add_parser("terminals", help="run agents' terminals as a long-lived service (used by the Desktop App)")
    t.add_argument("--machine", help="machine label shown in the hub (default: hostname)")
    t.add_argument("--stop", action="store_true", help="end the running service and every agent in it")
    t.add_argument("--status", action="store_true", help="print JSON: running, agents, version, and this code's version")
    t.set_defaults(func=_terminals)

    d = sub.add_parser("detect", help="list installed providers and their projects and sessions")
    d.add_argument("--machine")
    d.add_argument("--json", action="store_true")
    d.add_argument("--publish", action="store_true", help="also send the result to the hub")
    d.add_argument("--no-titles", action="store_true")
    d.set_defaults(func=_detect)

    h = sub.add_parser("herdr", help="bridge Herdr App (hc) or herdr TUI agents on this machine")
    h.add_argument("--machine", help="machine label shown in the hub (default: hostname)")
    h.add_argument("--backend", choices=["auto", "hc", "herdr"], default="auto", help="hc = Herdr App, herdr = TUI")
    h.add_argument("--herdr-bin", default=os.environ.get("HERDR_BIN_PATH", "herdr"))
    h.add_argument("--hc-bin", default="hc")
    h.add_argument("--herdr-machine", help="herdr/hc machine to route to")
    h.add_argument("--poll-interval", type=float, default=2.0)
    h.set_defaults(func=_herdr)

    k = sub.add_parser("hook", help="report one state change from an agent hook")
    k.add_argument("--state", required=True, choices=[s.value for s in AgentState if s != AgentState.OFFLINE])
    k.add_argument("--agent-id")
    k.add_argument("--name")
    k.add_argument("--project", help="default: basename of the hook's cwd")
    k.add_argument("--machine")
    k.add_argument("--kind", default="claude", help="agent kind, used in the default id")
    k.add_argument("--message")
    k.add_argument("--stdin-json", action="store_true", help="read hook JSON (cwd, message) from stdin")
    k.set_defaults(func=_hook)

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
