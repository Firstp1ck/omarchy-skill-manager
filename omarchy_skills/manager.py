"""Original-source skill links, metadata catalog, and conservative legacy cleanup."""
from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path

from .common import (Context, SkillError, TOOLS, digest, exists, file_node, json_node,
                     node_bytes, snapshot, symlink_node)
from .skills import SkillSource, check_existing_name, check_name, discover, inspect_source
from .storage import Plan


def state(ctx: Context) -> dict:
    node = snapshot(ctx.state / "state.json")
    if node is None:
        return {"version": 1, "skills": {}, "policies": []}
    try:
        data = json.loads(node_bytes(node))
    except (ValueError, TypeError) as exc:
        raise SkillError("Invalid catalog state; do not reset it while managed entries exist") from exc
    return validate_legacy(data)


def validate_legacy(data: dict) -> dict:
    try:
        if data["version"] != 1 or not isinstance(data["skills"], dict) or not isinstance(data["policies"], list):
            raise ValueError("unknown schema")
        for name, record in data["skills"].items():
            check_existing_name(name)
            if not isinstance(record["source"], str) or not Path(record["source"]).is_absolute() or not isinstance(record["targets"], dict):
                raise ValueError("invalid skill record")
            if record.get("mode", "copy") not in ("copy", "link"):
                raise ValueError("unknown storage mode")
            if record.get("mode") == "link" and record.get("source_kind") not in ("directory", "standalone"):
                raise ValueError("invalid linked source kind")
            if not set(record["targets"]).issubset(TOOLS):
                raise ValueError("unknown target")
            destinations = record.get("destinations", {})
            if not isinstance(destinations, dict) or not set(destinations).issubset(record["targets"]):
                raise ValueError("invalid destination records")
            if any(not isinstance(path, str) or not Path(path).is_absolute() or "\0" in path for path in destinations.values()):
                raise ValueError("invalid recorded destination")
            hashes = [record["hash"], *record["targets"].values()]
            if "adapter_hash" in record:
                hashes.append(record["adapter_hash"])
            if any(not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value) for value in hashes):
                raise ValueError("invalid content hash")
        for record in data["policies"]:
            if record["tool"] not in ("pi", "opencode", "claude", "codex") or not re.fullmatch(r"[0-9a-f]{12}", record["id"]):
                raise ValueError("invalid policy identity")
            if not isinstance(record["path"], str) or not isinstance(record["names"], list) or not isinstance(record["after_hash"], str):
                raise ValueError("invalid policy record")
            for name in record["names"]:
                check_name(name)
            if record["before"] is not None and record["before"].get("kind") != "file":
                raise ValueError("invalid policy backup")
        return data
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise SkillError("Invalid catalog state; do not reset it while managed entries exist") from exc


def new_plan(ctx: Context, title: str) -> tuple[Plan, dict]:
    plan = Plan(ctx, title=title)
    path = ctx.state / "state.json"
    plan.guards.append((path, digest(snapshot(path)), False))
    return plan, copy.deepcopy(state(ctx))


def finish(plan: Plan, data: dict) -> Plan:
    plan.add(plan.ctx.state / "state.json", json_node(data), "update source catalog and link ownership")
    return plan


def content_digest(node: dict | None) -> str:
    if node is None:
        return digest(None)
    value = copy.deepcopy(node)
    def normalize(n):
        if n["kind"] == "symlink":
            return
        n["mode"] = 0 if n["kind"] == "dir" else bool(n["mode"] & 0o111)
        if n["kind"] == "dir":
            for child in n["entries"].values():
                normalize(child)
    normalize(value)
    return digest(value)


def _check_owned(path: Path, expected: str, *, links=False) -> dict:
    current = snapshot(path, links=links)
    if current is None or digest(current) != expected:
        raise SkillError(f"Managed entry is missing or externally modified; refusing overwrite/removal: {path}")
    return current


def _destination(plan: Plan, name: str, tool: str, record: dict) -> Path:
    logical = plan.ctx.target(tool) / name
    physical = plan.skill_root(tool) / name
    if physical.is_relative_to(plan.ctx.state) or plan.ctx.state.is_relative_to(physical):
        raise SkillError("Catalog storage and native skill destinations overlap")
    if tool in record["targets"]:
        prior = record.get("destinations", {}).get(tool, str(logical))
        if str(physical) != prior:
            raise SkillError(f"Owned destination moved: {logical}. Recorded {prior}, now {physical}. Restore the original directory or migrate explicitly.")
    return physical


def _linked_record(record: dict, name: str):
    if record.get("mode") != "link":
        raise SkillError(f"{name} is a legacy copied entry. Remove its unchanged managed copies explicitly, then link the original source; no automatic conversion is performed.")


def _source_path(ctx: Context, path: Path, data: dict) -> Path:
    entry = path / "SKILL.md" if path.is_dir() else path
    directory = entry.parent.resolve(strict=True)
    if directory.is_relative_to(ctx.state):
        for name, record in data["skills"].items():
            adapter = ctx.state / "adapters" / name
            if record.get("mode") == "link" and record.get("source_kind") == "standalone" and directory == adapter:
                _check_owned(adapter, record["adapter_hash"], links=True)
                return Path(record["source"])
        raise SkillError("Do not link manager storage as an original source; choose the original skill or use Library")
    return directory / entry.name


def _guard_source(plan: Plan, source: SkillSource):
    plan.guards.append((source.directory, digest(snapshot(source.directory, links=True)), "links"))
    # The entry itself can be a link; guard its metadata/content as well.
    entry = source.file.resolve(strict=True)
    plan.guards.append((entry, digest(snapshot(entry, links=True)), "links"))


def _adapter(plan: Plan, name: str, source: SkillSource, record: dict) -> Path:
    if source.kind == "directory":
        return source.directory
    path = plan.ctx.state / "adapters" / name
    current = snapshot(path, links=True)
    if record.get("adapter_hash"):
        _check_owned(path, record["adapter_hash"], links=True)
    elif current is not None:
        raise SkillError(f"Unowned standalone adapter collision: {path}")
    node = source.adapter()
    # Resource links must not contain the adapter itself, directly or indirectly.
    for entry in node["entries"].values():
        resource = Path(entry["target"])
        if path.is_relative_to(resource):
            raise SkillError("Standalone resources contain manager storage; use a dedicated skill folder")
    plan.add(path, node, f"expose {name} as SKILL.md and resource symlinks; no content copies", links=True)
    record["adapter_hash"] = digest(node)
    return path


def _managed_link(path: Path, expected: str, *, missing_ok=False):
    current = snapshot(path, links=True)
    if current is None and missing_ok:
        return None
    if current is None or current["kind"] != "symlink" or digest(current) != expected or path.lstat().st_uid != os.getuid():
        raise SkillError(f"Managed link is missing or externally modified; refusing to replace it: {path}")
    return current


def _deploy(plan: Plan, source: SkillSource, record: dict, tools: list[str]):
    name = source.name
    target = _adapter(plan, name, source, record)
    link = symlink_node(target)
    for tool in dict.fromkeys(tools):
        destination = _destination(plan, name, tool, record)
        if source.kind == "directory" and destination == source.directory:
            plan.warnings.append(f"{tool}/{name}: original source is already in this discovery location; left unchanged and unowned")
            continue
        if source.kind == "standalone" and tool == "pi" and source.directory == plan.skill_root(tool):
            plan.warnings.append(f"pi/{name}: Pi already discovers the original standalone file; no duplicate link created")
            continue
        if source.kind == "directory" and destination.is_relative_to(source.directory):
            raise SkillError(f"A destination inside its source would create a directory cycle: {destination}")
        if source.kind == "standalone":
            for resource_name in source.tree["entries"]:
                resource = source.directory / resource_name
                if destination.is_relative_to(resource):
                    raise SkillError("Standalone resources contain a destination; use a dedicated skill folder")
        current = snapshot(destination, links=True)
        if tool in record["targets"]:
            _managed_link(destination, record["targets"][tool], missing_ok=True)
        elif current is not None:
            if current["kind"] == "symlink":
                try:
                    same = destination.resolve(strict=True) == target.resolve(strict=True)
                except (OSError, RuntimeError):
                    same = False
                if same:
                    plan.warnings.append(f"{tool}/{name}: existing source link reused read-only, not adopted")
                    continue
            elif source.kind == "directory" and content_digest(current) == content_digest(source.tree):
                plan.warnings.append(f"{tool}/{name}: identical existing directory left unowned; it is not a managed link and will not receive live source edits")
                continue
            raise SkillError(f"Unowned destination collision; no files or links overwritten: {destination}")
        plan.add(destination, link, f"link {name} unchanged for {tool}", links=True)
        record["targets"][tool] = digest(link)
        record.setdefault("destinations", {})[tool] = str(destination)


def _warnings(plan: Plan, source: SkillSource):
    for warning in source.warnings:
        if warning.startswith("Compatibility is unverified."):
            if warning not in plan.warnings:
                plan.warnings.append(warning)
        else:
            note = f"{source.name}: {warning}"
            plan.warnings.append(note)
            plan.compatibility_warnings.append(note)


def share(ctx: Context, sources: list[Path], tools: list[str], alias: str | None = None) -> Plan:
    if not sources or not tools or not set(tools).issubset(TOOLS):
        raise SkillError("Select local skills and one or more supported tools")
    plan, data = new_plan(ctx, "Link unchanged skills")
    seen = {}
    for path in sources:
        source = inspect_source(_source_path(ctx, path, data), tools)
        if alias and alias != source.name:
            raise SkillError("Aliases are not supported: linking preserves original skill names and content")
        if source.name in seen:
            if seen[source.name] != source.file:
                raise SkillError(f"Different sources share the name {source.name}; choose one source. Names are never rewritten.")
            continue
        seen[source.name] = source.file
        _guard_source(plan, source)
        _warnings(plan, source)
        record = data["skills"].get(source.name)
        if record:
            _linked_record(record, source.name)
            if record["source"] != str(source.file) or record["source_kind"] != source.kind:
                raise SkillError(f"{source.name} already refers to another original source. Unlink that catalog entry before selecting a different source.")
        else:
            record = {"mode": "link", "source": str(source.file), "source_kind": source.kind,
                      "hash": source.fingerprint, "targets": {}, "destinations": {}}
            data["skills"][source.name] = record
        _deploy(plan, source, record, tools)
        record["hash"] = source.fingerprint
    plan.warnings.extend([
        "Original files are not copied or rewritten. Later source edits are visible through every link without another approval, and editing through a link edits the original. Keep the source available and review updates there.",
        "Shared discovery roots may expose a skill to additional harnesses. Existing trust, permissions and required integrations are not changed.",
    ])
    return finish(plan, data)


def _selected(data: dict, names: list[str]) -> list[str]:
    # GUI selections are explicit names. "all" is a valid skill name, not a bulk command.
    selected = names
    if not selected:
        raise SkillError("Select at least one catalog skill")
    for name in selected:
        check_existing_name(name)
        if name not in data["skills"]:
            raise SkillError(f"Not in the catalog: {name}")
    return list(dict.fromkeys(selected))


def sync(ctx: Context, names: list[str], tools: list[str]) -> Plan:
    if not tools or not set(tools).issubset(TOOLS):
        raise SkillError("Select supported target tools")
    plan, data = new_plan(ctx, "Link catalog skills")
    for name in _selected(data, names):
        record = data["skills"][name]
        _linked_record(record, name)
        source = inspect_source(Path(record["source"]), tools)
        if source.name != name or source.kind != record["source_kind"]:
            raise SkillError(f"Source identity changed for {name}; unlink the old entry and select the original source again")
        _guard_source(plan, source)
        _warnings(plan, source)
        _deploy(plan, source, record, tools)
        record["hash"] = source.fingerprint
    plan.warnings.append("Links use the original sources. Future edits are live; sources must remain available. No skill content is copied or adapted.")
    return finish(plan, data)


def update(ctx: Context, names: list[str]) -> Plan:
    plan, data = new_plan(ctx, "Recheck linked sources")
    for name in _selected(data, names):
        record = data["skills"][name]
        _linked_record(record, name)
        source = inspect_source(Path(record["source"]), list(record["targets"]))
        if source.name != name or source.kind != record["source_kind"]:
            raise SkillError(f"Source identity changed for {name}; unlink the old entry and select the original source again")
        _guard_source(plan, source)
        _warnings(plan, source)
        _deploy(plan, source, record, list(record["targets"]))
        record["hash"] = source.fingerprint
    plan.warnings.append("Source edits already propagate through links. Recheck validates current content and repairs missing managed links or standalone resource adapters; it never updates a content copy.")
    return finish(plan, data)


def remove(ctx: Context, names: list[str]) -> Plan:
    plan, data = new_plan(ctx, "Unlink managed skills")
    selected = _selected(data, names)
    if any(data["skills"][name].get("mode") != "link" for name in selected):
        plan.title = "Remove managed entries, including legacy copies"
    for name in selected:
        record = data["skills"][name]
        if any(name in operation["names"] for operation in data["policies"]):
            raise SkillError(f"Restore the native restriction for {name} before removing its catalog record")
        linked = record.get("mode") == "link"
        for tool, expected in record["targets"].items():
            destination = _destination(plan, name, tool, record)
            if linked:
                _managed_link(destination, expected, missing_ok=True)
                plan.add(destination, None, f"unlink managed {tool}/{name}; keep its source", links=True)
            else:
                _check_owned(destination, expected)
                plan.add(destination, None, f"remove unchanged legacy copy {tool}/{name}; keep original source")
        if linked and record.get("source_kind") == "standalone":
            adapter = ctx.state / "adapters" / name
            _check_owned(adapter, record["adapter_hash"], links=True)
            plan.add(adapter, None, f"remove the symlink-only adapter for {name}", links=True)
        elif not linked:
            library = ctx.state / "library" / name
            _check_owned(library, record["hash"])
            plan.add(library, None, f"remove unchanged legacy library copy {name}")
            plan.warnings.append(f"{name}: this is an explicit cleanup of a legacy copied entry, not automatic migration")
        del data["skills"][name]
    plan.warnings.append("Original sources and unowned entries are never deleted. Removing links is not a guarantee of disabling inherited skills.")
    return finish(plan, data)


def create(ctx: Context, destination: Path, name: str, description: str) -> Plan:
    check_name(name)
    if not description.strip() or len(description) > 1024:
        raise SkillError("Provide a description of 1–1024 characters")
    if destination.name != name:
        raise SkillError("New skill directory must match its name")
    if exists(destination):
        raise SkillError(f"Will not overwrite an existing path: {destination}")
    text = f"---\nname: {name}\ndescription: {json.dumps(description, ensure_ascii=False)}\n---\n\n# {name.replace('-', ' ').capitalize()}\n\nDescribe the workflow, required inputs, and checks here.\n"
    plan = Plan(ctx, title=f"Create {name}")
    plan.add(destination, {"kind": "dir", "mode": 0o700, "entries": {"SKILL.md": file_node(text.encode())}}, "create a new original skill template")
    plan.warnings.append("This authoring action creates a new file. Linking existing skills never copies or rewrites their content.")
    return plan


def _legacy_inventory(ctx: Context, sources: list[Path] | None = None) -> dict:
    result = discover(ctx, sources).as_dict()
    data = state(ctx)
    result["library"] = []
    discovered_sources = {}
    for row in result["skills"]:
        row.update(linked_targets=[], link_issues={}, link_integrity="")
        try:
            identity = Path(row["path"]).resolve(strict=True)
            discovered_sources.setdefault(identity, []).append(row)
        except (OSError, ValueError, RuntimeError):
            pass
    for name, record in sorted(data["skills"].items()):
        warnings, description = [], ""
        linked_targets, link_issues = [], {}
        source_identity = None
        mode = record.get("mode", "copy")
        status = "legacy copy"
        if mode == "link":
            try:
                source = inspect_source(Path(record["source"]), list(record["targets"]))
                description, warnings = source.description, source.warnings
                status = "linked" if source.fingerprint == record["hash"] else "source changed"
                if source.name != name:
                    status = "source renamed"
                if record.get("source_kind") == "standalone":
                    _check_owned(ctx.state / "adapters" / name, record["adapter_hash"], links=True)
                source_identity = source.file.resolve(strict=True)
            except (SkillError, OSError, ValueError, RuntimeError) as exc:
                status = "needs attention"
                warnings = [str(exc)]
                link_issues = {tool: str(exc) for tool in record["targets"]}
            if source_identity is not None:
                plan = Plan(ctx)
                for tool, expected in record["targets"].items():
                    try:
                        destination = _destination(plan, name, tool, record)
                        _managed_link(destination, expected)
                        if (destination / "SKILL.md").resolve(strict=True) != source_identity:
                            raise SkillError(f"Managed link points to a different source: {destination}")
                        linked_targets.append(tool)
                    except (SkillError, OSError, ValueError, RuntimeError) as exc:
                        status = "needs attention"
                        link_issues[tool] = str(exc)
                        warnings.append(f"{tool}: {exc}")
        else:
            warnings = ["Legacy copied entry: no automatic conversion. Remove unchanged managed copies explicitly, then link the original source."]
        result["library"].append({"name": name, "source": record["source"], "description": description,
                                  "mode": mode, "integrity": status, "warnings": warnings,
                                  "owned_targets": list(record["targets"]),
                                  "linked_targets": sorted(linked_targets), "link_issues": link_issues,
                                  "link_integrity": status})
        if mode == "link":
            try:
                identity = Path(record["source"]).resolve(strict=True)
            except (OSError, ValueError, RuntimeError):
                continue
            for row in discovered_sources.get(identity, []):
                row["linked_targets"] = sorted(set(row["linked_targets"]) | set(linked_targets))
                row["link_issues"].update(link_issues)
                priority = {"": 0, "linked": 1, "source changed": 2, "source renamed": 3, "needs attention": 4}
                if priority.get(status, 0) > priority.get(row["link_integrity"], 0):
                    row["link_integrity"] = status
                row["warnings"] = list(dict.fromkeys([*row["warnings"], *warnings]))
    result["policy_operations"] = [{"id": p["id"], "tool": p["tool"], "names": p["names"]} for p in data["policies"]]
    return result


def inventory(ctx: Context, sources: list[Path] | None = None, *, instances=(), environ=None) -> dict:
    from . import catalog, storage
    result = catalog.inventory(ctx, sources, instances=instances, environ=environ)
    status = getattr(storage, "recovery_status", None)
    if status is not None:
        result["recovery"] = status(ctx)
    else:
        try:
            pending = storage._pending(ctx)
        except (SkillError, OSError, ValueError, TypeError, AttributeError):
            result["recovery"] = {"status": "unreadable", "pending": None, "writes_blocked": True}
            result["readOnly"] = True
            return result
        result["recovery"] = {"pending": pending is not None, "writes_blocked": pending is not None,
                              "status": pending["status"] if pending else "clear"}
    result["readOnly"] = result["readOnly"] or result["recovery"]["writes_blocked"]
    return result
