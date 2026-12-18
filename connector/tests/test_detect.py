"""Screen-based state detection (rules ported from herdr's manifests)."""

from agentrator_connector.detect import detect, manifests


def test_all_manifests_load():
    ids = set(manifests())
    for tool in ("claude", "codex", "gemini", "agy", "opencode", "copilot", "kiro", "hermes"):
        assert tool in ids, tool


def test_claude_states():
    assert detect("claude", "> \n? for shortcuts").state == "idle"
    assert detect("claude", "✻ Thinking… (3s · esc to interrupt)\n> \n").state == "working"
    assert detect("claude", "Do you want to proceed?\n❯ 1. Yes\nEnter to confirm · Esc to cancel").state == "blocked"


def test_antigravity_alias_and_unknown_tool():
    screen = "Run command?\n  Navigate · tab Amend · enter Accept · esc to cancel"
    assert detect("antigravity", screen).state == "blocked"
    assert detect("not-an-agent", "anything").state == "unknown"
