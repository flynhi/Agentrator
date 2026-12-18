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
import sqlite3
import time
from datetime import datetime, timezone
from urllib.parse import unquote, urlparse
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
    state: str | None = None  # live state when the provider stores one (working / idle)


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


def _read_sqlite(path: Path, sql: str) -> list[dict[str, Any]]:
    """Read-only query that tolerates a database another program has open (WAL)."""
    if not path.is_file():
        return []
    uri = path.resolve().as_uri() + "?mode=ro"
    try:
        con = sqlite3.connect(uri, uri=True, timeout=2)
    except sqlite3.Error:
        return []
    try:
        con.row_factory = sqlite3.Row
        return [dict(r) for r in con.execute(sql).fetchall()]
    except sqlite3.Error:
        return []
    finally:
        con.close()


def _parse_time(v: Any, fallback: float) -> float:
    if isinstance(v, (int, float)) and v > 0:
        return v / 1000 if v > 1e11 else float(v)
    if isinstance(v, str) and v:
        try:
            dt = datetime.fromisoformat(v.replace("Z", "+00:00").replace(" ", "T", 1))
        except ValueError:
            return fallback
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    return fallback


def file_uri_to_path(uri: str) -> str:
    if not uri.startswith("file:"):
        return uri
    path = unquote(urlparse(uri).path)
    if len(path) > 2 and path[0] == "/" and path[2] == ":":  # /C:/work -> C:\work
        path = path[1:].replace("/", "\\")
    return path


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
    index: dict[str, dict[str, Any]] = {}
    for obj in _head_json_lines(data_dir / "session_index.jsonl", limit=100_000):
        if obj.get("id"):
            index[str(obj["id"])] = obj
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
        meta = index.get(sid) or {}
        title = _title(meta.get("thread_name")) or title
        sessions.append(Session("codex", sid, cwd, title, _parse_time(meta.get("updated_at"), mtime), str(path)))
    return sessions


def scan_opencode(data_dir: Path) -> list[Session]:
    """OpenCode: SQLite <data>/opencode.db (table session_v2), or older JSON files
    <data>/storage/session/<project-id>/<session-id>.json"""
    sessions: list[Session] = []
    db = data_dir / "opencode.db"
    for r in _read_sqlite(db, f"SELECT * FROM session_v2 ORDER BY time_updated DESC LIMIT {MAX_SESSIONS_PER_PROVIDER}"):
        busy, idle = r.get("time_busy"), r.get("time_idle")
        state = None
        if isinstance(busy, (int, float)) and busy and (not isinstance(idle, (int, float)) or busy > idle):
            state = "working"
        elif idle:
            state = "idle"
        sessions.append(
            Session("opencode", str(r.get("id")), r.get("directory"), _title(r.get("title")),
                    _parse_time(r.get("time_updated"), 0.0), str(db), state)
        )
    root = data_dir / "storage" / "session"
    if not root.is_dir():
        return sessions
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
    """Gemini CLI: ~/.gemini/tmp/<slug>/chats/session-*.jsonl (current) or *.json (older).

    ``tmp/<slug>/.project_root`` holds the project folder. JSONL line 0 is
    ``{sessionId, projectHash, startTime, lastUpdated, kind}``; later lines are
    messages ``{id, timestamp, type: user|gemini|error|info, content}`` or
    ``{"$set": {"lastUpdated": ...}}`` patches.
    """
    root = data_dir
    if not root.is_dir():
        return []
    roots: dict[Path, str | None] = {}

    def project_of(chat: Path) -> str | None:
        slug_dir = chat.parent.parent
        if slug_dir not in roots:
            try:
                roots[slug_dir] = (slug_dir / ".project_root").read_text(encoding="utf-8").strip() or None
            except OSError:
                roots[slug_dir] = None
        return roots[slug_dir]

    files = list(root.glob("*/chats/*.jsonl")) + list(root.glob("*/chats/*.json"))
    sessions = []
    for path, mtime in _newest(iter(files)):
        sid, title, updated = path.stem, None, mtime
        if path.suffix == ".jsonl":
            for obj in _head_json_lines(path, limit=400):
                if "sessionId" in obj:
                    sid = obj["sessionId"]
                    updated = _parse_time(obj.get("lastUpdated"), updated)
                elif "$set" in obj and isinstance(obj["$set"], dict):
                    updated = _parse_time(obj["$set"].get("lastUpdated"), updated)
                elif title is None and obj.get("type") == "user":
                    title = _title(_text_of(obj.get("content")))
        else:
            try:
                obj = json.loads(path.read_text(encoding="utf-8", errors="replace"))
                for m in obj.get("messages", [])[:20]:
                    if m.get("type") == "user":
                        title = _title(_text_of(m.get("content")))
                        break
                sid = obj.get("sessionId") or sid
                updated = _parse_time(obj.get("lastUpdated"), updated)
            except (OSError, json.JSONDecodeError, AttributeError):
                pass
        sessions.append(Session("gemini", sid, project_of(path), title, updated, str(path)))
    return sessions


_AGY_STATES = {"CASCADE_RUN_STATUS_RUNNING": "working", "CASCADE_RUN_STATUS_IDLE": "idle"}
# Antigravity can leave a crashed or closed conversation marked RUNNING for hours.
AGY_STALE_RUNNING = 300.0


def scan_antigravity(data_dir: Path) -> list[Session]:
    """Google Antigravity (IDE and ``agy`` CLI).

    ``~/.gemini/antigravity/conversation_summaries.db`` (IDE and CLI) and
    ``~/.gemini/antigravity-cli/conversation_summaries.db`` (CLI copy, which can be
    fresher) hold table ``conversation_summaries`` with status RUNNING / IDLE.
    """
    merged: dict[str, Session] = {}
    for db in (data_dir / "conversation_summaries.db", data_dir.parent / "antigravity-cli" / "conversation_summaries.db"):
        try:
            fallback = db.stat().st_mtime
        except OSError:
            continue
        rows = _read_sqlite(db, f"SELECT * FROM conversation_summaries ORDER BY last_modified_time DESC LIMIT {MAX_SESSIONS_PER_PROVIDER}")
        for r in rows:
            cid = r.get("conversation_id")
            if not cid:
                continue
            try:
                uris = json.loads(r.get("workspace_uris") or "[]")
            except (json.JSONDecodeError, TypeError):
                uris = []
            project = file_uri_to_path(uris[0]) if uris and isinstance(uris[0], str) else None
            state = _AGY_STATES.get(str(r.get("status") or ""))
            if state == "idle" and r.get("not_fully_idle"):
                state = "working"
            if r.get("killed"):
                state = "idle"
            updated = _parse_time(r.get("last_modified_time"), fallback)
            if state == "working" and time.time() - updated > AGY_STALE_RUNNING:
                state = "idle"
            s = Session(
                "antigravity", str(cid), project, _title(r.get("title")) or _title(r.get("preview")),
                updated, str(db), state,
            )
            prev = merged.get(s.id)
            # The CLI copy can say RUNNING while the shared one still says IDLE.
            if prev is None or s.updated_at > prev.updated_at or (s.state == "working" and prev.state != "working"):
                if prev is not None:
                    s.project_path = s.project_path or prev.project_path
                    s.title = s.title or prev.title
                merged[s.id] = s
    return list(merged.values())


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
    ProviderSpec("antigravity", "Antigravity", ("agy", "antigravity-ide"), lambda: HOME / ".gemini" / "antigravity", scan_antigravity),
    ProviderSpec("gemini", "Gemini CLI", ("gemini",), lambda: HOME / ".gemini" / "tmp", scan_gemini),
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


# Folders that tools create for their own sessions, not user projects: tool
# home folders (~/.claude, ~/.t3, ...), claude-mem observer sessions, and
# scratch workspaces. Extend with AGENTRATOR_IGNORE_PATHS (comma-separated
# folder names or path fragments).
IGNORED_SEGMENTS = {".claude", ".claude-mem", ".codex", ".gemini", ".t3", ".kiro", ".copilot", "observer-sessions", "scratch-workspaces"}
IGNORED_PREFIXES = ("scratch-",)


def _ignored(path: str) -> bool:
    extra = [p.strip().lower() for p in os.environ.get("AGENTRATOR_IGNORE_PATHS", "").split(",") if p.strip()]
    low = path.replace("\\", "/").lower()
    segments = [seg for seg in low.split("/") if seg]
    if any(seg in IGNORED_SEGMENTS or seg.startswith(IGNORED_PREFIXES) for seg in segments):
        return True
    return any(e in low for e in extra)


def _tidy_path(p: str) -> str:
    return p[0].upper() + p[1:] if len(p) > 1 and p[1] == ":" else p


def combine(sessions: list[Session], *, sessions_per_project: int = 50) -> tuple[list[Project], list[Session]]:
    projects: dict[str, Project] = {}
    unassigned: list[Session] = []
    for s in sorted(sessions, key=lambda s: s.updated_at, reverse=True):
        if not s.project_path:
            unassigned.append(s)
            continue
        if _ignored(s.project_path):
            continue
        s.project_path = _tidy_path(s.project_path)
        key = normalize_project_path(s.project_path)
        p = projects.get(key)
        if p is None:
            name = Path(s.project_path.replace("\\", "/")).name or s.project_path
            p = projects[key] = Project(path=s.project_path, name=name)
        elif p.path[2:].islower() and not s.project_path[2:].islower():
            p.path = s.project_path  # prefer the real casing over a lowercased copy (Gemini)
            p.name = Path(s.project_path.replace("\\", "/")).name or p.name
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
