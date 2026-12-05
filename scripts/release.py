#!/usr/bin/env python3
"""Validate and assemble an allowlisted Omarchy source release. Never publish."""
from __future__ import annotations

import argparse
import ast
import configparser
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import struct
import tarfile
import tomllib
from urllib.parse import unquote, urlsplit

ROOT_FILES = ("manifest.json", "SkillManager.qml", "LICENSE", "README.md", "TECHNICAL.md",
              "DEVELOPMENT.md", "SECURITY.md", "CHANGELOG.md", "RELEASE.md", "pyproject.toml",
              "preview.png", ".gitignore")
PUBLIC_DIRS = ("omarchy_skills", "ui", "bin", "tests", "scripts", ".github", "images", "marketplace", "packaging")
SKIP_NAMES = {"__pycache__", ".git", ".venv", "node_modules", ".pytest_cache"}
FORBIDDEN_CLI = ("bin/omarchy-skill-manager", "omarchy_skills/cli.py", "omarchy_skills/__main__.py", "tests/test_cli.py")
LEGACY_ASSETS = ("bin/skill-manager", "bin/skill-manager-backend",
                 "packaging/skill-manager.desktop", "omarchy_skills/qml/skill-manager.svg")
REQUIRED = (*ROOT_FILES, "bin/sync-agent-skills-backend", "ui/Backend.qml", "marketplace/submission.md",
            ".github/workflows/check.yml", "bin/sync-agent-skills", "omarchy_skills/qml/Desktop.qml",
            "omarchy_skills/qml/SkillContent.qml", "omarchy_skills/qml/sync-agent-skills.svg",
            "packaging/sync-agent-skills.desktop", "packaging/arch/PKGBUILD")


def public_files(root: Path) -> list[Path]:
    files = [root / name for name in ROOT_FILES if (root / name).exists()]
    for directory in PUBLIC_DIRS:
        base = root / directory
        if base.is_symlink():
            raise ValueError(f"Release directory is a symlink: {directory}")
        if not base.exists():
            continue
        for path in sorted(base.rglob("*")):
            relative = path.relative_to(root)
            if any(part in SKIP_NAMES for part in relative.parts) or path.suffix in (".pyc", ".pyo"):
                continue
            if path.is_symlink():
                raise ValueError(f"Release contains a symlink: {relative}")
            if path.is_file():
                files.append(path)
    return sorted(set(files), key=lambda path: path.relative_to(root).as_posix())


def check(root: Path) -> dict:
    errors, warnings = [], []
    for name in FORBIDDEN_CLI:
        if (root / name).exists() or (root / name).is_symlink():
            errors.append(f"GUI-only release contains a removed CLI file: {name}")
    for name in LEGACY_ASSETS:
        if (root / name).exists() or (root / name).is_symlink():
            errors.append(f"Release contains a duplicate legacy asset: {name}")
    for name in REQUIRED:
        if not (root / name).is_file() or (root / name).is_symlink():
            errors.append(f"Missing or symlinked required file: {name}")
    try:
        files = public_files(root)
        manifest = json.loads((root / "manifest.json").read_text())
        package = tomllib.loads((root / "pyproject.toml").read_text())
        version = re.search(r'__version__\s*=\s*"([^"]+)"', (root / "omarchy_skills/__init__.py").read_text()).group(1)
        if manifest.get("schemaVersion") != 1 or manifest.get("id") != "firstpick.skill-manager":
            errors.append("Unexpected plugin schema or identity")
        if manifest.get("name") != "SyncAgentSkills" or package["project"].get("name") != "sync-agent-skills":
            errors.append("Unexpected public application or distribution name")
        desktop = configparser.ConfigParser(interpolation=None)
        desktop.read(root / "packaging/sync-agent-skills.desktop")
        if not desktop.has_section("Desktop Entry") or any(
            desktop["Desktop Entry"].get(key) != value for key, value in
            {"Name": "SyncAgentSkills", "Exec": "sync-agent-skills", "Icon": "sync-agent-skills", "Type": "Application"}.items()
        ):
            errors.append("Desktop application identity is inconsistent")
        for field in ("name", "author", "description", "version"):
            if not isinstance(manifest.get(field), str) or not manifest[field].strip():
                errors.append(f"Invalid manifest field: {field}")
        if manifest.get("license") != "MIT" or package["project"].get("license") != "MIT":
            errors.append("MIT license metadata is inconsistent")
        if not manifest["version"] == package["project"]["version"] == version:
            errors.append("Manifest, package and backend versions differ")
        if package["project"].get("scripts"):
            errors.append("GUI-only distribution must not publish Python console entrypoints")
        if package["project"].get("gui-scripts") != {"sync-agent-skills": "omarchy_skills.desktop:main"}:
            errors.append("Only the sync-agent-skills desktop GUI entrypoint is allowed")
        if manifest.get("kinds") != ["panel"] or manifest.get("entryPoints") != {"panel": "SkillManager.qml"}:
            errors.append("The manifest must declare the tested native panel")
        if "MIT License" not in (root / "LICENSE").read_text():
            errors.append("Missing MIT license text")
        public = {path.relative_to(root).as_posix() for path in files}
        for path in files:
            relative = path.relative_to(root).as_posix()
            if path.is_symlink():
                errors.append(f"Symlink: {relative}")
            if path.suffix == ".png":
                blob = path.read_bytes()
                if blob[:8] != b'\x89PNG\r\n\x1a\n' or len(blob) < 24:
                    errors.append(f"Invalid PNG: {relative}")
                else:
                    width, height = struct.unpack('>II', blob[16:24])
                    if len(blob) > 50_000_000 or width * height > 40_000_000:
                        errors.append(f"Preview exceeds marketplace limits: {relative}")
                continue
            try:
                text = path.read_text()
            except UnicodeError:
                errors.append(f"Unexpected binary in source release: {relative}")
                continue
            if path.suffix == ".py":
                ast.parse(text, filename=relative)
            if ("/home/" + "firstpick/") in text or ("/tmp/" + "skill-manager-live-check-") in text:
                errors.append(f"Machine-local path in public file: {relative}")
            if any(line.rstrip() != line for line in text.splitlines()):
                errors.append(f"Trailing whitespace: {relative}")
            if path.suffix == ".md":
                if sum(line.startswith('```') for line in text.splitlines()) % 2:
                    errors.append(f"Unbalanced code fence: {relative}")
                for link in re.findall(r'\[[^\]]*\]\(([^)]+)\)', text):
                    target = urlsplit(link)
                    if target.scheme or not target.path:
                        continue
                    resolved = (path.parent / unquote(target.path)).resolve()
                    if not resolved.is_relative_to(root.resolve()) or resolved.relative_to(root.resolve()).as_posix() not in public:
                        errors.append(f"Link does not ship: {relative} -> {link}")
        warnings.append("Public GitHub repository, owner attestations, exact-commit marketplace scan and maintainer approval are separate publication gates.")
        return {"status": "PASS" if not errors else "FAIL", "version": version, "files": len(files), "errors": errors, "notes": warnings}
    except (OSError, ValueError, KeyError, AttributeError, SyntaxError, configparser.Error) as exc:
        errors.append(str(exc))
        return {"status": "FAIL", "errors": errors, "notes": warnings}


def build(root: Path, output: Path) -> dict:
    result = check(root)
    if result["errors"]:
        raise ValueError("Release validation failed: " + "; ".join(result["errors"]))
    name = "sync-agent-skills-" + result["version"]
    stage = output / name
    archive = output / (name + ".tar.gz")
    if stage.exists() or archive.exists():
        raise ValueError("Refusing to overwrite an existing release; choose a fresh --output directory")
    output.mkdir(parents=True, exist_ok=True)
    stage.mkdir()
    files = public_files(root)
    hashes = {}
    for path in files:
        relative = path.relative_to(root)
        target = stage / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        blob = path.read_bytes()
        target.write_bytes(blob)
        mode = 0o755 if path.stat().st_mode & 0o111 else 0o644
        target.chmod(mode)
        hashes[relative.as_posix()] = hashlib.sha256(blob).hexdigest()
    with archive.open("xb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as compressed:
            with tarfile.open(mode="w", fileobj=compressed) as tar:
                for path in files:
                    relative = path.relative_to(root)
                    staged = stage / relative
                    blob = staged.read_bytes()
                    info = tarfile.TarInfo(name + "/" + relative.as_posix())
                    info.size, info.mode, info.mtime = len(blob), staged.stat().st_mode & 0o777, 0
                    info.uid = info.gid = 0
                    info.uname = info.gname = ""
                    tar.addfile(info, io.BytesIO(blob))
    checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
    (output / (archive.name + ".sha256")).write_text(checksum + "  " + archive.name + "\n")
    (output / "release-files.json").write_text(json.dumps(hashes, indent=2) + "\n")
    return {"status": "built", "archive": str(archive), "sourceFolder": str(stage), "sha256": checksum, "files": len(files)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    try:
        result = build(root, args.output or root / "dist") if args.build else check(root)
        print(json.dumps(result, indent=2))
        return 1 if result.get("errors") else 0
    except (OSError, ValueError) as exc:
        print(json.dumps({"status": "FAIL", "errors": [str(exc)]}, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
