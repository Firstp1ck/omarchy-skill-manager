"""Bounded filesystem access and environment-specific paths."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path

TOOLS = ("pi", "opencode", "claude", "cursor", "codex")
LABELS = dict(zip(TOOLS, ("Pi", "OpenCode", "Claude Code", "Cursor", "Codex CLI")))
MAX_BYTES = 32 * 1024 * 1024
MAX_FILES = 10000
MAX_DEPTH = 32


class SkillError(Exception):
    pass


def clean(value: object) -> str:
    """Do not send control characters from skill metadata to a terminal."""
    return "".join(c if c.isprintable() else " " for c in str(value))


def absolute(path: str | Path) -> Path:
    return Path(os.path.abspath(os.path.expanduser(str(path))))


def exists(path: Path) -> bool:
    return os.path.lexists(path)


def no_links(path: Path) -> None:
    for parent in (*reversed(path.parents), path):
        if parent.is_symlink():
            raise SkillError(f"Refusing symlink destination or ancestor: {parent}")


def read_bytes(path: Path, limit: int = MAX_BYTES) -> bytes:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise SkillError(f"Not a bounded regular file: {path}")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            data = stream.read(limit + 1)
        if len(data) > limit:
            raise SkillError(f"File exceeds {limit} bytes: {path}")
        return data
    finally:
        os.close(fd)


def file_node(data: bytes, mode: int = 0o600) -> dict:
    return {"kind": "file", "data": base64.b64encode(data).decode(), "mode": mode & 0o777}


def symlink_node(target: str | Path) -> dict:
    target = os.fspath(target)
    if not isinstance(target, str) or not target or "\0" in target or len(target) > 4096:
        raise SkillError("Invalid symbolic-link target")
    return {"kind": "symlink", "target": target}


def json_node(value: object) -> dict:
    return file_node((json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode())


def node_bytes(node: dict) -> bytes:
    return base64.b64decode(node["data"], validate=True)


def digest(node: dict | None) -> str:
    return hashlib.sha256(json.dumps(node, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def snapshot(path: Path, *, source: bool = False, exclude: set[str] | None = None, links: bool = False) -> dict | None:
    """Read a bounded tree. Explicit link mode records links without following them."""
    if source and links:
        raise SkillError("Choose source traversal or opaque links, not both")
    if not exists(path):
        return None
    root = path.resolve(strict=True) if source else path
    if not source:
        no_links(path.parent if links else path)
    if links and path.is_symlink():
        return symlink_node(os.readlink(path))
    boundary = root if root.is_dir() else root.parent
    count, size = 0, 0

    def visit(current: Path, stack: frozenset[Path], depth: int) -> dict:
        nonlocal count, size
        if depth > MAX_DEPTH:
            raise SkillError(f"Tree is deeper than {MAX_DEPTH}: {current}")
        count += 1
        if count > MAX_FILES:
            raise SkillError(f"Tree exceeds {MAX_FILES} entries")
        if links and current.is_symlink():
            return symlink_node(os.readlink(current))
        if source:
            real = current.resolve(strict=True)
            if not real.is_relative_to(boundary):
                raise SkillError(f"Skill symlink escapes its folder: {current}")
        else:
            if current.is_symlink():
                raise SkillError(f"Unexpected destination symlink: {current}")
            real = current
        info = real.stat(follow_symlinks=False)
        mode = stat.S_IMODE(info.st_mode) & 0o777
        if stat.S_ISDIR(info.st_mode):
            if real in stack:
                raise SkillError(f"Symlink cycle: {current}")
            return {"kind": "dir", "mode": mode, "entries": {
                child.name: visit(child, stack | {real}, depth + 1)
                for child in sorted(real.iterdir()) if not (depth == 0 and exclude and child.name in exclude)
            }}
        if not stat.S_ISREG(info.st_mode):
            raise SkillError(f"Special files cannot be shared: {current}")
        data = read_bytes(real, MAX_BYTES - size)
        size += len(data)
        return file_node(data, mode)

    return visit(root, frozenset(), 0)


@dataclass(frozen=True)
class Context:
    home: Path
    config: Path
    data: Path
    project: Path | None = None
    pi_agent: Path | None = None
    codex_home: Path | None = None

    @classmethod
    def current(cls, project: str | None = None) -> "Context":
        home = Path.home().resolve()
        def env_path(key: str, default: Path) -> Path:
            return absolute(os.environ.get(key, str(default)))
        p = absolute(project).resolve(strict=True) if project else None
        if p is not None and not p.is_dir():
            raise SkillError("Project must be an existing directory")
        return cls(home, env_path("XDG_CONFIG_HOME", home / ".config"),
                   env_path("XDG_DATA_HOME", home / ".local/share"), p,
                   env_path("PI_CODING_AGENT_DIR", home / ".pi/agent"),
                   env_path("CODEX_HOME", home / ".codex"))

    @property
    def pi(self) -> Path:
        return self.pi_agent or self.home / ".pi/agent"

    @property
    def codex(self) -> Path:
        return self.codex_home or self.home / ".codex"

    @property
    def state(self) -> Path:
        return self.project / ".omarchy-skills" if self.project else self.data / "omarchy-skill-manager"

    @property
    def scope(self) -> str:
        return "project" if self.project else "user"

    def target(self, tool: str) -> Path:
        if tool not in TOOLS:
            raise SkillError(f"Unknown tool: {tool}")
        if self.project:
            return self.project / {"pi": ".pi/skills", "opencode": ".opencode/skills",
                                   "claude": ".claude/skills", "cursor": ".cursor/skills",
                                   "codex": ".agents/skills"}[tool]
        return {"pi": self.pi / "skills", "opencode": self.config / "opencode/skills",
                "claude": self.home / ".claude/skills", "cursor": self.home / ".cursor/skills",
                "codex": self.home / ".agents/skills"}[tool]

    def ancestors(self) -> list[Path]:
        if self.project is None:
            return []
        result, current = [], self.project
        while True:
            result.append(current)
            if exists(current / ".git") or current.parent == current:
                return result
            current = current.parent

    def config_path(self, tool: str) -> Path:
        if self.project:
            return self.project / {"pi": ".pi/settings.json", "opencode": "opencode.json",
                                   "claude": ".claude/settings.local.json", "codex": ".codex/config.toml"}[tool]
        return {"pi": self.pi / "settings.json", "opencode": self.config / "opencode/opencode.json",
                "claude": self.home / ".claude/settings.json", "codex": self.codex / "config.toml"}[tool]
