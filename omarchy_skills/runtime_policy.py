"""Qualified whole-profile saved defaults, separate from native cell intent.

Only the installed utility writes defaults. Qualification is read-only and binds
future default TUI launches; it cannot establish what a running session loaded.
"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import re
import shutil
import stat

from . import activation, catalog, environments as envs, native_qualification, runtime_transactions as tx, storage
from .common import SkillError, digest, node_bytes, read_bytes, snapshot
from .runtime_profiles import MAX_BYTES, Profile, RuntimeBridge

EXTENSION = "@firstpick/pi-extension-setup-skills"
UTILITY = "@firstpick/pi-utils"
OMP_ADMISSION_REASON = "OMP new names require supported host-admitted catalog readback; filesystem presence does not establish native names or namespaces"
UNKNOWN = {"savedDefaultOnly": True, "effective": "unknown", "activeSession": "unknown",
           "sessionPins": "unknown", "adoption": "unknown", "refreshPending": True}
OVERRIDES = ("PI_CODING_AGENT_DIR", "PI_CONFIG_DIR", "PI_CONFIG_FILES", "OMP_PROFILE", "PI_PROFILE",
             "PI_WEBUI_SETTINGS_FILE", "NODE_OPTIONS", "NODE_PATH", "T3_PI_RESOURCE_PROFILES")


class ProfileBlocked(SkillError):
    def __init__(self, reason, details=None):
        super().__init__("Saved runtime profile blocked: " + str(reason))
        self.details = {**UNKNOWN, **(details or {}), "ready": False, "reasons": [str(reason)]}


def profile(value):
    if not isinstance(value, dict):
        raise ProfileBlocked("Choose a whole global or exact provider/model profile")
    if value == {"scope": "global"}:
        return Profile("global")
    if set(value) == {"scope", "provider", "modelId"} and value["scope"] == "model":
        for key, limit in (("provider", 160), ("modelId", 512)):
            text = value[key]
            if not isinstance(text, str) or not 0 < len(text) <= limit or text != text.strip() or any(ord(c) < 32 for c in text):
                raise ProfileBlocked("Exact provider and model ID must be canonical nonempty strings")
        return Profile("model", value["provider"], value["modelId"])
    raise ProfileBlocked("Only whole global or exact provider/model saved profiles are supported")


def public_profile(value):
    return {"scope": "global"} if value.scope == "global" else {"scope": "model", "provider": value.provider, "modelId": value.model_id}


def _json(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ProfileBlocked("Duplicate settings/package keys need repair through the upstream selector")
            result[key] = value
        return result
    result = json.loads(raw, object_pairs_hook=pairs, parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite JSON")))
    if not isinstance(result, dict):
        raise ProfileBlocked("Settings/package metadata must be an object")
    return result


def _registry_view(registry, store):
    """Allow only atomic changes of the selected default store's file metadata.

    All other registry evidence, store route, type, device and mode stay guarded.
    Utility/engine separately guard the store's route and selected field.
    """
    value = registry.as_dict()
    def visit(item):
        if isinstance(item, dict):
            if item.get("path") == str(store) and set(item) == {"path", "physical", "kind", "identity", "digest", "route", "error"}:
                identity = item["identity"]
                item["identity"] = [identity[0], identity[2]] if identity else []
                item["digest"] = None
            for child in item.values():
                visit(child)
        elif isinstance(item, list):
            for child in item:
                visit(child)
    visit(value)
    return value


class ProfilePlan(storage.Plan):
    """Continuous qualification guards; never the CatalogPlan preflight counter."""
    def __init__(self, ctx, instances, environ):
        super().__init__(ctx, title="Save whole runtime profile")
        self.instances = instances
        self.environ = dict(environ)
        self.evidence = {}
        self.bytes = 0
        self.binary_stamps = {}
        self.registry = envs.detect(ctx, instances=instances, environ=self.environ)
        self.store = ctx.home / ".pi/webui/settings.json"
        self.registry_view = _registry_view(self.registry, self.store)
        self.details = {}

    def observe(self, logical, *, tree=False, limit=MAX_BYTES):
        logical = Path(logical)
        if not logical.is_absolute() or ".." in logical.parts:
            raise ProfileBlocked("Qualification requires absolute normalized installed paths")
        physical = logical.resolve(strict=False)
        route = []
        for path in (*reversed(logical.parents), logical, *reversed(physical.parents), physical):
            try:
                info = path.lstat()
            except FileNotFoundError:
                continue
            if info.st_uid not in (0, os.getuid()) or not stat.S_ISLNK(info.st_mode) and info.st_mode & 0o022:
                raise ProfileBlocked(f"Untrusted installed/configuration route: {path}")
            route.append((str(path), info.st_dev, info.st_ino, info.st_uid, info.st_mode, os.readlink(path) if stat.S_ISLNK(info.st_mode) else None))
        if physical.is_file():
            read_bytes(physical, limit)
        node = snapshot(physical, links=tree)
        value = (node, route)
        key = (logical, tree, limit)
        if key in self.evidence and self.evidence[key] != value:
            raise ProfileBlocked(f"Qualification changed during inspection: {logical}")
        if key not in self.evidence:
            self.bytes += len(json.dumps(node))
            if len(self.evidence) >= 8192 or self.bytes > 32 * 1024 * 1024:
                raise ProfileBlocked("Qualification exceeds the bounded local evidence inventory")
            self.evidence[key] = value
        return node

    def text(self, path):
        node = self.observe(path)
        if node is None:
            return None
        if node["kind"] != "file":
            raise ProfileBlocked(f"Expected installed/configuration file: {path}")
        return node_bytes(node).decode("utf-8")

    def binary(self, path):
        stamp = native_qualification.executable_stamp(path)
        # Capture trusted directory/symlink routes without serializing binaries
        # into the bounded configuration/source observation collection.
        physical = Path(stamp[0])
        for parent in (path.parent, physical.parent):
            for ancestor in (*reversed(parent.parents), parent):
                info = ancestor.stat()
                if info.st_uid not in (0, os.getuid()) or info.st_mode & 0o022:
                    raise ProfileBlocked("Untrusted installed executable route")
        if path in self.binary_stamps and self.binary_stamps[path] != stamp:
            raise ProfileBlocked("Installed executable changed since preview")
        self.binary_stamps[path] = stamp

    def verify_roots(self):
        # Rebuild with the current process environment, so changed launch inputs
        # cannot be hidden by the retained snapshot used to plan the operation.
        observed = envs.detect(self.ctx, instances=self.instances, environ=dict(os.environ))
        if _registry_view(observed, self.store) != self.registry_view:
            raise ProfileBlocked("Installed client, source root, consumer or launcher registry changed; inspect and preview again")
        if any(os.environ.get(key) != self.environ.get(key) for key in OVERRIDES):
            raise ProfileBlocked("Launcher overrides changed; inspect and preview again")
        old = list(self.evidence.items())
        for (path, tree, limit), expected in old:
            if self.observe(path, tree=tree, limit=limit) != expected[0]:
                raise ProfileBlocked(f"Qualification changed since preview: {path}")
        for path in self.binary_stamps:
            self.binary(path)

    def verify_written(self, written):
        self.verify_roots()

    def preview(self):
        return {**super().preview(), "runtimeProfile": copy.deepcopy(self.details),
                "externalChange": True, "requiresApproval": True, "ready": True}


def _instances(ctx):
    if catalog.schema(ctx) != 2:
        raise ProfileBlocked("Initialize or migrate the source catalog explicitly before editing runtime profiles")
    node, data = catalog.read(ctx)
    return node, data, tuple(catalog.spec_from_dict(value) for value in data["instances"].values())


def _shape(ctx, environment, environ):
    spec = environment.spec
    if ctx.project is not None or ctx.pi != ctx.home / ".pi/agent":
        raise ProfileBlocked("Saved runtime defaults support only the default local user scope")
    if (spec.client not in (envs.Client.PI, envs.Client.OMP) or spec.host != "local" or spec.scope is not envs.Scope.USER
            or spec.mode not in (envs.Mode.UNKNOWN, envs.Mode.TUI) or spec.profile not in (None, "default")
            or environment.profile != "default" or any((spec.config_root, spec.skill_roots, spec.config_files, spec.executable, spec.policy_store))
            or spec.runtime != envs.RuntimeObservation()):
        raise ProfileBlocked(f"{spec.instance_id}: only independently qualified default Pi/OMP future TUI launches are supported; reported runtime flags, T3/RPC/ACP/print/JSON, custom launchers and stores cannot authorize edits")
    for key in OVERRIDES:
        if environ.get(key):
            raise ProfileBlocked(f"Launcher override {key} requires supported effective-configuration qualification")


def _package_root(plan, environment):
    contract, binary, _, _ = native_qualification.qualify(environment, plan.text)
    physical = binary.resolve(strict=True)
    plan.binary(binary)
    # Supported package/bin correspondence is required even for compiled clients.
    for root in list(physical.parents)[:5]:
        raw = plan.text(root / "package.json")
        if raw and _json(raw).get("name") == native_qualification.PACKAGES[environment.spec.client.value][0]:
            first = read_bytes(physical, 128 * 1024 * 1024).split(b"\n", 1)[0]
            if first not in (b"#!/usr/bin/env node", b"#!/usr/bin/node", b"#!/usr/bin/env bun"):
                raise ProfileBlocked("Custom client launchers and opaque binaries need supported installed package/launch correspondence")
            return root, contract
    raise ProfileBlocked("Installed client package/bin correspondence is unavailable")


def _resolve_package(plan, source, agent):
    if source in ("npm:" + EXTENSION, "npm:" + EXTENSION + "@0.3.1"):
        root = agent / "npm/node_modules" / EXTENSION
    elif isinstance(source, str) and Path(source).is_absolute() and ".." not in Path(source).parts:
        root = Path(source)
    else:
        raise ProfileBlocked("Only the setup-skills package in the client's managed npm layout or an explicitly configured absolute local installation is qualified")
    raw = plan.text(root / "package.json")
    if raw is None:
        raise ProfileBlocked("Configured setup-skills installation is missing; install it through the upstream client")
    manifest = _json(raw)
    if manifest.get("name") != EXTENSION or manifest.get("version") != "0.3.1":
        raise ProfileBlocked("Installed setup-skills 0.3.1 package correspondence is required")
    return root, manifest


def _utility(plan, extension):
    physical = extension.resolve(strict=True)
    for parent in (physical, *physical.parents):
        if parent.name == "node_modules":
            continue
        root = parent / "node_modules" / UTILITY
        raw = plan.text(root / "package.json")
        if raw is None:
            continue
        manifest = _json(raw)
        if (manifest.get("name"), manifest.get("version"), manifest.get("exports", {}).get("./resource-management")) != (UTILITY, "0.3.3", "./src/resource-management.mjs"):
            raise ProfileBlocked("Installed pi-utils must be exactly 0.3.3 with the supported resource-management export")
        plan.text(root / "src/resource-management.mjs")
        return root.resolve(strict=True)
    raise ProfileBlocked("No physically installed pi-utils 0.3.3 resolves from the configured setup-skills package")


def _empty(plan, path, label):
    node = plan.observe(path, tree=True)
    if node is not None and (node["kind"] != "dir" or node["entries"]):
        raise ProfileBlocked(f"{label}: {path}")


def _client(plan, environment):
    client = environment.spec.client.value
    _shape(plan.ctx, environment, plan.environ)
    root, contract = _package_root(plan, environment)
    agent = plan.ctx.pi if client == "pi" else plan.ctx.home / ".omp/agent"
    if client == "pi":
        raw = plan.text(agent / "settings.json")
        settings = _json(raw or "{}")
    else:
        raw = plan.text(agent / "config.yml")
        if plan.text(agent / "config.yaml") is not None or plan.text(agent / "settings.json") is not None:
            raise ProfileBlocked("OMP alternate/legacy configuration requires supported precedence qualification")
        from . import omp_settings
        settings = omp_settings._parse(raw or "").data
        if any(settings.get(key) for key in ("enabledProviders", "disabledExtensions", "discovery")):
            raise ProfileBlocked("OMP native provider filters/namespaces require host-admitted catalog readback")
        if set(settings.get("skills", {})) - {"ignoredSkills"}:
            raise ProfileBlocked("OMP skill roots/provider overrides require host-admitted catalog readback")
        if raw is None:
            _empty(plan, agent / "agent.db", "OMP legacy database needs upstream migration")
    if any(settings.get(key) for key in ("disableAllSkills", "noSkills", "skillPaths", "disableAllExtensions", "disabledExtensions")):
        raise ProfileBlocked("Native --no-skills or additional source layers must remain effective")
    packages = settings.get("packages", [])
    extensions = settings.get("extensions", [])
    if not isinstance(packages, list) or not isinstance(extensions, list):
        raise ProfileBlocked("Configured package/extension list has unsupported shape")
    configured = []
    for package in packages:
        if isinstance(package, dict):
            if set(package) - {"source", "extensions", "skills", "prompts", "agents"}:
                raise ProfileBlocked("Package policy contains unsupported filters")
            source = package.get("source")
        else:
            source = package
        extension, manifest = _resolve_package(plan, source, agent)
        entry = "./index.ts" if client == "pi" else "./omp.ts"
        if manifest.get(client, {}).get("extensions") != [entry]:
            raise ProfileBlocked("Installed setup-skills client export mapping is unsupported")
        if isinstance(package, dict) and "extensions" in package and package["extensions"] != [entry]:
            raise ProfileBlocked("Native package extension filters do not establish setup-skills loading")
        if manifest.get(client, {}).get("skills"):
            raise ProfileBlocked("Setup-skills package unexpectedly contributes native skills")
        _empty(plan, extension / "skills", "Package skill sources require supported native discovery")
        configured.append(extension)
    for entry in extensions:
        if not isinstance(entry, str) or not Path(entry).is_absolute():
            raise ProfileBlocked("Additional/custom extension routes require supported qualification")
        path = Path(entry)
        wanted = "index.ts" if client == "pi" else "omp.ts"
        if path.name != wanted:
            raise ProfileBlocked("Only the configured setup-skills client entry is qualified")
        extension, manifest = _resolve_package(plan, str(path.parent), agent)
        if manifest.get(client, {}).get("extensions") != ["./" + wanted]:
            raise ProfileBlocked("Setup-skills extension entry differs from the installed client export")
        configured.append(extension)
    if len(configured) != 1:
        raise ProfileBlocked(f"{client}: configure exactly one setup-skills 0.3.1 through the upstream selector; installed files alone do not establish future loading")
    extension = configured[0]
    for name in (("index.ts",) if client == "pi" else ("omp.ts", "omp-skills.ts")):
        if plan.text(extension / name) is None:
            raise ProfileBlocked("Configured setup-skills code is missing")
    for folder in ("extensions", "hooks"):
        _empty(plan, agent / folder, "Additional auto-loaded native extension policy is unresolved")
    utility = _utility(plan, extension)
    return {"environment": environment, "clientRoot": root, "utility": utility, "settings": settings, "contract": contract}


def _trusted_bridge(plan, utility):
    # Independent fixed host Node lookup, never a request/journal executable.
    executable = shutil.which("node", path=os.defpath)
    if executable is None:
        raise ProfileBlocked("A trusted physical Node executable is required; no package installation is performed")
    node = Path(executable).resolve(strict=True)
    plan.binary(node)
    if read_bytes(node, 128 * 1024 * 1024)[:4] not in (b"\x7fELF", b"\xcf\xfa\xed\xfe", b"\xfe\xed\xfa\xcf"):
        raise ProfileBlocked("Node must be a physical installed executable, not a custom launcher")
    return RuntimeBridge(node, utility)


def _consumers(plan):
    result = [{"environmentId": key, "label": key, "client": next(item.spec.client.value for item in plan.registry.configured_local if item.spec.instance_id == key)}
              for key in plan.registry.policy_consumers(plan.store)]
    # A supported installed WebUI is a known shared-store consumer even when no
    # private WebUI/T3 configuration is inspected.
    module_roots = [plan.ctx.home / ".npm-global/lib/node_modules", plan.ctx.home / ".local/lib/node_modules",
                    plan.ctx.pi / "npm/node_modules", plan.ctx.home / ".omp/agent/npm/node_modules"]
    for environment in plan.registry.configured_local:
        if environment.spec.client in (envs.Client.PI, envs.Client.OMP) and environment.executable:
            module_roots.extend(parent for parent in list(environment.executable.path.resolve().parents)[:7] if parent.name == "node_modules")
    for modules in dict.fromkeys(module_roots):
        root = modules / "@firstpick/pi-package-webui"
        raw = plan.text(root / "package.json")
        if raw is not None and _json(raw).get("name") == "@firstpick/pi-package-webui":
            result.append({"environmentId": "pi-webui", "label": "Pi WebUI (shared saved defaults)", "client": "pi-webui"})
            break
    return sorted(result, key=lambda item: item["environmentId"])


def availability(ctx, inventory, *, demo=False):
    registry = inventory.get("environments") or {}
    candidates = []
    for item in registry.get("environments", []):
        spec = item["spec"]
        if item["configured"] and (spec["client"] in ("pi", "omp") or spec["client"] == "t3" and item.get("runtime")):
            candidates.append({"environmentId": spec["instance_id"], "client": spec["client"], "label": spec["instance_id"],
                               "candidate": True, "reasons": ["Explicit installed-policy inspection required"], "savedDefaultOnly": True})
    reasons = ["Demo mode does not inspect or edit runtime profiles"] if demo else []
    if not demo:
        try:
            known = _consumers(ProfilePlan(ctx, (), os.environ))
            for consumer in known:
                if consumer["environmentId"] == "pi-webui":
                    candidates.append({**consumer, "candidate": True, "savedDefaultOnly": True,
                                       "reasons": ["Shared-store impact acknowledgement; no independent WebUI control"]})
        except (SkillError, OSError, ValueError) as exc:
            reasons.append("Shared consumer inventory needs explicit inspection: " + str(exc))
    status = inventory.get("recovery", {})
    return {**UNKNOWN, "candidates": candidates,
            "recovery": {"available": status.get("status") == "external-recovery", "ready": False,
                         "retainedDispositions": copy.deepcopy(status.get("retainedDispositions", {})),
                         "reasons": ["Choose a trusted installed helper context and explicit field disposition"] if status.get("status") == "external-recovery" else []},
            "reasons": reasons}


def _names(plan, data, contexts):
    routes = {}
    for context in contexts:
        environment = context["environment"]
        if environment.spec.client is envs.Client.OMP:
            continue
        # Match setup-skills' plain-local scanner. Packages, positive/glob filters
        # and custom roots are refused rather than approximated.
        settings = context["settings"]
        filters = settings.get("skills", [])
        if not isinstance(filters, list) or any(not isinstance(value, str) or not value.startswith("-") or not Path(value[1:]).is_absolute()
                                               or any(c in value for c in "*?[]{}!+") for value in filters):
            raise ProfileBlocked("Pi native include/package/glob filters require qualified native discovery")
        for root in (plan.ctx.pi / "skills", plan.ctx.home / ".agents/skills"):
            plan.observe(root, tree=True)
            seen = set()
            def visit(path, depth=0, at_root=False):
                if depth > 16 or len(seen) >= 4096:
                    raise ProfileBlocked("Plain-local skill inventory exceeds supported bounds")
                if not path.exists():
                    return
                real = path.resolve(strict=True)
                if real in seen:
                    return
                seen.add(real)
                if path.is_dir():
                    for filename in (".gitignore", ".ignore", ".fdignore"):
                        rules = plan.text(path / filename)
                        if rules and rules.strip():
                            raise ProfileBlocked("Pi native ignore files require supported admission readback before extension rediscovery can be qualified: " + str(path / filename))
                if path.is_dir() and (path / "SKILL.md").is_file():
                    entry = path / "SKILL.md"
                elif path.is_file() and at_root and path.suffix == ".md":
                    entry = path
                elif path.is_dir():
                    for child in sorted(path.iterdir()):
                        if not child.name.startswith(".") and child.name != "node_modules":
                            visit(child, depth + 1, at_root=depth == 0)
                    return
                else:
                    return
                text = plan.text(entry)
                match = re.match(r"^---\s*\n([\s\S]*?)\n---", text or "")
                name = re.search(r"^name:\s*(.+)$", match[1], re.M) if match else None
                if not name:
                    return
                runtime_name = name[1].strip().strip("'\"")
                source = activation.inspect_source(path if path.is_dir() else entry)
                if source.name != runtime_name:
                    raise ProfileBlocked("Native/source metadata and setup-skills name parsing disagree")
                plan.observe(source.directory, tree=True)
                ids = [key for key, record in data["sources"].items() if activation._matches(
                    {"canonical": str(source.directory if source.kind == "directory" else source.file.resolve()), "kind": source.kind}, record)]
                denied = any(entry.resolve().is_relative_to(Path(value[1:]).resolve()) or entry.resolve() == Path(value[1:]).resolve()
                             or entry == Path(value[1:]) or entry.is_relative_to(Path(value[1:])) for value in filters)
                routes.setdefault(runtime_name, []).append({"sourceIds": ids, "path": str(entry), "physical": str(entry.resolve()), "denied": denied})
            visit(root, at_root=True)
    visible = []
    for name, entries in sorted(routes.items()):
        ids = sorted({key for entry in entries for key in entry["sourceIds"]})
        reasons = []
        if len({entry["physical"] for entry in entries}) != 1 or len(ids) != 1:
            reasons.append("Same-name source mapping is ambiguous or not registered in this catalog")
        if any(entry["denied"] for entry in entries):
            reasons.append("Pi extension rediscovery could expose a native-excluded source; preserve native policy")
        if any(context["environment"].spec.client is envs.Client.OMP for context in contexts):
            reasons.append(OMP_ADMISSION_REASON)
        visible.append({"name": name, "sourceIds": ids, "paths": sorted({entry["path"] for entry in entries}), "selectable": not reasons, "reasons": reasons})
    return visible


def _qualify(ctx, ids, selected_profile):
    catalog_node, data, instances = _instances(ctx)
    plan = ProfilePlan(ctx, instances, os.environ)
    plan.guards.append((ctx.state / "state.json", digest(catalog_node), False))
    plan.text(ctx.state / "state.json")
    consumers = _consumers(plan)
    wanted = {item["environmentId"] for item in consumers}
    if not isinstance(ids, list) or not ids or len(ids) > 128 or any(not isinstance(value, str) for value in ids) or len(ids) != len(set(ids)):
        raise ProfileBlocked("Select explicit environment IDs and every known shared-store consumer")
    details = {**UNKNOWN, "profile": public_profile(selected_profile), "environmentIds": ids,
               "consumers": [{**item, "selected": item["environmentId"] in ids} for item in consumers], "crossProject": True,
               "crossProjectWarning": "This complete saved whitelist affects all known consumers and future projects, including skills not visible in this catalog. Session branch pins remain unknown."}
    if set(ids) != wanted:
        raise ProfileBlocked("Select exactly all known shared-store consumers: " + ", ".join(sorted(wanted)), details)
    if "pi-webui" in wanted:
        raise ProfileBlocked("Pi WebUI shares this store, but its installed consumer/version contract is unsupported; acknowledgement alone cannot qualify a profile save", details)
    contexts = []
    for key in ids:
        environment = next((item for item in plan.registry.configured_local if item.spec.instance_id == key), None)
        if environment is None:
            raise ProfileBlocked(f"{key}: installed configured local environment is unavailable", details)
        contexts.append(_client(plan, environment))
    if not contexts:
        raise ProfileBlocked("Choose at least one supported installed default Pi/OMP client", details)
    utilities = {context["utility"] for context in contexts}
    if len(utilities) != 1:
        raise ProfileBlocked("Shared consumers resolve different utility installations; resolve the shared-store contract explicitly", details)
    bridge = _trusted_bridge(plan, utilities.pop())
    visible = _names(plan, data, contexts)
    observation = bridge.inspect(plan.store, selected_profile)
    saved = observation.field.value or ()
    visible_names = {item["name"] for item in visible if item["selectable"]}
    prerequisites = []
    if not observation.details["route"]["exists"]:
        prerequisites.append("existing-store-required")
    if selected_profile.scope == "global" and not observation.field.present:
        prerequisites.append("canonical-global-field-required")
    if selected_profile.scope == "model" and observation.field.profile_present and not observation.field.present:
        prerequisites.append("canonical-model-field-required")
    overrides = []
    if observation.details["route"]["exists"]:
        raw = _json(read_bytes(plan.store, MAX_BYTES))
        overrides = [{"provider": value["provider"], "modelId": value["modelId"], "value": value.get("skills", {}).get("enabledSkills")}
                     for value in raw.get("resourceDefaults", {}).get("modelProfiles", [])]
    details.update(ready=not prerequisites, reasons=[] if not prerequisites else ["Use the upstream /skills (OMP /firstpick-skills) selector to provision canonical fields; this editor does not create stores or write raw settings"],
                   before=observation.field.as_dict())
    details.update({"global": observation.details["global_field"], "modelOverrides": overrides, "visible": visible,
                    "unavailableSavedNames": [name for name in saved if name not in visible_names], "prerequisites": prerequisites,
                    "store": str(plan.store), "launchContract": "future default local TUI; current extension activation unknown"})
    plan.details = details
    plan.verify_roots()
    return plan, bridge, observation, contexts


def inspect(ctx, ids, selected_profile, *, demo=False):
    if demo:
        raise ProfileBlocked("Demo mode does not inspect or edit runtime profiles")
    try:
        return _qualify(ctx, ids, profile(selected_profile))[0].details
    except ProfileBlocked:
        raise
    except (SkillError, OSError, ValueError, TypeError, KeyError) as exc:
        raise ProfileBlocked(str(exc)) from exc


def prepare(ctx, request, *, demo=False):
    if demo:
        raise ProfileBlocked("Demo mode does not inspect or edit runtime profiles")
    allowed = {"id", "action", "operation", "project", "environmentIds", "profile", "desired", "wholeProfileConfirmed", "sharedImpactConfirmed", "removeUnavailable", "removedNamesConfirmed"}
    if set(request) - allowed:
        raise ProfileBlocked("Runtime qualification is private; use the explicit whole-profile protocol without supplied paths, versions, runtime flags or per-cell intent")
    if request.get("wholeProfileConfirmed") is not True or request.get("sharedImpactConfirmed") is not True:
        raise ProfileBlocked("Explicitly confirm the whole profile and its shared cross-project consumer impact")
    desired = request.get("desired", ...)
    if desired is not None and (not isinstance(desired, list) or len(desired) > 1024 or any(not isinstance(name, str) or not 0 < len(name) <= 256 or name != name.strip() or any(ord(c) < 32 for c in name) for name in desired) or len(desired) != len(set(desired))):
        raise ProfileBlocked("desired must be null for whole inheritance or a complete canonical name list; [] selects none")
    remove = request.get("removeUnavailable", False)
    if type(remove) is not bool:
        raise ProfileBlocked("Choose unavailable-name removal explicitly")
    try:
        plan, bridge, observation, contexts = _qualify(ctx, request.get("environmentIds"), profile(request.get("profile")))
        details = plan.details
        if not details["ready"]:
            raise ProfileBlocked(details["reasons"][0], details)
        saved = list(observation.field.value or ())
        visible = {value["name"]: value for value in details["visible"]}
        if desired is not None:
            for name in desired:
                if name in saved and name not in visible:
                    continue
                item = visible.get(name)
                if item is None or not item["selectable"]:
                    # Retaining a saved shared name needs no new OMP admission.
                    # Pi ambiguity and native restrictions still block it.
                    if name in saved and item is not None and item["reasons"] == [OMP_ADMISSION_REASON]:
                        continue
                    raise ProfileBlocked("Cannot select " + name + ": " + ("; ".join(item["reasons"]) if item else "no verified current source-ID/runtime-name mapping; OMP requires native admitted catalog readback"), details)
        # Inheritance can rediscover all Pi candidates. Native exclusions must
        # remain authoritative even when resetting the complete whitelist.
        if desired is None and any("native-excluded" in reason for item in visible.values() for reason in item["reasons"]):
            raise ProfileBlocked("Whole inheritance could rediscover native-excluded Pi sources; resolve native policy first", details)
        if desired is None and any("ambiguous" in reason for item in visible.values() for reason in item["reasons"]):
            raise ProfileBlocked("Whole inheritance has ambiguous same-name current sources; resolve their runtime mapping first", details)
        unavailable = details["unavailableSavedNames"]
        removed_unavailable = [name for name in unavailable if desired is None or name not in desired]
        confirmations = request.get("removedNamesConfirmed", [])
        if not isinstance(confirmations, list) or any(not isinstance(name, str) for name in confirmations) or len(confirmations) != len(set(confirmations)):
            raise ProfileBlocked("Invalid unavailable-name removal confirmation", details)
        if desired is None and removed_unavailable and not remove:
            raise ProfileBlocked("Whole inheritance clears unavailable saved names; separately confirm every removed name", details)
        if remove and sorted(confirmations) != sorted(removed_unavailable):
            raise ProfileBlocked("Confirm exactly every unavailable saved name being removed: " + ", ".join(removed_unavailable), details)
        if not remove and confirmations:
            raise ProfileBlocked("Unavailable removal confirmation needs the separate removal choice", details)
        selected = desired if remove or desired is None else [name for name in desired if name in visible and visible[name]["selectable"]]
        mutation = bridge.prepare(plan.store, observation.profile, selected,
                                  visible_names=None if remove or desired is None else [name for name, item in visible.items() if item["selectable"]],
                                  allow_name_removal=True, observation=observation)
        after_names = list(mutation.after.value or ())
        if any(name in after_names and any("native-excluded" in reason or "ambiguous" in reason for reason in item["reasons"])
               for name, item in visible.items()):
            raise ProfileBlocked("Preserving this saved name would select an ambiguous or native-excluded Pi source; explicitly remove it or resolve native policy first", details)
        details.update(after=mutation.after.as_dict(), preservedNames=[name for name in unavailable if name in after_names],
                       removedNames=[name for name in saved if name not in after_names], structuralEffects=mutation.details["structural_effects"])
        plan.verify_roots()
        return tx.prepare(plan, mutation), bridge
    except ProfileBlocked:
        raise
    except (SkillError, OSError, ValueError, TypeError, KeyError) as exc:
        raise ProfileBlocked(str(exc)) from exc


def recovery(ctx, request, *, demo=False):
    """Resolve a trusted helper independently; original sources need not exist."""
    if demo:
        raise ProfileBlocked("Demo mode does not inspect or recover runtime profiles")
    if ctx.project:
        raise ProfileBlocked("Runtime recovery is user-scoped only")
    if set(request) - {"id", "action", "operation", "project", "environmentIds", "fieldDisposition", "dispositions"}:
        raise ProfileBlocked("Recovery never accepts journal/request executable, package or store paths")
    ids = request.get("environmentIds")
    if not isinstance(ids, list) or len(ids) != 1 or ids[0] not in ("pi", "omp"):
        raise ProfileBlocked("Choose one default Pi or OMP installed helper context for recovery")
    plan = ProfilePlan(ctx, (), os.environ)
    for key in OVERRIDES:
        if plan.environ.get(key):
            raise ProfileBlocked(f"Recovery helper context has unsupported launcher override {key}")
    # Recovery deliberately does not require the old client, extension or skill.
    # Resolve only fixed installed utility locations, never a journal path.
    agent = ctx.pi if ids[0] == "pi" else ctx.home / ".omp/agent"
    candidates = []
    # A configured local extension may have resolved its utility from an ancestor
    # node_modules. Reading that configured route does not require the extension
    # itself to survive, and never executes a path from the journal.
    raw = plan.text(agent / ("settings.json" if ids[0] == "pi" else "config.yml"))
    if raw is not None:
        if ids[0] == "pi":
            settings = _json(raw)
        else:
            from . import omp_settings
            settings = omp_settings._parse(raw).data
        roots = []
        for entry in settings.get("packages", []):
            source = entry.get("source") if isinstance(entry, dict) else entry
            if isinstance(source, str) and Path(source).is_absolute() and ".." not in Path(source).parts:
                roots.append(Path(source))
            elif source in ("npm:" + EXTENSION, "npm:" + EXTENSION + "@0.3.1"):
                roots.append(agent / "npm/node_modules" / EXTENSION)
        for entry in settings.get("extensions", []):
            if isinstance(entry, str) and Path(entry).is_absolute() and ".." not in Path(entry).parts:
                roots.append(Path(entry).parent)
        for root in roots:
            root = root.resolve(strict=False)
            candidates.extend(parent / "node_modules" / UTILITY for parent in (root, *root.parents) if parent.name != "node_modules")
    candidates.extend((agent / "npm/node_modules" / UTILITY,
                       ctx.home / ".npm-global/lib/node_modules" / UTILITY,
                       ctx.home / ".local/lib/node_modules" / UTILITY,
                       ctx.home / "node_modules" / UTILITY))
    bridge = None
    for root in dict.fromkeys(candidates):
        raw = plan.text(root / "package.json")
        if raw is None:
            continue
        manifest = _json(raw)
        if (manifest.get("name"), manifest.get("version"), manifest.get("exports", {}).get("./resource-management")) != (UTILITY, "0.3.3", "./src/resource-management.mjs"):
            raise ProfileBlocked("Recovery needs independently installed pi-utils 0.3.3; restore the original trusted installation")
        bridge = _trusted_bridge(plan, root.resolve(strict=True))
        break
    if bridge is None:
        raise ProfileBlocked("Trusted pi-utils recovery helper is missing. Restore its original supported installed location; do not clear transaction evidence")
    try:
        operation = tx.recovery_preview(ctx, bridge, field_disposition=request.get("fieldDisposition"), dispositions=request.get("dispositions"))
        return operation, bridge
    except (SkillError, OSError, ValueError, TypeError, KeyError) as exc:
        raise ProfileBlocked(str(exc)) from exc


def recovery_metadata(operation):
    value = operation.preview()
    details = {**operation.plan.details, **value["runtime"], "evidencePath": value["evidencePath"]}
    return {**value, "runtimeRecovery": details, "externalChange": True, "requiresApproval": True, "ready": details.get("ready", False)}
