"""Read configured local Codex plugin skill roots without running or fetching code."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import glob
import tomllib

from . import jsonc
from .common import Context, SkillError, read_bytes

MAX_METADATA = 1024 * 1024
MAX_MARKETPLACES = 64
MAX_PLUGIN_ENTRIES = 1024
MAX_ROOTS = 256


@dataclass(frozen=True)
class PluginSkills:
    path: Path
    plugin: str
    scope: str


def _local_path(base: Path, raw: object, *, home: Path, contained: bool) -> Path:
    if not isinstance(raw, str) or not raw or len(raw) > 4096 or "\0" in raw:
        raise SkillError("invalid local path")
    if "://" in raw or raw.startswith(("git:", "ssh:", "npm:")) or glob.has_magic(raw):
        raise SkillError("remote or pattern-based paths are not scanned automatically")
    value = Path(str(home) + raw[1:]) if raw == "~" or raw.startswith("~/") else Path(raw)
    path = (value if value.is_absolute() else base / value).resolve(strict=True)
    if contained and not path.is_relative_to(base.resolve(strict=True)):
        raise SkillError("declared path escapes its local plugin or marketplace")
    return path


def _metadata(base: Path, options: tuple[str, ...]) -> dict:
    for option in options:
        path = base / option
        if path.exists():
            resolved = path.resolve(strict=True)
            if not resolved.is_relative_to(base):
                raise SkillError("metadata link escapes its declared root")
            return jsonc.loads(read_bytes(resolved, MAX_METADATA).decode("utf-8"))
    raise SkillError("required local manifest is missing")


def plugin_skill_roots(ctx: Context, warnings: list[str]) -> list[PluginSkills]:
    layers = [(ctx.codex / "config.toml", "user")]
    layers.extend((parent / ".codex/config.toml", "project") for parent in reversed(ctx.ancestors()))
    if len(layers) > 64:
        warnings.append("Cannot inspect Codex plugins: configuration scope depth exceeds the limit")
        return []
    markets: dict[str, tuple[dict, Path]] = {}
    enabled: dict[str, tuple[bool, str]] = {}
    seen_configs = set()
    for path, scope in layers:
        if not path.exists():
            continue
        try:
            real = path.resolve(strict=True)
            if real in seen_configs:
                continue
            seen_configs.add(real)
            config = tomllib.loads(read_bytes(real, MAX_METADATA).decode("utf-8"))
            entries = config.get("marketplaces", {})
            plugins = config.get("plugins", {})
            if not isinstance(entries, dict) or not isinstance(plugins, dict):
                raise SkillError("marketplaces/plugins must be tables")
            if len(entries) > MAX_MARKETPLACES or len(plugins) > MAX_PLUGIN_ENTRIES:
                raise SkillError("configuration entry limit exceeded")
            for name, spec in entries.items():
                if not isinstance(spec, dict):
                    warnings.append(f"Codex marketplace {name}: invalid configuration table")
                    markets.pop(name, None)
                    continue
                previous, previous_base = markets.get(name, ({}, path.parent))
                markets[name] = ({**previous, **spec}, path.parent if "source" in spec else previous_base)
            for name, spec in plugins.items():
                if not isinstance(spec, dict):
                    warnings.append(f"Codex plugin {name}: invalid configuration table")
                    enabled[name] = (False, scope)
                    continue
                if "enabled" in spec:
                    if type(spec["enabled"]) is not bool:
                        warnings.append(f"Codex plugin {name}: enabled must be a boolean")
                        enabled[name] = (False, scope)
                        continue
                    enabled[name] = (spec["enabled"], scope)
        except (OSError, ValueError, UnicodeError, SkillError, RuntimeError):
            warnings.append(f"Cannot inspect Codex plugin configuration {path}: unreadable, invalid, or over limits")
            return []

    if len(markets) > MAX_MARKETPLACES or len(enabled) > MAX_PLUGIN_ENTRIES:
        warnings.append("Cannot inspect Codex plugins: merged configuration exceeds entry limits")
        return []
    result: list[PluginSkills] = []
    remaining = {key for key, value in enabled.items() if value[0]}
    total_entries = 0
    for market_name, (spec, declaring_dir) in markets.items():
        suffix = "@" + market_name
        wanted = {key for key in remaining if key.endswith(suffix)}
        if not wanted:
            continue
        if spec.get("source_type") != "local":
            warnings.append(f"Codex marketplace {market_name}: remote sources are not fetched; add its installed local source through Workspace if needed")
            continue
        try:
            base = _local_path(declaring_dir, spec.get("source"), home=ctx.home, contained=False)
            if not base.is_dir():
                raise SkillError("marketplace source is not a directory")
            manifest = _metadata(base, (".agents/plugins/marketplace.json", ".claude-plugin/marketplace.json"))
            entries = manifest.get("plugins", [])
            if not isinstance(entries, list):
                raise SkillError("marketplace plugins must be an array")
            total_entries += len(entries)
            if total_entries > MAX_PLUGIN_ENTRIES:
                raise SkillError("marketplace entry limit exceeded")
            indexed = {}
            for entry in entries:
                if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
                    raise SkillError("invalid marketplace plugin entry")
                if entry["name"] in indexed:
                    raise SkillError("duplicate plugin name in marketplace")
                indexed[entry["name"]] = entry
            for plugin_name, entry in indexed.items():
                key = plugin_name + suffix
                if key not in wanted:
                    continue
                remaining.discard(key)
                try:
                    source = entry.get("source")
                    if isinstance(source, str):
                        raw = source
                    elif isinstance(source, dict) and source.get("source") == "local":
                        raw = source.get("path")
                    else:
                        raise SkillError("only local plugin sources are inspected")
                    directory = _local_path(base, raw, home=ctx.home, contained=True)
                    if not directory.is_dir():
                        raise SkillError("plugin source is not a directory")
                    plugin = _metadata(directory, (".codex-plugin/plugin.json", ".claude-plugin/plugin.json"))
                    if plugin.get("name") != plugin_name:
                        raise SkillError("plugin name does not match marketplace entry")
                    explicit = "skills" in plugin
                    paths = plugin.get("skills", "./skills")
                    if paths is None:
                        paths = []
                    if isinstance(paths, str):
                        paths = [paths]
                    if not isinstance(paths, list) or len(paths) > 64:
                        raise SkillError("unsupported skills path declaration")
                    for raw_path in paths:
                        try:
                            skill_root = _local_path(directory, raw_path, home=ctx.home, contained=True)
                        except FileNotFoundError:
                            if explicit:
                                warnings.append(f"Codex plugin {key}: a declared skill path is missing")
                            continue
                        if not skill_root.is_dir() and skill_root.name != "SKILL.md":
                            raise SkillError("skill path must be a directory or SKILL.md file")
                        if len(result) >= MAX_ROOTS:
                            raise SkillError("skill root limit exceeded")
                        result.append(PluginSkills(skill_root, key, enabled[key][1]))
                except (OSError, ValueError, UnicodeError, SkillError, RuntimeError) as exc:
                    warnings.append(f"Cannot inspect Codex plugin {key}: {exc}")
        except (OSError, ValueError, UnicodeError, SkillError, RuntimeError) as exc:
            warnings.append(f"Cannot inspect Codex marketplace {market_name}: {exc}")
    for key in sorted(remaining):
        warnings.append(f"Codex plugin {key}: no usable local marketplace entry was resolved")
    return result
