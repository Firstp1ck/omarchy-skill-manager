"""Read-only installed-release qualification and explicitly requested version inspection.

Caller version/runtime reports never authorize edits. Inspection results stay in
one Bridge process; neither the catalog nor a request can manufacture them.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import resource
import signal
import stat
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from . import environments as envs, native_settings as native
from .common import SkillError, read_bytes

PACKAGES = {
    "codex": ("@openai/codex", "0.174.0"),
    "pi": ("@earendil-works/pi-coding-agent", "1.8.0"),
    "gemini": ("@google/gemini-cli", "0.71.1"),
    "omp": ("@oh-my-pi/pi-coding-agent", "19.2.1"),
    "claude": ("@anthropic-ai/claude-code", None),
    "opencode": ("opencode-ai", "1.19.6"),
}
MAX_EXECUTABLE = 512 * 1024 * 1024
INSPECTION_TTL = 300


def executable_stamp(path):
    """Hash a bounded regular executable, retaining route, identity and metadata."""
    resolved = path.resolve(strict=True)
    info = resolved.stat()
    if not stat.S_ISREG(info.st_mode) or not os.access(resolved, os.X_OK) or info.st_size > MAX_EXECUTABLE:
        raise SkillError("Native executable is missing, not executable, or exceeds the 512 MiB inspection bound")
    digest = hashlib.sha256()
    fd = os.open(resolved, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        opened = os.fstat(fd)
        if not stat.S_ISREG(opened.st_mode) or (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
            raise SkillError("Native executable identity changed before inspection")
        remaining = MAX_EXECUTABLE + 1
        with os.fdopen(fd, "rb", closefd=False) as stream:
            while remaining:
                chunk = stream.read(min(1024 * 1024, remaining))
                if not chunk:
                    break
                digest.update(chunk)
                remaining -= len(chunk)
        if remaining == 0:
            raise SkillError("Native executable exceeded the 512 MiB inspection bound")
        after = os.fstat(fd)
    finally:
        os.close(fd)
    def identity(value):
        return value.st_dev, value.st_ino, value.st_size, value.st_mode, value.st_mtime_ns, value.st_ctime_ns
    stamp = identity(info)
    if stamp != identity(after) or path.resolve(strict=True) != resolved or identity(resolved.stat()) != stamp:
        raise SkillError("Native executable changed during inspection")
    return str(resolved), stamp, digest.hexdigest()


def contract(client, version, evidence):
    if client not in PACKAGES:
        raise SkillError(f"{client}: no inspected native activation format")
    editor = "opencode-v1" if client == "opencode" else client
    if client == "opencode" and version != "1.19.6":
        raise SkillError("OpenCode needs inspected installed v1 1.19.6 correspondence; no installed v2 release is qualified")
    result = native.VersionContract(editor, version, native.FORMATS[editor], evidence)
    native.validate_records(result, "qualification", ())
    return result


@dataclass(frozen=True)
class Inspection:
    environment_id: str
    executable: Path
    stamp: tuple
    version: str
    created: float


def _executable(environment):
    if environment.spec.client.value not in PACKAGES or environment.executable is None or environment.availability is not envs.Availability.LOCAL:
        raise SkillError(f"{environment.spec.instance_id}: supported installed native executable required")
    return environment.executable.path


def inspect(environment, *, clock=time.monotonic):
    """Explicit operation only. Run exactly --version in disposable HOME/config/cache."""
    path = _executable(environment)
    stamp = executable_stamp(path)
    # The package manager's standalone clients are ELF/Mach-O binaries or a
    # documented node entrypoint. Shell launchers can change config/arguments.
    if read_bytes_prefix(Path(stamp[0]), 4) not in (b"\x7fELF", b"\xcf\xfa\xed\xfe", b"\xfe\xed\xfa\xcf"):
        raise SkillError("Standalone inspection requires a native binary; install a documented package for scripts/custom launchers")
    with tempfile.TemporaryDirectory(prefix="native-version-") as folder:
        boundary = Path(folder)
        env = {"HOME": folder, "XDG_CONFIG_HOME": str(boundary / "config"),
               "XDG_DATA_HOME": str(boundary / "data"), "XDG_CACHE_HOME": str(boundary / "cache"),
               "TMPDIR": folder, "PATH": "/usr/bin:/bin", "LANG": "C", "NO_COLOR": "1"}
        output = boundary / "version.txt"
        with output.open("wb") as stream:
            process = subprocess.Popen([str(path), "--version"], cwd=folder, env=env,
                                       stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT,
                                       start_new_session=True,
                                       preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (4096, 4096)))
            try:
                deadline = time.monotonic() + 5
                while process.poll() is None:
                    if output.stat().st_size > 4096 or time.monotonic() >= deadline:
                        raise SkillError("Native version inspection exceeded five seconds or 4096 output bytes")
                    time.sleep(0.02)
                if process.returncode != 0:
                    raise SkillError("Native --version inspection failed; no qualification was retained")
            finally:
                # Also stop descendants that inherited our output descriptor.
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
        value = read_bytes(output, 4096).decode("utf-8").strip()
    patterns = {"codex": r"codex-cli (\d+\.\d+\.\d+)", "pi": r"(\d+\.\d+\.\d+)",
                "omp": r"(?:omp )?(\d+\.\d+\.\d+)", "gemini": r"(\d+\.\d+\.\d+)",
                "claude": r"(\d+\.\d+\.\d+) \(Claude Code\)", "opencode": r"(\d+\.\d+\.\d+)"}
    match = re.fullmatch(patterns[environment.spec.client.value], value)
    if match is None:
        raise SkillError("Unrecognized native --version response; no qualification was retained")
    version = match[1]
    contract(environment.spec.client.value, version, "Explicit isolated --version and guarded executable")
    if executable_stamp(path) != stamp:
        raise SkillError("Native executable changed during --version inspection")
    return Inspection(environment.spec.instance_id, path, stamp, version, clock())


def read_bytes_prefix(path, count):
    with path.open("rb") as stream:
        return stream.read(count)



def _codex_payload(root, version, observe):
    """The inspected npm launcher delegates to a separate platform executable."""
    architecture = {"x86_64": ("x64", "x86_64-unknown-linux-musl"),
                    "aarch64": ("arm64", "aarch64-unknown-linux-musl")}.get(platform.machine())
    if sys.platform != "linux" or architecture is None:
        raise SkillError("Codex npm native payload layout is only qualified for inspected Linux x64/arm64 packages")
    cpu, target = architecture
    alias = f"@openai/codex-linux-{cpu}"
    payload = None
    for ancestor in (root, *root.parents):
        if len(ancestor.parts) > 32:
            raise SkillError("Codex package lookup exceeds bounded module ancestry")
        if ancestor.name == "node_modules":
            continue
        manifest = ancestor / "node_modules" / alias / "package.json"
        raw = observe(manifest)
        if raw is None:
            continue
        package = json.loads(raw)
        if (not isinstance(package, dict) or package.get("name") != "@openai/codex"
                or package.get("version") != f"{version}-linux-{cpu}"
                or package.get("os") != ["linux"] or package.get("cpu") != [cpu]):
            raise SkillError("Codex launcher and installed native payload release/platform disagree")
        payload = manifest.parent / "vendor" / target
        break
    if payload is None:
        payload = root / "vendor" / target
    raw = observe(payload / "codex-package.json")
    expected = {"layoutVersion": 1, "version": version, "target": target, "variant": "codex",
                "entrypoint": "bin/codex", "resourcesDir": "codex-resources", "pathDir": "codex-path"}
    if raw is None or json.loads(raw) != expected:
        raise SkillError("Codex native payload layout/version needs inspected package correspondence")
    binary = payload / "bin/codex"
    return {binary: executable_stamp(binary)}

def qualify(environment, observe, inspections=(), *, clock=time.monotonic):
    """Bind the actual executable to installed metadata, or private fresh inspection."""
    path = _executable(environment)
    stamp = executable_stamp(path)
    physical = Path(stamp[0])
    name, _ = PACKAGES[environment.spec.client.value]
    for parent in list(physical.parents)[:5]:
        manifest = parent / "package.json"
        raw = observe(manifest)
        if raw is None:
            continue
        try:
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("invalid installed package metadata")
            if data.get("name") != name:
                continue
            binary = data.get("bin", {})
            entry = binary.get(environment.spec.client.value) if isinstance(binary, dict) else binary
            if not isinstance(entry, str) or Path(entry).is_absolute() or ".." in Path(entry).parts:
                raise ValueError("invalid installed binary mapping")
            if (parent / entry).resolve(strict=True) != physical:
                raise ValueError("binary does not correspond to installed package")
            version = data["version"]
            result = contract(environment.spec.client.value, version, f"Installed {name} package/bin correspondence")
            extra = _codex_payload(parent, version, observe) if environment.spec.client is envs.Client.CODEX else {}
            return result, path, stamp, extra
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise SkillError(f"{environment.spec.instance_id}: installed package/bin correspondence is invalid") from exc
    for evidence in inspections:
        if (isinstance(evidence, Inspection) and evidence.environment_id == environment.spec.instance_id
                and evidence.executable == path and evidence.stamp == stamp
                and 0 <= clock() - evidence.created <= INSPECTION_TTL):
            return contract(environment.spec.client.value, evidence.version, "Private explicit isolated --version observation"), path, stamp, {}
    raise SkillError(f"{environment.spec.instance_id}: no matching installed package/bin version evidence; explicitly inspect-native, then preview within 300 seconds")
