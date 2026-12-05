"""Local stdio bridge for the native panel. No socket, shell, or implicit writes."""
from __future__ import annotations

import json
import os
import secrets
import signal
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path

from . import activation, catalog, environments, maintenance, manager, native_qualification, policy, runtime_policy, runtime_transactions
from .common import Context, SkillError, TOOLS, clean
from .skills import inspect_source, validate
from .storage import apply, apply_reconciliation, recover, recovery_plan, recovery_status

MAX_REQUEST = 1024 * 1024
PLAN_TTL = 300


def text(value, name, default="", limit=4096):
    if value is None:
        return default
    if not isinstance(value, str) or len(value) > limit or "\0" in value:
        raise SkillError(f"Invalid {name}")
    return value


def strings(value, name, *, limit=1000):
    if not isinstance(value, list) or len(value) > limit:
        raise SkillError(f"Invalid {name} list")
    return [text(item, name) for item in value]


class Bridge:
    def __init__(self, context: Context | None = None, *, demo=False, clock=time.monotonic):
        self.base = context or Context.current()
        self.clock = clock
        self.demo = demo
        self.pending = None
        self.native_inspections = {}
        self.stopping = False
        self.demo_temp = None
        if demo:
            self.demo_temp = tempfile.TemporaryDirectory(prefix="skill-manager-demo-")
            home = Path(self.demo_temp.name) / "home"
            home.mkdir(mode=0o700)
            self.base = Context(home, home / ".config", home / ".local/share")
            samples = [
                ("code-review", "Review a change for correctness, clear control flow, and missing tests."),
                ("debugging", "Trace a failing test, reproduce the cause, and verify a focused fix."),
                ("research-notes", "Compare sources and keep evidence-backed research notes."),
                ("test-driven-development", "Write a failing test, implement the smallest change, then refactor."),
                ("write-documentation", "Write practical documentation from verified project behavior."),
            ]
            for name, description in samples:
                folder = self.base.target("pi") / name
                folder.mkdir(parents=True)
                extra = "\nOptional: use archwiki_search when that integration is available.\n" if name == "research-notes" else ""
                (folder / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {description}\n---\n\n# {name}\n\nThis is a sample skill for the demonstration.\n" + extra)
            (home / "projects/example").mkdir(parents=True)

    def close(self):
        self.pending = None
        self.native_inspections.clear()
        if self.demo_temp:
            self.demo_temp.cleanup()

    def path(self, value: str) -> Path:
        value = text(value, "path")
        if not value.strip():
            raise SkillError("Choose a local path")
        if value == "~":
            path = self.base.home
        elif value.startswith("~/"):
            path = self.base.home / value[2:]
        else:
            path = Path(value)
            if not path.is_absolute():
                raise SkillError("Use an absolute path or ~/path")
        path = Path(__import__("os").path.abspath(path))
        if self.demo and not path.resolve().is_relative_to(self.base.home):
            raise SkillError("Demo mode cannot access paths outside its temporary home")
        return path

    def context(self, request) -> Context:
        project = text(request.get("project"), "project")
        if not project:
            return replace(self.base, project=None)
        path = self.path(project).resolve(strict=True)
        if not path.is_dir():
            raise SkillError("Project must be an existing directory")
        return replace(self.base, project=path)

    def handle(self, request: dict) -> dict:
        if not isinstance(request, dict):
            raise SkillError("Request must be an object")
        action = text(request.get("action"), "action", limit=40)
        if action == "cancel":
            self.pending = None
            return {"cancelled": True}
        if action == "apply":
            token = text(request.get("token"), "token", limit=128)
            pending, self.pending = self.pending, None
            if pending is None or not secrets.compare_digest(token, pending["token"]):
                raise SkillError("Preview is no longer valid; preview the operation again")
            if self.clock() - pending["created"] > PLAN_TTL:
                raise SkillError("Preview expired; preview the operation again")
            plan = pending["plan"]
            if pending.get("runtime"):
                result = runtime_transactions.apply(plan, pending["trusted_bridge"])
            elif pending.get("runtime_recovery"):
                result = runtime_transactions.recovery_apply(plan, pending["trusted_bridge"])
            elif pending.get("maintenance"):
                result = apply_reconciliation(plan)
            else:
                result = recover(plan.ctx, plan) if pending["recover"] else apply(plan)
            return {"applied": result, "demo": self.demo}
        # A changed context/list/preview always invalidates the old confirmation.
        self.pending = None
        ctx = self.context(request)
        if action == "list":
            sources = [self.path(item) for item in strings(request.get("sources", []), "sources", limit=32)]
            raw_instances = request.get("instances", [])
            if not isinstance(raw_instances, list) or len(raw_instances) > 128:
                raise SkillError("Invalid environment instance list")
            instances = tuple(self.instance(value) for value in raw_instances)
            try:
                data = manager.inventory(ctx, sources, instances=instances, environ={} if self.demo else None)
            except SkillError as exc:
                status = recovery_status(ctx)
                if not status["writes_blocked"]:
                    raise
                data = {"skills": [], "library": [], "warnings": [clean(exc), "Pending recovery keeps this scope read-only; preserve its evidence for repair"],
                        "policy_operations": [], "schemaVersion": None, "readOnly": True,
                        "initializationRequired": False, "migrationRequired": False,
                        "recovery": status, "environments": None, "configuredLocal": [],
                        "environmentFingerprint": None, "bindings": [], "deployments": []}
            data["maintenance"] = maintenance.availability(ctx)
            data["runtimeProfiles"] = runtime_policy.availability(ctx, data, demo=self.demo)
            return {**data, "home": str(ctx.home), "scope": ctx.scope,
                    "project": str(ctx.project) if ctx.project else "", "demo": self.demo,
                    "targets": {tool: str(ctx.target(tool)) for tool in TOOLS}}
        if action == "inspect-runtime-profile":
            allowed = {"id", "action", "project", "environmentIds", "profile"}
            if set(request) - allowed:
                raise runtime_policy.ProfileBlocked("Runtime inspection does not accept supplied paths, versions or runtime flags")
            return {"runtimeProfile": runtime_policy.inspect(ctx, request.get("environmentIds"), request.get("profile"), demo=self.demo), "demo": self.demo}
        if action == "inspect-native":
            raw_instances = request.get("instances", [])
            if not isinstance(raw_instances, list) or len(raw_instances) > 128:
                raise SkillError("Invalid environment instance list")
            supplied = tuple(self.instance(value) for value in raw_instances)
            retained = catalog.load(ctx)["instances"] if catalog.schema(ctx) == 2 else {}
            instances = {key: catalog.spec_from_dict(value) for key, value in retained.items()}
            for spec in supplied:
                if spec.instance_id in instances and instances[spec.instance_id] != spec:
                    raise SkillError("Retained environment identity changed")
                instances[spec.instance_id] = spec
            registry = environments.detect(ctx, instances=tuple(instances.values()), environ={} if self.demo else None)
            ids = strings(request.get("environmentIds", []), "environment IDs", limit=16)
            if not ids or len(ids) != len(set(ids)):
                raise SkillError("Select explicit environment IDs for native inspection")
            self.native_inspections = {key: value for key, value in self.native_inspections.items()
                                       if 0 <= self.clock() - value.created <= native_qualification.INSPECTION_TTL}
            results = []
            for environment_id in ids:
                self.native_inspections.pop((ctx, environment_id), None)
                environment = next((item for item in registry.configured_local if item.spec.instance_id == environment_id), None)
                if environment is None or self.demo:
                    raise SkillError("Explicit native inspection needs a configured installed local client outside demo mode")
                activation._shape(ctx, environment, os.environ)
                evidence = native_qualification.inspect(environment, clock=self.clock)
                if len(self.native_inspections) >= 128:
                    oldest = min(self.native_inspections, key=lambda key: self.native_inspections[key].created)
                    del self.native_inspections[oldest]
                self.native_inspections[(ctx, environment_id)] = evidence
                results.append({"environmentId": environment_id, "version": evidence.version,
                                "executable": str(evidence.executable), "expiresIn": 300,
                                "runtimeVerification": "not verified", "settingsChanged": False})
            return {"nativeInspection": results, "demo": self.demo}
        if action == "validate":
            path = self.path(request.get("path"))
            info = validate(path)
            if not info["errors"]:
                try:
                    source = inspect_source(path)
                    info["warnings"] = source.warnings
                except (SkillError, OSError, ValueError) as exc:
                    info["errors"].append(clean(exc))
            return {"validation": info}
        if action != "preview":
            raise SkillError("Unknown action")
        operation = text(request.get("operation"), "operation", limit=40)
        if operation in ("runtime-profile", "runtime-recovery"):
            recovery = operation == "runtime-recovery"
            retained, trusted = (runtime_policy.recovery(ctx, request, demo=self.demo) if recovery
                                 else runtime_policy.prepare(ctx, request, demo=self.demo))
            token = secrets.token_urlsafe(32)
            self.pending = {"token": token, "created": self.clock(), "plan": retained,
                            "trusted_bridge": trusted, "runtime": not recovery, "runtime_recovery": recovery}
            preview = runtime_policy.recovery_metadata(retained) if recovery else retained.preview()
            return {"preview": preview, "token": token, "expiresIn": PLAN_TTL, "demo": self.demo}
        if operation == "native-activation":
            if any(key in request for key in ("version", "versionContract", "qualification", "runtime", "all", "only", "names", "tools", "alias")):
                raise SkillError("Native qualification is private backend evidence; use explicit source/environment cells and selection")
            raw_instances = request.get("instances", [])
            if not isinstance(raw_instances, list) or len(raw_instances) > 128:
                raise SkillError("Invalid environment instance list")
            plan = activation.activate(ctx, strings(request.get("sourceIds", []), "source IDs"),
                strings(request.get("environmentIds", []), "environment IDs", limit=128),
                text(request.get("intent"), "intent", limit=16),
                selection=text(request.get("selection"), "selection", "subset", limit=32), cells=request.get("cells"),
                instances=tuple(self.instance(value) for value in raw_instances), environ={} if self.demo else None,
                inspections=tuple(value for (context, _), value in self.native_inspections.items() if context == ctx), clock=self.clock)
            return self.confirm(plan)
        if operation == "reconcile":
            return self.confirm(maintenance.reconcile(ctx, request.get("dispositions")), maintenance_operation=True)
        if operation == "prepare-downgrade":
            return self.confirm(maintenance.downgrade(ctx, environ={} if self.demo else None))
        v2_operations = {"initialize", "migrate", "register", "attach", "detach", "recheck", "forget", "legacy-cleanup", "legacy-restore"}
        if operation in v2_operations:
            if any(key in request for key in ("all", "only", "bulk", "intent", "tools", "names", "alias")):
                raise SkillError("Use explicit sourceIds/environmentIds; strict activation and bulk modes are unavailable")
            source_ids = strings(request.get("sourceIds", []), "source IDs")
            environment_ids = strings(request.get("environmentIds", []), "environment IDs", limit=128)
            raw_instances = request.get("instances", [])
            if not isinstance(raw_instances, list) or len(raw_instances) > 128:
                raise SkillError("Invalid environment instance list")
            instances = tuple(self.instance(value) for value in raw_instances)
            if operation == "initialize":
                plan = catalog.initialize(ctx)
            elif operation == "migrate":
                plan = catalog.migrate(ctx)
            elif operation == "register":
                plan = catalog.register(ctx, [self.path(item) for item in strings(request.get("paths", []), "paths")],
                                        environment_ids if "environmentIds" in request else None, instances=instances, environ={} if self.demo else None)
            elif operation == "attach":
                plan = catalog.attach(ctx, source_ids, environment_ids, instances=instances, environ={} if self.demo else None)
            elif operation == "detach":
                plan = catalog.detach(ctx, source_ids, environment_ids)
            elif operation == "recheck":
                plan = catalog.recheck(ctx, source_ids, environ={} if self.demo else None)
            elif operation == "forget":
                plan = catalog.forget(ctx, source_ids, environ={} if self.demo else None)
            elif operation == "legacy-cleanup":
                if catalog.schema(ctx) == 1:
                    raise SkillError("Use the dedicated v1 legacy-remove action or migrate first")
                plan = catalog.legacy_cleanup(ctx, source_ids)
            else:
                plan = catalog.legacy_restore(ctx, text(request.get("operationId"), "operation ID", limit=128))
            return self.confirm(plan)
        if operation == "share" and text(request.get("alias"), "alias", limit=64):
            raise SkillError("Aliases are not supported: source-ID linking preserves declared names and content")
        if operation == "disable" and request.get("tool") == "cursor":
            raise SkillError("Cursor independent disable is unavailable; use source-ID detach only for link maintenance")
        version = catalog.schema(ctx)
        if operation not in ("recover", "create", "legacy-remove", "legacy-enable"):
            raise SkillError("Use explicit initialize/migrate, then source-ID register/attach/detach/recheck/forget operations; old name-based mutation is unavailable")
        if version == 2 and operation not in ("recover", "create"):
            raise SkillError("Schema v2 requires source-ID legacy-cleanup or legacy-restore")
        names = strings(request.get("names", []), "names")
        tools = strings(request.get("tools", list(TOOLS)), "tools", limit=5)
        if not tools or not set(tools).issubset(TOOLS):
            raise SkillError("Select one or more supported tools")
        if operation == "legacy-remove":
            plan = manager.remove(ctx, names)
        elif operation == "create":
            plan = manager.create(ctx, self.path(request.get("path")), text(request.get("name"), "name", limit=64),
                                  text(request.get("description"), "description", limit=1024))
        elif operation == "legacy-enable":
            plan = policy.enable(ctx, text(request.get("operationId"), "operation ID", limit=128))
        elif operation == "recover":
            plan = recovery_plan(ctx)
        else:
            raise SkillError("Unknown operation")
        return self.confirm(plan, recover_operation=operation == "recover")

    def instance(self, value):
        spec = catalog.spec_from_dict(value)
        if self.demo:
            for path in (spec.config_root, spec.executable, spec.policy_store, *spec.skill_roots, *spec.config_files):
                if path is not None:
                    self.path(str(path))
        return spec

    def confirm(self, plan, *, recover_operation=False, maintenance_operation=False):
        if self.demo and any(not change.path.resolve(strict=False).is_relative_to(self.base.home) for change in plan.changes):
            raise SkillError("Demo mode cannot change paths outside its temporary home")
        token = secrets.token_urlsafe(32)
        self.pending = {"token": token, "created": self.clock(), "plan": plan, "recover": recover_operation, "maintenance": maintenance_operation}
        return {"preview": plan.preview(), "token": token, "expiresIn": PLAN_TTL, "demo": self.demo}


def serve(bridge: Bridge, stream=None, output=None):
    stream = stream or sys.stdin.buffer
    output = output or sys.stdout
    while not bridge.stopping:
        line = stream.readline(MAX_REQUEST + 1)
        if not line:
            break
        if len(line) > MAX_REQUEST:
            print(json.dumps({"id": None, "error": "Request exceeds size limit"}), file=output, flush=True)
            break
        request_id = None
        try:
            request = json.loads(line)
            if isinstance(request, dict):
                request_id = request.get("id")
            if type(request_id) is not int or request_id < 0 or request_id > 2**31 - 1:
                raise SkillError("Request id must be a non-negative integer")
            result = bridge.handle(request)
            reply = {"id": request_id, "result": result}
        except (SkillError, OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
            reply = {"id": request_id if type(request_id) is int else None, "error": clean(exc)[:4096]}
            if isinstance(exc, activation.ActivationBlocked):
                reply["nativeActivation"] = exc.details
            if isinstance(exc, runtime_policy.ProfileBlocked):
                reply["runtimeProfile"] = exc.details
        print(json.dumps(reply, ensure_ascii=True, separators=(",", ":")), file=output, flush=True)


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Private stdio backend for the SyncAgentSkills panel")
    parser.add_argument("--demo", action="store_true", help="use isolated sample skills and temporary storage")
    args = parser.parse_args()
    bridge = Bridge(demo=args.demo)
    def stop(_signum, _frame):
        bridge.stopping = True
        raise KeyboardInterrupt
    previous = signal.signal(signal.SIGTERM, stop)
    try:
        serve(bridge)
    except (BrokenPipeError, KeyboardInterrupt):
        pass
    finally:
        bridge.close()
        signal.signal(signal.SIGTERM, previous)
    return 0
