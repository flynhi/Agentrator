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
