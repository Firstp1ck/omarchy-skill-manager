"""Conservative native disable settings; no shared skill content is edited."""
from __future__ import annotations

import os
import re
import tomllib
import uuid
from dataclasses import replace as context_replace
from pathlib import Path

from . import jsonc
from .common import Context, SkillError, digest, file_node, node_bytes, snapshot
from .manager import finish, new_plan
from .skills import check_name, discover


def config_text(path: Path) -> tuple[str, dict | None]:
    node = snapshot(path)
    if node is None:
        return "{}\n", None
    if node["kind"] != "file":
        raise SkillError(f"Configuration is not a regular file: {path}")
    return node_bytes(node).decode("utf-8"), node


def _toml_disable(text: str, paths: list[str]) -> str:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise SkillError(f"Invalid Codex TOML: {exc}") from exc
    entries = data.get("skills", {}).get("config", [])
    if not isinstance(entries, list):
        raise SkillError("Codex skills.config must be an array of tables")
    # Only add absent entries. Editing a user-authored TOML table would need
    # a lossless TOML editor, so reject collisions rather than reserialize it.
    configured = {}
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            raise SkillError("Unsupported Codex skill configuration")
        key = entry["path"]
        if key in configured:
            raise SkillError("Duplicate Codex skills.config path")
        configured[key] = entry
    import json
    for path in paths:
        if path in configured:
            if configured[path].get("enabled") is False:
                continue
            raise SkillError(f"Codex already configures {path}; edit its existing entry explicitly")
        text += "\n[[skills.config]]\npath = " + json.dumps(path) + "\nenabled = false\n"
    try:
        tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise SkillError(f"Cannot safely extend this Codex TOML: {exc}") from exc
    return text


def disable(ctx: Context, tool: str, names: list[str]):
    if tool == "cursor":
        raise SkillError("Cursor skill disabling is intentionally unsupported; sharing works normally")
    if tool not in ("pi", "opencode", "claude", "codex"):
        raise SkillError("Unknown disable adapter")
    if not names:
        raise SkillError("Select at least one skill name")
    for name in names:
        check_name(name)
    if tool == "opencode" and any(os.environ.get(k) for k in ("OPENCODE_CONFIG", "OPENCODE_CONFIG_CONTENT", "OPENCODE_CONFIG_DIR")):
        raise SkillError("OpenCode custom config environment is unsupported for strict disable")
    plan, data = new_plan(ctx, f"Configure native skill disable for {tool}")
    found = discover(ctx)
    selected = [item for item in found.skills if item["name"] in names and tool in item["tools"]]
    absent = set(names) - {item["name"] for item in selected}
    if absent:
        raise SkillError("No known local skill for this tool: " + ", ".join(sorted(absent)))
    if any(item["errors"] for item in selected):
        raise SkillError("Cannot disable malformed skills reliably")
    if any(w.startswith(("Cannot ", "Broken ", "Pi skill glob")) for w in found.warnings):
        raise SkillError("Discovery is incomplete; resolve inventory warnings before native disabling")
    if tool == "pi" and any("package" in loc["source"] for item in selected for loc in item["locations"]):
        raise SkillError("Pi package skill disabling must use Pi's package filters; use pi config for this source")
    path = ctx.config_path(tool)
    if tool == "opencode":
        alternate = path.with_suffix(".jsonc")
        if path.exists() and alternate.exists():
            raise SkillError("Both OpenCode JSON and JSONC configs exist; resolve precedence first")
        if alternate.exists():
            path = alternate
    text, before = config_text(path)
    original = text
    global_ctx = context_replace(ctx, project=None)
    if tool in ("pi", "opencode", "claude"):
        config = jsonc.loads(text)
        if tool == "pi":
            inherited = []
            if ctx.project and "skills" not in config:
                global_text, _ = config_text(global_ctx.config_path(tool))
                inherited = jsonc.loads(global_text).get("skills", [])
                if not isinstance(inherited, list):
                    raise SkillError("Pi global skills must be an array")
            paths = sorted({"-" + loc["path"] for item in selected for loc in item["locations"]})
            text = jsonc.set_value(text, ["skills"], inherited + paths, append=True)
        elif tool == "claude":
            if any("plugins" in Path(item["path"]).parts for item in selected):
                raise SkillError("Claude plugin skills require plugin-level controls")
            for name in names:
                text = jsonc.set_value(text, ["skillOverrides", name], "off")
            plan.warnings.append("Requires Claude Code with skillOverrides support. Plugin and nested directory-qualified variants need their own native controls; use /skills to verify in a fresh session.")
        else:
            configs = [config]
            agent_dirs = [ctx.config / "opencode/agents", ctx.home / ".claude/agents"]
            if ctx.project:
                for parent in ctx.ancestors():
                    agent_dirs.append(parent / ".opencode/agents")
                    for candidate in (parent / ".opencode/opencode.json", parent / ".opencode/opencode.jsonc",
                                      parent / "opencode.json", parent / "opencode.jsonc"):
                        if candidate != path and candidate.is_file():
                            configs.append(jsonc.loads(config_text(candidate)[0]))
                gp = global_ctx.config_path(tool)
                for candidate in (gp, gp.with_suffix(".jsonc")):
                    if candidate != path and candidate.is_file():
                        configs.append(jsonc.loads(config_text(candidate)[0]))
            if any(c.get("agent") or c.get("agents") for c in configs) or any(p.is_dir() and any(p.rglob("*.md")) for p in agent_dirs):
                raise SkillError("OpenCode agent overrides may bypass a global deny; use native agent permissions")
            permission = config.get("permission", {})
            if isinstance(permission, str):
                text = jsonc.set_value(text, ["permission"], {"*": permission})
                permission = {"*": permission}
            if not isinstance(permission, dict):
                raise SkillError("Unsupported OpenCode permission value")
            skill = permission.get("skill", {})
            if isinstance(skill, str):
                text = jsonc.set_value(text, ["permission", "skill"], {"*": skill})
            elif not isinstance(skill, dict):
                raise SkillError("Unsupported OpenCode skill permission value")
            for name in names:
                text = jsonc.set_value(text, ["permission", "skill", name], "deny")
        jsonc.loads(text)
    else:
        if before is None:
            text = ""
        paths = sorted({loc["path"] for item in selected for loc in item["locations"]})
        text = _toml_disable(text, paths)
    if text == original:
        plan.warnings.append("The native setting already exists; it is not adopted or removed by this manager")
        return plan
    after = file_node(text.encode(), before["mode"] if before else 0o600)
    plan.add(path, after, f"apply documented {tool} skill restrictions without editing shared skills")
    operation = uuid.uuid4().hex[:12]
    data["policies"].append({"id": operation, "tool": tool, "names": names,
                             "path": str(path), "before": before, "after_hash": digest(after)})
    plan.warnings.extend([f"Restore operation {operation} from Controls > Preview restore. Restore operations for the same config in reverse order.",
                          "This config change is not a verified runtime disable. Start a fresh session. CLI, enterprise, plugin, nested and future project overrides are outside this adapter's guarantee.",
                          "A disabled skill's instructions already in a conversation cannot be removed by editing configuration."])
    return finish(plan, data)


def enable(ctx: Context, operation: str):
    plan, data = new_plan(ctx, "Restore a manager-created native disable operation")
    record = next((p for p in data["policies"] if p["id"] == operation), None)
    if record is None:
        raise SkillError("Unknown operation; refresh the panel and select an operation in Controls > Preview restore")
    path = Path(record["path"])
    allowed = ctx.config_path(record["tool"])
    if path not in (allowed, allowed.with_suffix(".jsonc")):
        raise SkillError("Policy record has an unexpected configuration path")
    current = snapshot(path)
    if digest(current) != record["after_hash"]:
        raise SkillError("Configuration changed since this disable; restore newer operations first, or resolve intervening edits manually")
    plan.add(path, record["before"], "restore exact prior configuration, including comments and restrictions")
    data["policies"].remove(record)
    plan.warnings.append("This restores the previous settings; pre-existing disables remain in force. Start a fresh session.")
    return finish(plan, data)
