import json
import os
from pathlib import Path

from agentrator_connector.providers import ProviderSpec, inventory, scan_claude, scan_codex, scan_opencode


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


def make_fixtures(home: Path, project: str) -> None:
    write_jsonl(
        home / ".claude/projects/-work-shop/abc.jsonl",
        [
            {"type": "user", "isMeta": True, "cwd": project, "sessionId": "abc", "message": {"content": "<command>init</command>"}},
            {"type": "user", "cwd": project, "sessionId": "abc", "message": {"content": [{"type": "text", "text": "Fix the checkout bug"}]}},
        ],
    )
    write_jsonl(
        home / ".codex/sessions/2026/12/17/rollout-2026-12-17T10-00-00-xyz.jsonl",
        [
            {"type": "session_meta", "payload": {"id": "xyz", "cwd": project}},
            {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "<environment_context>...</environment_context>"}]}},
            {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "Write tests for cart"}]}},
        ],
    )
    oc = home / ".local/share/opencode/storage/session/proj1/ses_1.json"
    oc.parent.mkdir(parents=True)
    oc.write_text(json.dumps({"id": "ses_1", "title": "Refactor API", "directory": "/work/other", "time": {"updated": 1_800_000_000_000}}))


def catalog(home: Path) -> tuple[ProviderSpec, ...]:
    return (
        ProviderSpec("claude", "Claude Code", ("claude",), lambda: home / ".claude", scan_claude),
        ProviderSpec("codex", "Codex CLI", ("codex",), lambda: home / ".codex", scan_codex),
        ProviderSpec("opencode", "OpenCode", ("opencode",), lambda: home / ".local/share/opencode", scan_opencode),
        ProviderSpec("aider", "Aider", ("aider",)),
        ProviderSpec("goose", "Goose", ("goose",)),
    )


def test_detects_and_combines_projects_across_providers(tmp_path):
    make_fixtures(tmp_path, "/work/shop")
    installed = {"claude": "/bin/claude", "aider": "/bin/aider"}
    inv = inventory("box", catalog=catalog(tmp_path), which=installed.get)

    by_id = {p.id: p for p in inv.providers}
    assert set(by_id) == {"claude", "codex", "opencode", "aider"}  # goose: no binary, no data
    assert by_id["claude"].installed and by_id["claude"].session_count == 1
    assert not by_id["codex"].installed and by_id["codex"].data_dir  # data only
    assert not by_id["aider"].sessions_supported

    projects = {p.path: p for p in inv.projects}
    shop = projects["/work/shop"]
    assert sorted(shop.providers) == ["claude", "codex"]
    assert shop.session_count == 2
    titles = {s.provider: s.title for s in shop.sessions}
    assert titles == {"claude": "Fix the checkout bug", "codex": "Write tests for cart"}
    assert projects["/work/other"].sessions[0].updated_at == 1_800_000_000
    assert inv.projects[0].path == "/work/other"  # most recent first


def test_titles_can_be_withheld_and_bad_files_are_skipped(tmp_path):
    make_fixtures(tmp_path, "/work/shop")
    (tmp_path / ".claude/projects/-x").mkdir()
    (tmp_path / ".claude/projects/-x/broken.jsonl").write_text("{not json\n\n")
    inv = inventory("box", catalog=catalog(tmp_path), which=lambda _: None, include_titles=False)
    assert all(s.title is None for p in inv.projects for s in p.sessions)
    assert any(s.id == "broken" for s in inv.unassigned_sessions)


def make_agy_db(path: Path, rows: list[tuple]) -> None:
    import sqlite3

    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("""CREATE TABLE IF NOT EXISTS conversation_summaries (conversation_id TEXT, title TEXT, preview TEXT,
        step_count INT, last_modified_time TEXT, workspace_uris TEXT, status TEXT, not_fully_idle INT, killed INT,
        last_user_input_time TEXT, source TEXT, agent_name TEXT, parent_conversation_id TEXT)""")
    con.execute("DELETE FROM conversation_summaries")
    con.executemany("INSERT INTO conversation_summaries VALUES (?,?,?,0,?,?,?,?,0,NULL,NULL,NULL,NULL)", rows)
    con.commit()
    con.close()


def test_antigravity_reads_both_dbs_and_prefers_running(tmp_path):
    from agentrator_connector.providers import scan_antigravity

    import time as _t

    now = _t.strftime("%Y-%m-%dT%H:%M:%SZ", _t.gmtime(_t.time() - 10))
    later = _t.strftime("%Y-%m-%dT%H:%M:%SZ", _t.gmtime())
    shared = tmp_path / ".gemini/antigravity/conversation_summaries.db"
    cli = tmp_path / ".gemini/antigravity-cli/conversation_summaries.db"
    make_agy_db(shared, [
        ("c1", "", "Add login page", now, '["file:///C:/work/shop"]', "CASCADE_RUN_STATUS_IDLE", 0),
        ("c2", "Docs", "", "2026-12-16 09:00:00", "[]", "CASCADE_RUN_STATUS_IDLE", 0),
    ])
    make_agy_db(cli, [("c1", "", "", later, "[]", "CASCADE_RUN_STATUS_RUNNING", 0)])
    sessions = {s.id: s for s in scan_antigravity(tmp_path / ".gemini/antigravity")}
    assert sessions["c1"].state == "working"
    assert sessions["c1"].project_path == "C:\\work\\shop"
    assert sessions["c1"].title == "Add login page"
    assert sessions["c2"].state == "idle" and sessions["c2"].project_path is None


def test_opencode_sqlite_and_codex_index(tmp_path):
    import sqlite3

    from agentrator_connector.providers import scan_codex, scan_opencode

    db = tmp_path / "opencode/opencode.db"
    db.parent.mkdir()
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE session_v2 (id TEXT, directory TEXT, title TEXT, time_updated INT, time_busy INT, time_idle INT)")
    con.execute("INSERT INTO session_v2 VALUES ('s1','/w/api','Fix auth',1800000000000,1800000000500,1800000000000)")
    con.commit()
    con.close()
    (s,) = scan_opencode(tmp_path / "opencode")
    assert (s.project_path, s.title, s.state, s.updated_at) == ("/w/api", "Fix auth", "working", 1_800_000_000)

    write_jsonl(tmp_path / ".codex/sessions/2026/12/17/rollout-x-abc.jsonl", [{"type": "session_meta", "payload": {"id": "abc", "cwd": "/w/shop"}}])
    write_jsonl(tmp_path / ".codex/session_index.jsonl", [{"id": "abc", "thread_name": "Cart tests", "updated_at": "2026-12-17T12:00:00Z"}])
    (c,) = scan_codex(tmp_path / ".codex")
    assert c.title == "Cart tests" and c.project_path == "/w/shop"


def test_antigravity_stale_running_is_idle(tmp_path):
    from agentrator_connector.providers import scan_antigravity

    db = tmp_path / ".gemini/antigravity/conversation_summaries.db"
    make_agy_db(db, [("old", "", "x", "2026-01-01T00:00:00Z", "[]", "CASCADE_RUN_STATUS_RUNNING", 1)])
    (s,) = scan_antigravity(tmp_path / ".gemini/antigravity")
    assert s.state == "idle"


def test_gemini_cli_jsonl_sessions(tmp_path):
    from agentrator_connector.providers import scan_gemini

    slug = tmp_path / ".gemini/tmp/shop"
    (slug / "chats").mkdir(parents=True)
    (slug / ".project_root").write_text("C:\\work\\shop")
    write_jsonl(slug / "chats/session-2026-12-17T16-30-abcd1234.jsonl", [
        {"sessionId": "g-1", "projectHash": "x", "startTime": "2026-12-17T16:30:00Z", "lastUpdated": "2026-12-17T16:30:01Z", "kind": "main"},
        {"id": "m1", "timestamp": "2026-12-17T16:30:02Z", "type": "user", "content": [{"text": "Explain the cart"}]},
        {"id": "m2", "timestamp": "2026-12-17T16:30:05Z", "type": "gemini", "content": "Sure"},
        {"$set": {"lastUpdated": "2026-12-17T16:31:00Z"}},
    ])
    (s,) = scan_gemini(tmp_path / ".gemini/tmp")
    assert (s.id, s.project_path, s.title) == ("g-1", "C:\\work\\shop", "Explain the cart")
    from datetime import datetime, timezone
    assert s.updated_at == datetime(2026, 12, 17, 16, 31, tzinfo=timezone.utc).timestamp()


def test_tool_internal_folders_are_ignored_and_casing_tidied():
    from agentrator_connector.providers import Session, combine

    sessions = [
        Session("claude", "a", "C:\\Users\\me\\.claude-mem\\observer-sessions\\-67", "x", 10, ""),
        Session("gemini", "b", "c:\\users\\me\\shop", "y", 30, ""),
        Session("claude", "c", "C:\\Users\\me\\Shop", "z", 20, ""),
    ]
    projects, _ = combine(sessions)
    assert [(p.path, p.name, p.session_count) for p in projects] == [("C:\\Users\\me\\Shop", "Shop", 2)]


def test_scratch_and_tool_home_folders_are_ignored():
    from agentrator_connector.providers import _ignored

    assert _ignored("C:\\Users\\me\\AppData\\Local\\Claude-Data\\x\\scratch-workspaces\\scratch-2026-12-17-1a935a")
    assert _ignored("C:\\Users\\me\\.t3\\scratch\\abc")
    assert _ignored("C:\\Users\\me\\.claude")
    assert not _ignored("C:\\Projects\\claude-omni-route")
    assert not _ignored("C:\\Projects\\CraftAnything\\InteriorStudio")
