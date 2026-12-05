"""Private coordination of a retained filesystem Plan and one utility mutation.

No capability or application entry point lives here. Recovery executable inputs
come from the caller, never from journal data. The utility is the only settings
writer and owns its separate field lock.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat

from . import storage
from .common import Context, SkillError, digest, json_node, node_bytes, no_links, read_bytes, snapshot
from .runtime_profiles import MAX_BYTES, Mutation, RuntimeBridge, RuntimeProfileError

MAX_JOURNAL = 4 * 1024 * 1024
MAX_CHANGES = 128
KINDS = ("runtime-profile", "runtime-reconciliation")
STATUSES = ("applying", "needs-recovery", "committed", "rolled-back")
EXTERNAL = ("not-started", "in-flight", "saved", "refused", "unknown", "compensating", "compensated", "preserved", "observed-before")


def _require(condition, message="Invalid runtime transaction evidence"):
    if not condition:
        raise SkillError(message)


def _keys(value, keys):
    _require(isinstance(value, dict) and set(value) == set(keys))


def _integer(value):
    return type(value) is int and 0 <= value <= 2**53 - 1


def _hash(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _identity(value, *, file=False):
    _keys(value, ("path", "dev", "ino", "size", "sha256") if file else ("dev", "ino", "uid", "mode"))
    _require(all(_integer(value[key]) for key in (("dev", "ino", "size") if file else ("dev", "ino", "uid", "mode"))))
    if file:
        storage._recovery_path(value["path"])
        _require(value["size"] <= 128 * 1024 * 1024 and _hash(value["sha256"]))
    else:
        _require(value["uid"] in (0, os.getuid()) and not value["mode"] & 0o022)


def _parents(value, path):
    expected = list(reversed(path.parents))
    expected = [str(parent) for parent in expected if parent != Path("/")]
    _require(isinstance(value, list) and len(value) <= 64 and [item.get("path") for item in value if isinstance(item, dict)] == expected)
    for item in value:
        _keys(item, ("path", "dev", "ino", "uid", "mode"))
        _identity({key: item[key] for key in ("dev", "ino", "uid", "mode")})
        _require(stat.S_ISDIR(item["mode"]))


def _route(value, path):
    _keys(value, ("parents", "exists", "file", "size"))
    _require(value["exists"] is True and _integer(value["size"]) and value["size"] <= MAX_BYTES)
    _identity(value["file"])
    _require(stat.S_ISREG(value["file"]["mode"]))
    _parents(value["parents"], path)


def _field(value):
    _keys(value, ("profile_present", "present", "value", "fingerprint"))
    _require(type(value["profile_present"]) is bool and type(value["present"]) is bool)
    names = value["value"]
    _require(names is None or isinstance(names, list) and len(names) <= 1024 and
             all(isinstance(name, str) and 0 < len(name) <= 256 and name == name.strip()
                 and "\0" not in name for name in names) and len(names) == len(set(names)))
    _require(value["profile_present"] or not value["present"] and names is None)
    _require(value["present"] or names is None)
    encoded = json.dumps({key: value[key] for key in ("profile_present", "present", "value")},
                         sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    _require(value["fingerprint"] == hashlib.sha256(encoded).hexdigest())


def _json_bounds(value):
    count = 0
    def visit(item, depth):
        nonlocal count
        count += 1
        _require(count <= 32768 and depth <= 64, "Runtime mutation exceeds structural bounds")
        if isinstance(item, dict):
            for key, child in item.items():
                _require(isinstance(key, str))
                visit(key, depth + 1)
                visit(child, depth + 1)
        elif isinstance(item, list):
            for child in item:
                visit(child, depth + 1)
        elif isinstance(item, str):
            _require(len(item.encode("utf-8")) <= MAX_BYTES)
        else:
            _require(item is None or type(item) is bool or type(item) is int and abs(item) <= 2**53 - 1
                     or type(item) is float and math.isfinite(item))
    visit(value, 0)


def validate_mutation(ctx, value):
    """Bounded structural validation only. Does not resolve/import an installation."""
    _json_bounds(value)
    _keys(value, ("protocol", "store", "profile", "installation", "parents", "before", "after",
                  "store_observation", "structural_effects", "prerequisites", "saved_default_only",
                  "effective", "adoption", "node_identity"))
    _require(type(value["protocol"]) is int and value["protocol"] == 1)
    _require(len(json.dumps(value, ensure_ascii=True, allow_nan=False).encode()) <= MAX_BYTES)
    store = storage._recovery_path(value["store"])
    _require(ctx.project is None and any(store.is_relative_to(root) for root in (ctx.home, ctx.config)),
             "Runtime transactions require an existing user-scoped settings store")
    _require(not store.is_relative_to(ctx.state) and not ctx.state.is_relative_to(store), "Runtime store overlaps transaction state")
    profile = value["profile"]
    _require(isinstance(profile, dict))
    if profile.get("scope") == "global":
        _keys(profile, ("scope",))
    else:
        _keys(profile, ("scope", "provider", "model_id"))
        _require(profile["scope"] == "model")
        for key, maximum in (("provider", 160), ("model_id", 512)):
            text = profile[key]
            _require(isinstance(text, str) and 0 < len(text) <= maximum and text == text.strip() and "\0" not in text)
    for key in ("before", "after"):
        _field(value[key])
    _require(value["prerequisites"] == [], "Resolve runtime mutation prerequisites through a separately approved operation")
    _require(value["before"]["present"] or profile["scope"] == "model" and not value["before"]["profile_present"])
    _require(value["saved_default_only"] is True and value["effective"] == value["adoption"] == "unknown")
    _identity(value["node_identity"], file=True)
    installed = value["installation"]
    _keys(installed, ("root", "entry", "manifest", "manifest_route", "source", "route"))
    root = storage._recovery_path(installed["root"])
    _require(installed["entry"] == str(root / "src/resource-management.mjs"))
    _require(_hash(installed["manifest"]) and _hash(installed["source"]))
    _route(installed["manifest_route"], root / "package.json")
    _route(installed["route"], root / "src/resource-management.mjs")
    observed = value["store_observation"]
    _keys(observed, ("route", "fingerprint", "version"))
    _route(observed["route"], store)
    _require(_hash(observed["fingerprint"]) and value["parents"] == observed["route"]["parents"])
    _keys(observed["version"], ("present", "value"))
    _require(type(observed["version"]["present"]) is bool and
             (_integer(observed["version"]["value"]) if observed["version"]["present"] else observed["version"]["value"] is None))
    effects = value["structural_effects"]
    _require(isinstance(effects, list) and len(effects) <= 4096)
    for effect in effects:
        _keys(effect, ("path", "after"))
        path = effect["path"]
        _require(isinstance(path, list) and 1 <= len(path) <= 16 and path[0] in ("version", "resourceDefaults")
                 and all(isinstance(part, str) and 0 < len(part) <= 256 or _integer(part) for part in path))
    return Mutation.from_dict(value)


def _changes(ctx, changes, store):
    _require(isinstance(changes, list) and len(changes) <= MAX_CHANGES)
    _require(len(node_bytes(json_node(changes))) <= 2 * 1024 * 1024, "Runtime filesystem evidence exceeds the two MiB limit")
    storage._recovery_changes({"changes": changes}, ctx)
    for item in changes:
        _keys(item, ("path", "before", "after", "reason", "links"))
        path = Path(item["path"])
        _require(not (store.is_relative_to(path) or path.is_relative_to(store)), "Runtime store overlaps filesystem changes")
        _require(len(item["reason"]) <= 4096)
        _require(all(node is None or node["kind"] in ("file", "symlink") for node in (item["before"], item["after"])),
                 "Runtime transactions currently support regular files and symbolic links only")
        _require(not path.is_relative_to(ctx.state / "recovery-evidence"), "Filesystem changes overlap retained recovery evidence")
    catalog = str(ctx.state / "state.json")
    _require(not any(item["path"] == catalog for item in changes[:-1]), "Catalog changes must be logically last")


def _progress(value, changes, *, recovery=False):
    _keys(value, ("external", "written", "in_flight"))
    allowed = ("not-started", "compensating", "compensated", "preserved", "observed-before", "unknown") if recovery else EXTERNAL[:5]
    _require(value["external"] in allowed)
    written = value["written"]
    _require(isinstance(written, list) and len(written) <= len(changes))
    for index, item in enumerate(written):
        _keys(item, ("index", "identity"))
        _require(type(item["index"]) is int and item["index"] == index)
        identity = item["identity"]
        _require(identity is None or isinstance(identity, list) and len(identity) == 2 and all(_integer(x) for x in identity))
        _require((changes[index]["after"] is None) == (identity is None))
    flight = value["in_flight"]
    _require(flight is None or type(flight) is int and flight == len(written) and flight < len(changes))


def _validate_record(ctx, record):
    """Validate v3 kinds before any destination read or executable invocation."""
    _require(isinstance(record, dict) and type(record.get("version")) is int and record["version"] == 3)
    kind = record.get("kind")
    _require(kind in KINDS)
    base = ("version", "kind", "status", "scope", "state", "changes", "progress")
    _keys(record, (*base, "mutation", "before_identities") if kind == "runtime-profile" else
          (*base, "original", "dispositions", "field_disposition", "field_observation"))
    _require(record["status"] in STATUSES and record["state"] == str(ctx.state) and record["scope"] == ctx.scope)
    _require(len(node_bytes(json_node(record))) <= MAX_JOURNAL, "Runtime journal exceeds bounded read limit")
    if kind == "runtime-profile":
        mutation = validate_mutation(ctx, record["mutation"])
        identities = record["before_identities"]
        _require(isinstance(identities, list) and isinstance(record["changes"], list) and len(identities) == len(record["changes"]))
        for identity, change in zip(identities, record["changes"]):
            _require(identity is None or isinstance(identity, list) and len(identity) == 2 and all(_integer(x) for x in identity))
            _require((change["before"] is None) == (identity is None))
    else:
        storage._recovery_node(record["original"], False)
        _require(record["original"] is not None and record["original"]["kind"] == "file")
        original = json.loads(node_bytes(record["original"]), object_pairs_hook=storage._recovery_object)
        _require(isinstance(original, dict) and original.get("kind") == "runtime-profile" and original.get("status") in ("applying", "needs-recovery"))
        validate_record(ctx, original)
        mutation = Mutation.from_dict(original["mutation"])
        _require(record["field_disposition"] in ("restore-before", "preserve-external"))
        observed = record["field_observation"]
        _keys(observed, ("field", "route", "store_fingerprint", "installation", "node_identity"))
        _field(observed["field"])
        _route(observed["route"], Path(mutation.details["store"]))
        _require(_hash(observed["store_fingerprint"]) and observed["installation"] == mutation.details["installation"]
                 and observed["node_identity"] == mutation.details["node_identity"]
                 and observed["route"]["parents"] == mutation.details["parents"])
        if record["field_disposition"] == "restore-before":
            _require(observed["field"] in (mutation.before.as_dict(), mutation.after.as_dict()))
        choices = record["dispositions"]
        _require(isinstance(choices, dict) and len(choices) <= MAX_CHANGES)
        paths = {item["path"] for item in original["changes"]}
        _require(all(path in paths and choice == "preserve-external" for path, choice in choices.items()))
        _require(all(item["path"] in paths | {str(ctx.state / "state.json")} and item["path"] not in choices for item in record["changes"]))
    _changes(ctx, record["changes"], Path(mutation.details["store"]))
    _progress(record["progress"], record["changes"], recovery=kind == "runtime-reconciliation")
    progress = record["progress"]
    if kind == "runtime-profile":
        noncatalog = sum(item["path"] != str(ctx.state / "state.json") for item in record["changes"])
        count = len(progress["written"])
        _require(count <= noncatalog or progress["external"] == "saved")
        _require(progress["external"] == "not-started" or count >= noncatalog)
        _require(progress["in_flight"] != noncatalog or noncatalog == len(record["changes"]) or progress["external"] == "saved")
    else:
        _require(not progress["written"] and progress["in_flight"] is None or progress["external"] in ("compensated", "preserved", "observed-before"))
        if record["field_disposition"] == "preserve-external":
            _require(progress["external"] in ("not-started", "preserved"))
        else:
            _require(progress["external"] != "preserved")
            if progress["external"] == "observed-before":
                _require(record["field_observation"]["field"] == mutation.before.as_dict())
            elif progress["external"] in ("compensating", "compensated", "unknown"):
                _require(record["field_observation"]["field"] == mutation.after.as_dict())
    if record["status"] in ("committed", "rolled-back"):
        _require(record["progress"]["in_flight"] is None and len(record["progress"]["written"]) == len(record["changes"]))
        _require(record["progress"]["external"] in (("saved",) if kind == "runtime-profile" else ("compensated", "preserved", "observed-before")))
        _require(record["status"] == ("committed" if kind == "runtime-profile" else "rolled-back"))
    return mutation


def validate_record(ctx, record):
    try:
        return _validate_record(ctx, record)
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError, UnicodeError, OverflowError) as error:
        raise SkillError("Invalid runtime transaction evidence; preserve it for repair") from error


def journal_status(ctx, record):
    """Read-only external recovery dispatch used by storage; never starts Node."""
    validate_record(ctx, record)
    pending = record["status"] in ("applying", "needs-recovery")
    return {"status": "external-recovery" if pending else "completed", "pending": pending,
            "writes_blocked": pending, "write_block_reason": "Use a trusted runtime recovery preview" if pending else None,
            "kind": record["kind"], "external_progress": record["progress"]["external"],
            "retainedDispositions": copy.deepcopy(record.get("dispositions", {})) if pending else {}}


def _ordered(changes, ctx):
    return sorted(changes, key=lambda change: change.path == ctx.state / "state.json")


def _check(plan, written):
    plan.verify_roots()
    for path, expected, mode in plan.guards:
        actual = storage.guarded_snapshot(path, mode)
        wanted = written[path][0] if path in written else None
        if digest(actual) != (digest(wanted) if path in written else expected):
            raise SkillError(f"Source or state changed since preview: {path}")
    for path, expected in getattr(plan, "entry_guards", []):
        if storage.entry_identity(path) != (written[path][1] if path in written else expected):
            raise SkillError(f"Entry changed since preview: {path}")
    for (path, tree), (node, identity) in getattr(plan, "observations", {}).items():
        wanted, stamp = (written[path][:2] if path in written else (node, identity))
        if storage.entry_identity(path) != stamp or snapshot(path, links=tree) != wanted:
            raise SkillError(f"Retained Plan evidence changed: {path}")
    for directory, expected in getattr(plan, "dependency_guards", []):
        from .catalog import _dependency_entries
        if _dependency_entries(directory) != expected:
            raise SkillError(f"Adapter dependency inventory changed: {directory}")
    for path, expected in getattr(plan, "executables", {}).items():
        from .native_qualification import executable_stamp
        if executable_stamp(path) != expected:
            raise SkillError(f"Native executable changed: {path}")
    for path, (node, identity, links) in written.items():
        if storage.entry_identity(path) != identity or snapshot(path, links=links) != node:
            raise SkillError(f"Written transaction entry changed: {path}")


def _persist(plan, record):
    validate_record(plan.ctx, record)
    storage._plan_journal(plan, record)


def _write(plan, record, change, index, written):
    _check(plan, written)
    change.verify_before()
    record["progress"]["in_flight"] = index
    _persist(plan, record)
    _check(plan, written)
    change.verify_before()
    storage.replace(change.path, change.after, links=change.links)
    identity = storage.entry_identity(change.path)
    _require(snapshot(change.path, links=change.links) == change.after, f"Write readback failed: {change.path}")
    written[change.path] = (change.after, identity, change.links)
    plan.record_written(change.path, change.after, identity, links=change.links)
    record["progress"]["written"].append({"index": index, "identity": list(identity) if identity else None})
    record["progress"]["in_flight"] = None
    _persist(plan, record)


def _bridge_matches(bridge, mutation):
    _require(isinstance(bridge, RuntimeBridge) and bridge.node_identity == mutation.details["node_identity"], "Trusted runtime executable does not match the journal")
    _require(bridge.package_root is None or bridge.package_root == mutation.details["installation"]["root"], "Trusted runtime installation does not match the journal")


def _observe(bridge, mutation):
    _bridge_matches(bridge, mutation)
    # Supply the existing protocol's expected installation on inspection too.
    # The helper checks it BEFORE import, so changed package code never runs
    # merely to discover that it differs from the retained transaction.
    observed = bridge._call("inspect", Path(mutation.details["store"]), mutation.profile,
                            expected_installation=mutation.details["installation"])
    observed["node_identity"] = copy.deepcopy(bridge.node_identity)
    _require(observed["installation"] == mutation.details["installation"] and
             observed["route"]["parents"] == mutation.details["parents"], "Runtime installation or store route changed")
    _require(observed["route"]["exists"], "Runtime settings store is missing")
    return {key: copy.deepcopy(observed[key]) for key in
             ("field", "route", "store_fingerprint", "installation", "node_identity")}


@dataclass(frozen=True)
class RuntimeOperation:
    """Retains the approved Plan subclass and a private copy of one mutation."""
    plan: storage.Plan
    mutation: Mutation
    signature: str

    def preview(self):
        return {**self.plan.preview(), "runtime": {"store": self.mutation.details["store"],
                "profile": self.mutation.profile.as_dict(), "before": self.mutation.before.as_dict(),
                "after": self.mutation.after.as_dict(), "structuralEffects": copy.deepcopy(self.mutation.details["structural_effects"]),
                "savedDefaultOnly": True, "effective": "unknown", "adoption": "unknown"}}


def _signature(plan, mutation):
    return digest({"changes": [change.record() for change in plan.changes], "mutation": mutation.as_dict(),
                   "guards": [(str(path), value, mode) for path, value, mode in plan.guards],
                   "identities": [change.before_identity for change in plan.changes]})


def _forward_record(plan, mutation):
    changes = _ordered(plan.changes, plan.ctx)
    return {"version": 3, "kind": "runtime-profile", "status": "applying", "state": str(plan.ctx.state),
            "scope": plan.ctx.scope, "mutation": mutation.as_dict(), "changes": [change.record() for change in changes],
            "before_identities": [list(change.before_identity) if change.before_identity else None for change in changes],
            "progress": {"external": "not-started", "written": [], "in_flight": None}}


def _recovery_budget(ctx, record, catalog_node=None):
    """Reserve the nested original, restoration nodes and bounded helper readback.

    Recovery embeds the raw forward journal as a base64 node. Its cap therefore
    cannot be inferred from the forward changes alone. Maximal progress and all
    path choices overestimate every partial-write combination. Two helper read
    limits cover the observation plus pretty-print expansion of its fixed schema.
    """
    maximum = 2**53 - 1
    original = copy.deepcopy(record)
    original["status"] = "needs-recovery"
    original["progress"] = {"external": "saved", "in_flight": None,
        "written": [{"index": index, "identity": [maximum, maximum] if change["after"] else None}
                    for index, change in enumerate(original["changes"])]}
    restore = [{"path": change["path"], "before": change["after"], "after": change["before"],
                "reason": "restore recorded runtime transaction and reconcile ownership",
                "links": change["path"] != str(ctx.state / "state.json")} for change in original["changes"]]
    if original["changes"]:
        from .maintenance import ownership_release_budget
        state_path = str(ctx.state / "state.json")
        nodes = [catalog_node if catalog_node is not None else snapshot(ctx.state / "state.json")]
        for change in original["changes"]:
            if change["path"] == state_path:
                nodes.extend((change["before"], change["after"]))
        budgets = [budget for node in nodes if node is not None
                   if (budget := ownership_release_budget(ctx, node)) is not None]
        if budgets:
            largest = max(budgets, key=lambda node: len(node_bytes(node)))
            # Preservation may introduce a catalog correction even when the
            # original operation did not change that file.
            restore = [change for change in restore if change["path"] != state_path]
            restore.append({"path": state_path, "before": largest, "after": largest,
                "reason": "restore recorded runtime transaction and reconcile ownership", "links": False})
    _require(len(restore) <= MAX_CHANGES, "Runtime recovery path limit requires space for catalog ownership reconciliation")
    _require(len(node_bytes(json_node(restore))) <= 2 * 1024 * 1024,
             "Runtime recovery filesystem evidence would exceed the two MiB limit; narrow filesystem changes")
    projected = {"version": 3, "kind": "runtime-reconciliation", "status": "needs-recovery",
        "scope": ctx.scope, "state": str(ctx.state), "original": json_node(original), "changes": restore,
        "dispositions": {change["path"]: "preserve-external" for change in restore},
        "field_disposition": "preserve-external",
        "field_observation": {"boundedHelperObservation": " " * (2 * MAX_BYTES)},
        "progress": {"external": "observed-before", "in_flight": None,
            "written": [{"index": index, "identity": [maximum, maximum] if change["after"] else None}
                        for index, change in enumerate(restore)]}}
    _require(len(node_bytes(json_node(projected))) <= MAX_JOURNAL,
             "Runtime recovery evidence would exceed the four MiB limit; narrow filesystem changes")


def _guard_recovery_catalog(plan):
    if not plan.changes:
        return
    path = plan.ctx.state / "state.json"
    identity = storage.entry_identity(path)
    node = snapshot(path)
    _require(storage.entry_identity(path) == identity, "Catalog changed during runtime recovery admission")
    plan.guards.append((path, digest(node), False))
    guards = getattr(plan, "entry_guards", [])
    plan.entry_guards = [*guards, (path, identity)]
    return node


def prepare(plan: storage.Plan, mutation: Mutation) -> RuntimeOperation:
    """Compose an already prepared utility mutation; never replans filesystem work."""
    _require(isinstance(plan, storage.Plan) and isinstance(mutation, Mutation), "Expected a retained Plan and one prepared Mutation")
    retained = validate_mutation(plan.ctx, mutation.as_dict())
    _changes(plan.ctx, [change.record() for change in _ordered(plan.changes, plan.ctx)], Path(retained.details["store"]))
    catalog_node = _guard_recovery_catalog(plan)
    _recovery_budget(plan.ctx, _forward_record(plan, retained), catalog_node)
    _require(not storage.recovery_status(plan.ctx)["writes_blocked"], "Resolve pending recovery before preparing runtime changes")
    return RuntimeOperation(plan, retained, _signature(plan, retained))


def apply(operation: RuntimeOperation, bridge: RuntimeBridge):
    _require(isinstance(operation, RuntimeOperation), "Apply requires the retained runtime operation")
    plan, mutation = operation.plan, operation.mutation
    _require(operation.signature == _signature(plan, mutation), "Retained runtime operation changed")
    _bridge_matches(bridge, mutation)
    changes = _ordered(plan.changes, plan.ctx)
    record = _forward_record(plan, mutation)
    validate_record(plan.ctx, record)
    _recovery_budget(plan.ctx, record)
    written = {}
    _check(plan, written)
    with storage.locked(plan.ctx):
        _require(not storage.recovery_status(plan.ctx)["writes_blocked"], "Pending recovery blocks runtime changes")
        _check(plan, written)
        for change in changes:
            change.verify_before()
        observed = _observe(bridge, mutation)
        _require(observed["field"] == mutation.before.as_dict(), "Runtime selected field changed since preview")
        # Full file identity is deliberately not an apply guard: utility-locked
        # expected fields preserve cooperating saves to unrelated settings.
        plan.begin_writes()
        _persist(plan, record)
        try:
            for index, change in enumerate(changes):
                if change.path != plan.ctx.state / "state.json":
                    _write(plan, record, change, index, written)
            _check(plan, written)
            record["progress"]["external"] = "in-flight"
            _persist(plan, record)
            result = bridge.apply(mutation)
            _require(result.get("outcome") in ("saved-default", "unchanged") and result.get("field") == mutation.after.as_dict(), "Unexpected utility save response")
            record["progress"]["external"] = "saved"
            _persist(plan, record)
            _require(_observe(bridge, mutation)["field"] == mutation.after.as_dict(), "Runtime selected field changed after save")
            for index, change in enumerate(changes):
                if change.path == plan.ctx.state / "state.json":
                    _write(plan, record, change, index, written)
            _check(plan, written)
            plan.verify_written(written)
            _require(_observe(bridge, mutation)["field"] == mutation.after.as_dict(), "Runtime selected field changed before commit")
            record["status"] = "committed"
            _persist(plan, record)
        except BaseException as error:
            # Never erase a pending external outcome or automatically compensate
            # a save. Both require a separate, explicit recovery preview.
            if isinstance(error, RuntimeProfileError) and record["progress"]["external"] == "in-flight":
                record["progress"]["external"] = "unknown" if error.outcome == "unknown" else "refused"
            record["status"] = "needs-recovery"
            try:
                _persist(plan, record)
            except (OSError, SkillError):
                pass
            raise
    return {"status": "committed", **operation.preview(), "outcome": result["outcome"]}


@dataclass(frozen=True)
class RuntimeRecovery:
    plan: storage.Plan
    mutation: Mutation
    record: dict
    signature: str
    evidence_path: Path
    evidence_node: dict

    def preview(self):
        value = self.plan.preview()
        value.update(evidencePath=str(self.evidence_path), runtime={
            "store": self.mutation.details["store"], "profile": self.mutation.profile.as_dict(),
            "observed": copy.deepcopy(self.record["field_observation"]["field"]),
            "disposition": self.record["field_disposition"],
            "compensationRequired": self.record["field_disposition"] == "restore-before" and
                self.record["field_observation"]["field"] != self.mutation.before.as_dict(),
            "structuralEffectsMayRemain": bool(self.mutation.details["structural_effects"]),
            "effective": "unknown", "adoption": "unknown"})
        return value


def _read_record(ctx):
    path = ctx.state / "transaction.json"
    try:
        no_links(path)
        raw = read_bytes(path, MAX_JOURNAL)
        record = json.loads(raw, object_pairs_hook=storage._recovery_object)
        validate_record(ctx, record)
        return record
    except (ValueError, UnicodeError, RecursionError, OSError) as error:
        raise SkillError("Runtime recovery evidence is unreadable or malformed; preserve it for repair") from error


def _approval(ctx, record):
    node = json_node({key: value for key, value in record.items() if key not in ("progress", "status")})
    return ctx.state / "recovery-evidence" / (hashlib.sha256(node_bytes(node)).hexdigest() + ".json"), node


def recovery_preview(ctx: Context, bridge: RuntimeBridge, *, field_disposition: str,
                     dispositions: dict | None = None) -> RuntimeRecovery:
    """Preview explicit field compensation/preservation and filesystem restoration.

    Even an unknown writer outcome needs an explicit field choice. Equality with
    after never finalizes a transaction automatically. Neither-value outcomes can
    only be preserved, with independent catalog ownership reconciliation.
    """
    from . import maintenance
    plan = maintenance.MaintenancePlan(ctx, "Recover runtime profile transaction")
    journal = plan.observe(ctx.state / "transaction.json", links=False)
    active = _read_record(ctx)
    _require(json.loads(node_bytes(journal), object_pairs_hook=storage._recovery_object) == active, "Runtime journal changed during preview")
    _require(active["status"] in ("applying", "needs-recovery"), "No pending runtime transaction")
    original_node = journal if active["kind"] == "runtime-profile" else active["original"]
    original = json.loads(node_bytes(original_node), object_pairs_hook=storage._recovery_object)
    mutation = validate_record(ctx, original)
    observed = _observe(bridge, mutation)
    _require(field_disposition in ("restore-before", "preserve-external"), "Choose restore-before or preserve-external explicitly")
    field = observed["field"]
    _require(field_disposition != "restore-before" or field in (mutation.before.as_dict(), mutation.after.as_dict()),
             "Selected field has intervening edits; preview preserve-external or repair the field explicitly")
    choices = {} if dispositions is None else copy.deepcopy(dispositions)
    _require(isinstance(choices, dict) and all(choice == "preserve-external" for choice in choices.values()), "Invalid filesystem recovery dispositions")
    overlay, conflicts, readbacks = {}, set(), []
    state_path = ctx.state / "state.json"
    # Resumption retains previously approved preservation choices. A new edit to
    # a restoration path may be preserved only through a fresh explicit preview.
    previous = active.get("dispositions", {})
    _require(all(choices.get(path) == choice for path, choice in previous.items()), "Retain previously approved preserve-external choices")
    resumed_targets = {item["path"]: item["after"] for item in active["changes"]} if active["kind"] == "runtime-reconciliation" else {}
    original_written = {item["index"]: item["identity"] for item in original["progress"]["written"]}
    resumed_written = {active["changes"][item["index"]]["path"]: item["identity"] for item in active["progress"]["written"]} if active["kind"] == "runtime-reconciliation" else {}
    for index, item in enumerate(original["changes"]):
        path = Path(item["path"])
        # A new leaf symlink is an external conflict, not permission to follow it.
        # Ancestors and the catalog retain strict no-symlink handling.
        current = plan.observe(path, links=path != state_path)
        state = "before" if current == item["before"] else "after" if current == item["after"] else "neither"
        identity = storage.entry_identity(path)
        identity = list(identity) if identity else None
        expected_identity = original["before_identities"][index] if state == "before" else original_written.get(index, identity)
        identity_drift = state != "neither" and identity != expected_identity
        # The catalog does not own its own inode. Exact recorded catalog bytes
        # can be restored manually; validate all referenced ownership below and
        # bind approval to the freshly observed inode instead of demanding an
        # irretrievably replaced metadata inode.
        if identity_drift and path != state_path:
            state = "neither"
        if str(path) in resumed_targets and current == resumed_targets[str(path)] and (
                str(path) not in resumed_written or identity == resumed_written[str(path)]):
            state = "recovery-after"
        if state == "neither" or str(path) in previous:
            conflicts.add(path)
            overlay[path] = current
        else:
            overlay[path] = item["before"]
        readbacks.append({"path": str(path), "state": state, "observedHash": digest(current),
                          "observedIdentity": identity, "identityDrift": identity_drift})
    _require(set(choices) <= {str(path) for path in conflicts}, "Disposition does not name a current recovery conflict")
    _require(state_path not in conflicts, "Catalog has intervening edits; restore a recorded catalog node before recovery")
    current_state = plan.observe(state_path, links=False)
    data = maintenance._decode(ctx, overlay.get(state_path, current_state))
    corrections = maintenance._release_conflicts(plan, data, conflicts)
    if corrections:
        overlay[state_path] = json_node(data)
    maintenance._consistent(plan, data, overlay)
    write_modes = {Path(item["path"]): item["links"] for item in original["changes"]}
    for path, target in overlay.items():
        if path not in conflicts:
            plan.add(path, target, "restore recorded runtime transaction and reconcile ownership", links=write_modes.get(path, False))
    maintenance._guard_adapter_restorations(plan, original)
    plan.changes = _ordered(plan.changes, ctx)
    missing = sorted(str(path) for path in conflicts if str(path) not in choices)
    plan.details = {"ready": not missing, "requiredDispositions": missing,
                    "preservedPaths": sorted(map(str, conflicts)), "ownershipCorrections": corrections,
                    "filesystemReadback": readbacks,
                    "externalProgress": active["progress"]["external"],
                    "fieldState": "before" if field == mutation.before.as_dict() else "after" if field == mutation.after.as_dict() else "neither"}
    record = {"version": 3, "kind": "runtime-reconciliation", "status": "applying", "scope": ctx.scope,
              "state": str(ctx.state), "original": copy.deepcopy(original_node),
              "changes": [change.record() for change in plan.changes], "dispositions": choices,
              "field_disposition": field_disposition, "field_observation": observed,
              "progress": {"external": "not-started", "written": [], "in_flight": None}}
    validate_record(ctx, record)
    evidence_path, evidence_node = _approval(ctx, record)
    existing = storage.check_reconciliation_evidence(evidence_path, evidence_node)
    _require(plan.observe(evidence_path, links=False) == existing, "Runtime recovery evidence changed")
    signature = digest({"operation": _signature(plan, mutation), "record": record})
    return RuntimeRecovery(plan, mutation, record, signature, evidence_path, evidence_node)


def _retain_approval(operation):
    plan, path, node = operation.plan, operation.evidence_path, operation.evidence_node
    current = storage.check_reconciliation_evidence(path, node)
    if current is None:
        storage.ensure_parent(path)
        # Append-only artifacts use exclusive creation, never replacement. A
        # crash can leave an incomplete artifact, which must be repaired rather
        # than silently overwritten on a later preview.
        storage.materialize(path, node)
        storage._sync_directory(path.parent)
    plan.record_written(path, node, storage.entry_identity(path))


def recovery_apply(operation: RuntimeRecovery, bridge: RuntimeBridge):
    _require(isinstance(operation, RuntimeRecovery), "Recovery requires the retained runtime recovery preview")
    plan, mutation = operation.plan, operation.mutation
    _require(operation.signature == digest({"operation": _signature(plan, mutation), "record": operation.record}), "Retained runtime recovery changed")
    _require(plan.details["ready"], "Choose every filesystem conflict disposition before recovery")
    _bridge_matches(bridge, mutation)
    record = copy.deepcopy(operation.record)
    written = {}
    with storage.locked(plan.ctx):
        _check(plan, written)
        _read_record(plan.ctx)
        _require(_observe(bridge, mutation) == record["field_observation"], "Runtime field/store identity changed since recovery preview")
        for change in plan.changes:
            change.verify_before()
        plan.begin_writes()
        _retain_approval(operation)
        _check(plan, written)
        _persist(plan, record)
        try:
            if record["field_disposition"] == "preserve-external":
                record["progress"]["external"] = "preserved"
            elif record["field_observation"]["field"] == mutation.before.as_dict():
                record["progress"]["external"] = "observed-before"
            else:
                record["progress"]["external"] = "compensating"
                _persist(plan, record)
                response = bridge.compensate(mutation)
                _require(response.get("outcome") in ("compensated", "unchanged") and response.get("field") == mutation.before.as_dict(), "Unexpected utility compensation response")
                record["progress"]["external"] = "compensated"
            _persist(plan, record)
            expected = (record["field_observation"]["field"] if record["field_disposition"] == "preserve-external"
                        else mutation.before.as_dict())
            _require(_observe(bridge, mutation)["field"] == expected, "Runtime field changed during recovery")
            for index, change in enumerate(plan.changes):
                _write(plan, record, change, index, written)
            _check(plan, written)
            plan.verify_written(written)
            _require(_observe(bridge, mutation)["field"] == expected, "Runtime field changed before recovery completion")
            record["status"] = "rolled-back"
            _persist(plan, record)
        except BaseException:
            record["status"] = "needs-recovery"
            if record["progress"]["external"] == "compensating":
                record["progress"]["external"] = "unknown"
            try:
                _persist(plan, record)
            except (OSError, SkillError):
                pass
            raise
    return {"status": "reconciled", **operation.preview()}
