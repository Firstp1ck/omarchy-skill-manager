"""Schema-v2 source identity and selective link maintenance, never runtime activation."""
from __future__ import annotations

import copy
import json
import os
import re
import uuid
from dataclasses import asdict
from pathlib import Path

from . import environments as envs, manager
from .common import Context, SkillError, digest, json_node, node_bytes, snapshot, symlink_node
from .paths import SkillRoot, resolve_skill_root
from .skills import check_existing_name, discover, inspect_source
from .storage import Plan, _pending, entry_identity

HASH = re.compile(r"[0-9a-f]{64}")
IDS = {"source": re.compile(r"src_[0-9a-f]{32}"), "deployment": re.compile(r"dep_[0-9a-f]{32}"),
       "binding": re.compile(r"bnd_[0-9a-f]{32}")}
LINK_CLIENTS = {envs.Client.PI, envs.Client.OMP, envs.Client.CODEX, envs.Client.CLAUDE,
                envs.Client.CURSOR, envs.Client.OPENCODE, envs.Client.GEMINI,
                envs.Client.ANTIGRAVITY_APP, envs.Client.ANTIGRAVITY_CLI, envs.Client.ANTIGRAVITY_IDE}


def _writes_blocked(ctx):
    from . import storage
    inspector = getattr(storage, "recovery_status", None)
    if inspector is not None:
        return inspector(ctx)["writes_blocked"]
    try:
        return _pending(ctx) is not None
    except (SkillError, OSError, ValueError, TypeError, AttributeError):
        return True


def _path(value):
    if not isinstance(value, str) or not value or len(value) > 4096 or "\0" in value:
        raise ValueError("invalid path")
    path = Path(value)
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("path must be absolute and normalized")
    return path


def _hash(value):
    if not isinstance(value, str) or not HASH.fullmatch(value):
        raise ValueError("invalid hash")


def _id(value, kind):
    if not isinstance(value, str) or not IDS[kind].fullmatch(value):
        raise ValueError(f"invalid {kind} ID")


def spec_from_dict(value):
    """Decode the immutable registry contract; reject unknown or mistyped fields."""
    if not isinstance(value, dict):
        raise SkillError("Invalid retained environment specification")
    data = dict(value)
    try:
        for key, enum in (("client", envs.Client), ("scope", envs.Scope), ("mode", envs.Mode),
                          ("execution_client", envs.Client)):
            if key in data and data[key] is not None:
                data[key] = enum(data[key])
        for key in ("config_root", "executable", "policy_store"):
            if data.get(key) is not None:
                data[key] = _path(data[key])
        for key in ("skill_roots", "config_files"):
            if key in data:
                if not isinstance(data[key], list):
                    raise ValueError("invalid path list")
                data[key] = tuple(_path(path) for path in data[key])
        for key, cls in (("version", envs.VersionEvidence), ("runtime", envs.RuntimeObservation)):
            if key in data:
                fields = dict(data[key])
                if key == "runtime" and "extension" in fields:
                    fields["extension"] = envs.Presence(fields["extension"])
                data[key] = cls(**fields)
        return envs.InstanceSpec(**data)
    except (TypeError, ValueError, KeyError) as exc:
        raise SkillError("Invalid retained environment specification") from exc


def _spec_dict(spec):
    def convert(value):
        if isinstance(value, Path):
            return str(value)
        if isinstance(value, dict):
            return {key: convert(item) for key, item in value.items()}
        if isinstance(value, (tuple, list)):
            return [convert(item) for item in value]
        return value
    return convert(asdict(spec))


def _root_dict(root):
    return {"logical": str(root.logical), "physical": str(root.physical),
            "boundary": str(root.boundary), "links": [list(link) for link in root.links]}


def _root(value, ctx):
    logical, physical, boundary = (_path(value[key]) for key in ("logical", "physical", "boundary"))
    if boundary != (ctx.project or ctx.home).resolve(strict=True):
        raise ValueError("wrong root scope")
    if ctx.project and (not logical.is_relative_to(boundary) or not physical.is_relative_to(boundary)):
        raise ValueError("project root escapes its scope")
    links = value["links"]
    if not isinstance(links, list) or len(links) > 40:
        raise ValueError("invalid root route")
    for link in links:
        if not isinstance(link, list) or len(link) != 5:
            raise ValueError("invalid root link")
        _path(link[0]); _path(link[4])
        if type(link[1]) is not int or type(link[2]) is not int or not isinstance(link[3], str) or "\0" in link[3]:
            raise ValueError("invalid root identity")
    return SkillRoot(logical, physical, boundary, tuple(tuple(link) for link in links))


def _read(ctx):
    node = snapshot(ctx.state / "state.json")
    if node is None:
        return None, None
    try:
        value = json.loads(node_bytes(node))
        version = value["version"]
        if type(version) is not int or version not in (1, 2):
            raise ValueError("unknown schema")
        return node, value
    except (TypeError, ValueError, KeyError) as exc:
        raise SkillError("Invalid catalog state; do not reset it while managed entries exist") from exc


def schema(ctx):
    _, data = _read(ctx)
    return data["version"] if data is not None else None


def read(ctx):
    """Return validated v2 data and the exact file node from which it was decoded."""
    node, data = _read(ctx)
    if data is None or data["version"] != 2:
        raise SkillError("Initialize or migrate the catalog explicitly before using source-ID operations")
    return node, validate(ctx, data)


def load(ctx):
    """Validate IDs, references, ownership and scope before trusting persisted state."""
    return read(ctx)[1]


def validate(ctx, data):
    """Validate a decoded saved catalog without mutating filesystem state."""
    try:
        if type(data["version"]) is not int or data["version"] != 2:
            raise ValueError("unknown schema")
        if data["scope"] != ctx.scope or data["state_path"] != str(ctx.state):
            raise ValueError("wrong catalog context")
        for key in ("sources", "deployments", "bindings", "instances"):
            if not isinstance(data[key], dict) or len(data[key]) > 10000:
                raise ValueError("invalid catalog collection")
        if not isinstance(data["legacy_policies"], list):
            raise ValueError("unsupported restriction records")
        for key, value in data["instances"].items():
            if spec_from_dict(value).instance_id != key:
                raise ValueError("instance identity mismatch")
        canonical = set()
        for key, value in data["sources"].items():
            _id(key, "source"); check_existing_name(value["name"])
            _path(value["path"]); _path(value["canonical"]); _hash(value["hash"])
            if value["kind"] not in ("directory", "standalone", "legacy-copy"):
                raise ValueError("invalid source kind")
            identity = (value["kind"], value["canonical"])
            if identity in canonical:
                raise ValueError("duplicate canonical source")
            canonical.add(identity)
            if not isinstance(value["provenance"], list) or not value["provenance"]:
                raise ValueError("invalid provenance")
            for path in value["provenance"]:
                _path(path)
            if value.get("adapter") is not None:
                adapter = _path(value["adapter"]["path"]); _hash(value["adapter"]["hash"])
                if adapter.parent != ctx.state / "adapters" or value["kind"] != "standalone":
                    raise ValueError("invalid adapter ownership")
                if adapter.name != key:
                    previous = data["legacy_v1"]["data"]["skills"][value["name"]]
                    if adapter.name != value["name"] or previous.get("source_kind") != "standalone" or previous["source"] != value["path"]:
                        raise ValueError("unrecognized migrated adapter path")
        paths = set()
        for key, value in data["deployments"].items():
            _id(key, "deployment"); _id(value["source_id"], "source"); _hash(value["hash"])
            path = _path(value["path"])
            if value["source_id"] not in data["sources"] or str(path) in paths:
                raise ValueError("duplicate or orphan deployment")
            if key != "dep_" + digest(str(path))[:32]:
                raise ValueError("deployment path identity mismatch")
            paths.add(str(path))
            if value["kind"] not in ("link", "legacy-copy"):
                raise ValueError("invalid deployment kind")
            source = data["sources"][value["source_id"]]
            if path.name != source["name"] or path.is_relative_to(ctx.state) or ctx.state.is_relative_to(path):
                raise ValueError("invalid deployment path")
            if (value["kind"] == "legacy-copy") != (source["kind"] == "legacy-copy"):
                raise ValueError("deployment kind mismatch")
            if value["kind"] == "link":
                expected_target = source["adapter"]["path"] if source["adapter"] else str(Path(source["path"]).parent)
                if value["target"] != expected_target:
                    raise ValueError("deployment source target mismatch")
                _path(value["target"])
                if digest(symlink_node(value["target"])) != value["hash"]:
                    raise ValueError("invalid deployment hash")
        pairs, dependents = set(), set()
        for key, value in data["bindings"].items():
            _id(key, "binding"); _id(value["source_id"], "source")
            if value["source_id"] not in data["sources"] or value["scope"] != ctx.scope:
                raise ValueError("invalid binding source/scope")
            environment_id = value["environment_id"]
            if environment_id not in {client.value for client in envs.Client} and environment_id not in data["instances"]:
                raise ValueError("unretained environment reference")
            pair = (value["source_id"], value["environment_id"])
            if pair in pairs or key != _binding_id(*pair):
                raise ValueError("duplicate or invalid binding")
            pairs.add(pair)
            if value["intent"] not in ("on", "off", "inherit") or value["exposure"] not in ("managed", "borrowed", "origin", "detached", "legacy-copy"):
                raise ValueError("invalid intent/exposure")
            if value.get("activation") not in (None, "native"):
                raise ValueError("invalid activation origin")
            deployment_id = value["deployment_id"]
            if deployment_id is not None:
                _id(deployment_id, "deployment")
                deployment = data["deployments"][deployment_id]
                root = _root(value["root"], ctx)
                if value["intent"] not in ("on", "off") or value["exposure"] != ("managed" if deployment["kind"] == "link" else "legacy-copy"):
                    raise ValueError("deployment intent/exposure mismatch")
                if deployment["source_id"] != value["source_id"] or _path(deployment["path"]).parent != root.physical:
                    raise ValueError("binding ownership mismatch")
                dependents.add(deployment_id)
            elif value.get("root") is not None:
                _root(value["root"], ctx)
        if dependents != set(data["deployments"]):
            raise ValueError("deployment has no binding")
        from .activation import validate_restrictions
        validate_restrictions(ctx, data)
        manager.validate_legacy({"version": 1, "skills": {}, "policies": data["legacy_policies"]})
        legacy = data["legacy_v1"]
        if legacy is not None:
            if not isinstance(legacy, dict) or legacy["node"]["kind"] != "file":
                raise ValueError("invalid v1 snapshot")
            manager.validate_legacy(legacy["data"])
            _hash(legacy["hash"])
            if digest(legacy["node"]) != legacy["hash"] or json.loads(node_bytes(legacy["node"])) != legacy["data"]:
                raise ValueError("v1 snapshot mismatch")
        return data
    except (KeyError, ValueError, TypeError, AttributeError, SkillError) as exc:
        raise SkillError("Invalid schema-v2 catalog; preserve state and review ownership") from exc


def _binding_id(source_id, environment_id):
    return "bnd_" + digest([source_id, environment_id])[:32]


class CatalogPlan(Plan):
    """Recheck registry before writes, then retain storage's per-change route guards.

    storage.apply calls verify_roots before locking and again under the lock.
    Later calls follow our own writes, which legitimately change detection paths.
    """
    def __init__(self, ctx, title, instances=(), *, registry=True, environ=None):
        super().__init__(ctx, title=title)
        self.instances = instances
        self.environ = dict(environ) if environ is not None else None
        self.registry = envs.detect(ctx, instances=instances, environ=self.environ) if registry else None
        self._preflight_checks = 0

    def verify_roots(self):
        super().verify_roots()
        if self._preflight_checks < 2:
            for directory, expected in getattr(self, "dependency_guards", []):
                if _dependency_entries(directory) != expected:
                    raise SkillError(f"Adapter dependency inventory changed: {directory}")
            for path, expected in getattr(self, "entry_guards", []):
                if entry_identity(path) != expected:
                    raise SkillError(f"Entry changed since preview: {path}")
            if _writes_blocked(self.ctx):
                raise SkillError("Pending recovery blocks catalog writes; review recovery first")
            if self.registry is not None:
                envs.guard_snapshot(self.registry, envs.detect(self.ctx, instances=self.instances, environ=self.environ))
            self._preflight_checks += 1

    def preview(self):
        value = super().preview()
        if self.registry is not None:
            value.update(environmentSnapshot=self.registry.as_dict(), environmentFingerprint=self.registry.fingerprint)
        value.update(runtimeVerification="not verified", activation="unchanged")
        return value


def _begin(ctx, title, instances=(), *, registry=True, environ=None):
    if _writes_blocked(ctx):
        raise SkillError("Pending recovery blocks catalog writes; review recovery first")
    node, data = read(ctx)
    if not isinstance(instances, tuple) or len(instances) > 128 or any(not isinstance(spec, envs.InstanceSpec) for spec in instances):
        raise SkillError("Instances must be a bounded tuple of validated registry records")
    if len({spec.instance_id for spec in instances}) != len(instances):
        raise SkillError("Duplicate selected environment instance ID")
    retained = {key: spec_from_dict(value) for key, value in data["instances"].items()}
    for spec in instances:
        if spec.instance_id in retained and retained[spec.instance_id] != spec:
            raise SkillError("Retained environment identity changed; explicit profile migration is required")
        retained[spec.instance_id] = spec
    plan = CatalogPlan(ctx, title, tuple(retained.values()), registry=registry, environ=environ)
    data["instances"] = {key: _spec_dict(spec) for key, spec in retained.items()}
    # The guard must describe the parsed input, even if another frontend commits
    # while this preview is being constructed.
    plan.guards.append((ctx.state / "state.json", digest(node), False))
    return plan, data


def _finish(plan, data):
    validate(plan.ctx, data)
    plan.add(plan.ctx.state / "state.json", json_node(data), "update schema-v2 source and physical binding catalog")
    return plan


def initialize(ctx):
    if _writes_blocked(ctx):
        raise SkillError("Pending recovery blocks initialization")
    if schema(ctx) is not None:
        raise SkillError("Catalog already exists; use explicit migration for version 1")
    plan = CatalogPlan(ctx, "Initialize schema-v2 catalog", registry=False)
    plan.guards.append((ctx.state / "state.json", digest(None), False))
    return _finish(plan, {"version": 2, "scope": ctx.scope, "state_path": str(ctx.state), "sources": {},
                          "deployments": {}, "bindings": {}, "instances": {}, "restrictions": [],
                          "legacy_policies": [], "legacy_v1": None})


def _selection(data, source_ids):
    if not isinstance(source_ids, list) or not source_ids or len(source_ids) > 1000:
        raise SkillError("Select explicit source IDs")
    for source_id in source_ids:
        if not isinstance(source_id, str) or source_id not in data["sources"]:
            raise SkillError(f"Unknown catalog source ID: {source_id}")
    return list(dict.fromkeys(source_ids))


def _inspect(plan, record):
    if record["kind"] == "legacy-copy":
        raise SkillError("Legacy copies require explicit cleanup; no automatic conversion")
    source = inspect_source(Path(record["path"]))
    canonical = str(source.directory if source.kind == "directory" else source.file.resolve(strict=True))
    if source.name != record["name"] or source.kind != record["kind"] or canonical != record["canonical"]:
        raise SkillError("Source identity changed; retire it explicitly and select the new original")
    manager._guard_source(plan, source)
    _guard_source_route(plan, source.file)
    manager._warnings(plan, source)
    record["hash"] = source.fingerprint
    return source


def register(ctx, paths, environment_ids=None, *, instances=(), environ=None):
    if not isinstance(paths, list) or not paths or len(paths) > 1000 or any(not isinstance(path, Path) or not path.is_absolute() for path in paths):
        raise SkillError("Select local source paths")
    if environment_ids is not None:
        _environment_selection(environment_ids)
    plan, data = _begin(ctx, "Register and share original sources" if environment_ids else "Register original sources", instances, environ=environ)
    registered = []
    for path in paths:
        logical = Path(path).absolute()
        # Manager adapters must resolve back through their recorded ownership.
        entry = logical / "SKILL.md" if logical.is_dir() else logical
        directory = entry.parent.resolve(strict=True)
        if directory.is_relative_to(ctx.state):
            candidates = [value for value in data["sources"].values() if value.get("adapter") and Path(value["adapter"]["path"]) == directory]
            if len(candidates) != 1:
                raise SkillError("Select an original source outside catalog storage")
            record = candidates[0]
            manager._check_owned(directory, record["adapter"]["hash"], links=True)
            logical = Path(record["path"])
        _guard_source_route(plan, logical)
        source = inspect_source(logical)
        canonical = str(source.directory if source.kind == "directory" else source.file.resolve(strict=True))
        record = next((value for value in data["sources"].values() if value["canonical"] == canonical and value["kind"] == source.kind), None)
        if record is None:
            source_id = "src_" + uuid.uuid4().hex
            record = {"name": source.name, "path": str(source.file), "canonical": canonical, "kind": source.kind,
                      "hash": source.fingerprint, "provenance": [], "adapter": None}
            data["sources"][source_id] = record
        elif record["name"] != source.name:
            raise SkillError("Registered source changed its declared name")
        provenance = str(Path(path).absolute())
        if provenance not in record["provenance"]:
            record["provenance"].append(provenance)
        source = _inspect(plan, record)
        source_id = next(key for key, value in data["sources"].items() if value is record)
        if source_id not in registered:
            registered.append(source_id)
            for environment_id in dict.fromkeys(environment_ids or []):
                _attach_one(plan, data, source_id, record, source, environment_id)
    plan.warnings.append("Registration retains originals without deploying or executing them. Future linked edits remain live.")
    return _finish(plan, data)


def _candidate(plan, environment_id):
    environment = next((item for item in plan.registry.configured_local if item.spec.instance_id == environment_id), None)
    if environment is None or environment.spec.client not in LINK_CLIENTS or environment.availability in (envs.Availability.CLOUD, envs.Availability.MANUAL):
        raise SkillError(f"No supported local link destination for {environment_id}; account, remote, manual and T3 profiles require a separate adapter")
    candidates = [root for root in environment.roots if root.destination_candidate and root.scope.value == plan.ctx.scope]
    if not candidates:
        raise SkillError(f"No verified safe destination candidate for {environment_id}")
    candidate = candidates[0]
    if candidate.evidence.error:
        raise SkillError(f"Unreadable destination evidence for {environment_id}")
    root = resolve_skill_root(candidate.evidence.path, plan.ctx.project or plan.ctx.home)
    _scope_root(plan.ctx, root)
    if root not in plan.roots:
        plan.roots.append(root)
    return root


def _scope_root(ctx, root):
    if ctx.project and (not root.logical.is_relative_to(ctx.project) or not root.physical.is_relative_to(ctx.project)):
        raise SkillError("Project actions cannot write user-owned destination aliases")
    if root.physical.is_relative_to(ctx.state) or ctx.state.is_relative_to(root.physical):
        raise SkillError("Catalog storage and skill roots overlap")


def _capture_root(plan, value):
    root = _root(value, plan.ctx)
    _scope_root(plan.ctx, root)
    root.verify()
    if root not in plan.roots:
        plan.roots.append(root)
    return root


def _guard_entry(plan, path):
    plan.guards.append((path, digest(snapshot(path, links=True)), "links"))
    # Existing borrowed entries have no Change to enforce their stat identity.
    plan.entry_guards = getattr(plan, "entry_guards", []) + [(path, entry_identity(path))]


def _target(plan, source_id, record, source):
    if source.kind == "directory":
        return source.directory
    adapter = record["adapter"]
    path = Path(adapter["path"]) if adapter else plan.ctx.state / "adapters" / source_id
    current = snapshot(path, links=True)
    staged = next((change for change in plan.changes if change.path == path), None)
    if staged is not None:
        if staged.after is None or digest(staged.after) != adapter["hash"]:
            raise SkillError("Conflicting adapter changes")
        return path
    if adapter:
        manager._check_owned(path, adapter["hash"], links=True)
    elif current is not None:
        raise SkillError(f"Unowned source-ID adapter collision: {path}")
    _guard_entry(plan, path)
    node = source.adapter()
    for entry in node["entries"].values():
        if path.is_relative_to(Path(entry["target"])):
            raise SkillError("Standalone resource contains catalog storage")
    plan.add(path, node, "maintain symlink-only source-ID adapter", links=True)
    record["adapter"] = {"path": str(path), "hash": digest(node)}
    return path


def _attach_one(plan, data, source_id, record, source, environment_id):
    root = _candidate(plan, environment_id)
    destination = root.physical / source.name
    binding_id = _binding_id(source_id, environment_id)
    prior = data["bindings"].get(binding_id)
    from .activation import guard_off_attachment
    guard_off_attachment(plan, data, source_id, environment_id, root)
    if prior and prior["deployment_id"]:
        prior_root = _capture_root(plan, prior["root"])
        if prior_root != root:
            raise SkillError("Owned destination root changed; restore it before maintenance")
    for binding in data["bindings"].values():
        if binding["environment_id"] == environment_id and binding["source_id"] != source_id and binding["intent"] == "on" and data["sources"][binding["source_id"]]["name"] == source.name:
            raise SkillError("Same-name source collision in selected environment; detach the other source first")
    target = source.directory if source.kind == "directory" else plan.ctx.state / "adapters" / source_id
    if record["adapter"]:
        target = Path(record["adapter"]["path"])
    origin = source.kind == "directory" and destination == source.directory
    selected_environment = next(item for item in plan.registry.configured_local if item.spec.instance_id == environment_id)
    origin = origin or (source.kind == "standalone" and selected_environment.spec.client in (envs.Client.PI, envs.Client.OMP) and source.directory == root.physical)
    if destination.is_relative_to(source.directory) and not origin:
        raise SkillError("A destination inside its source would create a resource cycle")
    deployment = next(((key, item) for key, item in data["deployments"].items() if item["path"] == str(destination)), None)
    exposure, deployment_id = "origin" if origin else "managed", None
    if deployment:
        deployment_id, owned = deployment
        if owned["source_id"] != source_id or owned["kind"] != "link" or owned["target"] != str(target):
            raise SkillError("Physical destination already belongs to a different source")
        manager._managed_link(destination, owned["hash"], missing_ok=True)
        _guard_entry(plan, destination)
        _target(plan, source_id, record, source)
        plan.add(destination, symlink_node(target), "repair retained managed link", links=True)
    elif not origin:
        current = snapshot(destination, links=True)
        if current is not None:
            equivalent = (current["kind"] == "symlink" and destination.resolve(strict=False) == target.resolve(strict=False))
            equivalent = equivalent or (source.kind == "directory" and current["kind"] == "dir" and manager.content_digest(current) == manager.content_digest(source.tree))
            if not equivalent:
                raise SkillError(f"Unowned destination collision; originals and entries remain unchanged: {destination}")
            exposure = "borrowed"
            _guard_entry(plan, destination)
            plan.warnings.append(f"{destination}: equivalent existing entry stays borrowed and unowned; it may not receive source edits")
        else:
            target = _target(plan, source_id, record, source)
            link = symlink_node(target)
            plan.add(destination, link, f"share unchanged {source.name} with {environment_id}", links=True)
            deployment_id = "dep_" + digest(str(destination))[:32]
            data["deployments"][deployment_id] = {"source_id": source_id, "path": str(destination), "kind": "link", "target": str(target), "hash": digest(link)}
    else:
        _guard_entry(plan, destination)
    data["bindings"][binding_id] = {"source_id": source_id, "environment_id": environment_id, "scope": plan.ctx.scope,
                                      "intent": prior["intent"] if prior and prior["intent"] == "off" else "on",
                                      "deployment_id": deployment_id, "exposure": exposure, "root": _root_dict(root)}
    if prior and prior.get("activation"):
        data["bindings"][binding_id]["activation"] = prior["activation"]
    readers = plan.registry.readers_for(destination)
    plan.warnings.append(f"{environment_id}/{source.name}: known candidate readers {', '.join(readers) or 'unverified'}. Linking does not verify runtime enablement or precedence.")


def _environment_selection(environment_ids):
    if not isinstance(environment_ids, list) or not environment_ids or len(environment_ids) > 128 or any(not isinstance(value, str) for value in environment_ids):
        raise SkillError("Select explicit environment IDs; implicit bulk operations are unsupported")


def attach(ctx, source_ids, environment_ids, *, instances=(), environ=None):
    _environment_selection(environment_ids)
    plan, data = _begin(ctx, "Share with selected local environments", instances, environ=environ)
    for source_id in _selection(data, source_ids):
        record = data["sources"][source_id]
        source = _inspect(plan, record)
        for environment_id in dict.fromkeys(environment_ids):
            _attach_one(plan, data, source_id, record, source, environment_id)
    return _finish(plan, data)


def detach(ctx, source_ids, environment_ids):
    _environment_selection(environment_ids)
    plan, data = _begin(ctx, "Detach selected managed bindings", registry=False)
    _selection(data, source_ids)
    _detach_selected(plan, data, source_ids, environment_ids)
    return _finish(plan, data)


def _detach_selected(plan, data, source_ids, environment_ids):
    from .activation import owned_for, drop_borrowed_cells
    selected = set(source_ids)
    pairs = {(source_id, environment_id) for source_id in selected for environment_id in environment_ids}
    drop_borrowed_cells(data, pairs)
    for binding in data["bindings"].values():
        if binding["source_id"] not in selected or binding["environment_id"] not in environment_ids:
            continue
        if binding["exposure"] == "legacy-copy":
            raise SkillError("Use dedicated legacy cleanup for copied entries")
        if binding["root"] is not None:
            _capture_root(plan, binding["root"])
        retained_off = owned_for(data, binding["source_id"], binding["environment_id"])
        binding.update(intent="off" if retained_off else "inherit", deployment_id=None, exposure="detached")
        if not retained_off:
            binding.pop("activation", None)
    retained = {binding["deployment_id"] for binding in data["bindings"].values()}
    for deployment_id, deployment in list(data["deployments"].items()):
        if deployment_id not in retained:
            path = Path(deployment["path"])
            manager._managed_link(path, deployment["hash"], missing_ok=True)
            plan.add(path, None, "remove link after its last managed binding detaches", links=True)
            del data["deployments"][deployment_id]
    plan.warnings.append("Detached bindings inherit unmanaged discovery. Other roots, origins and borrowed entries may still expose the skill. Catalog sources remain retained.")


def recheck(ctx, source_ids, *, environ=None):
    plan, data = _begin(ctx, "Recheck retained source bindings", environ=environ)
    for source_id in _selection(data, source_ids):
        record = data["sources"][source_id]
        source = _inspect(plan, record)
        attached = [binding["environment_id"] for binding in data["bindings"].values() if binding["source_id"] == source_id and binding["intent"] in ("on", "off") and binding["exposure"] != "detached"]
        for environment_id in attached:
            _attach_one(plan, data, source_id, record, source, environment_id)
    return _finish(plan, data)


def forget(ctx, source_ids, *, environ=None):
    plan, data = _begin(ctx, "Forget retired catalog sources", registry=False, environ=environ)
    for source_id in _selection(data, source_ids):
        record = data["sources"][source_id]
        if any(item["source_id"] == source_id for item in data["deployments"].values()):
            raise SkillError("Detach owned deployments before forgetting a source")
        from .activation import owned_for, drop_borrowed_cells
        if any(owned_for(data, source_id, binding["environment_id"]) for binding in data["bindings"].values() if binding["source_id"] == source_id):
            raise SkillError("Release owned native restrictions with native inherit before forgetting a source")
        drop_borrowed_cells(data, {(source_id, binding["environment_id"]) for binding in data["bindings"].values() if binding["source_id"] == source_id})
        if any(record["name"] in operation["names"] for operation in data["legacy_policies"]):
            raise SkillError("Restore recorded legacy restrictions before forgetting a source")
        if record["kind"] == "legacy-copy":
            raise SkillError("Use dedicated legacy cleanup before forgetting copied entries")
        if record["adapter"]:
            path = Path(record["adapter"]["path"])
            manager._check_owned(path, record["adapter"]["hash"], links=True)
            _adapter_dependencies(plan, path)
            plan.add(path, None, "retire unchanged adapter without known borrowed dependencies", links=True)
        data["bindings"] = {key: value for key, value in data["bindings"].items() if value["source_id"] != source_id}
        del data["sources"][source_id]
    return _finish(plan, data)


def migrate(ctx):
    """Metadata-only migration with exact v1 backup, never inferred ownership."""
    if _writes_blocked(ctx):
        raise SkillError("Pending recovery blocks migration; review recovery first")
    old_node, old = _read(ctx)
    if old is None or old["version"] != 1:
        raise SkillError("Migration requires an existing schema-v1 catalog")
    old = manager.validate_legacy(old)
    plan = CatalogPlan(ctx, "Migrate catalog metadata to schema v2", registry=False)
    plan.guards.append((ctx.state / "state.json", digest(old_node), False))
    data = {"version": 2, "scope": ctx.scope, "state_path": str(ctx.state), "sources": {},
            "deployments": {}, "bindings": {}, "instances": {}, "restrictions": [],
            "legacy_policies": copy.deepcopy(old["policies"]),
            "legacy_v1": {"node": old_node, "hash": digest(old_node), "data": old}}
    for name, previous in old["skills"].items():
        source_path = _path(previous["source"])
        linked = previous.get("mode") == "link"
        kind = previous["source_kind"] if linked else "legacy-copy"
        canonical = str((source_path if kind == "standalone" else source_path.parent).resolve(strict=False))
        if any(value["kind"] == kind and value["canonical"] == canonical for value in data["sources"].values()):
            raise SkillError("Ambiguous legacy canonical source ownership; review the v1 records")
        source_id = "src_" + uuid.uuid4().hex
        record = {"name": name, "path": str(source_path), "canonical": canonical, "kind": kind,
                  "hash": previous["hash"], "provenance": [str(source_path)], "adapter": None,
                  "legacy_record": copy.deepcopy(previous)}
        if kind == "standalone":
            adapter = ctx.state / "adapters" / name
            manager._check_owned(adapter, previous["adapter_hash"], links=True)
            _guard_entry(plan, adapter)
            record["adapter"] = {"path": str(adapter), "hash": previous["adapter_hash"]}
        elif not linked:
            library = ctx.state / "library" / name
            manager._check_owned(library, previous["hash"])
            plan.guards.append((library, previous["hash"], False))
        data["sources"][source_id] = record
        for tool, expected in previous["targets"].items():
            destination = manager._destination(plan, name, tool, previous)
            if linked:
                node = manager._managed_link(destination, expected, missing_ok=True)
                if node is None:
                    raise SkillError(f"Missing legacy owned entry cannot establish migration ownership: {destination}")
                target = Path(record["adapter"]["path"]) if kind == "standalone" else source_path.parent
                if node["target"] != str(target):
                    raise SkillError("Ambiguous legacy link target; preserve v1 and review ownership")
            else:
                node = manager._check_owned(destination, expected)
            _guard_entry(plan, destination)
            deployment_id = "dep_" + digest(str(destination))[:32]
            deployment = {"source_id": source_id, "path": str(destination), "hash": expected,
                          "kind": "link" if linked else "legacy-copy"}
            if linked:
                deployment["target"] = node["target"]
            if deployment_id in data["deployments"] and data["deployments"][deployment_id] != deployment:
                raise SkillError("Ambiguous legacy physical ownership; no migration changes were written")
            data["deployments"][deployment_id] = deployment
            root = next(root for root in plan.roots if root.logical == ctx.target(tool))
            _scope_root(ctx, root)
            binding_id = _binding_id(source_id, tool)
            data["bindings"][binding_id] = {"source_id": source_id, "environment_id": tool, "scope": ctx.scope,
                "intent": "on", "deployment_id": deployment_id, "exposure": "managed" if linked else "legacy-copy", "root": _root_dict(root)}
    plan.warnings.append("Only metadata changes. Existing links, copies, adapter paths and whole-file restriction backups remain unchanged. Older binaries reject schema v2; downgrade preparation is a separate future maintenance operation.")
    return _finish(plan, data)


def legacy_cleanup(ctx, source_ids):
    plan, data = _begin(ctx, "Clean up unchanged migrated legacy copies", registry=False)
    for source_id in _selection(data, source_ids):
        record = data["sources"][source_id]
        if record["kind"] != "legacy-copy":
            raise SkillError("Legacy cleanup accepts only migrated copied entries; use selective detach for links")
        from .activation import owned_for, drop_borrowed_cells
        if any(owned_for(data, source_id, binding["environment_id"]) for binding in data["bindings"].values() if binding["source_id"] == source_id):
            raise SkillError("Release owned native restrictions with native inherit before forgetting a source")
        drop_borrowed_cells(data, {(source_id, binding["environment_id"]) for binding in data["bindings"].values() if binding["source_id"] == source_id})
        if any(record["name"] in operation["names"] for operation in data["legacy_policies"]):
            raise SkillError("Restore legacy restrictions before removing their catalog source")
        for binding in data["bindings"].values():
            if binding["source_id"] == source_id and binding["root"]:
                _capture_root(plan, binding["root"])
        for deployment_id, deployment in list(data["deployments"].items()):
            if deployment["source_id"] != source_id:
                continue
            path = Path(deployment["path"])
            manager._check_owned(path, deployment["hash"])
            plan.add(path, None, "remove unchanged migrated legacy copy; preserve original")
            del data["deployments"][deployment_id]
        library = ctx.state / "library" / record["name"]
        manager._check_owned(library, record["hash"])
        plan.add(library, None, "remove unchanged legacy library copy")
        data["bindings"] = {key: value for key, value in data["bindings"].items() if value["source_id"] != source_id}
        del data["sources"][source_id]
    return _finish(plan, data)


def legacy_restore(ctx, operation_id):
    plan, data = _begin(ctx, "Restore an exact legacy restriction operation", registry=False)
    record = next((value for value in data["legacy_policies"] if value["id"] == operation_id), None)
    if record is None:
        raise SkillError("Unknown legacy restriction operation")
    path = Path(record["path"])
    allowed = ctx.config_path(record["tool"])
    if path not in (allowed, allowed.with_suffix(".jsonc")):
        raise SkillError("Legacy policy record has an unexpected configuration path")
    if ctx.project and not path.is_relative_to(ctx.project):
        raise SkillError("Project restoration cannot write user settings")
    if digest(snapshot(path)) != record["after_hash"]:
        raise SkillError("Configuration changed; restore newer operations first or review intervening edits")
    plan.add(path, record["before"], "restore exact legacy whole-file backup including prior restrictions")
    data["legacy_policies"].remove(record)
    plan.warnings.append("Legacy whole-file restoration is a maintenance action, not an independent enable toggle. Runtime state remains unverified.")
    return _finish(plan, data)


def inventory(ctx, extra=None, *, instances=(), environ=None):
    version = schema(ctx)
    data = load(ctx) if version == 2 else None
    retained = {key: spec_from_dict(value) for key, value in data["instances"].items()} if data else {}
    for spec in instances:
        if spec.instance_id in retained and retained[spec.instance_id] != spec:
            raise SkillError("Retained environment identity changed; explicit migration is required")
        retained[spec.instance_id] = spec
    registry = envs.detect(ctx, instances=tuple(retained.values()), environ=environ)
    discovered = discover(ctx, extra, registry=registry).as_dict()
    for row in discovered["skills"]:
        row.update(linked_targets=[], link_issues={}, link_integrity="")
    discovered.update(schemaVersion=version, migrationRequired=version == 1, initializationRequired=version is None,
                      readOnly=version != 2, environments=registry.as_dict(), environmentFingerprint=registry.fingerprint,
                      configuredLocal=[item.spec.instance_id for item in registry.configured_local],
                      bindings=[], deployments=[], policy_operations=[], library=[],
                      maintenance={"downgrade": "pending wave2c", "reconciliation": "pending wave2c"})
    if data is None:
        # Keep the old presentation shape while exposing the migration boundary.
        legacy = manager._legacy_inventory(ctx, extra)
        discovered.update(library=legacy["library"], policy_operations=legacy["policy_operations"])
        legacy_by_path = {}
        for old_row in legacy["skills"]:
            legacy_by_path.setdefault(Path(old_row["path"]).resolve(strict=False), old_row)
        for row in discovered["skills"]:
            old_row = legacy_by_path.get(Path(row["path"]).resolve(strict=False))
            if old_row is not None:
                for key in ("linked_targets", "link_issues", "link_integrity"):
                    row[key] = old_row[key]
                row["warnings"] = list(dict.fromkeys([*row["warnings"], *old_row["warnings"]]))
        return discovered
    from .activation import inventory as native_inventory
    discovered["nativeActivation"] = native_inventory(ctx, data, registry)
    discovered["bindings"] = [{"id": key, **value} for key, value in data["bindings"].items()]
    discovered["deployments"] = [{"id": key, **value} for key, value in data["deployments"].items()]
    discovered_directories, discovered_files = {}, {}
    for item in discovered["skills"]:
        try:
            path = Path(item["path"])
            discovered_directories.setdefault(str(path.parent.resolve(strict=True)), []).append(item)
            discovered_files.setdefault(str(path.resolve(strict=True)), []).append(item)
        except (OSError, RuntimeError, ValueError):
            pass
    for source_id, record in data["sources"].items():
        warnings, issues, linked_targets = [], {}, []
        status, description = "legacy copy" if record["kind"] == "legacy-copy" else "retained", ""
        if record["kind"] != "legacy-copy":
            try:
                source = inspect_source(Path(record["path"]))
                description, warnings = source.description, source.warnings
                status = "source changed" if source.fingerprint != record["hash"] else "linked"
                canonical = str(source.directory if source.kind == "directory" else source.file.resolve(strict=True))
                if source.name != record["name"] or source.kind != record["kind"] or canonical != record["canonical"]:
                    raise SkillError("Original source identity changed")
                if record["adapter"]:
                    manager._check_owned(Path(record["adapter"]["path"]), record["adapter"]["hash"], links=True)
                for binding in data["bindings"].values():
                    if binding["source_id"] != source_id or binding["deployment_id"] is None:
                        continue
                    environment_id = binding["environment_id"]
                    try:
                        root = _root(binding["root"], ctx)
                        root.verify()
                        deployment = data["deployments"][binding["deployment_id"]]
                        path = Path(deployment["path"])
                        manager._managed_link(path, deployment["hash"])
                        if (path / "SKILL.md").resolve(strict=True) != source.file.resolve(strict=True):
                            raise SkillError("Managed link resolves to a different original")
                        linked_targets.append(environment_id)
                    except (SkillError, OSError, RuntimeError, ValueError) as exc:
                        issues[environment_id] = str(exc)
                        status = "needs attention"
            except (SkillError, OSError, RuntimeError, ValueError) as exc:
                status = "needs attention"
                warnings = [str(exc)]
                issues = {binding["environment_id"]: str(exc) for binding in data["bindings"].values()
                          if binding["source_id"] == source_id and binding["deployment_id"] is not None}
        bindings = [value for value in discovered["bindings"] if value["source_id"] == source_id]
        row = {"id": source_id, "source_id": source_id, "name": record["name"], "source": record["path"],
               "description": description, "mode": "copy" if record["kind"] == "legacy-copy" else "link",
               "source_kind": record["kind"], "legacy_copy": record["kind"] == "legacy-copy",
               "integrity": status, "warnings": warnings, "provenance": record["provenance"],
               "owned_targets": sorted(binding["environment_id"] for binding in bindings if binding["deployment_id"]),
               "linked_targets": sorted(set(linked_targets)), "link_issues": issues, "link_integrity": status,
               "bindings": bindings, "runtime_status": "not verified", "exposure": "unverified"}
        discovered["library"].append(row)
        candidates = discovered_directories if record["kind"] == "directory" else discovered_files
        for item in candidates.get(record["canonical"], []):
            item.update(source_id=source_id, linked_targets=row["linked_targets"], link_issues=issues, link_integrity=status)
    discovered["policy_operations"] = [{"id": value["id"], "tool": value["tool"], "names": value["names"], "legacy": True} for value in data["legacy_policies"]]
    return discovered


def _adapter_dependencies(plan, adapter, *, removals=()):
    """Guard known readers; callers establish ownership of exact removed links."""
    registry = envs.detect(plan.ctx, instances=plan.instances, environ=plan.environ)
    if getattr(plan, "registry", None) is not None:
        envs.guard_snapshot(plan.registry, registry)
    plan.registry = registry
    excluded = {change.path: change for change in removals}
    for change in excluded.values():
        if change.after is not None or not change.links or change.before is None or change.before["kind"] != "symlink":
            raise SkillError("Adapter scan exclusions require exact owned link removals")
        change.verify_before()
    count = 0
    visited = set()
    def visit(path, depth=0):
        nonlocal count
        count += 1
        if count > 10000 or depth > 32:
            raise SkillError("Adapter dependency scan incomplete; use narrower configured roots before retirement")
        if path in excluded:
            excluded[path].verify_before()
            return
        if path.is_symlink():
            _adapter_dependency_route(plan, path, adapter)
            return
        if not path.is_dir() or path in visited:
            return
        visited.add(path)
        if path == plan.ctx.state or path == adapter:
            return
        for child in path.iterdir():
            if child.name not in (".git", "__pycache__"):
                visit(child, depth + 1)
    try:
        for environment in registry.configured_local:
            for candidate in environment.roots:
                if candidate.evidence.error:
                    raise SkillError("Adapter dependency inventory is incomplete")
                # Resolve directory-root aliases but never traverse skill/resource links.
                _adapter_dependency_route(plan, candidate.evidence.path, adapter)
                visit(candidate.evidence.path.resolve(strict=False))
    except (OSError, RuntimeError) as exc:
        raise SkillError(f"Cannot establish adapter dependency safety: {exc}") from exc
    # A new dependency under an inspected directory invalidates this preview.
    for directory in visited:
        plan.dependency_guards = getattr(plan, "dependency_guards", []) + [(directory, _dependency_entries(directory))]


def _adapter_dependency_route(plan, path, adapter):
    # Full resolution hides adapter children because their own links point back
    # to the original. Inspect each route component before following that link.
    pending = list(path.parts[1:])
    current = Path(path.anchor)
    hops = 0
    captured = getattr(plan, "dependency_route_paths", set())
    plan.dependency_route_paths = captured
    if not hasattr(plan, "entry_guards"):
        plan.entry_guards = []
    for _ in range(512):
        if not pending:
            return
        part, *pending = pending
        current = current.parent if part == ".." else current / part
        if current == adapter or current.is_relative_to(adapter):
            raise SkillError(f"Borrowed adapter dependency must be removed by its owner first: {path}")
        if current not in captured:
            plan.entry_guards.append((current, entry_identity(current)))
            captured.add(current)
        if current.is_symlink():
            hops += 1
            if hops > 40:
                break
            _guard_entry(plan, current)
            target = Path(os.readlink(current))
            current = Path(target.anchor) if target.is_absolute() else current.parent
            pending = list(target.parts[1:] if target.is_absolute() else target.parts) + pending
    raise SkillError(f"Adapter dependency route exceeds the inspection bound: {path}")


def _dependency_entries(directory):
    entries = []
    for child in sorted(directory.iterdir()):
        info = child.lstat()
        entries.append((child.name, info.st_dev, info.st_ino, info.st_mode, info.st_mtime_ns,
                        os.readlink(child) if child.is_symlink() else None))
    return tuple(entries)


def _guard_source_route(plan, path):
    # Main definitions may cross several symlinked files/directories. Resource
    # links deliberately remain opaque; only the inspected main entry is followed.
    visited = set()
    def capture(current):
        if current in visited:
            return
        visited.add(current)
        if len(visited) > 128:
            raise SkillError("Main skill entry exceeds the symlink route bound")
        for candidate in (*reversed(current.parents), current):
            if candidate.is_symlink():
                candidate = candidate.parent.resolve(strict=True) / candidate.name
                _guard_entry(plan, candidate)
                raw = Path(os.readlink(candidate))
                target = raw if raw.is_absolute() else candidate.parent.resolve(strict=True) / raw
                capture(target)
    capture(path)
