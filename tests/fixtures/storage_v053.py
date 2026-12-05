"""Previewed, locked multi-path transactions with persistent recovery records."""
from __future__ import annotations

import fcntl
import json
import os
import shutil
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from .common import (MAX_BYTES, Context, SkillError, digest, exists, json_node, no_links,
                     node_bytes, read_bytes, snapshot, symlink_node)
from .paths import SkillRoot, resolve_skill_root


def materialize(path: Path, node: dict, *, links: bool = False) -> None:
    if node["kind"] == "symlink":
        if not links:
            raise SkillError("Symbolic links require an explicit link operation")
        os.symlink(symlink_node(node["target"])["target"], path)
    elif node["kind"] == "file":
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, node["mode"])
        with os.fdopen(fd, "wb") as stream:
            stream.write(node_bytes(node))
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(path, node["mode"])
    elif node["kind"] == "dir":
        path.mkdir(mode=0o700)
        for name, child in node["entries"].items():
            if name in ("", ".", "..") or "/" in name or "\0" in name:
                raise SkillError("Invalid path in recovery data")
            materialize(path / name, child, links=links)
        os.chmod(path, node["mode"])
    else:
        raise SkillError("Invalid node in recovery data")


def ensure_parent(path: Path, *, links: bool = False) -> None:
    no_links(path.parent if links else path)
    missing = []
    current = path.parent
    while not current.exists():
        missing.append(current)
        current = current.parent
    if not current.is_dir():
        raise SkillError(f"Parent is not a directory: {current}")
    for folder in reversed(missing):
        folder.mkdir(mode=0o700)


def replace(path: Path, node: dict | None, *, links: bool = False) -> None:
    """Replace a checked entry; opaque link operations never traverse its target."""
    ensure_parent(path, links=links)
    stage = path.parent / (".omarchy-skills-" + uuid.uuid4().hex)
    try:
        if node is not None:
            materialize(stage, node, links=links)
        if path.is_symlink():
            if not links:
                raise SkillError(f"Unexpected symbolic link: {path}")
            if node is None or node["kind"] == "dir":
                path.unlink()
        elif exists(path) and path.is_dir():
            shutil.rmtree(path)
        elif exists(path) and node is None:
            path.unlink()
        if node is not None:
            os.replace(stage, path)
        fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        if stage.is_symlink():
            stage.unlink()
        elif stage.is_dir():
            shutil.rmtree(stage)
        elif exists(stage):
            stage.unlink()


def entry_identity(path: Path) -> tuple[int, int] | None:
    try:
        info = path.lstat()
        return info.st_dev, info.st_ino
    except FileNotFoundError:
        return None


def guarded_snapshot(path: Path, mode: bool | str) -> dict | None:
    return snapshot(path, source=mode is True, links=mode == "links")


@dataclass
class Change:
    path: Path
    before: dict | None
    after: dict | None
    reason: str
    links: bool = False
    before_identity: tuple[int, int] | None = None

    def record(self):
        return {"path": str(self.path), "before": self.before, "after": self.after, "reason": self.reason, "links": self.links}

    def verify_before(self):
        no_links(self.path.parent if self.links else self.path)
        if snapshot(self.path, links=self.links) != self.before or entry_identity(self.path) != self.before_identity:
            raise SkillError(f"Destination changed since preview: {self.path}")


@dataclass
class Plan:
    ctx: Context
    changes: list[Change] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    compatibility_warnings: list[str] = field(default_factory=list)
    guards: list[tuple[Path, str, bool | str]] = field(default_factory=list)
    title: str = "Skill changes"
    roots: list[SkillRoot] = field(default_factory=list)

    def skill_root(self, tool: str) -> Path:
        logical = self.ctx.target(tool)
        for root in self.roots:
            if root.logical == logical:
                return root.physical
        root = resolve_skill_root(logical, self.ctx.project or self.ctx.home)
        self.roots.append(root)
        if root.links:
            self.warnings.append(f"{tool}: directory symlinks are preserved. {root.logical} resolves to {root.physical}; changes below use that physical directory.")
        return root.physical

    def verify_roots(self) -> None:
        for root in self.roots:
            root.verify()

    def add(self, path: Path, after: dict | None, reason: str, *, links: bool = False):
        no_links(path.parent if links else path)
        before = snapshot(path, links=links)
        if before == after:
            return
        for change in self.changes:
            if path == change.path and before == change.before and after == change.after and links == change.links:
                return
            if path == change.path or path.is_relative_to(change.path) or change.path.is_relative_to(path):
                raise SkillError(f"Overlapping transaction paths: {path}")
        self.changes.append(Change(path, before, after, reason, links, entry_identity(path)))

    def preview(self) -> dict:
        return {"title": self.title, "scope": self.ctx.scope,
                "project": str(self.ctx.project) if self.ctx.project else None,
                "changes": [{"path": str(c.path), "action": "unlink" if c.after is None and c.before and c.before["kind"] == "symlink" else "remove" if c.after is None else "link" if c.after["kind"] == "symlink" else "create" if c.before is None else "update",
                             "reason": c.reason, **({"target": c.after["target"]} if c.after and c.after["kind"] == "symlink" else {})} for c in self.changes], "warnings": self.warnings,
                "compatibilityWarnings": list(dict.fromkeys(self.compatibility_warnings))}


@contextmanager
def locked(ctx: Context):
    no_links(ctx.state)
    ctx.state.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = ctx.state.stat()
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise SkillError(f"State directory must be owned by you with mode 0700: {ctx.state}")
    path = ctx.state / "lock"
    no_links(path)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SkillError("Another skill-manager operation is running") from exc
        yield
    finally:
        os.close(fd)


def _journal(ctx: Context, record: dict) -> None:
    replace(ctx.state / "transaction.json", json_node(record))


def _pending(ctx: Context) -> dict | None:
    path = ctx.state / "transaction.json"
    no_links(path)
    if not path.exists():
        return None
    record = json.loads(read_bytes(path, MAX_BYTES * 40))
    return record if record.get("status") not in ("committed", "rolled-back") else None


def apply(plan: Plan) -> dict:
    plan.verify_roots()
    if not plan.changes:
        return {"status": "unchanged", **plan.preview()}
    with locked(plan.ctx):
        plan.verify_roots()
        if _pending(plan.ctx):
            raise SkillError("An interrupted transaction needs recovery; open Controls > Preview recovery first")
        for path, expected, source in plan.guards:
            if digest(guarded_snapshot(path, source)) != expected:
                raise SkillError(f"Source or state changed since preview: {path}")
        for change in plan.changes:
            change.verify_before()
        record = {"version": 1, "status": "applying", "scope": plan.ctx.scope,
                  "state": str(plan.ctx.state), "changes": [c.record() for c in plan.changes]}
        _journal(plan.ctx, record)
        applied: list[tuple[Change, tuple[int, int] | None]] = []
        try:
            for change in plan.changes:
                plan.verify_roots()
                change.verify_before()
                # Include the in-flight path so a failed write is recoverable.
                applied.append((change, None))
                if change.links:
                    replace(change.path, change.after, links=True)
                else:
                    replace(change.path, change.after)
                applied[-1] = (change, entry_identity(change.path))
            plan.verify_roots()
            record["status"] = "committed"
            _journal(plan.ctx, record)
        except BaseException as exc:
            failures = []
            for change, written_identity in reversed(applied):
                try:
                    current = snapshot(change.path, links=change.links)
                    if current == change.before:
                        continue
                    if current not in (None, change.after) or (written_identity is not None and current is not None and entry_identity(change.path) != written_identity):
                        raise SkillError("intervening edit")
                    if change.links:
                        replace(change.path, change.before, links=True)
                    else:
                        replace(change.path, change.before)
                except BaseException as rollback_error:
                    failures.append(f"{change.path}: {rollback_error}")
            record["status"] = "needs-recovery" if failures else "rolled-back"
            try:
                _journal(plan.ctx, record)
            except OSError:
                pass
            detail = "; recovery needed: " + "; ".join(failures) if failures else "; changes rolled back"
            raise SkillError(f"Transaction failed: {exc}{detail}") from exc
    return {"status": "committed", **plan.preview()}


def recovery_plan(ctx: Context) -> Plan:
    record = _pending(ctx)
    plan = Plan(ctx, title="Recover interrupted skill transaction")
    if not record:
        return plan
    if record.get("state") != str(ctx.state) or record.get("version") != 1:
        raise SkillError("Recovery record belongs to a different context or version")
    for item in reversed(record["changes"]):
        path = Path(item["path"])
        # Journals are private local state, not portable plans from another machine.
        if not path.is_absolute() or ".." in path.parts or not (
            path.is_relative_to(ctx.home) or (ctx.project and path.is_relative_to(ctx.project))
            or path.is_relative_to(ctx.state) or path.is_relative_to(ctx.config)
        ):
            raise SkillError("Recovery path is outside the selected context")
        links = item.get("links") is True
        current = snapshot(path, links=links)
        if current not in (None, item["before"], item["after"]):
            raise SkillError(f"Recovery would overwrite an intervening edit: {path}")
        plan.add(path, item["before"], "restore pre-transaction entry", links=links)
    return plan


def recover(ctx: Context, expected: Plan) -> dict:
    with locked(ctx):
        fresh = recovery_plan(ctx)
        if [c.record() for c in fresh.changes] != [c.record() for c in expected.changes]:
            raise SkillError("Recovery state changed since preview")
        record = _pending(ctx)
        if record is None:
            return {"status": "unchanged"}
        for change in fresh.changes:
            change.verify_before()
            if change.links:
                replace(change.path, change.after, links=True)
            else:
                replace(change.path, change.after)
        record["status"] = "rolled-back"
        _journal(ctx, record)
    return {"status": "rolled-back", **fresh.preview()}
