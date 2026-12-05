"""Private, guarded native activation transactions over schema-v2 source cells.

This coordinator owns no policy format. Native editors own entry edits; catalog
owns links and source identities; storage owns every write and recovery journal.
"""
from __future__ import annotations

import json
import os
import tomllib
from pathlib import Path
from contextlib import contextmanager

import yaml

from . import catalog, environments as envs, jsonc, native_qualification as qualification, native_settings as native
from .common import SkillError, digest, file_node, node_bytes, read_bytes, snapshot
from .skills import inspect_source, metadata
from .storage import entry_identity

MAX_CELLS = 4096
MAX_OBSERVATIONS = 8192
MAX_OBSERVATION_BYTES = 32 * 1024 * 1024


def default_config(ctx, spec):
    """The supported default native write resource; custom profiles need an adapter."""
    client = spec.client.value
    if ctx.project:
        relative = {"codex": ".codex/config.toml", "pi": ".pi/settings.json", "omp": ".omp/config.yml",
                    "claude": ".claude/settings.local.json", "gemini": ".gemini/settings.json",
                    "opencode": "opencode.json"}
        if client in relative:
            return ctx.project / relative[client]
    else:
        defaults = {"codex": ctx.codex / "config.toml", "pi": ctx.pi / "settings.json",
                    "omp": ctx.home / ".omp/agent/config.yml", "claude": ctx.home / ".claude/settings.json",
                    "gemini": ctx.home / ".gemini/settings.json", "opencode": ctx.config / "opencode/opencode.json"}
        if client in defaults:
            return defaults[client]
    raise SkillError(f"{spec.instance_id}: no supported default native settings resource")



def config_candidates(ctx, spec):
    primary = default_config(ctx, spec)
    if spec.client is envs.Client.OPENCODE:
        return primary, primary.with_suffix(".jsonc")
    if spec.client is envs.Client.OMP:
        return primary, primary.with_suffix(".yaml")
    return (primary,)


def _effective_config(plan, environment):
    paths = config_candidates(plan.ctx, environment.spec)
    present = [path for path in paths if plan.text(path) is not None]
    if len(present) > 1:
        raise SkillError(f"{environment.spec.instance_id}: multiple native config variants need explicit precedence qualification")
    return present[0] if present else paths[0]

def source_identity(source_id, record):
    return digest([source_id, record["kind"], record["path"], record["canonical"]])


def profile_id(ctx, config, client, format_id):
    return "native:" + digest([ctx.scope, str(config), client, format_id, "default"])


def _spec(data, environment_id, ctx):
    return catalog.spec_from_dict(data["instances"][environment_id]) if environment_id in data["instances"] else envs.InstanceSpec(environment_id, envs.Client(environment_id), scope=envs.Scope(ctx.scope))


def validate_restrictions(ctx, data):
    """Validate native entries and their exact source/environment/config identity."""
    records = data["restrictions"]
    if not isinstance(records, list) or len(records) > 4096:
        raise ValueError("invalid native restrictions")
    identities = set()
    cells = set()
    for record in records:
        if not isinstance(record, dict) or set(record) != {"revision", "scope", "config", "profile", "cells", "entry"}:
            raise ValueError("unknown native restriction fields")
        if type(record["revision"]) is not int or record["revision"] != 1 or record["scope"] != ctx.scope:
            raise ValueError("invalid native restriction revision/scope")
        config = catalog._path(record["config"])
        if str(config) != record["config"]:
            raise ValueError("native physical config must be normalized")
        boundaries = (ctx.project,) if ctx.project else (ctx.home, ctx.config)
        if not any(config.is_relative_to(p) for p in boundaries) or config.is_relative_to(ctx.state):
            raise ValueError("native config outside selected scope")
        entry = record["entry"]
        contract = native.VersionContract(entry["client"], entry["version"], entry["format_id"], "Persisted native ownership validation")
        expected_profile = profile_id(ctx, config, contract.client, contract.format_id)
        if record["profile"] != expected_profile:
            raise ValueError("native configuration/profile identity mismatch")
        native.validate_records(contract, expected_profile, [entry])
        identity = (str(config), entry["selector"]["kind"], entry["selector"]["value"])
        if identity in identities:
            raise ValueError("duplicate native selector ownership")
        identities.add(identity)
        if not isinstance(record["cells"], list) or not 1 <= len(record["cells"]) <= MAX_CELLS:
            raise ValueError("invalid native restriction cells")
        seen = set()
        for cell in record["cells"]:
            if not isinstance(cell, dict) or set(cell) != {"source_id", "environment_id", "logical_config", "source_identity"}:
                raise ValueError("invalid native cell identity")
            source_id, environment_id = cell["source_id"], cell["environment_id"]
            if source_id not in data["sources"]:
                raise ValueError("orphan native source")
            spec = _spec(data, environment_id, ctx)
            canonical_client = "opencode" if contract.client.startswith("opencode-") else contract.client
            if spec.client.value != canonical_client or cell["logical_config"] not in {str(path) for path in config_candidates(ctx, spec)} or spec.scope.value != ctx.scope:
                raise ValueError("cross-environment native restriction")
            source = data["sources"][source_id]
            if cell["source_identity"] != source_identity(source_id, source):
                raise ValueError("native selector owner original-source identity mismatch")
            selector = entry["selector"]
            if selector["kind"] == "name":
                if selector["value"] != source["name"]:
                    raise ValueError("native selector belongs to another source")
            else:
                allowed = {source["path"]}
                canonical = Path(source["canonical"])
                allowed.add(str(canonical / "SKILL.md") if source["kind"] == "directory" else str(canonical))
                if source["adapter"]:
                    allowed.add(str(Path(source["adapter"]["path"]) / "SKILL.md"))
                for provenance in source["provenance"]:
                    original = Path(provenance)
                    allowed.add(str(original / "SKILL.md") if source["kind"] == "directory" else str(original))
                roots, _, _ = envs._layout(ctx, spec, {})
                for root, *_ in roots:
                    allowed.add(str(root / source["name"] / "SKILL.md"))
                for binding in data["bindings"].values():
                    if binding["source_id"] == source_id and binding["environment_id"] == environment_id and binding["root"]:
                        for key in ("logical", "physical"):
                            allowed.add(str(Path(binding["root"][key]) / source["name"] / "SKILL.md"))
                if selector["value"] not in allowed:
                    raise ValueError("native path selector has no recorded source/loading identity")
            if (spec.config_root is not None or spec.config_files or spec.skill_roots or spec.policy_store is not None
                    or spec.profile not in (None, "default") or spec.host != "local"):
                raise ValueError("native ownership references unsupported custom profile")
            pair = source_id, environment_id
            binding = data["bindings"].get(catalog._binding_id(*pair))
            if binding is None or binding["intent"] != "off" or pair in seen:
                raise ValueError("native restriction has no matching off binding")
            seen.add(pair)
            cells.add(pair)
    groups = {}
    for record in records:
        key = record["config"], record["profile"]
        groups.setdefault(key, []).append(record["entry"])
    for (_, profile), entries in groups.items():
        first = entries[0]
        native.validate_records(native.VersionContract(first["client"], first["version"], first["format_id"], "Saved native config group"), profile, entries)
    for binding in data["bindings"].values():
        if binding["intent"] == "off" and (binding["source_id"], binding["environment_id"]) not in cells:
            raise ValueError("off binding has no native restriction")


def owned_for(data, source_id, environment_id):
    return any(record["entry"]["owned"] and any(cell["source_id"] == source_id and cell["environment_id"] == environment_id for cell in record["cells"]) for record in data["restrictions"])


def drop_borrowed_cells(data, pairs):
    retained = []
    for record in data["restrictions"]:
        if not record["entry"]["owned"]:
            record["cells"] = [cell for cell in record["cells"] if (cell["source_id"], cell["environment_id"]) not in pairs]
        if record["cells"]:
            retained.append(record)
    data["restrictions"] = retained


class ActivationBlocked(SkillError):
    def __init__(self, requested, reasons, configured, selection):
        super().__init__("Native activation blocked: " + "; ".join(f"{key}: {reason}" for key, reason in reasons.items()))
        self.details = {"ready": False, "selection": selection, "configuredLocalSnapshot": sorted(configured),
                        "cells": [{"sourceId": pair[0], "environmentId": pair[1], "savedIntent": action,
                                   "configured": False, "configuredState": "blocked", "runtimeVerification": "not verified",
                                   "freshness": "not-applied", "reasons": [reasons.get(pair[1], "Another selected cell blocks this atomic batch")]} for pair, action in requested.items()]}


@contextmanager
def _batch_failure(requested, configured, selection):
    try:
        yield
    except ActivationBlocked:
        raise
    except (SkillError, OSError, ValueError, TypeError) as exc:
        raise ActivationBlocked(requested, {pair[1]: str(exc) for pair in requested}, configured, selection) from exc


class ActivationPlan(catalog.CatalogPlan):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.observations = {}
        self.executables = {}
        self.routes = {}
        self.observation_bytes = 0
        self.details = {}
        self.resulting = None

    def observe(self, logical, *, tree=False):
        catalog._guard_source_route(self, logical)
        path = logical.resolve(strict=False)
        for parent in path.parents:
            self.routes.setdefault(parent, entry_identity(parent))
        identity = entry_identity(path)
        node = snapshot(path, links=tree)
        if identity != entry_identity(path):
            raise SkillError(f"Native evidence changed during preview: {path}")
        key = path, tree
        value = node, identity
        if key in self.observations and self.observations[key] != value:
            raise SkillError(f"Native evidence changed during preview: {path}")
        if key not in self.observations:
            self.observation_bytes += len(json.dumps(node))
            if len(self.observations) >= MAX_OBSERVATIONS or self.observation_bytes > MAX_OBSERVATION_BYTES:
                raise SkillError("Native preflight observation bound exceeded; narrow the supported configuration")
            self.observations[key] = value
        return node

    def text(self, path):
        # Bound configuration and package reads before constructing a snapshot.
        physical = path.resolve(strict=False)
        if physical.exists():
            read_bytes(physical, native.MAX_TEXT_BYTES)
        node = self.observe(path)
        if node is None:
            return None
        if node["kind"] != "file":
            raise SkillError(f"Native configuration must be a bounded regular file: {path}")
        try:
            return node_bytes(node).decode("utf-8")
        except UnicodeError as exc:
            raise SkillError(f"Native configuration is not UTF-8: {path}") from exc

    def verify_roots(self):
        preflight = self._preflight_checks < 2
        super().verify_roots()
        for parent, identity in self.routes.items():
            if (preflight or identity is not None) and entry_identity(parent) != identity:
                raise SkillError(f"Native evidence directory route changed since preview: {parent}")
        if preflight:
            for (path, tree), (node, identity) in self.observations.items():
                if entry_identity(path) != identity or snapshot(path, links=tree) != node:
                    raise SkillError(f"Native configuration/discovery evidence changed since preview: {path}")
            for path, expected in self.executables.items():
                if qualification.executable_stamp(path) != expected:
                    raise SkillError(f"Native executable changed since preview: {path}")

    def verify_written(self, written):
        for (path, tree), (node, identity) in self.observations.items():
            if not any(path == change.path or tree and (path.is_relative_to(change.path) or change.path.is_relative_to(path)) for change in self.changes):
                if entry_identity(path) != identity or snapshot(path, links=tree) != node:
                    raise SkillError(f"Retained native evidence changed during apply: {path}")
        for path, expected in self.executables.items():
            if qualification.executable_stamp(path) != expected:
                raise SkillError(f"Native executable changed during apply: {path}")
        for path, (node, identity, links) in written.items():
            if entry_identity(path) != identity or snapshot(path, links=links) != node:
                raise SkillError(f"Native transaction entry changed before commit: {path}")
        if self.resulting is not None:
            catalog.validate(self.ctx, self.resulting)
            validate_config_entries(self.resulting, lambda path: snapshot(path))

    def preview(self):
        return {**super().preview(), "activation": self.details, "runtimeVerification": "not verified"}


def _begin(ctx, instances, environ):
    # Keep the catalog's canonical retained-instance checks and registry guards.
    base, data = catalog._begin(ctx, "Configure native activation", instances, environ=environ)
    plan = ActivationPlan(ctx, base.title, base.instances, environ=base.environ)
    plan.guards = base.guards
    plan.observe(ctx.state / "state.json")
    return plan, data


def _shape(ctx, environment, environ):
    spec = environment.spec
    if (spec.host != "local" or spec.scope.value != ctx.scope or spec.client.value not in qualification.PACKAGES
            or spec.config_root is not None or spec.config_files or spec.skill_roots or spec.policy_store is not None
            or spec.executable is not None or spec.profile not in (None, "default") or environment.profile != "default"
            or spec.mode not in (envs.Mode.UNKNOWN, envs.Mode.TUI)):
        raise SkillError(f"{spec.instance_id}: native activation requires a default local user/project profile; custom roots, overlays, remote/host modes need supported readback")
    if spec.runtime != envs.RuntimeObservation():
        raise SkillError(f"{spec.instance_id}: reported runtime overrides cannot authorize native writes; combined runtime policy readback is required")
    keys = {"codex": ("CODEX_HOME", "CODEX_CONFIG", "CODEX_PROFILE"), "pi": ("PI_CODING_AGENT_DIR", "PI_CONFIG_DIR", "PI_WEBUI_SETTINGS_FILE"),
            "omp": ("PI_CODING_AGENT_DIR", "PI_CONFIG_DIR", "PI_CONFIG_FILES", "OMP_PROFILE", "PI_PROFILE", "PI_WEBUI_SETTINGS_FILE"),
            "claude": ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_SETTINGS", "CLAUDE_CODE_ADDITIONAL_DIRECTORIES"),
            "gemini": ("GEMINI_CLI_HOME", "GEMINI_CLI_SYSTEM_SETTINGS_PATH", "GEMINI_CLI_SYSTEM_DEFAULTS_PATH"),
            "opencode": ("OPENCODE_CONFIG", "OPENCODE_CONFIG_DIR", "OPENCODE_CONFIG_CONTENT")}
    for key in keys[spec.client.value]:
        if environ.get(key):
            raise SkillError(f"{spec.instance_id}: launcher override {key} requires explicit effective-configuration qualification")
    if (ctx.codex != ctx.home / ".codex" and spec.client is envs.Client.CODEX) or (ctx.pi != ctx.home / ".pi/agent" and spec.client is envs.Client.PI):
        raise SkillError("Custom Context client directories require effective-launcher qualification")


def _empty_resource(plan, path, reason):
    node = plan.observe(path, tree=True)
    if node is not None and (node["kind"] != "dir" or node["entries"]):
        raise SkillError(f"{reason}: {path}; resolve this policy/source layer before native activation")


def _policy(plan, environment, contract, logical, *, enabling):
    """Resolve the supported default policy envelope; refuse uninspected layers."""
    ctx, client = plan.ctx, environment.spec.client.value
    config = logical.resolve(strict=False)
    boundaries = (ctx.project,) if ctx.project else (ctx.home, ctx.config)
    if not any(config.is_relative_to(boundary) for boundary in boundaries) or config.is_relative_to(ctx.state):
        raise SkillError("Project/native configuration alias escapes selected scope")
    # Resolve directory aliases through the same captured route as link roots.
    root = catalog.resolve_skill_root(logical.parent, ctx.project or ctx.home)
    catalog._scope_root(ctx, root)
    if root not in plan.roots:
        plan.roots.append(root)
    text = plan.text(logical)
    if config.exists() and config.stat().st_nlink != 1:
        raise SkillError(f"Hard-linked native configuration needs explicit independent provisioning: {logical}")
    settings = [Path(item.path) for item in environment.configuration]
    extras = {"codex": [Path("/etc/codex/config.toml"), Path("/etc/codex/managed_config.toml"), Path("/etc/codex/requirements.toml"), ctx.codex / "requirements.toml"],
              "claude": [Path("/etc/claude-code/managed-settings.json"), ctx.home / ".claude/settings.local.json"],
              "gemini": [Path("/etc/gemini-cli/settings.json"), Path("/etc/gemini-cli/system-defaults.json")],
              "pi": [], "omp": [], "opencode": [ctx.config / "opencode/config.json"]}
    settings.extend(extras[client])
    if client == "claude":
        legacy_text = plan.text(ctx.home / ".claude.json")
        if legacy_text is not None:
            legacy = jsonc.loads(legacy_text)
            if not isinstance(legacy.get("projects", {}), dict):
                raise SkillError("Claude legacy project policy has an unsupported shape")
            policy = ("skillOverrides", "permissions", "allowedTools", "deniedTools", "settings")
            if any(legacy.get(key) for key in policy):
                raise SkillError("Claude legacy policy requires qualified settings precedence")
            project_policy = legacy.get("projects", {}).get(str(ctx.project), {}) if ctx.project else {}
            if not isinstance(project_policy, dict):
                raise SkillError("Claude legacy project policy has an unsupported shape")
            if any(project_policy.get(key) for key in policy):
                raise SkillError("Claude legacy project policy requires qualified settings precedence")
    if client == "omp":
        bases = [ctx.home / ".omp/agent"]
        if ctx.project:
            bases.extend(ancestor / ".omp" for ancestor in ctx.ancestors())
            for folder, filename in ((".claude", "settings.json"), (".claude", "settings.local.json"),
                                     (".codex", "config.toml"), (".gemini", "settings.json"),
                                     (".opencode", "opencode.json"), (".opencode", "opencode.jsonc")):
                settings.append(ctx.project / folder / filename)
        for base in bases:
            legacy = plan.text(base / "settings.json")
            if legacy is not None:
                raise SkillError(f"OMP legacy settings require client migration before native edits: {base / 'settings.json'}")
        if text is None:
            _empty_resource(plan, ctx.home / ".omp/agent/agent.db", "OMP legacy DB settings require client migration before native edits")
    for path in dict.fromkeys(settings):
        if path.resolve(strict=False) == config:
            continue
        inherited = plan.text(path)
        if inherited is not None:
            # An exact inherited deny cannot be erased by a selected-scope allow.
            # A full version-specific merge beyond empty settings is not assumed.
            try:
                parsed = tomllib.loads(inherited) if client == "codex" else jsonc.loads(inherited) if client != "omp" else yaml.safe_load(inherited)
            except (ValueError, SkillError, yaml.YAMLError) as exc:
                raise SkillError(f"Unreadable inherited/native policy layer: {path}") from exc
            if parsed not in ({}, None):
                raise SkillError(f"Inherited/alternate policy requires qualified precedence: {path}")
    if client == "codex":
        data = tomllib.loads(text or "")
        if any(key in data for key in ("profile", "profiles", "plugins")) or set(data.get("skills", {})) - {"config"}:
            raise SkillError("Codex profiles/plugins or additional skill catalogs require qualified precedence")
    elif client == "omp":
        from . import omp_settings
        # The pure editor exposes the complete restricted mapping and list.
        data = omp_settings._parse(text or "").data
        if set(data.get("skills", {})) - {"ignoredSkills"} or any(data.get(k) for k in ("extensions", "enabledProviders", "disabledExtensions", "discovery")):
            raise SkillError("OMP include/source/provider/runtime policy requires host-admitted catalog readback")
    else:
        data = jsonc.loads(text or "{}")
        blocked = {"pi": ("packages", "extensions", "disableAllSkills", "skillPaths"),
                   "claude": ("enabledPlugins", "extraKnownMarketplaces", "permissions", "additionalDirectories", "sandbox"),
                   "gemini": ("extensions", "experimental", "security"),
                   "opencode": ("agent", "agents", "mode", "plugin", "plugins", "skills", "instructions")}[client]
        if any(data.get(key) for key in blocked):
            raise SkillError(f"{client}: additional native permission/agent/plugin/source policy requires qualified precedence")
        if client == "gemini" and set(data.get("skills", {})) - {"disabled"}:
            raise SkillError("Gemini skill include/discovery overrides require qualified precedence")
        if client == "pi" and any(not isinstance(item, str) or not item.startswith("-") or not Path(item[1:]).is_absolute() for item in data.get("skills", [])):
            raise SkillError("Pi include/package/glob filters require native/runtime discovery readback")
    bases = {"codex": [ctx.codex / "plugins"], "claude": [ctx.home / ".claude/plugins"],
             "gemini": [ctx.home / ".gemini/extensions"], "opencode": [ctx.config / "opencode/plugins", ctx.config / "opencode/plugin"],
             "pi": [ctx.pi / "extensions", ctx.pi / "hooks", ctx.pi / "node_modules", ctx.pi / "git", ctx.home / ".pi/webui/settings.json"],
             "omp": [ctx.home / ".omp/agent/extensions", ctx.home / ".omp/agent/hooks", ctx.home / ".omp/agent/packages", ctx.home / ".omp/plugins", ctx.home / ".omp/agent/skills.lock.json", ctx.home / ".pi/webui/settings.json"]}
    if ctx.project:
        folder = {"codex": ".codex", "pi": ".pi", "omp": ".omp", "claude": ".claude", "gemini": ".gemini", "opencode": ".opencode"}[client]
        bases[client].extend([ctx.project / folder / "extensions", ctx.project / folder / "plugins", ctx.project / folder / "node_modules", ctx.project / folder / "hooks", ctx.project / folder / "skills.lock.json"])
    for path in bases[client]:
        _empty_resource(plan, path, f"{client} has an unresolved plugin/extension/runtime policy")
    return config, text


def _sources(plan, environment):
    """Bounded actual root scan retaining every logical loading route and source ID."""
    result = []
    seen, count = set(), 0
    roots = [root.evidence.path for root in environment.roots]
    shared_roots = {root.evidence.path for root in environment.roots
                    if root.kind is envs.RootKind.SHARED}
    if environment.spec.client is envs.Client.GEMINI and environment.executable:
        roots.append(environment.executable.path.resolve(strict=True).parent / "builtin")
    for logical in dict.fromkeys(roots):
        node = plan.observe(logical, tree=True)
        if node is None:
            continue
        physical = logical.resolve(strict=False)
        plan.observe(physical, tree=True)
        def visit(path, depth=0):
            nonlocal count
            count += 1
            if count > 4096 or depth > 16:
                raise SkillError("Native discovery exceeds bounded source inventory")
            real = path.resolve(strict=True)
            if real in seen:
                return
            # Keep logical aliases even when their contents were already scanned.
            if path.is_dir() and (path / "SKILL.md").is_file():
                source = inspect_source(path)
                catalog.manager._guard_source(plan, source)
                catalog._guard_source_route(plan, path / "SKILL.md")
                result.append({"name": source.name, "canonical": str(source.directory), "kind": "directory", "path": str(path / "SKILL.md"), "physical": str(source.file.resolve(strict=True))})
                return
            if path.is_file():
                # Pi's package manager uses different Markdown admission rules
                # for native roots and shared .agents roots.
                pi_markdown = depth > 1 if logical in shared_roots else depth == 1
                standalone = (environment.spec.client is envs.Client.PI and pi_markdown
                              or environment.spec.client is envs.Client.OMP)
                if path.suffix == ".md" and standalone:
                    source = inspect_source(path)
                    catalog.manager._guard_source(plan, source)
                    result.append({"name": source.name, "canonical": str(source.file.resolve(strict=True)), "kind": "standalone", "path": str(path), "physical": str(source.file.resolve(strict=True))})
                return
            if not path.is_dir():
                raise SkillError(f"Unresolved native discovery route: {path}")
            seen.add(real)
            for child in sorted(path.iterdir()):
                if child.name not in (".git", "__pycache__"):
                    visit(child, depth + 1)
        seen.clear()
        visit(logical)
    return result


def _matches(source, record):
    if source["canonical"] == record["canonical"] and source["kind"] == record["kind"]:
        return True
    return bool(record["adapter"] and source["canonical"] == record["adapter"]["path"])


def _selector_list(contract, record, routes):
    if contract.client in ("codex", "pi"):
        values = {route[key] for route in routes for key in ("path", "physical")}
        if not values:
            values.add(record["path"])
        return [native.Selector("path", value) for value in sorted(values)]
    return [native.Selector("name", record["name"])]


def _external_policy(contract, text, selectors, profile, *, enabling):
    candidate = native.plan_edit(contract, text, selectors, enabled=True, profile=profile)
    policy = candidate.local_policy
    if contract.client == "codex":
        targets = {selector.value for selector in selectors}
        if any(entry.get("name") is not None or entry.get("path") in targets for entry in policy["ordered_entries"]):
            if enabling or any(entry.get("name") is not None or entry.get("enabled") is not False for entry in policy["ordered_entries"]):
                raise SkillError("Codex external name/path policy must remain effective; resolve overlapping selectors explicitly")
    elif contract.client == "opencode-v1":
        if policy.get("agent_overrides_present") or any(key not in {s.value for s in selectors} for key in policy["entries"]):
            # Pattern order and agent overrides are not guessed.
            if any(any(char in key for char in "*?[]{}") for key in policy["entries"]) or policy.get("agent_overrides_present"):
                raise SkillError("OpenCode wildcard/agent policy needs qualified precedence")
    elif contract.client == "pi":
        if any(any(char in value for char in "*?[]{}!+") for value in policy["entries"]):
            raise SkillError("Pi glob/include exclusions require qualified native match evaluation")
        if enabling:
            paths = [Path(selector.value) for selector in selectors]
            if any(any(path == Path(value[1:]) or path.is_relative_to(Path(value[1:])) for path in paths) for value in policy["entries"]):
                raise SkillError("External Pi native exclusion remains effective")
    elif contract.client == "omp":
        if any(any(char in value for char in "*?[]{}!\\") for value in policy["entries"]):
            raise SkillError("OMP external glob exclusions require qualified native match evaluation")
    if enabling and any(impact["remaining_unmanaged_exclusion"] for impact in candidate.impacts):
        raise SkillError("External native exclusion remains effective; manager enable cannot remove it")
    return candidate


def validate_config_entries(data, node_for):
    """Check every retained entry against resulting planned config, without release."""
    groups = {}
    for record in data["restrictions"]:
        groups.setdefault((record["config"], record["profile"]), []).append(record)
    for (path, profile), records in groups.items():
        node = node_for(Path(path))
        if node is not None and node["kind"] != "file":
            raise SkillError(f"Native ownership configuration is no longer a file: {path}")
        text = node_bytes(node).decode("utf-8") if node else None
        first = records[0]["entry"]
        contract = native.VersionContract(first["client"], first["version"], first["format_id"], "Retained native entry consistency")
        entries = [record["entry"] for record in records]
        native.validate_records(contract, profile, entries)
        for record in records:
            selector = native.Selector(**record["entry"]["selector"])
            native.plan_edit(contract, text, [selector], enabled=False, profile=profile, records=entries)


def guard_off_attachment(plan, data, source_id, environment_id, root):
    """Retain native off only when unchanged path exclusions cover the loading route."""
    binding = data["bindings"].get(catalog._binding_id(source_id, environment_id))
    if not binding or binding["intent"] != "off":
        return
    pair = source_id, environment_id
    records = [record for record in data["restrictions"]
               if any((cell["source_id"], cell["environment_id"]) == pair for cell in record["cells"])]
    paths = [record for record in records if record["entry"]["selector"]["kind"] == "path"]
    if not paths:
        return
    for record in records:
        path = Path(record["config"])
        for cell in record["cells"]:
            logical = Path(cell["logical_config"])
            if logical.resolve(strict=False) != path:
                raise SkillError("Recorded native configuration route changed; restore it before attachment")
            catalog._guard_source_route(plan, logical)
            config_root = catalog.resolve_skill_root(logical.parent, plan.ctx.project or plan.ctx.home)
            catalog._scope_root(plan.ctx, config_root)
            config_root.verify()
            if config_root not in plan.roots:
                plan.roots.append(config_root)
        read_bytes(path, native.MAX_TEXT_BYTES)
        catalog._guard_entry(plan, path)
    validate_config_entries({"restrictions": records}, lambda path: snapshot(path))
    # Pi compares the discovered logical filename exactly, without realpath.
    # Other path-selector clients conservatively require both root identities.
    source = data["sources"][source_id]
    name = source["name"]
    pi = paths[0]["entry"]["client"] == "pi"
    bases = (root.logical,) if pi else (root.logical, root.physical)
    relative = Path(name) / "SKILL.md"
    if pi and source["kind"] == "standalone" and Path(source["canonical"]).parent == root.physical:
        relative = Path(source["canonical"]).name
    required = {str(base / relative) for base in bases}
    covered = {record["entry"]["selector"]["value"] for record in paths}
    if not required <= covered:
        raise SkillError(f"{environment_id}/{name}: native off does not cover the resulting logical loading path; "
                         "use native activation on to attach and release exclusions, or qualify off with this route already present")


def _remove_owners(plan, data, pairs, working):
    retained = []
    for record in data["restrictions"]:
        removed = [cell for cell in record["cells"] if (cell["source_id"], cell["environment_id"]) in pairs]
        if not removed:
            retained.append(record)
            continue
        remaining = [cell for cell in record["cells"] if cell not in removed]
        if remaining:
            if record["entry"]["owned"]:
                raise SkillError("Native selector/config is shared with an unselected off cell; select the complete affected set")
            retained.append({**record, "cells": remaining})
            continue
        path = Path(record["config"])
        for cell in removed:
            logical = Path(cell["logical_config"])
            if logical.resolve(strict=False) != path:
                raise SkillError("Recorded native configuration route changed; restore the recorded alias before release")
            plan.text(logical)
        if plan.ctx.project and not path.is_relative_to(plan.ctx.project):
            raise SkillError("Project native release cannot write user settings")
        text = working.setdefault(path, plan.text(path))
        entry = record["entry"]
        contract = native.VersionContract(entry["client"], entry["version"], entry["format_id"], "Release unchanged recorded native ownership")
        edit = native.plan_edit(contract, text, [native.Selector(**entry["selector"])], enabled=True, profile=record["profile"], records=[entry])
        working[path] = edit.text
    data["restrictions"] = retained


def activate(ctx, source_ids, environment_ids, intent, *, selection="subset", cells=None,
             instances=(), environ=None, inspections=(), clock=None):
    """Plan explicit cells, or an exact configured-local all/only snapshot."""
    if intent not in ("on", "off", "inherit") or selection not in ("subset", "all-configured", "only"):
        raise SkillError("Native activation requires on/off/inherit and subset/all-configured/only")
    plan, data = _begin(ctx, instances, environ)
    sources = catalog._selection(data, source_ids)
    configured = {item.spec.instance_id: item for item in plan.registry.configured_local}
    if cells is not None:
        if environment_ids:
            raise SkillError("Explicit cells cannot be combined with environmentIds; each cell names its environment")
        if selection != "subset" or not isinstance(cells, list) or not 1 <= len(cells) <= MAX_CELLS:
            raise SkillError("Explicit cells require a bounded subset selection")
        requested = {}
        for cell in cells:
            if not isinstance(cell, dict) or set(cell) != {"sourceId", "environmentId", "intent"} or not isinstance(cell["environmentId"], str) or cell["sourceId"] not in sources or cell["intent"] not in ("on", "off", "inherit"):
                raise SkillError("Invalid explicit native cell")
            pair = cell["sourceId"], cell["environmentId"]
            if pair in requested:
                raise SkillError("Duplicate explicit native cell")
            requested[pair] = cell["intent"]
    else:
        if selection == "all-configured":
            if environment_ids and set(environment_ids) != set(configured):
                explicit = {(source_id, environment_id): intent for source_id in sources for environment_id in environment_ids}
                raise ActivationBlocked(explicit, {value: "Explicit all-configured membership differs from current configured local snapshot; omit environmentIds to capture the current set" for value in environment_ids}, configured, selection)
            environment_ids = list(configured)
        catalog._environment_selection(environment_ids)
        selected = set(environment_ids)
        if selection == "only" and intent != "on":
            raise SkillError("Only requires on intent and an explicit configured-local subset")
        requested = {(source_id, environment_id): ("off" if selection == "only" and environment_id not in selected else intent)
                     for source_id in sources for environment_id in (dict.fromkeys([*environment_ids, *configured]) if selection == "only" else dict.fromkeys(environment_ids))}
    if not requested or len(requested) > MAX_CELLS:
        raise SkillError("Select between 1 and 4096 native cells")
    selected_environments = {pair[1] for pair in requested}
    if not selected_environments <= set(configured):
        raise ActivationBlocked(requested, {key: "No configured local environment; manual/cloud/unavailable explanations remain in inventory" for key in selected_environments - set(configured)}, configured, selection)
    plan.details = {"selection": selection, "configuredLocalSnapshot": sorted(configured),
                    "environmentFingerprint": plan.registry.fingerprint, "cells": [],
                    "otherEnvironments": [{"environmentId": item.spec.instance_id, "availability": item.availability.value,
                                           "reasons": list(item.membership_reasons)} for item in plan.registry.environments if item.spec.instance_id not in selected_environments],
                    "freshness": "fresh session or documented native reload required", "runtimeVerification": "not verified"}
    with _batch_failure(requested, configured, selection):
        # Releasing an owned entry is maintenance, so it also works after executable
        # or source disappearance. New on/off requests still need full qualification.
        working, qualified, scans = {}, {}, {}
        launch_env = dict(os.environ if environ is None else environ)
        blocked = {}
        for environment_id in sorted(selected_environments):
            actions = {value for pair, value in requested.items() if pair[1] == environment_id}
            if actions == {"inherit"}:
                continue
            environment = configured[environment_id]
            try:
                _shape(ctx, environment, launch_env)
                kwargs = {"clock": clock} if clock is not None else {}
                contract, executable, stamp, payloads = qualification.qualify(environment, plan.text, inspections, **kwargs)
                plan.executables[executable] = stamp
                plan.executables.update(payloads)
                for resource in (executable, *payloads):
                    catalog._guard_source_route(plan, resource)
                logical = _effective_config(plan, environment)
                path, text = _policy(plan, environment, contract, logical, enabling="on" in actions)
                if any(Path(policy["path"]).resolve(strict=False) == path for policy in data["legacy_policies"]):
                    raise SkillError("Restore legacy whole-file restrictions before native activation in this config; ownership cannot overlap")
                profile = profile_id(ctx, path, contract.client, contract.format_id)
                qualified[environment_id] = contract, logical, path, profile
                working.setdefault(path, text)
                scans[environment_id] = _sources(plan, environment)
            except (SkillError, OSError, ValueError, TypeError) as exc:
                blocked[environment_id] = str(exc)
        if blocked:
            raise ActivationBlocked(requested, blocked, configured, selection)
        # One config cannot represent contrary independent requests for a selector.
        selectors_by_cell, attachments = {}, {}
        for pair, action in requested.items():
            if action == "inherit":
                continue
            source_id, environment_id = pair
            contract, logical, path, profile = qualified[environment_id]
            record = data["sources"][source_id]
            routes = [route for route in scans[environment_id] if _matches(route, record)]
            if action == "off" and ctx.project and contract.client == "pi":
                user_roots = (ctx.pi / "skills", ctx.home / ".agents/skills")
                if any(any(Path(route["path"]).is_relative_to(root) for root in user_roots) for route in routes):
                    raise SkillError("Pi project exclusions do not govern inherited user resources; "
                                     "configure off in user scope or remove the inherited loading route explicitly")
            if action == "on":
                source = catalog._inspect(plan, record)
                source_policy, _ = metadata(read_bytes(source.file.resolve(strict=True), native.MAX_TEXT_BYTES).decode("utf-8"))
                if any(str(source_policy.get(key, "")).lower() == value for key, value in
                       (("disable-model-invocation", "true"), ("hide", "true"), ("enabled", "false"), ("user-invocable", "false"))):
                    raise SkillError("Source frontmatter restricts native advertisement/invocation; enable preserves this external preference")
                for parent in list(source.file.parents)[:8]:
                    for manifest in (parent / ".claude-plugin/plugin.json", parent / ".codex-plugin/plugin.json", parent / "plugin.json"):
                        if plan.text(manifest) is not None:
                            raise SkillError("Plugin-origin source requires its qualified plugin lifecycle; native file sharing cannot establish activation")
                attachments[pair] = source
                root = catalog._candidate(plan, environment_id)
                for base in {root.logical, root.physical}:
                    routes.append({"path": str(base / record["name"] / "SKILL.md"), "physical": str(source.file.resolve(strict=True))})
            selectors = _selector_list(contract, record, routes)
            selectors_by_cell[pair] = selectors
            if contract.client not in ("codex", "pi"):
                for binding in data["bindings"].values():
                    other = binding["source_id"], binding["environment_id"]
                    if (binding["environment_id"] == environment_id and binding["source_id"] != source_id
                            and data["sources"][binding["source_id"]]["name"] == record["name"]
                            and action == "off" and binding["intent"] == "on" and requested.get(other) != "off"):
                        raise SkillError(f"{environment_id}/{record['name']}: native name selector conflicts with unselected saved on intent for {other[0]}")
                for route in scans[environment_id]:
                    if route["name"] != record["name"] or _matches(route, record):
                        continue
                    affected = next((key for key, value in data["sources"].items() if _matches(route, value)), None)
                    if affected is None or requested.get((affected, environment_id)) != action:
                        raise SkillError(f"{environment_id}/{record['name']}: native name selector affects an unselected distinct source {affected or route['path']} at {route['path']}; select the complete affected set")
            else:
                # Path exclusions do not resolve the loader's same-name winner.
                if any(route["name"] == record["name"] and not _matches(route, record) for route in scans[environment_id]):
                    raise SkillError(f"{environment_id}/{record['name']}: same-name source precedence is unresolved")
        impacts = {}
        for pair, selectors in selectors_by_cell.items():
            contract, logical, path, profile = qualified[pair[1]]
            for selector in selectors:
                identity = str(path), selector.kind, selector.value
                if identity in impacts and impacts[identity] != requested[pair]:
                    raise SkillError("Shared native configuration cannot represent contradictory independent cell states")
                impacts[identity] = requested[pair]
            # Known aliases reading this same config cannot silently acquire intent.
            for other_id, other in configured.items():
                if other_id == pair[1] or other.spec.client != configured[pair[1]].spec.client:
                    continue
                try:
                    candidates = config_candidates(ctx, other.spec)
                    other_path = next((candidate for candidate in candidates if candidate.exists()), candidates[0]).resolve(strict=False)
                except SkillError:
                    continue
                if other_path == path and requested.get((pair[0], other_id)) != requested[pair]:
                    raise SkillError(f"Shared native configuration also controls {other_id}; explicitly select coupled consumers")
        releases = {pair for pair, action in requested.items() if action in ("on", "inherit")}
        _remove_owners(plan, data, releases, working)
        for pair, action in requested.items():
            source_id, environment_id = pair
            if action == "inherit":
                catalog._detach_selected(plan, data, [source_id], [environment_id])
                continue
            contract, logical, path, profile = qualified[environment_id]
            selectors = selectors_by_cell[pair]
            retained = [record for record in data["restrictions"] if record["config"] == str(path)]
            entries = [record["entry"] for record in retained]
            native.validate_records(contract, profile, entries)
            text = working[path]
            # Check external policy after releasing only our selected owned entries.
            _external_policy(contract, text, selectors, profile, enabling=action == "on")
            edit = native.plan_edit(contract, text, selectors, enabled=action == "on", profile=profile, records=entries)
            working[path] = edit.text
            if action == "off":
                for selector in selectors:
                    entry = next(value for value in edit.records if value["selector"] == {"kind": selector.kind, "value": selector.value})
                    owner = next((value for value in retained if value["entry"]["selector"] == entry["selector"]), None)
                    cell = {"source_id": source_id, "environment_id": environment_id, "logical_config": str(logical), "source_identity": source_identity(source_id, data["sources"][source_id])}
                    if owner:
                        if cell not in owner["cells"]:
                            owner["cells"].append(cell)
                    else:
                        owner = {"revision": 1, "scope": ctx.scope, "config": str(path), "profile": profile, "cells": [cell], "entry": entry}
                        data["restrictions"].append(owner)
                        retained.append(owner)
            binding_id = catalog._binding_id(*pair)
            if binding_id not in data["bindings"]:
                root = catalog._candidate(plan, environment_id)
                data["bindings"][binding_id] = {"source_id": source_id, "environment_id": environment_id, "scope": ctx.scope,
                    "intent": action, "deployment_id": None, "exposure": "detached", "root": catalog._root_dict(root)}
            data["bindings"][binding_id].update(intent=action, activation="native")
            if action == "on":
                # Attachment sees the resulting intent only after qualified release
                # and external-policy validation, without a caller bypass flag.
                catalog._attach_one(plan, data, source_id, data["sources"][source_id], attachments[pair], environment_id)
        for path, text in working.items():
            before = plan.observe(path)
            after = file_node(text.encode("utf-8"), before["mode"] if before else 0o600) if text is not None else None
            plan.add(path, after, "configure individually owned native exclusions")
        for pair, action in requested.items():
            binding = data["bindings"].get(catalog._binding_id(*pair))
            item = {"sourceId": pair[0], "environmentId": pair[1], "savedIntent": action,
                    "configuredState": action if action != "inherit" else "unmanaged", "configured": True,
                    "runtimeVerification": "not verified", "freshness": "refresh-pending", "reasons": [],
                    "exposure": binding["exposure"] if binding else "detached", "nativeSelectors": [],
                    "observedExposure": [route for route in scans.get(pair[1], []) if _matches(route, data["sources"][pair[0]])],
                    "affectedReaders": sorted({cell["environment_id"] for record in data["restrictions"] if any(cell["source_id"] == pair[0] and cell["environment_id"] == pair[1] for cell in record["cells"]) for cell in record["cells"]} or {pair[1]}),
                    "affectedScope": ctx.scope}
            if pair in selectors_by_cell:
                contract, logical, path, profile = qualified[pair[1]]
                item.update(configPath=str(path), logicalConfig=str(logical), version=contract.version,
                            nativeSelectors=[{"kind": value.kind, "value": value.value} for value in selectors_by_cell[pair]])
            else:
                item["reasons"].append("Scope-owned restrictions and link bindings released; external discovery and policy remain unmanaged")
            plan.details["cells"].append(item)
        plan.warnings.append("Native settings are configured for the inspected default profile. Existing sessions need a fresh session or documented reload. Arbitrary file access is not blocked; runtime enforcement is not verified.")
        for pair, action in requested.items():
            if action == "on":
                root = catalog._candidate(plan, pair[1])
                readers = plan.registry.readers_for(root.physical / data["sources"][pair[0]]["name"])
                incidental = sorted(set(readers) - {value[1] for value in requested if value[0] == pair[0]})
                if incidental:
                    plan.warnings.append(f"{pair[0]}: incidental candidate exposure in {', '.join(incidental)}; their saved intent is unchanged")
        catalog.validate(ctx, data)
        validate_config_entries(data, lambda path: next((change.after for change in plan.changes if change.path == path), snapshot(path)))
        plan.resulting = data
        return catalog._finish(plan, data)


def inventory(ctx, data, registry):
    """Saved/configured observations only; never run a client or infer runtime on."""
    cells = []
    for binding in data["bindings"].values():
        pair = binding["source_id"], binding["environment_id"]
        records = [record for record in data["restrictions"] if any((cell["source_id"], cell["environment_id"]) == pair for cell in record["cells"])]
        reasons, consistent = [], True
        try:
            validate_config_entries({"restrictions": records}, lambda path: snapshot(path))
            for record in records:
                for cell in record["cells"]:
                    if Path(cell["logical_config"]).resolve(strict=False) != Path(record["config"]):
                        raise SkillError("Recorded native configuration alias changed")
        except (SkillError, OSError, ValueError, UnicodeError) as exc:
            consistent = False
            reasons.append(str(exc))
        native_intent = binding.get("activation") == "native"
        saved_enable = native_intent and binding["intent"] == "on"
        if not native_intent:
            reasons.append("Link-maintenance intent does not configure or verify runtime activation")
        if not records and binding["intent"] == "on" and native_intent:
            reasons.append("Saved enable request; effective policy must be requalified at preview")
        cells.append({"sourceId": pair[0], "environmentId": pair[1], "savedIntent": binding["intent"],
                      "configured": consistent and native_intent and not saved_enable, "configuredState": "saved-enable" if saved_enable else binding["intent"] if consistent and native_intent else "drift" if not consistent else "unqualified",
                      "ownership": "owned" if any(record["entry"]["owned"] for record in records) else "external" if records else "none",
                      "runtimeVerification": "not verified", "freshness": "refresh-pending" if native_intent else "not-inspected",
                      "reasons": reasons, "nativeSelectors": [record["entry"]["selector"] for record in records],
                      "configPaths": sorted({record["config"] for record in records})})
    return {"operation": "native-activation", "inspectionAction": "inspect-native", "maxCells": MAX_CELLS,
            "cells": cells, "runtimeVerification": "not verified",
            "qualification": [{"environmentId": item.spec.instance_id, "state": "preview-required" if item.spec.client.value in qualification.PACKAGES else "unsupported",
                               "reason": "Preview independently verifies installed release, default configuration and all supported policy layers" if item.spec.client.value in qualification.PACKAGES else "No inspected native exclusion adapter"}
                              for item in registry.environments]}
