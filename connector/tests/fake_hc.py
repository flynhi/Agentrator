#!/usr/bin/env python3
"""Stand-in for Herdr App's `hc` CLI. State lives in $FAKE_HC_STATE (JSON)."""
import json, os, sys

path = os.environ["FAKE_HC_STATE"]
state = json.load(open(path))
args = sys.argv[1:]


def find(addr):
    for t in state["terminals"]:
        if addr in (t["address"], t.get("name")):
            return t
    print(json.dumps({"error": {"kind": "not_found", "message": f'no terminal "{addr}"', "hint": "see `hc ls --all`"}}), file=sys.stderr)
    sys.exit(3)


def save():
    json.dump(state, open(path, "w"))


if args[:1] == ["ls"]:
    # like real hc: ls gives a summary without status/foreground
    # like real hc: status flattened to its state word, agent becomes the reporting app
    out = []
    for t in state["terminals"]:
        row = {k: t[k] for k in ("address", "agent", "cwd", "state", "turn") if k in t}
        if t.get("status"):
            row["status"] = t["status"]["state"]
            row["agent"] = t["status"].get("app") or row.get("agent")
        out.append(row)
    print(json.dumps({"hidden_finished": 0, "terminals": out}))
elif args[:1] == ["get"]:
    print(json.dumps(find(args[1])))
elif args[:1] == ["send"]:
    t = find(args[1])
    state.setdefault("sent", []).append([t["address"], args[2]])
    save()
    print(json.dumps({"turn": t["turn"], "status": t.get("status"), "started": True}))
elif args[:1] == ["interrupt"]:
    t = find(args[1])
    state.setdefault("interrupted", []).append(t["address"])
    save()
    print(json.dumps({"outcome": "stopped", "key": "esc"}))
else:
    sys.exit(2)
