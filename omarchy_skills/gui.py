"""Local stdio bridge for the native panel. No socket, shell, or implicit writes."""
from __future__ import annotations

import json
import secrets
import signal
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path

from . import manager, policy
from .common import Context, SkillError, TOOLS, clean
from .skills import inspect_source, validate
from .storage import apply, recover, recovery_plan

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
            result = recover(plan.ctx, plan) if pending["recover"] else apply(plan)
            return {"applied": result, "demo": self.demo}
        # A changed context/list/preview always invalidates the old confirmation.
        self.pending = None
        ctx = self.context(request)
        if action == "list":
            sources = [self.path(item) for item in strings(request.get("sources", []), "sources", limit=32)]
            data = manager.inventory(ctx, sources)
            return {**data, "home": str(ctx.home), "scope": ctx.scope,
                    "project": str(ctx.project) if ctx.project else "", "demo": self.demo,
                    "targets": {tool: str(ctx.target(tool)) for tool in TOOLS}}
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
        names = strings(request.get("names", []), "names")
        tools = strings(request.get("tools", list(TOOLS)), "tools", limit=5)
        if not tools or not set(tools).issubset(TOOLS):
            raise SkillError("Select one or more supported tools")
        if operation == "share":
            paths = [self.path(item) for item in strings(request.get("paths", []), "paths")]
            alias = text(request.get("alias"), "alias", limit=64) or None
            plan = manager.share(ctx, paths, tools, alias)
        elif operation == "sync":
            plan = manager.sync(ctx, names, tools)
        elif operation == "update":
            plan = manager.update(ctx, names)
        elif operation == "remove":
            plan = manager.remove(ctx, names)
        elif operation == "create":
            plan = manager.create(ctx, self.path(request.get("path")), text(request.get("name"), "name", limit=64),
                                  text(request.get("description"), "description", limit=1024))
        elif operation == "disable":
            plan = policy.disable(ctx, text(request.get("tool"), "tool", limit=30), names)
        elif operation == "enable":
            plan = policy.enable(ctx, text(request.get("operationId"), "operation ID", limit=128))
        elif operation == "recover":
            plan = recovery_plan(ctx)
        else:
            raise SkillError("Unknown operation")
        token = secrets.token_urlsafe(32)
        self.pending = {"token": token, "created": self.clock(), "plan": plan, "recover": operation == "recover"}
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
        print(json.dumps(reply, ensure_ascii=True, separators=(",", ":")), file=output, flush=True)


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Private stdio backend for the Skill Manager panel")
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
