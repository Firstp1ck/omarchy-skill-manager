"""Local skill discovery, validation and portable folder snapshots."""
from __future__ import annotations

import glob
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

from . import jsonc
from .codex_plugins import plugin_skill_roots
from .common import Context, MAX_BYTES, MAX_DEPTH, MAX_FILES, SkillError, digest, file_node, read_bytes, snapshot, symlink_node

NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")


class FrontmatterLoader(yaml.BaseLoader):
    def construct_mapping(self, node, deep=False):
        result = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str) or key in result:
                raise SkillError("Frontmatter keys must be unique strings")
            result[key] = self.construct_object(value_node, deep=deep)
        return result


def check_name(name: str) -> None:
    if not isinstance(name, str) or len(name) > 64 or not NAME.fullmatch(name):
        raise SkillError("Skill name must be 1–64 lowercase letters/digits with single separating hyphens")


def check_existing_name(name: str) -> None:
    """A safe literal filename is distinct from the portable naming convention."""
    if (not isinstance(name, str) or not name or len(name) > 128
            or len(name.encode("utf-8")) > 255 or name != name.strip()
            or not name[0].isalnum()
            or any(not (char.isalnum() or char in " ._-") for char in name)):
        raise SkillError("Imported skill name must be a safe single filename without separators or control characters")


def metadata(text: str) -> tuple[dict, str]:
    text = text.lstrip("\ufeff").replace("\r\n", "\n")
    match = re.match(r"\A---[ \t]*\n([\s\S]*?)\n---[ \t]*(?:\n|$)", text)
    if not match or len(match[1]) > 65536:
        raise SkillError("SKILL.md needs bounded YAML frontmatter between --- lines")
    try:
        # BaseLoader preserves scalar text, including valid names such as 'on'.
        # No Python constructors or executable YAML tags are used.
        data = yaml.load(match[1], Loader=FrontmatterLoader)
    except yaml.YAMLError as exc:
        raise SkillError(f"Invalid YAML frontmatter: {exc}") from exc
    if not isinstance(data, dict):
        raise SkillError("Skill frontmatter must be a mapping")
    return data, text[match.end():]


def validate(path: Path) -> dict:
    file = path / "SKILL.md" if path.is_dir() else path
    result = {"path": str(file), "name": file.parent.name, "description": "", "errors": [], "warnings": []}
    try:
        text = read_bytes(file.resolve(strict=True), 1024 * 1024).decode("utf-8")
        data, body = metadata(text)
        name = data.get("name")
        if isinstance(name, str):
            result["name"] = name
        check_existing_name(name)
        if len(name) > 64 or not NAME.fullmatch(name):
            result["warnings"].append("Non-standard skill name: some harnesses require 1–64 lowercase letters/digits with single hyphens. The original name is preserved, not rewritten.")
        description = data.get("description")
        if not isinstance(description, str) or not description.strip() or len(description) > 1024:
            raise SkillError("description must contain 1–1024 characters")
        result["description"] = description
        if file.parent.name != name:
            result["warnings"].append("Folder name differs from frontmatter; sharing uses the declared skill name")
        if not body.strip():
            result["warnings"].append("The skill has no instructions below its frontmatter")
        portable = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}
        extras = sorted(set(data) - portable)
        if extras:
            result["warnings"].append("Tool-specific frontmatter may be ignored elsewhere: " + ", ".join(extras))
        if data.get("disable-model-invocation") == "true":
            result["warnings"].append("Source requests manual invocation; sharing preserves that preference")
        if data.get("compatibility"):
            result["warnings"].append("Declared compatibility: " + str(data["compatibility"])[:1000])
        if re.search(r"(?:~|/home/[^/\s]+)/|\$\{?(?:CLAUDE|PI|CODEX)_|\b(?:hyprwiki_|archwiki_|repo_explorer_|questionnaire\b|pi install)", text):
            result["warnings"].append("Instructions reference local paths or tool-specific commands; review before reuse")
        if re.search(r"^!`|context:\s*fork|allowed-tools:", text, re.M):
            result["warnings"].append("Execution, subagent or permission semantics differ between tools")
        for parent in list(file.parent.resolve().parents)[:5] + [file.parent.resolve()]:
            if (parent / ".codex-plugin/plugin.json").is_file():
                result["warnings"].append("Codex plugin skill: linking its files does not install the plugin's apps, MCP tools, runtime resources, authentication, or license permissions. Verify those requirements separately.")
                break
    except (SkillError, OSError, UnicodeError, RecursionError) as exc:
        result["errors"].append(str(exc))
    return result


@dataclass
class SkillSource:
    name: str
    description: str
    file: Path
    directory: Path
    kind: str
    tree: dict
    warnings: list[str]
    entry_hash: str

    @property
    def fingerprint(self) -> str:
        return digest({"tree": self.tree, "entry": self.entry_hash})

    def adapter(self) -> dict:
        entries = {"SKILL.md": symlink_node(self.file)}
        for name in self.tree["entries"]:
            if name != self.file.name:
                entries[name] = symlink_node(self.directory / name)
        return {"kind": "dir", "mode": 0o700, "entries": entries}


def inspect_source(path: Path, tools: list[str] | None = None) -> SkillSource:
    path = path.absolute()
    file = path / "SKILL.md" if path.is_dir() else path
    # Resolve the containing directory, not the contents of a SKILL.md link.
    file = file.parent.resolve(strict=True) / file.name
    info = validate(file)
    if info["errors"]:
        raise SkillError("; ".join(info["errors"]))
    kind = "directory" if file.name == "SKILL.md" else "standalone"
    excluded = set()
    if kind == "standalone":
        for sibling in file.parent.iterdir():
            if sibling == file:
                continue
            if sibling.name == "SKILL.md" or (sibling.is_dir() and (sibling / "SKILL.md").is_file()):
                excluded.add(sibling.name)
            elif sibling.suffix == ".md" and sibling.is_file() and not validate(sibling)["errors"]:
                excluded.add(sibling.name)
        info["warnings"].append(f"Standalone file {file} is exposed through SKILL.md and resource symlinks only. Recheck after adding or removing top-level sibling resources; source text is never rewritten.")
    tree = snapshot(file.parent, links=True, exclude=excluded)
    if tree is None or tree["kind"] != "dir":
        raise SkillError("Skill directory disappeared")
    def has_links(node):
        return node["kind"] == "symlink" or (node["kind"] == "dir" and any(has_links(n) for n in node["entries"].values()))
    if has_links(tree):
        info["warnings"].append("Resource symlinks are preserved, not followed during tree validation. External, missing or cyclic targets may not work in another harness.")
    entry = read_bytes(file.resolve(strict=True), 1024 * 1024)
    text = entry.decode("utf-8")
    selected = tools or []
    other_tools = [tool for tool in selected if tool != "pi"]
    if other_tools and re.search(r"\b(?:archwiki_\w+|hyprwiki_\w+|repo_explorer_explore|questionnaire)\b", text):
        info["warnings"].append("Named Pi integrations appear in the instructions; verify equivalents in " + ", ".join(other_tools) + ". Symlinks do not provide those tools.")
    if any(tool != "claude" for tool in selected) and re.search(r"\$\{?CLAUDE_|^!`|context:\s*fork", text, re.M):
        info["warnings"].append("Claude-specific execution or context syntax may not be honored by other harnesses.")
    if any(tool != "codex" for tool in selected) and re.search(r"\bimage_gen\b|\$CODEX_HOME", text):
        info["warnings"].append("Codex-specific tools or paths appear in this skill; other harnesses may require an explicitly configured equivalent.")
    info["warnings"].append("Compatibility is unverified. Skill names, frontmatter and instructions remain unchanged; required tools, runtimes and permissions are not supplied automatically.")
    return SkillSource(info["name"], info["description"], file, file.parent, kind, tree, info["warnings"], digest(file_node(entry)))


def skill_snapshot(path: Path, alias: str | None = None) -> tuple[str, dict, list[str]]:
    """Compatibility helper for validation; never normalizes or rewrites content."""
    source = inspect_source(path)
    if alias and alias != source.name:
        raise SkillError("Aliases are not supported: symlink sharing preserves the original skill name")
    return source.name, source.tree, source.warnings


@dataclass
class Root:
    path: Path
    tools: tuple[str, ...]
    scope: str
    source: str = "standard folder"
    root_markdown: bool = False


@dataclass
class Inventory:
    skills: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)


def _package_roots(base: Path, scope: str, warnings: list[str]) -> list[Root]:
    result = []
    modules = base / "npm/node_modules"
    if not modules.is_dir():
        return result
    try:
        packages = []
        for child in sorted(modules.iterdir()):
            if child.name.startswith("@") and child.is_dir():
                packages.extend(sorted(child.iterdir()))
            elif not child.name.startswith("."):
                packages.append(child)
        for package in packages:
            manifest = package / "package.json"
            if not manifest.is_file():
                continue
            try:
                data = jsonc.loads(read_bytes(manifest.resolve(), 1024 * 1024).decode())
                config = data.get("pi", {})
                entries = config.get("skills", ["skills"]) if isinstance(config, dict) else ["skills"]
                if not isinstance(entries, list):
                    continue
                # Include excluded resources too: inventory is for reuse, not a claim of loading.
                for entry in entries:
                    if not isinstance(entry, str) or entry.startswith(("!", "-")):
                        continue
                    resource = Path(entry.lstrip("+"))
                    if glob.has_magic(str(resource)):
                        # Scan the static prefix with our bounded walker instead
                        # of glob's unbounded recursive filesystem traversal.
                        prefix = []
                        for part in resource.parts:
                            if glob.has_magic(part):
                                break
                            prefix.append(part)
                        resource = Path(*prefix) if prefix else Path(".")
                    result.append(Root(package / resource, ("pi",), scope, "installed Pi package"))
            except (SkillError, OSError, UnicodeError) as exc:
                warnings.append(f"Cannot inspect package {manifest}: {exc}")
    except OSError as exc:
        warnings.append(f"Cannot inspect installed Pi packages: {exc}")
    return result


def roots(ctx: Context, extra: list[Path], warnings: list[str]) -> list[Root]:
    shared = ("pi", "opencode", "cursor", "codex")
    claude = ("claude", "opencode", "cursor")
    result = [Root(ctx.pi / "skills", ("pi",), "user", root_markdown=True),
              Root(ctx.home / ".agents/skills", shared, "user"),
              Root(ctx.home / ".claude/skills", claude, "user"),
              Root(ctx.config / "opencode/skills", ("opencode",), "user"),
              Root(ctx.home / ".cursor/skills", ("cursor",), "user"),
              Root(ctx.codex / "skills", ("codex", "cursor"), "user", "legacy/system Codex folder")]
    result.extend(Root(item.path, ("codex",), item.scope, "Codex plugin " + item.plugin)
                  for item in plugin_skill_roots(ctx, warnings))
    bases = [(ctx.pi, "user")]
    for project in ctx.ancestors():
        result.extend((Root(project / ".pi/skills", ("pi",), "project", root_markdown=True),
                       Root(project / ".agents/skills", shared, "project"),
                       Root(project / ".claude/skills", claude, "project"),
                       Root(project / ".opencode/skills", ("opencode",), "project"),
                       Root(project / ".cursor/skills", ("cursor",), "project"),
                       Root(project / ".codex/skills", ("codex", "cursor"), "project", "legacy Codex folder")))
        bases.append((project / ".pi", "project"))
    for base, scope in bases:
        result.extend(_package_roots(base, scope, warnings))
        settings = base / "settings.json"
        if settings.is_file():
            try:
                data = jsonc.loads(read_bytes(settings.resolve(), 1024 * 1024).decode())
                for entry in data.get("skills", []):
                    if not isinstance(entry, str):
                        continue
                    raw = entry.lstrip("!+-")
                    if glob.has_magic(raw):
                        warnings.append(f"Pi skill glob requires an explicit source scan: {raw}")
                        continue
                    path = Path(raw.replace("~/", str(ctx.home) + "/", 1))
                    result.append(Root(path if path.is_absolute() else base / path, ("pi",), scope, "Pi settings", True))
                for entry in data.get("packages", []):
                    source = entry if isinstance(entry, str) else entry.get("source", "")
                    if source.startswith(("/", ".", "~")):
                        path = Path(source.replace("~/", str(ctx.home) + "/", 1))
                        result.append(Root(path if path.is_absolute() else base / path, ("pi",), scope, "local Pi package"))
                    elif source.startswith(("git:", "https:", "ssh:")):
                        # Existing git checkouts only. No fetching or package hooks.
                        result.append(Root(base / "git", ("pi",), scope, "installed Pi git packages"))
            except (SkillError, OSError, UnicodeError, TypeError, AttributeError) as exc:
                warnings.append(f"Cannot inspect {settings}: {exc}")
    result.extend(Root(path, (), ctx.scope, "explicit local source", True) for path in extra)
    return result


def discover(ctx: Context, extra: list[Path] | None = None, *, registry=None) -> Inventory:
    result = Inventory()
    found: dict[str, dict] = {}
    visited_roots = set()
    aggregate_count, aggregate_bytes = 0, 0
    inputs = roots(ctx, extra or [], result.warnings)
    if registry is not None:
        for environment in registry.configured_local:
            for candidate in environment.roots:
                inputs.append(Root(candidate.evidence.path, (environment.spec.instance_id,), candidate.scope.value,
                                   "environment registry: " + environment.spec.instance_id,
                                   environment.spec.client.value in ("pi", "omp")))
            result.warnings.extend(environment.warnings)
        result.warnings.append("Registry roots and installed versions are discovery observations; native precedence and runtime loading remain unverified.")
    for root in inputs:
        key = (str(root.path), root.tools, root.scope, root.source)
        if key in visited_roots:
            continue
        visited_roots.add(key)
        seen: set[Path] = set()

        def visit(path: Path, depth: int):
            nonlocal aggregate_count
            aggregate_count += 1
            if aggregate_count > MAX_FILES or depth > MAX_DEPTH:
                raise SkillError(f"Scan limit reached at {path}; choose a narrower collection folder in Scope & sources")
            try:
                real = path.resolve(strict=True)
            except FileNotFoundError:
                if path.is_symlink():
                    result.warnings.append(f"Broken skill symlink: {path}")
                return
            if real in seen:
                return
            seen.add(real)
            if real.is_dir():
                if (path / "SKILL.md").is_file():
                    add(path / "SKILL.md")
                    return
                for child in sorted(path.iterdir()):
                    if child.name in (".git", "__pycache__"):
                        continue
                    if child.is_dir() or child.is_symlink():
                        visit(child, depth + 1)
                    elif child.suffix == ".md" and root.root_markdown:
                        add(child, valid_only=True)
            elif path.suffix == ".md":
                add(path)

        def add(path: Path, *, valid_only=False):
            nonlocal aggregate_bytes
            real = str(path.parent.resolve() / path.name) if path.name == "SKILL.md" else str(path.resolve())
            if real not in found:
                aggregate_bytes += path.stat().st_size
                if aggregate_bytes > MAX_BYTES:
                    raise SkillError("Aggregate skill metadata byte limit reached; choose narrower roots")
                info = validate(path)
                if valid_only and info["errors"]:
                    return
                found[real] = {**info, "id": digest({"path": real})[:12], "tools": [], "locations": [],
                               "runtime_status": "not verified"}
            item = found[real]
            item["tools"] = sorted(set(item["tools"]) | set(root.tools))
            location = {"path": str(path), "scope": root.scope, "source": root.source}
            if location not in item["locations"]:
                item["locations"].append(location)

        try:
            visit(root.path, 0)
        except (OSError, SkillError, RuntimeError) as exc:
            result.warnings.append(f"Cannot fully scan {root.path}: {exc}")
    result.skills = sorted(found.values(), key=lambda item: (item["name"], item["path"]))
    result.warnings.append("Inventory shows local discovery candidates, not runtime enablement. Use Scope & sources to scan custom, nested project or plugin collections. Remote skills are not fetched; no network access is used.")
    return result
