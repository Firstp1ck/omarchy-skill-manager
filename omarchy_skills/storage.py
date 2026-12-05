"""Previewed, locked multi-path transactions with persistent recovery records."""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import shutil
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, NotRequired, TypedDict

from .common import (MAX_BYTES, MAX_DEPTH, MAX_FILES, Context, SkillError, digest, exists, json_node, no_links,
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

    def verify_written(self, written: dict) -> None:
        """Optional final resource verification after our writes, before commit."""

    def begin_writes(self) -> None:
        """Switch optional observation guards to transaction progress."""

    def record_written(self, path: Path, node: dict | None, identity, *, links=False) -> None:
        """Account for a verified transaction write in optional live guards."""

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


def _plan_journal(plan, record):
    _journal(plan.ctx, record)
    path = plan.ctx.state / "transaction.json"
    plan.record_written(path, json_node(record), entry_identity(path))


def _pending(ctx: Context) -> dict | None:
    path = ctx.state / "transaction.json"
    no_links(path)
    if not path.exists():
        return None
    record = json.loads(read_bytes(path, MAX_BYTES * 40))
    return record if record.get("status") not in ("committed", "rolled-back") else None


def apply(plan: Plan) -> dict:
    plan.verify_roots()
    with locked(plan.ctx):
        plan.verify_roots()
        if recovery_status(plan.ctx)["writes_blocked"]:
            raise SkillError("An interrupted transaction needs recovery; open Controls > Preview recovery first")
        for path, expected, source in plan.guards:
            if digest(guarded_snapshot(path, source)) != expected:
                raise SkillError(f"Source or state changed since preview: {path}")
        for change in plan.changes:
            change.verify_before()
        if not plan.changes:
            return {"status": "unchanged", **plan.preview()}
        record = {"version": 1, "status": "applying", "scope": plan.ctx.scope,
                  "state": str(plan.ctx.state), "changes": [c.record() for c in plan.changes]}
        for boundary in (plan.ctx.home, plan.ctx.config, plan.ctx.data, plan.ctx.state):
            _recovery_path(str(boundary))
        _validated_v1_changes(record, plan.ctx)
        if len(node_bytes(json_node(record))) > MAX_BYTES * 40:
            raise SkillError("Transaction journal would exceed the recovery read limit")
        plan.begin_writes()
        applied: list[tuple[Change, tuple[int, int] | None]] = []
        try:
            _plan_journal(plan, record)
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
                plan.record_written(change.path, change.after, applied[-1][1], links=change.links)
            plan.verify_roots()
            plan.verify_written({change.path: (change.after, identity, change.links)
                                 for change, identity in applied})
            record["status"] = "committed"
            _plan_journal(plan, record)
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


class RecoveryConflict(TypedDict):
    path: str | None
    code: str
    message: str


class RecoveryContext(TypedDict):
    valid: bool | None
    scope: str
    state: str


class RecoveryPathStatus(TypedDict):
    path: str
    links: bool
    before_hash: str
    after_hash: str
    observed_hash: str | None
    observed_identity: tuple[int, int] | None
    observed_kind: str | None
    observed_state: Literal["uninspected", "before", "after", "missing", "conflict", "unreadable"]
    restore_eligible: bool
    restore_required: bool | None
    conflicts: list[RecoveryConflict]


class RecoveryStatus(TypedDict):
    status: Literal["absent", "completed", "recoverable", "conflicted", "invalid", "unreadable", "external-recovery"]
    pending: bool | None
    version: int | None
    journal_status: str | None
    journal_hash: str | None
    context: RecoveryContext
    writes_blocked: bool
    write_block_reason: str | None
    conflicts: list[RecoveryConflict]
    paths: list[RecoveryPathStatus]
    kind: NotRequired[str]
    external_progress: NotRequired[str]


class _InvalidRecovery(SkillError):
    def __init__(self, code: str, message: str, path: str | None = None):
        super().__init__(message)
        self.conflict: RecoveryConflict = {"path": path, "code": code, "message": message}


def _recovery_path(value: object) -> Path:
    if (not isinstance(value, str) or not value or not value.isprintable()
            or not value.startswith("/") or any(part in (".", "..") for part in value.split("/"))
            or str(Path(value)) != value or value.startswith("//")):
        raise _InvalidRecovery("invalid-path", "Recovery paths must be absolute, canonical and free of control characters or traversal")
    return Path(value)


def _recovery_node(node: object, links: bool) -> tuple[int, int, bool]:
    """Validate one saved tree before hashing it or reading any destination."""
    count, size, has_links = 0, 0, False

    def visit(value: object, depth: int) -> None:
        nonlocal count, size, has_links
        count += 1
        if count > MAX_FILES or depth > MAX_DEPTH:
            raise _InvalidRecovery("node-limit", "Recovery tree exceeds the entry or depth limit")
        if not isinstance(value, dict):
            raise _InvalidRecovery("invalid-node", "Recovery nodes must be objects")
        kind = value.get("kind")
        keys = {"file": {"kind", "data", "mode"}, "dir": {"kind", "entries", "mode"},
                "symlink": {"kind", "target"}}
        if not isinstance(kind, str) or kind not in keys or set(value) != keys[kind]:
            raise _InvalidRecovery("invalid-node", "Recovery node has an invalid kind or fields")
        if kind == "symlink":
            if not links or not isinstance(value["target"], str):
                raise _InvalidRecovery("invalid-node", "Recovery symbolic links require links=true and a string target")
            try:
                symlink_node(value["target"])
            except SkillError as exc:
                raise _InvalidRecovery("invalid-node", "Recovery symbolic link has an invalid target") from exc
            has_links = True
            return
        if type(value["mode"]) is not int or not 0 <= value["mode"] <= 0o777:
            raise _InvalidRecovery("invalid-node", "Recovery node mode must be permission bits")
        if kind == "file":
            if not isinstance(value["data"], str) or len(value["data"]) > ((MAX_BYTES + 2) // 3) * 4:
                raise _InvalidRecovery("node-limit", "Recovery file exceeds the byte limit or has invalid data")
            try:
                size += len(node_bytes(value))
            except (ValueError, UnicodeError) as exc:
                raise _InvalidRecovery("invalid-node", "Recovery file data is not valid base64") from exc
            if size > MAX_BYTES:
                raise _InvalidRecovery("node-limit", "Recovery tree exceeds the byte limit")
            return
        if not isinstance(value["entries"], dict):
            raise _InvalidRecovery("invalid-node", "Recovery directory entries must be an object")
        for name, child in value["entries"].items():
            if (not isinstance(name, str) or not name or not name.isprintable()
                    or name in (".", "..") or "/" in name):
                raise _InvalidRecovery("invalid-node", "Recovery directory contains an unsafe entry name")
            visit(child, depth + 1)

    if node is not None:
        visit(node, 0)
    return count, size, has_links


def _recovery_changes(record: dict, ctx: Context) -> list[dict]:
    changes = record.get("changes")
    if not isinstance(changes, list) or len(changes) > MAX_FILES:
        raise _InvalidRecovery("invalid-changes", "Recovery changes must be a bounded list")
    paths: set[Path] = set()
    for item in changes:
        if (not isinstance(item, dict) or not {"path", "before", "after", "reason"} <= item.keys()
                or set(item) - {"path", "before", "after", "reason", "links"}):
            raise _InvalidRecovery("invalid-change", "Recovery change has missing or unsupported fields")
        path = _recovery_path(item["path"])
        if path in paths:
            raise _InvalidRecovery("overlapping-paths", "Recovery paths overlap or are duplicated", str(path))
        paths.add(path)
        # A project nested in home grants no authority over other user paths.
        boundaries = (ctx.project,) if ctx.project else (ctx.home, ctx.config, ctx.state)
        if not any(path.is_relative_to(boundary) for boundary in boundaries):
            raise _InvalidRecovery("outside-scope", "Recovery path is outside the selected scope", str(path))
        if (ctx.state.is_relative_to(path) or path in (ctx.state / "transaction.json", ctx.state / "lock")):
            raise _InvalidRecovery("unsafe-path", "Recovery path would replace its own evidence or lock", str(path))
        if type(item.get("links", False)) is not bool or not isinstance(item["reason"], str):
            raise _InvalidRecovery("invalid-change", "Recovery links must be boolean and reason must be text", str(path))
        for node in (item["before"], item["after"]):
            try:
                _recovery_node(node, item.get("links", False))
            except _InvalidRecovery as exc:
                exc.conflict["path"] = str(path)
                raise
    ordered = sorted(paths, key=lambda path: path.parts)
    for parent, path in zip(ordered, ordered[1:]):
        if path.is_relative_to(parent):
            raise _InvalidRecovery("overlapping-paths", "Recovery paths overlap or are duplicated", str(path))
    return changes


def _recovery_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise _InvalidRecovery("duplicate-field", "Recovery JSON contains duplicate fields")
        result[key] = value
    return result


def recovery_status(ctx: Context) -> RecoveryStatus:
    """Inspect filesystem v1 or external v3 evidence without executing a writer.

    `restore_eligible` describes a path's observed compatibility with the saved
    before/after states, including a missing in-flight entry. It authorizes no
    write or journal finalization. A later builder must reread the journal and
    recheck snapshots/identities under the mutation lock, then reconcile catalog
    ownership. `recoverable` still means normal writes are blocked.

    Legacy records may omit scope and links (default false). Completed journals
    are validated but their destinations are not read. Invalid journals are
    never used to inspect destinations; unreadable/unsafe observations remain
    explicit conflicts. Results contain hashes and metadata, never saved bytes.
    """
    result: RecoveryStatus = {"status": "absent", "pending": False, "version": None,
        "journal_status": None, "journal_hash": None,
        "context": {"valid": None, "scope": ctx.scope, "state": str(ctx.state)},
        "writes_blocked": False, "write_block_reason": None, "conflicts": [], "paths": []}
    path = ctx.state / "transaction.json"
    try:
        for boundary in (ctx.home, ctx.config, ctx.data, ctx.state):
            _recovery_path(str(boundary))
    except _InvalidRecovery as exc:
        result.update(status="invalid", pending=None, writes_blocked=True,
                      write_block_reason="The selected recovery context is unsafe")
        result["context"]["valid"] = False
        result["conflicts"].append(exc.conflict)
        return result
    try:
        no_links(path)
        if not exists(path):
            return result
        raw = read_bytes(path, MAX_BYTES * 40)
    except (OSError, SkillError) as exc:
        result.update(status="unreadable", pending=None, writes_blocked=True,
                      write_block_reason="Recovery evidence cannot be safely read")
        result["conflicts"].append({"path": str(path), "code": "journal-unreadable", "message": str(exc)})
        return result
    result["pending"] = None
    result["journal_hash"] = hashlib.sha256(raw).hexdigest()
    try:
        record = json.loads(raw, object_pairs_hook=_recovery_object)
        if not isinstance(record, dict):
            raise _InvalidRecovery("invalid-journal", "Recovery journal must be an object")
        version, status = record.get("version"), record.get("status")
        result["version"] = version if type(version) is int else None
        if isinstance(status, str) and status in ("applying", "needs-recovery", "committed", "rolled-back"):
            result["journal_status"] = status
            result["pending"] = status in ("applying", "needs-recovery")
        else:
            result["pending"] = None
            raise _InvalidRecovery("invalid-status", "Recovery journal has an unknown transaction status")
        if type(version) is int and version == 3:
            from .runtime_transactions import journal_status
            result.update(journal_status(ctx, record))
            result["context"]["valid"] = True
            return result
        if type(version) is not int or version != 1:
            raise _InvalidRecovery("unsupported-version", "Recovery inspection supports filesystem v1 or private runtime v3 journals")
        valid_context = (record.get("state") == str(ctx.state)
                         and record.get("scope", ctx.scope) == ctx.scope)
        result["context"]["valid"] = valid_context
        if not valid_context:
            raise _InvalidRecovery("context-mismatch", "Recovery journal belongs to a different state directory or scope")
        changes = _validated_v1_changes(record, ctx)
    except (ValueError, UnicodeError, RecursionError, SkillError) as exc:
        result.update(status="invalid", writes_blocked=True,
                      write_block_reason="Recovery evidence failed validation; preserve it for repair")
        result["conflicts"].append(exc.conflict if isinstance(exc, _InvalidRecovery) else
            {"path": None, "code": "invalid-journal", "message": "Recovery journal is malformed or exceeds validation limits"})
        return result
    result.update(status="recoverable" if result["pending"] else "completed", writes_blocked=bool(result["pending"]))
    if result["pending"]:
        result["write_block_reason"] = "An interrupted transaction must be resolved before normal writes"
    count, size = 0, 0
    for item in changes:
        entry: RecoveryPathStatus = {"path": item["path"], "links": item.get("links", False),
            "before_hash": digest(item["before"]), "after_hash": digest(item["after"]),
            "observed_hash": None, "observed_identity": None, "observed_kind": None,
            "observed_state": "uninspected", "restore_eligible": False,
            "restore_required": None, "conflicts": []}
        result["paths"].append(entry)
        if not result["pending"]:
            continue
        try:
            if count >= MAX_FILES or size >= MAX_BYTES:
                raise _InvalidRecovery("inspection-limit", "Recovery inspection reached its aggregate entry or byte limit")
            destination = Path(item["path"])
            no_links(destination.parent)
            identity = entry_identity(destination)
            # Opaque mode also exposes unexpected links without opening sources.
            try:
                current = snapshot(destination, links=True)
                entry.update(observed_hash=digest(current), observed_identity=entry_identity(destination),
                             observed_kind=current["kind"] if current else None)
                nodes, data_size, has_links = _recovery_node(current, True)
            except (OSError, SkillError):
                # A failed walk cannot report its consumed budget; stop further walks.
                count, size = MAX_FILES, MAX_BYTES
                raise
            count, size = count + nodes, size + data_size
            if count > MAX_FILES or size > MAX_BYTES:
                raise _InvalidRecovery("inspection-limit", "Recovery inspection exceeded its aggregate entry or byte limit")
            if identity != entry["observed_identity"]:
                raise _InvalidRecovery("observation-changed", "Recovery destination changed during inspection")
            if has_links and not entry["links"]:
                raise _InvalidRecovery("unexpected-link", "Recovery destination contains a link but the journal does not allow links")
            entry["restore_required"] = current != item["before"]
            entry["observed_state"] = ("before" if current == item["before"] else
                "after" if current == item["after"] else "missing" if current is None else "conflict")
            if entry["observed_state"] == "conflict":
                raise _InvalidRecovery("intervening-edit", "Recovery would overwrite an intervening edit")
            entry["restore_eligible"] = True
        except (OSError, SkillError) as exc:
            conflict: RecoveryConflict = (dict(exc.conflict, path=item["path"]) if isinstance(exc, _InvalidRecovery) else
                {"path": item["path"], "code": "path-unreadable", "message": str(exc)})
            entry["observed_state"] = ("conflict" if entry["observed_hash"] is not None else
                "uninspected" if conflict["code"] == "inspection-limit" else "unreadable")
            entry["conflicts"].append(conflict)
            result["conflicts"].append(conflict)
            result["status"] = "conflicted"
    return result


def recovery_plan(ctx: Context) -> Plan:
    from .maintenance import MaintenancePlan, reconcile
    status = recovery_status(ctx)
    if not status["writes_blocked"]:
        plan = MaintenancePlan(ctx, "Recover interrupted skill transaction")
        plan.observe(ctx.state / "transaction.json", links=False)
    else:
        plan = reconcile(ctx)
        if plan.details.get("requiredDispositions") or plan.reconciliation.get("dispositions"):
            paths = ", ".join(plan.details.get("requiredDispositions", []) or plan.reconciliation["dispositions"])
            raise SkillError(f"Recovery would preserve an intervening edit: {paths}; use Review recovery conflicts and choose explicit dispositions")
    plan.strict_recovery = True
    return plan


def recover(ctx: Context, expected: Plan) -> dict:
    from .maintenance import MaintenancePlan
    if not isinstance(expected, MaintenancePlan) or not getattr(expected, "strict_recovery", False) or expected.ctx != ctx:
        raise SkillError("Recovery requires a retained strict recovery preview for this context")
    if expected.reconciliation is None:
        with locked(ctx):
            expected.record_created_routes(ctx.state / "transaction.json")
            expected.verify_evidence()
            if recovery_status(ctx)["writes_blocked"]:
                raise SkillError("Recovery state changed since preview")
        return {"status": "unchanged", **expected.preview()}
    return {**apply_reconciliation(expected), "status": "rolled-back"}


def _maintenance_v1(record, ctx):
    if set(record) - {"version", "status", "state", "scope", "changes"}:
        raise SkillError("Unsupported journal fields/kind; this maintenance coordinator handles filesystem v1 transactions only")
    changes = _recovery_changes(record, ctx)
    for item in changes:
        if set(item) - {"path", "before", "after", "links", "reason"}:
            raise SkillError("Unsupported journal change kind; preserve evidence for a compatible coordinator")


def _validated_v1_changes(record, ctx):
    extras = set(record) - {"version", "status", "state", "scope", "changes"}
    if extras:
        if extras != {"maintenance"} or record["status"] != "rolled-back":
            raise _InvalidRecovery("unsupported-fields", "Recovery journal contains unsupported fields or kind")
        envelope = record["maintenance"]
        if not isinstance(envelope, dict) or envelope.get("version") != 2:
            raise _InvalidRecovery("invalid-maintenance", "Completed reconciliation evidence is invalid")
        maintenance_record(ctx, json_node(envelope))
        original = json.loads(node_bytes(envelope["original"]), object_pairs_hook=_recovery_object)
        if {key: value for key, value in record.items() if key != "maintenance"} != {**original, "status": "rolled-back"}:
            raise _InvalidRecovery("invalid-maintenance", "Completed reconciliation differs from its original evidence")
    changes = _recovery_changes(record, ctx)
    for item in changes:
        if set(item) - {"path", "before", "after", "links", "reason"}:
            raise _InvalidRecovery("unsupported-change", "Recovery journal contains an unsupported change kind", item["path"])
    return changes


def maintenance_record(ctx: Context, node: dict | None) -> dict | None:
    """Validate the complete bounded maintenance envelope before reading paths.

    Version 2 is a roll-forward reconciliation, never a force-clear. Older
    binaries reject its recovery version and their ordinary writes see pending.
    The final v1 wrapper retains the exact original file plus the full envelope.
    """
    if node is None:
        return None
    try:
        _recovery_node(node, False)
        if node["kind"] != "file":
            raise ValueError("journal must be a file")
        record = json.loads(node_bytes(node), object_pairs_hook=_recovery_object)
        if not isinstance(record, dict) or type(record.get("version")) is not int:
            raise ValueError("invalid journal version")
        if record.get("state") != str(ctx.state) or record.get("scope", ctx.scope) != ctx.scope:
            raise ValueError("journal context mismatch")
        if record.get("status") not in ("applying", "needs-recovery", "committed", "rolled-back"):
            raise ValueError("unknown journal status")
        if record["version"] == 1:
            if record["status"] in ("committed", "rolled-back"):
                _validated_v1_changes(record, ctx)
                return None
            _maintenance_v1(record, ctx)
        elif record["version"] == 3:
            from .runtime_transactions import validate_record
            validate_record(ctx, record)
            if record["status"] in ("committed", "rolled-back"):
                return None
            raise SkillError("External runtime recovery requires an explicit trusted runtime recovery preview")
        elif record["version"] == 2:
            if set(record) - {"directory_moves"} != {"version", "status", "state", "scope", "changes", "original", "dispositions", "kind"}:
                raise ValueError("invalid reconciliation fields")
            if record["kind"] != "reconciliation" or record["status"] != "applying":
                raise ValueError("unsupported reconciliation kind/status")
            _recovery_node(record["original"], False)
            original = json.loads(node_bytes(record["original"]), object_pairs_hook=_recovery_object)
            if (type(original.get("version")) is not int or original["version"] != 1
                    or original.get("state") != str(ctx.state)
                    or original.get("scope", ctx.scope) != ctx.scope
                    or original.get("status") not in ("applying", "needs-recovery")):
                raise ValueError("invalid original recovery evidence")
            _maintenance_v1(original, ctx)
            _recovery_changes(record, ctx)
            choices = record["dispositions"]
            if not isinstance(choices, dict) or len(choices) > MAX_FILES:
                raise ValueError("invalid conflict dispositions")
            original_paths = {item["path"] for item in original["changes"]}
            for path, choice in choices.items():
                if path not in original_paths or choice != "preserve-external":
                    raise ValueError("invalid preserved conflict")
            allowed = original_paths | {str(ctx.state / "state.json")}
            if any(item["path"] not in allowed or item["path"] in choices for item in record["changes"]):
                raise ValueError("reconciliation writes outside original evidence/catalog")
            _directory_moves(record, ctx)
        else:
            raise ValueError("unsupported journal version")
        return record if record["status"] in ("applying", "needs-recovery") else None
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError, SkillError) as exc:
        raise SkillError("Invalid maintenance journal; preserve evidence and repair it before retrying") from exc


def _directory_moves(record, ctx):
    """Validate progress before any backup/destination inspection."""
    moves = record.get("directory_moves", [])
    if not isinstance(moves, list) or len(moves) > MAX_FILES:
        raise ValueError("invalid directory move progress")
    changes = {item["path"]: item for item in record["changes"]}
    backup_changes = []
    seen = set()
    for move in moves:
        if not isinstance(move, dict) or set(move) != {"path", "backup", "identity"}:
            raise ValueError("invalid directory move fields")
        path, backup = _recovery_path(move["path"]), _recovery_path(move["backup"])
        item = changes.get(str(path))
        if (item is None or item["before"] is None
                or not (item["before"]["kind"] == "dir" or item["after"] is not None and item["after"]["kind"] == "dir")
                or backup.parent != path.parent
                or not re.fullmatch(r"\.omarchy-skills-recovery-[0-9a-f]{32}", backup.name)
                or str(path) in seen or str(backup) in seen):
            raise ValueError("invalid directory move route")
        identity = move["identity"]
        if not isinstance(identity, list) or len(identity) != 2 or any(type(value) is not int or value < 0 for value in identity):
            raise ValueError("invalid directory move identity")
        backup_changes.append({**item, "path": str(backup)})
        seen.update((str(path), str(backup)))
    if moves:
        _recovery_changes({"changes": [*record["changes"], *backup_changes]}, ctx)
    return moves


def reconciliation_record(plan: Plan) -> dict:
    retained = plan.reconciliation
    if retained.get("version") == 2:
        return retained
    return {"version": 2, "kind": "reconciliation", "status": "applying",
            "state": str(plan.ctx.state), "scope": plan.ctx.scope,
            "original": retained["original"], "dispositions": retained["dispositions"],
            "changes": [change.record() for change in plan.changes]}


def reconciliation_evidence(ctx: Context, record: dict) -> tuple[Path, dict]:
    maintenance_record(ctx, json_node(record))
    # Approval is immutable; directory rename progress belongs only to the active
    # journal/completed wrapper and never changes the retained approval hash.
    node = json_node({key: value for key, value in record.items() if key != "directory_moves"})
    name = hashlib.sha256(node_bytes(node)).hexdigest() + ".json"
    return ctx.state / "recovery-evidence" / name, node


def check_reconciliation_evidence(path: Path, expected: dict) -> dict | None:
    no_links(path)
    if exists(path.parent):
        info = path.parent.stat(follow_symlinks=False)
        if not path.parent.is_dir() or info.st_uid != os.getuid() or info.st_mode & 0o777 != 0o700:
            raise SkillError(f"Recovery evidence directory must be owned by you with mode 0700: {path.parent}")
    current = snapshot(path)
    if current is not None:
        info = path.stat(follow_symlinks=False)
        if current != expected or info.st_uid != os.getuid():
            raise SkillError(f"Recovery evidence collision; preserve it and repair the artifact without overwriting: {path}")
    return current


def prepare_directory_moves(plan, record):
    """Approve bounded, absent sibling routes before persisting any evidence."""
    moves = list(record.get("directory_moves", []))
    existing = {item["path"] for item in moves}
    prepared = {}
    for change in plan.changes:
        if (str(change.path) not in existing and change.before is not None
                and (change.before["kind"] == "dir" or change.after is not None and change.after["kind"] == "dir")):
            backup = change.path.parent / (".omarchy-skills-recovery-" + uuid.uuid4().hex)
            move = {"path": str(change.path), "backup": str(backup), "identity": list(change.before_identity)}
            prepared[change.path] = move
            moves.append(move)
    prospective = {**record, "directory_moves": moves}
    maintenance_record(plan.ctx, json_node(prospective))
    original = json.loads(node_bytes(record["original"]), object_pairs_hook=_recovery_object)
    completed = {**original, "status": "rolled-back", "maintenance": prospective}
    if len(node_bytes(json_node(completed))) > MAX_BYTES * 40:
        raise SkillError("Completed directory recovery would exceed the recovery read limit")
    for move in prepared.values():
        backup = Path(move["backup"])
        if plan.observe(backup, links=True) is not None:
            raise SkillError(f"Recovery backup already exists: {backup}")
    plan.prepared_directory_moves = prepared


def _sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _replace_reconciliation_directory(plan, change, record):
    move = next((item for item in record.get("directory_moves", []) if item["path"] == str(change.path)), None)
    if (move is None and change.before is not None
            and (change.before["kind"] == "dir" or change.after is not None and change.after["kind"] == "dir")):
        move = plan.prepared_directory_moves[change.path]
        record.setdefault("directory_moves", []).append(move)
        maintenance_record(plan.ctx, json_node(record))
        _plan_journal(plan, record)
    if move is not None:
        backup = Path(move["backup"])
        if not exists(backup):
            plan.verify_roots()
            change.verify_before()
            if entry_identity(change.path) != tuple(move["identity"]):
                raise SkillError(f"Directory move identity changed: {change.path}")
            os.rename(change.path, backup)
            _sync_directory(change.path.parent)
            plan.record_written(backup, change.before, entry_identity(backup), links=change.links)
            plan.record_written(change.path, None, None, links=change.links)
        elif snapshot(change.path, links=change.links) is not None:
            raise SkillError(f"Directory move destination changed: {change.path}")
    plan.verify_roots()
    replace(change.path, change.after, links=change.links)


def apply_reconciliation(plan: Plan) -> dict:
    """Apply an approved maintenance plan under the existing filesystem lock.

    A failure deliberately keeps the forward journal pending. Each write can be
    resumed from its recorded before/after state or a proven directory move.
    The maintenance builder rechecks catalog consistency before resumption.
    """
    if not plan.details.get("ready"):
        raise SkillError("Choose preserve-external explicitly for every recovery conflict")
    with locked(plan.ctx):
        plan.verify_evidence()
        for change in plan.changes:
            change.verify_before()
        record = reconciliation_record(plan)
        # Persist append-only evidence independently of the replaceable journal.
        evidence_path, evidence_node = reconciliation_evidence(plan.ctx, record)
        original = json.loads(node_bytes(record["original"]), object_pairs_hook=_recovery_object)
        completed = {**original, "status": "rolled-back", "maintenance": record}
        _validated_v1_changes(completed, plan.ctx)
        if len(node_bytes(json_node(completed))) > MAX_BYTES * 40:
            raise SkillError("Completed reconciliation would exceed the recovery read limit")
        if check_reconciliation_evidence(evidence_path, evidence_node) is None:
            replace(evidence_path, evidence_node)
            plan.record_written(evidence_path, evidence_node, entry_identity(evidence_path))
        evidence_identity = entry_identity(evidence_path)
        plan.begin_writes()
        _plan_journal(plan, record)
        written = {evidence_path: (evidence_node, evidence_identity, False)}
        for change in plan.changes:
            plan.verify_roots()
            change.verify_before()
            _replace_reconciliation_directory(plan, change, record)
            plan.record_written(change.path, change.after, entry_identity(change.path), links=change.links)
            written[change.path] = (change.after, entry_identity(change.path), change.links)
        plan.verify_retained(written)
        plan.guard_directory_backups(record)
        plan.verify_retained(written)
        check_reconciliation_evidence(evidence_path, evidence_node)
        completed["maintenance"] = record
        _validated_v1_changes(completed, plan.ctx)
        _plan_journal(plan, completed)
        # Cleanup follows finalization. An interruption here leaves only a
        # recorded redundant backup, never a partially removed live destination.
        for move in record.get("directory_moves", []):
            backup = Path(move["backup"])
            before = next(item["before"] for item in record["changes"] if item["path"] == move["path"])
            if entry_identity(backup) == tuple(move["identity"]) and snapshot(backup, links=True) == before:
                replace(backup, None, links=True)
    return {"status": "reconciled", **plan.preview()}
