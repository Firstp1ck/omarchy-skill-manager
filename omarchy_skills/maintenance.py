"""Explicit conflict preservation and constrained restoration of saved v1 state."""
from __future__ import annotations

import json
import hashlib
from pathlib import Path

from . import activation, catalog, environments, manager, native_settings, storage
from .common import (Context, SkillError, digest, file_node, json_node, node_bytes, snapshot,
                     symlink_node)
from .skills import inspect_source


class MaintenancePlan(storage.Plan):
    def __init__(self, ctx, title):
        super().__init__(ctx, title=title)
        self.evidence = {}
        self.routes = {}
        self.dependency_guards = []
        self.instances = ()
        self.environ = None
        self.details = {}
        self.reconciliation = None
        self.started = False
        self.observation_files = 0
        self.observation_bytes = 0

    def observe(self, path, *, links=True, scoped=True):
        storage._recovery_path(str(path))
        if scoped and path != self.ctx.state / "transaction.json":
            storage._recovery_changes({"changes": [{"path": str(path), "before": None,
                "after": None, "links": links, "reason": "maintenance evidence"}]}, self.ctx)
        if path not in self.evidence and (self.observation_files >= storage.MAX_FILES or self.observation_bytes >= storage.MAX_BYTES):
            raise SkillError(f"Maintenance observation budget exhausted at {path}; use manual repair before retrying")
        identity = storage.entry_identity(path)
        node = snapshot(path, links=links)
        if identity != storage.entry_identity(path):
            raise SkillError(f"Entry changed during preview: {path}")
        evidence = (node, identity, links)
        if path in self.evidence and self.evidence[path] != evidence:
            raise SkillError(f"Entry changed during preview: {path}")
        if path not in self.evidence:
            count, size, _ = storage._recovery_node(node, links)
            self.observation_files += count
            self.observation_bytes += size
            if self.observation_files > storage.MAX_FILES or self.observation_bytes > storage.MAX_BYTES:
                raise SkillError(f"Maintenance observation budget exceeded at {path}; use manual repair before retrying")
        self.evidence[path] = evidence
        for parent in path.parents:
            if parent not in self.routes:
                self.routes[parent] = storage.entry_identity(parent)
        return node

    def verify_roots(self):
        self.verify_evidence()

    def _verify_registry(self, *, own_write=None):
        registry = getattr(self, "registry", None)
        if registry is None:
            return
        observed = environments.detect(self.ctx, instances=self.instances, environ=self.environ)
        expected_data, observed_data = registry.as_dict(), observed.as_dict()
        own_parent = own_write[0].parent if own_write else None
        if own_write:
            path, node, identity, links = own_write
            if storage.entry_identity(path) != identity or snapshot(path, links=links) != node:
                raise SkillError(f"Entry changed during maintenance write: {path}")

        def account(before, after):
            if isinstance(before, dict) and isinstance(after, dict):
                if (own_parent is not None and before.get("kind") == after.get("kind") == "directory"
                        and before.get("physical") == after.get("physical") == str(own_parent)
                        and before.get("identity", [])[:3] == after.get("identity", [])[:3]):
                    # Only this directory's stat metadata changes on our leaf write.
                    # Its child inventory is independently compared below.
                    after["identity"] = before["identity"]
                if (own_write is not None and node is not None and node["kind"] == "file"
                        and before.get("kind") == after.get("kind") == "file"
                        and before.get("physical") == after.get("physical") == str(path)
                        and before.get("path") == after.get("path")
                        and before.get("route") == after.get("route")
                        and tuple(after.get("identity", [])[:2]) == identity
                        and after.get("digest") in (None, hashlib.sha256(node_bytes(node)).hexdigest())
                        and before.get("error") is None and after.get("error") is None):
                    # A verified config reversal legitimately replaces this file.
                    # Other paths, aliases and derived membership still compare.
                    after["identity"] = before["identity"]
                    after["digest"] = before["digest"]
                for key in before.keys() & after.keys():
                    account(before[key], after[key])
            elif isinstance(before, list) and isinstance(after, list):
                for left, right in zip(before, after):
                    account(left, right)

        account(expected_data, observed_data)
        if expected_data != observed_data:
            raise SkillError("Environment evidence changed; rebuild the maintenance preview")
        self.registry = observed

    def record_written(self, path, node, identity, *, links=False):
        if storage.entry_identity(path) != identity or snapshot(path, links=links) != node:
            raise SkillError(f"Entry changed during maintenance write: {path}")
        updated = []
        for directory, expected in self.dependency_guards:
            actual = catalog._dependency_entries(directory)
            target = list(expected)
            if directory == path.parent:
                target = [entry for entry in target if entry[0] != path.name]
                target.extend(entry for entry in actual if entry[0] == path.name)
                target.sort()
            elif path.parent.is_relative_to(directory):
                child = path.relative_to(directory).parts[0]
                # A descendant write changes only that existing directory's mtime.
                current = {entry[0]: entry for entry in actual}
                target = [(*entry[:4], current[child][4], *entry[5:])
                          if entry[0] == child and child in current and current[child][:4] == entry[:4]
                          else entry for entry in target]
            if tuple(target) != actual:
                raise SkillError(f"Adapter dependency inventory changed: {directory}")
            updated.append((directory, actual))
        self.dependency_guards = updated
        self._verify_registry(own_write=(path, node, identity, links))
        if path in self.evidence or path == self.ctx.state / "transaction.json":
            self.evidence[path] = (node, identity, links)
        self.guards = [(entry, digest(node) if entry == path else expected, mode)
                       for entry, expected, mode in self.guards]
        self.entry_guards = [(entry, identity if entry == path else expected)
                             for entry, expected in getattr(self, "entry_guards", [])]
        self.record_created_routes(path)

    def verify_routes(self):
        for parent, identity in self.routes.items():
            if storage.entry_identity(parent) != identity:
                raise SkillError(f"Directory route changed since preview: {parent}")

    def record_created_routes(self, path):
        for parent in path.parents:
            if self.routes.get(parent) is None:
                self.routes[parent] = storage.entry_identity(parent)

    def verify_evidence(self):
        super().verify_roots()
        self.verify_routes()
        self._verify_registry()
        for path, (node, identity, links) in self.evidence.items():
            if storage.entry_identity(path) != identity or snapshot(path, links=links) != node:
                label = "Retained resource changed during maintenance" if self.started else "Entry changed since preview"
                raise SkillError(f"{label}: {path}")
        for path, expected, mode in self.guards:
            if digest(storage.guarded_snapshot(path, mode)) != expected:
                raise SkillError(f"Source or state changed since preview: {path}")
        for path, identity in getattr(self, "entry_guards", []):
            if storage.entry_identity(path) != identity:
                raise SkillError(f"Source route changed since preview: {path}")
        identities = {}
        for path, (_, identity, _) in self.evidence.items():
            if identity is not None and identity in identities and identities[identity] != path:
                raise SkillError(f"Physical maintenance entries alias each other: {path}")
            identities[identity] = path
        for directory, expected in self.dependency_guards:
            if catalog._dependency_entries(directory) != expected:
                raise SkillError(f"Adapter dependency inventory changed: {directory}")

    def guard_directory_backups(self, record):
        base = self.ctx.state / "adapters"
        for move in record.get("directory_moves", []):
            path = Path(move["path"])
            if path == base or path.is_relative_to(base):
                # Backup retirement is destructive too. Never remove a new reader
                # which explicitly routed through our private recovery backup.
                remaining = [change for change in getattr(self, "adapter_removals", [])
                             if storage.entry_identity(change.path) == change.before_identity]
                catalog._adapter_dependencies(self, Path(move["backup"]), removals=remaining)

    def begin_writes(self):
        self.started = True

    def verify_written(self, written):
        self.verify_retained(written)

    def verify_retained(self, written):
        self.verify_evidence()
        for path, (node, identity, links) in {**self.evidence, **written}.items():
            if storage.entry_identity(path) != identity or snapshot(path, links=links) != node:
                raise SkillError(f"Entry changed during reconciliation: {path}")

    def preview(self):
        return {**super().preview(), **self.details,
                "runtimeVerification": "not verified", "activation": "unchanged"}


def _decode(ctx, node):
    if node is None:
        return None
    storage._recovery_node(node, False)
    if node["kind"] != "file":
        raise SkillError(f"Catalog must be a regular file: {ctx.state / 'state.json'}")
    try:
        data = json.loads(node_bytes(node), object_pairs_hook=storage._recovery_object)
        if not isinstance(data, dict) or type(data.get("version")) is not int:
            raise ValueError("invalid schema")
        if data["version"] == 1:
            manager.validate_legacy(data)
        elif data["version"] == 2:
            catalog.validate(ctx, data)
            if data["legacy_v1"] is not None:
                saved = _decode(ctx, data["legacy_v1"]["node"])
                if saved is None or saved["version"] != 1 or saved != data["legacy_v1"]["data"]:
                    raise ValueError("invalid retained v1 snapshot")
        else:
            raise ValueError("unsupported schema")
        return data
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError, SkillError) as exc:
        raise SkillError(f"Invalid saved catalog at {ctx.state / 'state.json'}; preserve evidence and repair its structure") from exc


def _policy_path(ctx, policy):
    path = storage._recovery_path(policy["path"])
    allowed = ctx.config_path(policy["tool"])
    if path not in (allowed, allowed.with_suffix(".jsonc")):
        raise SkillError(f"Unexpected policy path; repair restriction record: {path}")
    storage._recovery_node(policy["before"], False)
    catalog._hash(policy["after_hash"])
    return path


def _planned_node(path, overlay):
    for parent in (path, *path.parents):
        if parent not in overlay:
            continue
        node = overlay[parent]
        for name in path.relative_to(parent).parts:
            if node is None:
                break
            if node["kind"] != "dir":
                raise SkillError(f"Planned ancestor is not a directory for retained resource: {path}")
            node = node["entries"].get(name)
        return True, node
    return False, None


def _owned(plan, path, expected, overlay):
    planned, node = _planned_node(path, overlay)
    if not planned:
        node = plan.observe(path)
    if node is None or digest(node) != expected:
        raise SkillError(f"Cannot establish consistent ownership at {path}; restore recorded bytes/link or retire it explicitly before retrying")
    return node


def _legacy_resources(plan, data, overlay):
    resources = {}
    for name, record in data["skills"].items():
        linked = record.get("mode") == "link"
        for tool, expected in record["targets"].items():
            path = manager._destination(plan, name, tool, record)
            node = _owned(plan, path, expected, overlay)
            if linked:
                target = (plan.ctx.state / "adapters" / name if record["source_kind"] == "standalone"
                          else Path(record["source"]).parent)
                if node != symlink_node(target):
                    raise SkillError(f"Legacy link does not match its original source: {path}")
            resources[path] = expected
        if linked and record["source_kind"] == "standalone":
            path = plan.ctx.state / "adapters" / name
            _owned(plan, path, record["adapter_hash"], overlay)
            resources[path] = record["adapter_hash"]
        elif not linked:
            path = plan.ctx.state / "library" / name
            _owned(plan, path, record["hash"], overlay)
            resources[path] = record["hash"]
    return resources


def _consistent(plan, data, overlay):
    if data is None:
        return
    if data["version"] == 1:
        _legacy_resources(plan, data, overlay)
        policies = data["policies"]
    else:
        catalog.validate(plan.ctx, data)
        for binding in data["bindings"].values():
            if binding["root"] is not None:
                catalog._capture_root(plan, binding["root"])
        for deployment in data["deployments"].values():
            _owned(plan, Path(deployment["path"]), deployment["hash"], overlay)
        for source in data["sources"].values():
            if source["adapter"]:
                _owned(plan, Path(source["adapter"]["path"]), source["adapter"]["hash"], overlay)
            if source["kind"] == "legacy-copy":
                _owned(plan, plan.ctx.state / "library" / source["name"], source["hash"], overlay)
        def native_node(path):
            planned, node = _planned_node(path, overlay)
            return node if planned else plan.observe(path, links=False)
        for restriction in data["restrictions"]:
            for cell in restriction["cells"]:
                logical = Path(cell["logical_config"])
                if logical.resolve(strict=False) != Path(restriction["config"]):
                    raise SkillError("Native ownership config alias changed; restore its recorded route before recovery")
                catalog._guard_source_route(plan, logical)
        activation.validate_config_entries(data, native_node)
        policies = data["legacy_policies"]
    # Restriction records are ordered whole-file backups. Only the final record
    # for a file describes its live state; earlier links must form an exact chain.
    final = {}
    for policy in policies:
        path = _policy_path(plan.ctx, policy)
        if path in final and digest(policy["before"]) != final[path]:
            raise SkillError(f"Restriction backup chain is inconsistent: {path}")
        final[path] = policy["after_hash"]
    for path, expected in final.items():
        _owned(plan, path, expected, overlay)


def ownership_release_budget(ctx, node):
    """Bound a catalog rewrite without removing records from the projection.

    Conflict release deletes ownership or changes binding state. Retaining all
    records with the longest binding-state values bounds every subset of those
    corrections; the projection is evidence sizing only, never persisted state.
    """
    data = _decode(ctx, node)
    if data is None:
        return None
    if data["version"] == 2:
        for binding in data["bindings"].values():
            binding.update(intent="inherit", exposure="legacy-copy")
    return max((node, json_node(data)), key=lambda value: len(node_bytes(value)))


def _release_conflicts(plan, data, conflicts):
    if data is None:
        return []
    corrections = []
    if data["version"] == 2:
        for deployment_id, deployment in list(data["deployments"].items()):
            if Path(deployment["path"]) in conflicts:
                del data["deployments"][deployment_id]
                for binding in data["bindings"].values():
                    if binding["deployment_id"] == deployment_id:
                        binding.update(deployment_id=None, intent="inherit", exposure="detached")
                corrections.append({"path": deployment["path"], "action": "release-deployment-ownership"})
        for source_id, source in data["sources"].items():
            if source["adapter"] and Path(source["adapter"]["path"]) in conflicts:
                if any(dep["source_id"] == source_id for dep in data["deployments"].values()):
                    raise SkillError(f"Conflicted adapter still has retained deployments: {source['adapter']['path']}; restore the recorded adapter before retrying")
                corrections.append({"path": source["adapter"]["path"], "action": "release-adapter-ownership"})
                source["adapter"] = None
            if source["kind"] == "legacy-copy" and plan.ctx.state / "library" / source["name"] in conflicts:
                raise SkillError(f"Conflicted legacy library requires explicit manual repair: {source['name']}")
        released_cells = set()
        retained_native = []
        for restriction in data["restrictions"]:
            if Path(restriction["config"]) in conflicts:
                released_cells.update((cell["source_id"], cell["environment_id"]) for cell in restriction["cells"])
                corrections.append({"path": restriction["config"], "action": "release-native-entry-ownership",
                                    "selector": restriction["entry"]["selector"]})
            else:
                retained_native.append(restriction)
        data["restrictions"] = retained_native
        for pair in released_cells:
            binding = data["bindings"][catalog._binding_id(*pair)]
            if not any(any((cell["source_id"], cell["environment_id"]) == pair for cell in item["cells"]) for item in retained_native):
                binding.update(intent="on" if binding["deployment_id"] else "inherit")
                binding.pop("activation", None)
        key = "legacy_policies"
    else:
        for name, record in data["skills"].items():
            for tool in list(record["targets"]):
                path = manager._destination(plan, name, tool, record)
                if path in conflicts:
                    del record["targets"][tool]
                    record.get("destinations", {}).pop(tool, None)
                    corrections.append({"path": str(path), "action": "release-deployment-ownership"})
            if plan.ctx.state / "adapters" / name in conflicts or plan.ctx.state / "library" / name in conflicts:
                raise SkillError(f"Conflicted legacy adapter/library requires manual repair: {name}")
        key = "policies"
    retained = []
    for policy in data[key]:
        path = _policy_path(plan.ctx, policy)
        if path in conflicts:
            corrections.append({"path": str(path), "action": "release-restriction-ownership", "operationId": policy["id"]})
        else:
            retained.append(policy)
    data[key] = retained
    return corrections


def _guard_adapter_restorations(plan, original, *, restoration=None):
    """Exclude only unchanged, owned links this restoration actually removes."""
    state_path = plan.ctx.state / "state.json"
    state_nodes = [plan.observe(state_path, links=False)]
    for item in original["changes"]:
        if item["path"] == str(state_path):
            state_nodes.extend((item["before"], item["after"]))
    adapters, owned, instances = set(), {}, {}
    for node in state_nodes:
        data = _decode(plan.ctx, node)
        if data is None:
            continue
        if data["version"] == 2:
            for value in data["instances"].values():
                spec = catalog.spec_from_dict(value)
                if spec.instance_id in instances and instances[spec.instance_id] != spec:
                    raise SkillError("Recovery has conflicting reader instances; repair retained catalog evidence")
                instances[spec.instance_id] = spec
            for deployment in data["deployments"].values():
                owned.setdefault(Path(deployment["path"]), set()).add(deployment["hash"])
            adapters.update(Path(source["adapter"]["path"]) for source in data["sources"].values() if source["adapter"])
        else:
            for name, value in data["skills"].items():
                for tool, expected in value["targets"].items():
                    # Recovery owns recorded physical entries even if a client
                    # root now points elsewhere; never redirect it through that root.
                    path = storage._recovery_path(value.get("destinations", {}).get(tool, str(plan.ctx.target(tool) / name)))
                    owned.setdefault(path, set()).add(expected)
                if value.get("mode") == "link" and value["source_kind"] == "standalone":
                    adapters.add(plan.ctx.state / "adapters" / name)
    base = plan.ctx.state / "adapters"
    for item in original["changes"]:
        path = Path(item["path"])
        if path.is_relative_to(base) and path != base:
            adapters.add(base / path.relative_to(base).parts[0])
        elif path == base:
            for node in (item["before"], item["after"]):
                if node and node["kind"] == "dir":
                    adapters.update(base / name for name in node["entries"])
    plan.instances = tuple(instances.values())
    overlay = {change.path: change.after for change in plan.changes}
    if restoration is not None:
        overlay.update({Path(item["path"]): item["after"] for item in restoration["changes"]
                        if item["before"] is not None})
    removals = [change for change in plan.changes if change.after is None and change.before
                and change.before["kind"] == "symlink" and change.links
                and digest(change.before) in owned.get(change.path, set())]
    plan.adapter_removals = removals
    for adapter in sorted(adapters):
        if any(adapter == path or adapter.is_relative_to(path) or path.is_relative_to(adapter)
               for path in overlay):
            catalog._adapter_dependencies(plan, adapter, removals=removals)


def _prepare_evidence(plan):
    storage.prepare_directory_moves(plan, storage.reconciliation_record(plan))
    path, node = storage.reconciliation_evidence(plan.ctx, storage.reconciliation_record(plan))
    current = storage.check_reconciliation_evidence(path, node)
    observed = plan.observe(path, links=False)
    if observed != current:
        raise SkillError(f"Recovery evidence changed during preview: {path}")
    plan.details.update(evidencePath=str(path), evidenceAction="create" if current is None else "reuse")
    return plan


def reconcile(ctx: Context, dispositions=None):
    """Preview restoration; every conflict permits only explicit preservation."""
    plan = MaintenancePlan(ctx, "Review recovery conflicts")
    journal_path = ctx.state / "transaction.json"
    node = plan.observe(journal_path, links=False)
    record = storage.maintenance_record(ctx, node)
    if record is None:
        raise SkillError("No pending transaction to reconcile")
    if record["version"] == 2:
        if dispositions not in (None, {}, record["dispositions"]):
            raise SkillError("Resume uses the recorded approved dispositions; new conflict choices require manual repair")
        return _resume(plan, record)
    status = storage.recovery_status(ctx)
    if status["status"] not in ("recoverable", "conflicted"):
        raise SkillError("Recovery evidence is invalid or unreadable; preserve the journal and repair it before retrying")
    if dispositions is None:
        dispositions = {}
    if not isinstance(dispositions, dict) or any(value != "preserve-external" for value in dispositions.values()):
        raise SkillError("Conflict dispositions must map exact paths to preserve-external")
    conflicts, overlay = set(), {}
    state_path = ctx.state / "state.json"
    for item, observed in zip(record["changes"], status["paths"]):
        path = Path(item["path"])
        current = plan.observe(path, links=path != state_path)
        if digest(current) != observed["observed_hash"] or storage.entry_identity(path) != observed["observed_identity"]:
            raise SkillError(f"Recovery changed during preview: {path}")
        if not observed["restore_eligible"]:
            if observed["observed_state"] != "conflict":
                raise SkillError(f"Cannot inspect {path}; repair its route or permissions before retrying")
            conflicts.add(path)
            overlay[path] = current
        else:
            overlay[path] = item["before"]
    if set(dispositions) - {str(path) for path in conflicts}:
        raise SkillError("Disposition does not name a current recovery conflict")
    state_path = ctx.state / "state.json"
    if state_path in conflicts:
        raise SkillError(f"Catalog itself has intervening edits: {state_path}; manually restore a recorded catalog node before retrying")
    current_state = plan.observe(state_path, links=False)
    desired_node = overlay.get(state_path, current_state)
    data = _decode(ctx, desired_node)
    corrections = _release_conflicts(plan, data, conflicts)
    if corrections:
        desired_node = json_node(data)
        overlay[state_path] = desired_node
    _consistent(plan, data, overlay)
    for path, after in overlay.items():
        if path not in conflicts:
            plan.add(path, after, "restore recorded entry and reconcile ownership", links=path != state_path)
    missing = sorted(str(path) for path in conflicts if str(path) not in dispositions)
    plan.details = {"conflicts": [{"path": str(path), "choices": ["preserve-external"],
                                  "disposition": dispositions.get(str(path))} for path in sorted(conflicts)],
                    "ownershipCorrections": corrections, "requiredDispositions": missing,
                    "ready": not missing, "preservedPaths": sorted(map(str, conflicts))}
    plan.reconciliation = {"original": node, "dispositions": dict(dispositions)}
    _guard_adapter_restorations(plan, record)
    return _prepare_evidence(plan)


def _resume(plan, record):
    overlay = {}
    moves = {}
    for move in storage._directory_moves(record, plan.ctx):
        backup = Path(move["backup"])
        node = plan.observe(backup, links=True)
        item = next(item for item in record["changes"] if item["path"] == move["path"])
        if node is not None and (node != item["before"] or storage.entry_identity(backup) != tuple(move["identity"])):
            raise SkillError(f"Directory recovery backup changed: {backup}; preserve evidence for manual repair")
        moves[move["path"]] = (move, node)
    for item in record["changes"]:
        path = Path(item["path"])
        current = plan.observe(path, links=item.get("links", False))
        moved = False
        if item["path"] in moves:
            move, backup_node = moves[item["path"]]
            moved = backup_node is not None
            if ((moved and current not in (None, item["after"]))
                    or (not moved and (current != item["before"] or storage.entry_identity(path) != tuple(move["identity"])))):
                raise SkillError(f"Directory recovery route changed: {path}; preserve evidence for manual repair")
        if current not in (item["before"], item["after"]) and not (moved and current is None):
            raise SkillError(f"Reconciliation interrupted with new edits at {path}; preserve journal and manually restore one recorded state before resuming")
        overlay[path] = item["after"]
        plan.add(path, item["after"], "resume interrupted reconciliation", links=item.get("links", False))
    state_path = plan.ctx.state / "state.json"
    current = plan.observe(state_path, links=False)
    _consistent(plan, _decode(plan.ctx, overlay.get(state_path, current)), overlay)
    plan.reconciliation = record
    _guard_adapter_restorations(plan, json.loads(node_bytes(record["original"])), restoration=record)
    plan.guard_directory_backups(record)
    plan.details = {"ready": True, "resuming": True, "requiredDispositions": [],
                    "preservedPaths": sorted(record["dispositions"])}
    return _prepare_evidence(plan)


def downgrade(ctx: Context, *, environ=None):
    if storage.recovery_status(ctx)["writes_blocked"]:
        raise SkillError("Resolve pending recovery before preparing downgrade")
    plan = MaintenancePlan(ctx, "Prepare downgrade to 0.5.3")
    plan.environ = environ
    state_path = ctx.state / "state.json"
    node = plan.observe(state_path, links=False)
    data = _decode(ctx, node)
    if data is None or data["version"] != 2 or data["legacy_v1"] is None:
        raise SkillError("No retained v1 catalog; downgrade requires a valid saved migration snapshot. Keep this version or explicitly retire managed entries first")
    saved = data["legacy_v1"]
    old = _decode(ctx, saved["node"])
    if old is None or old["version"] != 1 or old != saved["data"]:
        raise SkillError("Invalid saved v1 catalog; preserve state for repair")
    if data["legacy_policies"] != old["policies"]:
        raise SkillError("Legacy restrictions changed since migration; restore their saved compatible state before downgrade")
    _consistent(plan, data, {})
    native_working = {}
    for restriction in data["restrictions"]:
        path = Path(restriction["config"])
        node = plan.observe(path, links=False)
        current_text = native_working.setdefault(path, node_bytes(node).decode("utf-8") if node else None)
        entry = restriction["entry"]
        contract = native_settings.VersionContract(entry["client"], entry["version"], entry["format_id"], "Safe reversal before exact-v1 downgrade")
        edit = native_settings.plan_edit(contract, current_text, [native_settings.Selector(**entry["selector"])],
            enabled=True, profile=restriction["profile"], records=[entry])
        native_working[path] = edit.text
    for path, text in native_working.items():
        before = plan.observe(path, links=False)
        after = file_node(text.encode("utf-8"), before["mode"] if before else 0o600) if text is not None else None
        plan.add(path, after, "reverse unchanged individually owned native restrictions before exact-v1 downgrade")
    retained = _legacy_resources(plan, old, {})
    current_owned = {Path(value["path"]): value["hash"] for value in data["deployments"].values()}
    for source in data["sources"].values():
        if source["adapter"]:
            current_owned[Path(source["adapter"]["path"])] = source["adapter"]["hash"]
        if source["kind"] == "legacy-copy":
            current_owned[ctx.state / "library" / source["name"]] = source["hash"]
    for path, expected in retained.items():
        if current_owned.get(path) != expected:
            raise SkillError(f"Saved v1 resource is no longer manager-owned in compatible state: {path}; restore its managed binding through explicit catalog maintenance before downgrade")
    for name, record in old["skills"].items():
        if record.get("mode") == "link":
            source = inspect_source(Path(record["source"]))
            if source.name != name or source.kind != record["source_kind"] or source.fingerprint != record["hash"]:
                raise SkillError(f"Original source changed since v1 snapshot: {record['source']}; restore original/resources before downgrade")
            plan.observe(source.directory, scoped=False)
            manager._guard_source(plan, source)
            catalog._guard_source_route(plan, source.file)
    plan.instances = tuple(catalog.spec_from_dict(value) for value in data["instances"].values())
    for deployment in data["deployments"].values():
        path = Path(deployment["path"])
        if path in retained:
            if deployment["hash"] != retained[path]:
                raise SkillError(f"Saved v1 deployment no longer representable: {path}")
            continue
        if deployment["kind"] != "link":
            raise SkillError(f"Legacy-copy cleanup is required explicitly: {path}")
        plan.add(path, None, "remove unchanged v2-only owned link", links=True)
    for source in data["sources"].values():
        adapter = source["adapter"]
        if adapter and Path(adapter["path"]) not in retained:
            path = Path(adapter["path"])
            # This scan deliberately refuses even managed dependents until they
            # are detached: it cannot silently classify collateral links as ours.
            try:
                catalog._adapter_dependencies(plan, path)
            except SkillError as exc:
                raise SkillError(f"Cannot retire v2-only adapter {path}: {exc}. Detach its managed bindings first; borrowed dependencies must be removed by their owner, then preview downgrade again") from exc
            plan.add(path, None, "remove unchanged v2-only adapter without borrowed dependencies", links=True)
    plan.add(state_path, saved["node"], "restore exact saved v1 catalog bytes and mode")
    plan.details = {"ready": True, "targetVersion": "0.5.3",
                    "warnings": [*plan.warnings, "Registered v2-only source identities are retired; originals remain unchanged."]}
    return plan


def availability(ctx):
    status = storage.recovery_status(ctx)
    recovery_available = status["status"] in ("recoverable", "conflicted")
    recovery_reason = status["write_block_reason"]
    if status["version"] == 2:
        try:
            node = snapshot(ctx.state / "transaction.json")
            record = storage.maintenance_record(ctx, node)
            recovery_available = record is not None
            recovery_reason = "Resume the interrupted reconciliation with a new preview"
        except (SkillError, OSError, ValueError, TypeError):
            recovery_available = False
    downgrade_available, downgrade_reason = False, "Resolve pending recovery first"
    if not status["writes_blocked"]:
        try:
            data = catalog.load(ctx)
            downgrade_available = data["legacy_v1"] is not None
            downgrade_reason = ("Preview required; resources and restrictions must still match the saved v1 state"
                                if downgrade_available else "No retained v1 snapshot; keep this version or explicitly retire managed entries")
        except (SkillError, OSError, ValueError, TypeError):
            downgrade_reason = "A valid schema-v2 catalog with a saved v1 migration snapshot is required"
    return {"reconciliation": {"operation": "reconcile", "available": recovery_available,
                                "reason": recovery_reason, "requiresPreview": True},
            "downgrade": {"operation": "prepare-downgrade", "available": downgrade_available,
                          "reason": downgrade_reason, "requiresPreview": True}}
