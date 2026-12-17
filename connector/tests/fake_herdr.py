#!/usr/bin/env python3
"""Stand-in for the herdr CLI. State lives in $FAKE_HERDR_STATE (JSON)."""
import json, os, sys

path = os.environ["FAKE_HERDR_STATE"]
state = json.load(open(path))
args = sys.argv[1:]
if args[:2] == ["agent", "list"]:
    print(json.dumps({"id": "1", "result": {"type": "agent_list", "agents": state["agents"]}}))
elif args[:2] == ["agent", "prompt"]:
    target, text = args[2], args[3]
    for a in state["agents"]:
        if target in (a.get("name"), a["pane_id"]):
            a["agent_status"] = "working"
            state.setdefault("prompts", []).append([target, text])
            break
    else:
        print(json.dumps({"id": "1", "error": {"code": "agent_not_found", "message": "no such agent"}}))
        sys.exit(1)
    json.dump(state, open(path, "w"))
    print(json.dumps({"id": "1", "result": {"type": "agent_prompted"}}))
elif args[:2] == ["agent", "send-keys"]:
    state.setdefault("keys", []).append(args[2:])
    json.dump(state, open(path, "w"))
    print(json.dumps({"id": "1", "result": {"type": "ok"}}))
else:
    sys.exit(2)
