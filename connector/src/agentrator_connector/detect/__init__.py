"""Agent state from a terminal screen, using herdr's detection manifests.

Python port of herdr's manifest engine (src/detect/manifest.rs, Apache-2.0,
https://github.com/herdrdev/herdr). Each manifest lists rules; a rule names a
region of the screen (or the OSC title / progress), a gate of contains / regex /
line_regex / all / any / not matchers, a state and a priority. The highest
priority matching rule wins; a known agent with no match is idle.
"""

from __future__ import annotations

import re
import tomllib

import regex  # supports Rust-style \p{Alphabetic} classes
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

MANIFEST_DIR = Path(__file__).parent / "manifests"


@dataclass
class Gate:
    contains: list[str] = field(default_factory=list)  # lowercased
    regex: list[regex.Pattern] = field(default_factory=list)
    line_regex: list[regex.Pattern] = field(default_factory=list)
    all: list["Gate"] = field(default_factory=list)
    any: list["Gate"] = field(default_factory=list)
    not_: list["Gate"] = field(default_factory=list)

    def matches(self, text: str, lower: str) -> bool:
        if not all(n in lower for n in self.contains):
            return False
        if not all(r.search(text) for r in self.regex):
            return False
        if self.line_regex:
            lines = text.splitlines()
            if not all(any(r.search(line) for line in lines) for r in self.line_regex):
                return False
        if not all(g.matches(text, lower) for g in self.all):
            return False
        if self.any and not any(g.matches(text, lower) for g in self.any):
            return False
        if any(g.matches(text, lower) for g in self.not_):
            return False
        return True


@dataclass
class Rule:
    id: str
    state: str  # idle | working | blocked | unknown
    priority: int
    region: str
    gate: Gate
    skip_state_update: bool = False


@dataclass
class Manifest:
    id: str
    aliases: list[str]
    rules: list[Rule]


@dataclass
class Detection:
    state: str  # idle | working | blocked | unknown
    rule: str | None
    skip_state_update: bool = False


_HEX = re.compile(r"\\[xu]\{([0-9A-Fa-f]+)\}")


def _py_regex(pattern: str) -> regex.Pattern:
    """Rust regex -> Python `regex`: \\x{2800} and \\u{fe0e} escapes, \\z end anchor."""

    def repl(m: re.Match) -> str:
        cp = int(m.group(1), 16)
        return f"\\u{cp:04x}" if cp <= 0xFFFF else f"\\U{cp:08x}"

    return regex.compile(_HEX.sub(repl, pattern).replace("\\z", "\\Z"))


def _gate(d: dict) -> Gate:
    return Gate(
        contains=[c.lower() for c in d.get("contains", [])],
        regex=[_py_regex(p) for p in d.get("regex", [])],
        line_regex=[_py_regex(p) for p in d.get("line_regex", [])],
        all=[_gate(g) for g in d.get("all", [])],
        any=[_gate(g) for g in d.get("any", [])],
        not_=[_gate(g) for g in d.get("not", [])],
    )


def _load(path: Path) -> Manifest:
    d = tomllib.loads(path.read_text(encoding="utf-8"))
    rules = [
        Rule(
            id=r["id"],
            state=r.get("state", "unknown"),
            priority=int(r.get("priority", 0)),
            region=r.get("region", "whole_recent"),
            gate=_gate(r),
            skip_state_update=bool(r.get("skip_state_update", False)),
        )
        for r in d.get("rules", [])
    ]
    return Manifest(id=d["id"], aliases=[a.lower() for a in d.get("aliases", [])], rules=rules)


@lru_cache(maxsize=1)
def manifests() -> dict[str, Manifest]:
    """Every manifest, keyed by id and by each alias."""
    out: dict[str, Manifest] = {}
    for path in sorted(MANIFEST_DIR.glob("*.toml")):
        m = _load(path)
        for key in (m.id, *m.aliases):
            out[key.lower()] = m
    return out


# Agentrator provider ids that differ from herdr's manifest ids.
_PROVIDER_TO_MANIFEST = {"antigravity": "agy", "kiro": "kiro", "copilot": "copilot", "claude": "claude", "gemini": "gemini"}


def manifest_for(provider: str | None) -> Manifest | None:
    if not provider:
        return None
    key = provider.lower()
    return manifests().get(_PROVIDER_TO_MANIFEST.get(key, key))


def detect(provider: str | None, screen: str, osc_title: str = "", osc_progress: str = "") -> Detection:
    m = manifest_for(provider)
    if m is None:
        return Detection("unknown", None)
    best: Rule | None = None
    lowered: dict[str, tuple[str, str]] = {}
    for rule in m.rules:
        if rule.region not in lowered:
            text = region(rule.region, screen, osc_title, osc_progress)
            lowered[rule.region] = (text, text.lower())
        text, lower = lowered[rule.region]
        if rule.gate.matches(text, lower) and (best is None or rule.priority > best.priority):
            best = rule
    if best is None:
        return Detection("idle", None)  # known agent, nothing matched: at its prompt
    return Detection(best.state, best.id, best.skip_state_update)


# ---- regions (same definitions as herdr) ------------------------------------------


def region(spec: str, screen: str, osc_title: str = "", osc_progress: str = "") -> str:
    spec = spec.strip()
    if spec == "osc_title":
        return osc_title
    if spec == "osc_progress":
        return osc_progress
    lines = screen.split("\n")
    if spec == "whole_recent":
        return screen
    if spec == "after_last_prompt_marker":
        idx = _rindex(lines, _codex_prompt_line)
        return screen if idx is None else "\n".join(lines[idx + 1 :])
    if spec == "before_current_prompt_marker":
        idx = _current_codex_prompt(lines)
        return screen if idx is None else "\n".join(lines[:idx]) + ("\n" if idx else "")
    if spec == "whole_recent_without_current_prompt_marker":
        return "" if _current_codex_prompt(lines) is not None else screen
    if spec in ("current_prompt_block_marker", "after_current_prompt_block_marker"):
        p = _current_codex_prompt(lines)
        if p is None:
            return ""
        b = _rindex(lines[:p], _codex_block_marker_line)
        if b is None:
            return ""
        return lines[b] if spec == "current_prompt_block_marker" else "\n".join(lines[b:])
    if spec in ("prompt_box_body", "above_prompt_box", "last_non_empty_above_prompt_box"):
        top = _prompt_box_top(lines)
        if spec == "prompt_box_body":
            if top is None:
                return ""
            rest = lines[top + 1 :]
            end = next((i for i, line in enumerate(rest) if _is_rule(line)), len(rest))
            return "\n".join(rest[:end]) + ("\n" if end else "")
        above = screen if top is None else "\n".join(lines[:top]) + ("\n" if top else "")
        if spec == "above_prompt_box":
            return above
        return next((line for line in reversed(above.split("\n")) if line.strip()), "")
    if spec == "after_last_horizontal_rule":
        idx = _rindex(lines, _is_rule)
        return screen if idx is None else "\n".join(lines[idx + 1 :])
    m = re.fullmatch(r"(bottom_lines|bottom_non_empty_lines|top_non_empty_lines)\((\d+)\)", spec)
    if m:
        kind, n = m.group(1), int(m.group(2))
        if kind == "bottom_lines":
            return "\n".join(lines[max(0, len(lines) - n) :])
        non_empty = [i for i, line in enumerate(lines) if line.strip()]
        if not non_empty:
            return ""
        if kind == "bottom_non_empty_lines":
            return "\n".join(lines[non_empty[-n:][0] :]) if n else ""
        if n == 0:
            return ""
        end = non_empty[:n][-1]
        return "\n".join(lines[: end + 1]) + "\n"
    return ""


def _rindex(lines: list[str], pred) -> int | None:
    for i in range(len(lines) - 1, -1, -1):
        if pred(lines[i]):
            return i
    return None


def _codex_prompt_line(line: str) -> bool:
    return line == "›" or line.startswith("› ")


def _codex_block_marker_line(line: str) -> bool:
    return line[:1] in ("•", "■", "✗", "✓")


def _current_codex_prompt(lines: list[str]) -> int | None:
    p = _rindex(lines, _codex_prompt_line)
    if p is None or any(_codex_block_marker_line(line) for line in lines[p + 1 :]):
        return None
    return p


def _is_rule(line: str) -> bool:
    t = line.strip()
    if not t:
        return False
    n = len(t) - len(t.lstrip("─"))
    if n == 0:
        return False
    return not t[n:].strip() or n >= 3


def _prompt_box_top(lines: list[str]) -> int | None:
    seen = 0
    for i in range(len(lines) - 1, -1, -1):
        if _is_rule(lines[i]):
            seen += 1
            if seen == 2:
                return i
    return None
