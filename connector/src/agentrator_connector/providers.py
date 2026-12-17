"""Auto-detect agent providers installed on this machine and list their sessions.

Detection looks for each provider's executable on PATH and for its data folder.
For providers whose on-disk session format we can read, it lists sessions
(id, project folder, title, last update) without starting the agent. Results
from every provider are combined into one list of projects.

Session formats are undocumented and change between versions, so every
scanner is defensive: a file it can't parse is skipped, never fatal.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import time
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

HOME = Path.home()
MAX_SESSIONS_PER_PROVIDER = 500
HEAD_LINES = 60  # lines read from the top of a transcript to find cwd and title
TITLE_LEN = 120


@dataclass
class Session:
    provider: str
    id: str
    project_path: str | None
    title: str | None
    updated_at: float
    file: str


@dataclass
class Provider:
    id: str
    name: str
    installed: bool
    executable: str | None
    data_dir: str | None
    sessions_supported: bool
    session_count: int = 0


@dataclass
class Project:
    path: str
    name: str
    providers: list[str] = field(default_factory=list)
    session_count: int = 0
    last_active: float = 0.0
    sessions: list[Session] = field(default_factory=list)


@dataclass
class Inventory:
    machine: str
    os: str
    scanned_at: float
    providers: list[Provider]
    projects: list[Project]
    unassigned_sessions: list[Session]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _env_path(var: str, default: Path) -> Path:
    v = os.environ.get(var)
    return Path(v).expanduser() if v else default


def _head_json_lines(path: Path, limit: int = HEAD_LINES) -> Iterator[dict[str, Any]]:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as f:
            for i, line in enumerate(f):
                if i >= limit:
                    break
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(obj, dict):
                    yield obj
    except OSError:
        return


def _text_of(content: Any) -> str | None:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        for part in content:
            if isinstance(part, dict):
                t = part.get("text") or part.get("input_text")
                if isinstance(t, str):
                    return t
            elif isinstance(part, str):
                return part
    return None


def _title(text: str | None) -> str | None:
    if not text:
        return None
    text = " ".join(text.split())
    if not text or text.startswith("<"):  # injected context blocks, not the user's words
        return None
    return text[:TITLE_LEN]


def _newest(files: Iterator[Path], limit: int = MAX_SESSIONS_PER_PROVIDER) -> list[tuple[Path, float]]:
    out = []
    for p in files:
        try:
            out.append((p, p.stat().st_mtime))
        except OSError:
            continue
    out.sort(key=lambda x: x[1], reverse=True)
    return out[:limit]


def normalize_project_path(p: str) -> str:
    p = p.strip().rstrip("/\\") or p
    if platform.system() == "Windows" or (len(p) > 1 and p[1] == ":"):
        p = p.replace("/", "\\").lower()
    return p


# ---------------------------------------------------------------------------
# session scanners
# ---------------------------------------------------------------------------


def scan_claude(data_dir: Path) -> list[Session]:
    """Claude Code: <data>/projects/<encoded-cwd>/<session-id>.jsonl"""
    root = data_dir / "projects"
    if not root.is_dir():
        return []
    sessions = []
    for path, mtime in _newest(root.glob("*/*.jsonl")):
        cwd = title = None
        sid = path.stem
        for obj in _head_json_lines(path):
            cwd = cwd or obj.get("cwd")
            sid = obj.get("sessionId") or sid
            if title is None and obj.get("type") == "user" and not obj.get("isMeta"):
                msg = obj.get("message") or {}
                title = _title(_text_of(msg.get("content")))
            if obj.get("type") == "summary" and obj.get("summary"):
                title = _title(obj["summary"]) or title
            if cwd and title:
                break
        sessions.append(Session("claude", sid, cwd, title, mtime, str(path)))
    return sessions


def scan_codex(data_dir: Path) -> list[Session]:
    """Codex CLI: <data>/sessions/YYYY/MM/DD/rollout-*.jsonl"""
    root = data_dir / "sessions"
    if not root.is_dir():
        return []
    sessions = []
    for path, mtime in _newest(root.rglob("rollout-*.jsonl")):
        cwd = title = None
        sid = path.stem.removeprefix("rollout-")
        for obj in _head_json_lines(path):
            payload = obj.get("payload") if isinstance(obj.get("payload"), dict) else obj
            if obj.get("type") == "session_meta" or "instructions" in obj:
                sid = payload.get("id") or sid
                cwd = cwd or payload.get("cwd")
            if obj.get("type") == "turn_context":
                cwd = cwd or payload.get("cwd")
            if title is None and payload.get("type") == "message" and payload.get("role") == "user":
                title = _title(_text_of(payload.get("content")))
            if title is None and payload.get("type") == "user_message":
                title = _title(payload.get("message"))
            if cwd and title:
                break
        sessions.append(Session("codex", sid, cwd, title, mtime, str(path)))
    return sessions


def scan_opencode(data_dir: Path) -> list[Session]:
    """OpenCode: <data>/storage/session/<project-id>/<session-id>.json"""
    root = data_dir / "storage" / "session"
    if not root.is_dir():
        return []
    sessions = []
    for path, mtime in _newest(root.rglob("*.json")):
        try:
            obj = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(obj, dict) or "id" not in obj:
            continue
        updated = (obj.get("time") or {}).get("updated")
        ts = updated / 1000 if isinstance(updated, (int, float)) and updated > 1e11 else mtime
        sessions.append(Session("opencode", str(obj["id"]), obj.get("directory"), _title(obj.get("title")), ts, str(path)))
    return sessions


def scan_gemini(data_dir: Path) -> list[Session]:
    """Gemini CLI: <data>/tmp/<project-hash>/chats/session-*.json (project path not stored)."""
    root = data_dir / "tmp"
    if not root.is_dir():
        return []
    sessions = []
    for path, mtime in _newest(root.glob("*/chats/*.json")):
        title = None
        try:
            obj = json.loads(path.read_text(encoding="utf-8", errors="replace"))
            for m in obj.get("messages", [])[:20]:
                if m.get("type") == "user":
                    title = _title(_text_of(m.get("content")))
                    break
            sid = obj.get("sessionId") or path.stem
        except (OSError, json.JSONDecodeError, AttributeError):
            sid = path.stem
        sessions.append(Session("gemini", sid, None, title, mtime, str(path)))
    return sessions


# ---------------------------------------------------------------------------
# provider catalog
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ProviderSpec:
    id: str
    name: str
    executables: tuple[str, ...]
    data_dir: Callable[[], Path] | None = None
    scanner: Callable[[Path], list[Session]] | None = None


CATALOG: tuple[ProviderSpec, ...] = (
    ProviderSpec("claude", "Claude Code", ("claude",), lambda: _env_path("CLAUDE_CONFIG_DIR", HOME / ".claude"), scan_claude),
    ProviderSpec("codex", "Codex CLI", ("codex",), lambda: _env_path("CODEX_HOME", HOME / ".codex"), scan_codex),
    ProviderSpec("opencode", "OpenCode", ("opencode",), lambda: _env_path("XDG_DATA_HOME", HOME / ".local" / "share") / "opencode", scan_opencode),
    ProviderSpec("gemini", "Gemini CLI", ("gemini",), lambda: HOME / ".gemini", scan_gemini),
    ProviderSpec("cursor", "Cursor Agent", ("cursor-agent",), lambda: HOME / ".cursor"),
    ProviderSpec("copilot", "GitHub Copilot CLI", ("copilot",), lambda: HOME / ".copilot"),
    ProviderSpec("qwen", "Qwen Code", ("qwen",), lambda: HOME / ".qwen"),
    ProviderSpec("kimi", "Kimi Code", ("kimi",), lambda: HOME / ".kimi"),
    ProviderSpec("grok", "Grok Build", ("grok",), lambda: HOME / ".grok"),
    ProviderSpec("goose", "Goose", ("goose",), lambda: HOME / ".config" / "goose"),
    ProviderSpec("aider", "Aider", ("aider",)),
    ProviderSpec("amp", "Amp", ("amp",), lambda: HOME / ".config" / "amp"),
    ProviderSpec("droid", "Droid", ("droid",), lambda: HOME / ".factory"),
    ProviderSpec("devin", "Devin CLI", ("devin",)),
    ProviderSpec("pi", "Pi", ("pi",), lambda: _env_path("PI_CODING_AGENT_DIR", HOME / ".pi" / "agent")),
    ProviderSpec("kiro", "Kiro CLI", ("kiro-cli", "kiro"), lambda: HOME / ".kiro"),
    # Runtimes and control planes that host the agents above.
    ProviderSpec("herdr-app", "Herdr App", ("hc", "herdr-app")),
    ProviderSpec("herdr", "herdr (TUI)", ("herdr",)),
    ProviderSpec("t3", "T3 Code", ("t3",), lambda: HOME / ".t3"),
    ProviderSpec("omnigent", "Omnigent", ("omnigent",)),
)


def detect(
    catalog: tuple[ProviderSpec, ...] = CATALOG,
    *,
    which: Callable[[str], str | None] = shutil.which,
    include_sessions: bool = True,
) -> tuple[list[Provider], list[Session]]:
    providers: list[Provider] = []
    sessions: list[Session] = []
    for spec in catalog:
        exe = next((p for p in (which(e) for e in spec.executables) if p), None)
        ddir = spec.data_dir() if spec.data_dir else None
        has_data = bool(ddir and ddir.is_dir())
        if not exe and not has_data:
            continue
        found: list[Session] = []
        if include_sessions and spec.scanner and ddir and has_data:
            try:
                found = spec.scanner(ddir)
            except Exception:  # a broken scanner must not hide other providers
                found = []
        providers.append(
            Provider(
                id=spec.id,
                name=spec.name,
                installed=bool(exe),
                executable=exe,
                data_dir=str(ddir) if has_data else None,
                sessions_supported=spec.scanner is not None,
                session_count=len(found),
            )
        )
        sessions.extend(found)
    return providers, sessions


def combine(sessions: list[Session], *, sessions_per_project: int = 50) -> tuple[list[Project], list[Session]]:
    projects: dict[str, Project] = {}
    unassigned: list[Session] = []
    for s in sorted(sessions, key=lambda s: s.updated_at, reverse=True):
        if not s.project_path:
            unassigned.append(s)
            continue
        key = normalize_project_path(s.project_path)
        p = projects.get(key)
        if p is None:
            name = Path(s.project_path.replace("\\", "/")).name or s.project_path
            p = projects[key] = Project(path=s.project_path, name=name)
        if s.provider not in p.providers:
            p.providers.append(s.provider)
        p.session_count += 1
        p.last_active = max(p.last_active, s.updated_at)
        if len(p.sessions) < sessions_per_project:
            p.sessions.append(s)
    ordered = sorted(projects.values(), key=lambda p: p.last_active, reverse=True)
    return ordered, unassigned


def inventory(
    machine: str | None = None,
    *,
    catalog: tuple[ProviderSpec, ...] = CATALOG,
    which: Callable[[str], str | None] = shutil.which,
    include_titles: bool = True,
) -> Inventory:
    providers, sessions = detect(catalog, which=which)
    if not include_titles:
        for s in sessions:
            s.title = None
    projects, unassigned = combine(sessions)
    return Inventory(
        machine=machine or platform.node(),
        os=platform.system(),
        scanned_at=time.time(),
        providers=providers,
        projects=projects,
        unassigned_sessions=unassigned[:200],
    )
