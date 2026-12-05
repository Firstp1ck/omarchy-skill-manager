"""Read-only client inventory. Candidate contracts never authorize mutations.

This module deliberately does not import the catalog, policy, GUI or client SDKs.
It does not execute clients or inspect T3's private configuration.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Mapping

from .common import Context, SkillError, read_bytes

CONTRACT_REVISION = 1
MAX_INSTANCES = 128
MAX_PATH_ENTRIES = 64
MAX_CONFIG_BYTES = 256 * 1024
MAX_INVENTORY_CONFIG_BYTES = 8 * 1024 * 1024
MAX_PROBES = 8192
LEGACY_IDS = ("pi", "opencode", "claude", "cursor", "codex")


class Client(str, Enum):
    PI = "pi"
    OMP = "omp"
    CODEX = "codex"
    CHATGPT_LOCAL = "chatgpt-local"
    CHATGPT_ACCOUNT = "chatgpt-account"
    CLAUDE = "claude"
    CLAUDE_CODE_DESKTOP = "claude-code-desktop"
    CLAUDE_APP = "claude-app"
    GEMINI = "gemini"
    GEMINI_CONSUMER = "gemini-consumer"
    ANTIGRAVITY_APP = "antigravity-app"
    ANTIGRAVITY_CLI = "antigravity-cli"
    ANTIGRAVITY_IDE = "antigravity-ide"
    CURSOR = "cursor"
    OPENCODE = "opencode"
    T3 = "t3"


def client_id(value: str | Client) -> Client:
    aliases = {"codex-cli": "codex", "claude-code": "claude", "gemini-cli": "gemini",
               "oh-my-pi": "omp", "chatgpt-desktop": "chatgpt-local"}
    try:
        return Client(aliases.get(value, value))
    except (ValueError, TypeError) as exc:
        raise SkillError(f"Unknown environment client: {value!r}") from exc


class Scope(str, Enum):
    USER = "user"
    PROJECT = "project"
    ACCOUNT = "account"


class Mode(str, Enum):
    UNKNOWN = "unknown"
    TUI = "tui"
    RPC = "rpc"
    ACP = "acp"
    PRINT = "print"
    JSON = "json"
    APP = "app"
    IDE = "ide"
    ACCOUNT = "account"


class Availability(str, Enum):
    LOCAL = "local"
    UNAVAILABLE = "unavailable"
    MANUAL = "manual"
    CLOUD = "cloud"


class Status(str, Enum):
    CANDIDATE = "candidate"
    UNVERIFIED = "unverified"
    UNSUPPORTED = "unsupported"
    MANUAL = "manual"


class RootKind(str, Enum):
    NATIVE = "native"
    SHARED = "shared"
    LEGACY = "legacy"
    SYSTEM = "system"
    EXPLICIT = "explicit"


class Operation(str, Enum):
    DISCOVER = "discover"
    LINK = "link"
    NATIVE_DISABLE = "native-disable"
    RUNTIME_PROFILE = "runtime-profile"
    POLICY_REFRESH = "policy-refresh"
    CATALOG_REFRESH = "catalog-refresh"
    ACCOUNT_SYNC = "account-sync"


class Presence(str, Enum):
    UNKNOWN = "unknown"
    PRESENT = "present"
    ABSENT = "absent"
    DISABLED = "disabled"


def _text(value: str, label: str, *, limit: int = 512) -> None:
    if not isinstance(value, str) or not value or len(value) > limit or any(ord(c) < 32 for c in value):
        raise SkillError(f"Invalid {label}")


def _enum(value: Enum, enum: type[Enum], label: str) -> None:
    if not isinstance(value, enum):
        raise SkillError(f"Invalid {label}: {value!r}")


def _path(value: Path, label: str) -> None:
    if not isinstance(value, Path) or not value.is_absolute() or ".." in value.parts:
        raise SkillError(f"{label} must be an absolute normalized path")
    _text(str(value), label, limit=4096)
    if len(value.parts) > 64:
        raise SkillError(f"{label} exceeds 64 path components")


@dataclass(frozen=True)
class VersionEvidence:
    value: str | None = None
    source: str = "Not probed; client execution is disabled during inventory"

    def __post_init__(self) -> None:
        _text(self.source, "version evidence")
        if self.value is not None:
            _text(self.value, "reported version", limit=128)


@dataclass(frozen=True)
class RuntimeObservation:
    """Caller-supplied host readback, not an enforcement certificate."""

    extension: Presence = Presence.UNKNOWN
    extension_active: bool | None = None
    extension_version: str | None = None
    utility_version: str | None = None
    source: str = "No supported runtime readback"
    process_id: int | None = None
    ownership_marker: str | None = None
    launcher_store_verified: bool = False
    native_no_skills: bool | None = None
    model_provider: str | None = None
    model_id: str | None = None

    def __post_init__(self) -> None:
        _enum(self.extension, Presence, "extension presence")
        _text(self.source, "runtime observation source")
        for name in ("extension_version", "utility_version", "ownership_marker", "model_provider", "model_id"):
            if (value := getattr(self, name)) is not None:
                _text(value, name)
        if self.process_id is not None and (type(self.process_id) is not int or self.process_id <= 0):
            raise SkillError("Invalid runtime process ID")
        if (type(self.launcher_store_verified) is not bool
                or any(value is not None and type(value) is not bool for value in (self.native_no_skills, self.extension_active))):
            raise SkillError("Invalid runtime verification flag")
        if (self.model_provider is None) != (self.model_id is None):
            raise SkillError("Exact model evidence needs both provider and model ID")


@dataclass(frozen=True)
class InstanceSpec:
    """An explicitly retained profile; paths refer to its named host only.

    T3 requires both a provider instance ID and its execution client. A model
    provider in RuntimeObservation never selects a client adapter.
    """

    instance_id: str
    client: Client
    host: str = "local"
    scope: Scope = Scope.USER
    mode: Mode = Mode.UNKNOWN
    profile: str | None = None
    config_root: Path | None = None
    skill_roots: tuple[Path, ...] = ()
    config_files: tuple[Path, ...] = ()
    executable: Path | None = None
    policy_store: Path | None = None
    provider_instance: str | None = None
    execution_client: Client | None = None
    version: VersionEvidence = field(default_factory=VersionEvidence)
    runtime: RuntimeObservation = field(default_factory=RuntimeObservation)

    def __post_init__(self) -> None:
        if not isinstance(self.instance_id, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}", self.instance_id):
            raise SkillError("Invalid environment instance ID")
        _enum(self.client, Client, "client")
        if self.instance_id in {client.value for client in Client} and self.instance_id != self.client.value:
            raise SkillError("Reserved default instance ID belongs to another client")
        _enum(self.scope, Scope, "scope")
        _enum(self.mode, Mode, "mode")
        _text(self.host, "host", limit=128)
        if self.profile is not None and (not isinstance(self.profile, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", self.profile) or self.profile in (".", "..")):
            raise SkillError("Invalid profile")
        for name in ("config_root", "executable", "policy_store"):
            if (value := getattr(self, name)) is not None:
                _path(value, name)
        for name in ("skill_roots", "config_files"):
            values = getattr(self, name)
            if not isinstance(values, tuple) or len(values) > 32:
                raise SkillError(f"{name} must be a bounded immutable tuple")
            for value in values:
                _path(value, name)
        if not isinstance(self.version, VersionEvidence) or not isinstance(self.runtime, RuntimeObservation):
            raise SkillError("Invalid version/runtime evidence")
        if self.client is Client.T3:
            _enum(self.execution_client, Client, "T3 execution client")
            if self.execution_client not in (Client.PI, Client.OMP, Client.CODEX, Client.CLAUDE, Client.ANTIGRAVITY_CLI, Client.OPENCODE):
                raise SkillError("T3 needs a supported execution client")
            _text(self.provider_instance, "T3 provider instance", limit=128)
        elif self.provider_instance is not None or self.execution_client is not None:
            raise SkillError("Provider instance/execution client belong to T3 instances only")
        account = self.client in _ACCOUNT_CLIENTS
        if account != (self.scope is Scope.ACCOUNT):
            raise SkillError("Account clients require account scope; local clients require user/project scope")
        if account and self.mode not in (Mode.UNKNOWN, Mode.ACCOUNT, Mode.APP):
            raise SkillError("Invalid account client mode")
        if not account and self.mode is Mode.ACCOUNT:
            raise SkillError("Invalid local client mode")
        gui_modes = (Mode.UNKNOWN, Mode.APP, Mode.IDE)
        if self.client in (Client.CHATGPT_LOCAL, Client.CLAUDE_CODE_DESKTOP, Client.CURSOR,
                           Client.ANTIGRAVITY_APP, Client.ANTIGRAVITY_IDE) and self.mode not in gui_modes:
            raise SkillError("Invalid GUI client mode")
        if self.client in (Client.PI, Client.OMP, Client.CODEX, Client.CLAUDE, Client.GEMINI,
                           Client.OPENCODE, Client.ANTIGRAVITY_CLI, Client.T3) and self.mode in (Mode.APP, Mode.IDE):
            raise SkillError("Invalid execution client mode")
        engine = self.execution_client or self.client
        if self.policy_store is not None and engine not in (Client.PI, Client.OMP):
            raise SkillError("Runtime policy stores belong to Pi/OMP only")


_ACCOUNT_CLIENTS = frozenset((Client.CHATGPT_ACCOUNT, Client.CLAUDE_APP, Client.GEMINI_CONSUMER))
_MANUAL_CLIENTS = frozenset((Client.CHATGPT_LOCAL, Client.CLAUDE_CODE_DESKTOP))
_BINARIES = {
    Client.PI: ("pi",), Client.OMP: ("omp",), Client.CODEX: ("codex",),
    Client.CLAUDE: ("claude",), Client.GEMINI: ("gemini",),
    Client.ANTIGRAVITY_APP: ("antigravity",), Client.ANTIGRAVITY_IDE: ("antigravity-ide",),
    Client.ANTIGRAVITY_CLI: ("agy",), Client.CURSOR: ("cursor",),
    Client.OPENCODE: ("opencode",), Client.CHATGPT_LOCAL: ("chatgpt",),
}


@dataclass(frozen=True)
class PathEvidence:
    path: Path
    physical: Path | None
    kind: str
    identity: tuple[int, ...] = ()
    digest: str | None = None
    route: tuple[tuple[str, str], ...] = ()
    error: str | None = None

    def __post_init__(self) -> None:
        _path(self.path, "evidence path")
        if self.physical is not None:
            _path(self.physical, "physical evidence path")
        if self.kind not in ("missing", "file", "directory", "symlink", "special", "unreadable", "remote"):
            raise SkillError("Invalid evidence kind")
        if not isinstance(self.identity, tuple) or not isinstance(self.route, tuple):
            raise SkillError("Path evidence must be immutable")
        if self.identity and (len(self.identity) != 6 or any(type(value) is not int for value in self.identity)):
            raise SkillError("Invalid path identity")
        if self.digest is not None and not re.fullmatch(r"[0-9a-f]{64}", self.digest):
            raise SkillError("Invalid configuration digest")
        for entry in self.route:
            if not isinstance(entry, tuple) or len(entry) != 2 or any(not isinstance(value, str) for value in entry):
                raise SkillError("Invalid immutable path route")


@dataclass(frozen=True)
class Root:
    evidence: PathEvidence
    scope: Scope
    kind: RootKind
    destination_candidate: bool
    basis: str

    def __post_init__(self) -> None:
        if not isinstance(self.evidence, PathEvidence):
            raise SkillError("Invalid root evidence")
        _enum(self.scope, Scope, "root scope")
        _enum(self.kind, RootKind, "root kind")
        if type(self.destination_candidate) is not bool:
            raise SkillError("Invalid destination candidate flag")
        _text(self.basis, "root basis")


@dataclass(frozen=True)
class Capability:
    operation: Operation
    status: Status
    mechanism: str
    reason: str
    requirements: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _enum(self.operation, Operation, "operation")
        _enum(self.status, Status, "capability status")
        _text(self.mechanism, "mechanism")
        _text(self.reason, "capability reason")
        if not isinstance(self.requirements, tuple):
            raise SkillError("Capability requirements must be immutable")
        for requirement in self.requirements:
            _text(requirement, "capability requirement")

    @property
    def authorizes_write(self) -> bool:
        return False


@dataclass(frozen=True)
class RuntimeContract:
    store: PathEvidence
    observation: RuntimeObservation
    candidate_status: Status
    reason: str
    identity: str
    policy_refresh: str
    catalog_refresh: str
    selection: str = "whole-name-whitelist"
    inherit: str = "null inherits the whole lower selection; [] selects none"
    precedence: tuple[str, ...] = ("session-branch", "exact-provider-model", "global", "native-runtime-default")
    scopes: tuple[str, ...] = ("session", "exact-model", "global")
    inspected_extension: str = "0.3.1"
    inspected_utility: str = "0.3.3"

    def __post_init__(self) -> None:
        if not isinstance(self.store, PathEvidence) or not isinstance(self.observation, RuntimeObservation):
            raise SkillError("Invalid runtime contract evidence")
        _enum(self.candidate_status, Status, "runtime status")
        for name in ("reason", "identity", "policy_refresh", "catalog_refresh"):
            _text(getattr(self, name), name)
        if (self.selection != "whole-name-whitelist" or self.scopes != ("session", "exact-model", "global")
                or self.precedence != ("session-branch", "exact-provider-model", "global", "native-runtime-default")
                or self.inherit != "null inherits the whole lower selection; [] selects none"
                or self.inspected_extension != "0.3.1" or self.inspected_utility != "0.3.3"):
            raise SkillError("Runtime semantics differ from the inspected contract")


@dataclass(frozen=True)
class Environment:
    spec: InstanceSpec
    profile: str
    configured: bool
    availability: Availability
    membership_reasons: tuple[str, ...]
    executable: PathEvidence | None
    detection: tuple[PathEvidence, ...]
    configuration: tuple[PathEvidence, ...]
    roots: tuple[Root, ...]
    capabilities: tuple[Capability, ...]
    native_identity: str
    runtime: RuntimeContract | None = None
    external_layers: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.spec, InstanceSpec) or type(self.configured) is not bool:
            raise SkillError("Invalid environment identity/membership")
        _text(self.profile, "resolved profile", limit=64)
        _text(self.native_identity, "native identity")
        _enum(self.availability, Availability, "availability")
        for name, item_type in (("detection", PathEvidence), ("configuration", PathEvidence), ("roots", Root), ("capabilities", Capability),
                                ("membership_reasons", str), ("external_layers", str), ("warnings", str)):
            values = getattr(self, name)
            if not isinstance(values, tuple) or any(not isinstance(value, item_type) for value in values):
                raise SkillError(f"Invalid immutable environment {name}")
        if self.executable is not None and not isinstance(self.executable, PathEvidence):
            raise SkillError("Invalid executable evidence")
        if self.runtime is not None and not isinstance(self.runtime, RuntimeContract):
            raise SkillError("Invalid runtime contract")
        if {item.operation for item in self.capabilities} != set(Operation) or len(self.capabilities) != len(Operation):
            raise SkillError("Environment needs exactly one capability per operation")

    def capability(self, operation: Operation) -> Capability:
        return next(capability for capability in self.capabilities if capability.operation is operation)


def _json_value(value):
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {key: _json_value(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_json_value(item) for item in value]
    return value


@dataclass(frozen=True)
class RegistrySnapshot:
    local_host: str
    context: tuple[str | None, ...]
    inputs: tuple[tuple[str, str], ...]
    environments: tuple[Environment, ...]
    contract_revision: int = CONTRACT_REVISION

    def __post_init__(self) -> None:
        _text(self.local_host, "local host", limit=128)
        if not isinstance(self.environments, tuple) or any(not isinstance(value, Environment) for value in self.environments):
            raise SkillError("Invalid immutable inventory")
        if len({value.spec.instance_id for value in self.environments}) != len(self.environments):
            raise SkillError("Duplicate inventory instance")
        if not isinstance(self.context, tuple) or not isinstance(self.inputs, tuple) or self.contract_revision != CONTRACT_REVISION:
            raise SkillError("Invalid inventory evidence revision")
        for value in self.context:
            if value is not None and not isinstance(value, str):
                raise SkillError("Invalid context evidence")
        for entry in self.inputs:
            if not isinstance(entry, tuple) or len(entry) != 2 or any(not isinstance(value, str) for value in entry):
                raise SkillError("Invalid launcher evidence")

    @property
    def configured_local(self) -> tuple[Environment, ...]:
        return tuple(item for item in self.environments if item.configured and
                     item.spec.host == self.local_host and item.spec.scope is not Scope.ACCOUNT)

    def as_dict(self) -> dict:
        return _json_value(asdict(self))

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(json.dumps(self.as_dict(), sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def readers_for(self, path: Path) -> tuple[str, ...]:
        """Known configured readers only; does not certify effective loading."""
        _path(path, "reader lookup")
        physical = _lookup_physical(path, "reader lookup")
        return tuple(item.spec.instance_id for item in self.configured_local if any(
            root.evidence.physical is not None and physical.is_relative_to(root.evidence.physical)
            for root in item.roots))

    def policy_consumers(self, store: Path) -> tuple[str, ...]:
        _path(store, "policy store lookup")
        physical = _lookup_physical(store, "policy consumer lookup")
        return tuple(item.spec.instance_id for item in self.configured_local if item.runtime is not None
                     and item.runtime.store.physical == physical)


def guard_snapshot(expected: RegistrySnapshot, observed: RegistrySnapshot) -> None:
    """Re-detect with the same inputs at apply time, then compare the entire set."""
    if expected.fingerprint != observed.fingerprint:
        raise SkillError("Environment evidence changed; rebuild the all/only preview")


def _lookup_physical(path: Path, operation: str) -> Path:
    try:
        try:
            path.stat()
        except FileNotFoundError:
            pass
        return path.resolve()
    except (OSError, RuntimeError) as exc:
        raise SkillError(f"Cannot resolve {operation} path: {path}") from exc


class _Probe:
    def __init__(self):
        self.remaining = MAX_PROBES
        self.bytes_remaining = MAX_INVENTORY_CONFIG_BYTES
        self.cache: dict[tuple[Path, bool], PathEvidence] = {}

    def path(self, path: Path, *, content: bool = False) -> PathEvidence:
        _path(path, "probe path")
        key = (path, content)
        if key in self.cache:
            return self.cache[key]
        self.remaining -= 1
        if self.remaining < 0:
            raise SkillError("Environment inventory probe budget exceeded")
        route = []
        try:
            for ancestor in (*reversed(path.parents), path):
                try:
                    info = ancestor.lstat()
                except FileNotFoundError:
                    break
                if stat.S_ISLNK(info.st_mode):
                    route.append((str(ancestor), os.readlink(ancestor)))
            physical = path.resolve()
            try:
                info = path.stat()
            except FileNotFoundError:
                result = PathEvidence(path, physical, "missing", route=tuple(route))
            else:
                kind = "directory" if stat.S_ISDIR(info.st_mode) else "file" if stat.S_ISREG(info.st_mode) else "special"
                identity = (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
                digest, error = None, None
                if content and kind == "file":
                    try:
                        limit = min(MAX_CONFIG_BYTES, self.bytes_remaining)
                        if info.st_size > limit:
                            raise SkillError(f"Fingerprint byte limit is {limit}")
                        data = read_bytes(physical, limit)
                        self.bytes_remaining -= len(data)
                        digest = hashlib.sha256(data).hexdigest()
                    except (OSError, SkillError) as exc:
                        error = f"Configuration cannot be fingerprinted: {type(exc).__name__}"
                elif content:
                    error = "Configuration is not a regular file"
                result = PathEvidence(path, physical, kind, identity, digest, tuple(route), error)
        except (OSError, RuntimeError) as exc:
            result = PathEvidence(path, None, "unreadable", route=tuple(route), error=type(exc).__name__)
        self.cache[key] = result
        return result


_ENV_KEYS = ("PATH", "OMP_PROFILE", "PI_PROFILE", "PI_CONFIG_DIR", "PI_CODING_AGENT_DIR", "PI_CONFIG_FILES",
             "CLAUDE_CONFIG_DIR", "OPENCODE_CONFIG_DIR", "OPENCODE_CONFIG", "GEMINI_CLI_HOME",
             "GEMINI_HOME", "PI_WEBUI_SETTINGS_FILE", "CODEX_HOME", "CODEX_CONFIG", "CODEX_PROFILE",
             "CLAUDE_CODE_SETTINGS", "CLAUDE_CODE_ADDITIONAL_DIRECTORIES", "GEMINI_CLI_SYSTEM_SETTINGS_PATH",
             "GEMINI_CLI_SYSTEM_DEFAULTS_PATH", "OPENCODE_CONFIG_CONTENT")


def _env_path(env: Mapping[str, str], key: str, default: Path, ctx: Context) -> Path:
    value = env.get(key)
    if not value:
        return default
    if value == "~" or value.startswith("~/"):
        value = str(ctx.home) + value[1:]
    result = Path(value)
    _path(result, key)
    return result


def _profile(spec: InstanceSpec, env: Mapping[str, str]) -> str:
    if spec.profile is not None:
        return spec.profile
    if (spec.execution_client or spec.client) is Client.OMP:
        profile = env.get("OMP_PROFILE", env.get("PI_PROFILE", "default")).strip() or "default"
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", profile) or profile in (".", ".."):
            raise SkillError("Invalid OMP profile override")
        return profile
    return "default"


def _base(ctx: Context, spec: InstanceSpec, env: Mapping[str, str]) -> Path | None:
    if spec.config_root is not None:
        return spec.config_root
    client = spec.execution_client or spec.client
    if client is Client.PI:
        return ctx.pi
    if client is Client.OMP:
        omp = _env_path(env, "PI_CONFIG_DIR", ctx.home / ".omp", ctx)
        profile = _profile(spec, env)
        if profile != "default":
            return omp / "profiles" / profile / "agent"
        return _env_path(env, "PI_CODING_AGENT_DIR", omp / "agent", ctx)
    if client is Client.CODEX:
        return ctx.codex
    if client is Client.CLAUDE:
        return _env_path(env, "CLAUDE_CONFIG_DIR", ctx.home / ".claude", ctx)
    if client is Client.CURSOR:
        return ctx.home / ".cursor"
    if client is Client.OPENCODE:
        return _env_path(env, "OPENCODE_CONFIG_DIR", ctx.config / "opencode", ctx)
    if client is Client.GEMINI:
        return _env_path(env, "GEMINI_CLI_HOME", ctx.home, ctx) / ".gemini"
    if client in (Client.ANTIGRAVITY_APP, Client.ANTIGRAVITY_CLI, Client.ANTIGRAVITY_IDE):
        return _env_path(env, "GEMINI_HOME", ctx.home / ".gemini", ctx)
    return None


def _layout(ctx: Context, spec: InstanceSpec, env: Mapping[str, str]):
    base = _base(ctx, spec, env)
    client = spec.execution_client or spec.client
    roots: list[tuple[Path, Scope, RootKind, bool, str]] = []
    configs: list[Path] = []
    markers: list[Path] = []

    def root(path, scope=Scope.USER, kind=RootKind.NATIVE, destination=True, basis="Documented default; effective loader unverified"):
        roots.append((path, scope, kind, destination and scope is spec.scope, basis))

    if base is not None:
        if client not in (Client.GEMINI, Client.ANTIGRAVITY_APP, Client.ANTIGRAVITY_CLI, Client.ANTIGRAVITY_IDE):
            markers.append(base)
        settings = {Client.PI: ("settings.json",), Client.OMP: ("config.yml", "config.yaml", "settings.json"),
                    Client.CODEX: ("config.toml",), Client.CLAUDE: ("settings.json",),
                    Client.CURSOR: (), Client.OPENCODE: ("opencode.json", "opencode.jsonc"),
                    Client.GEMINI: ("settings.json",)}
        configs.extend(base / name for name in settings.get(client, ()))
        if client is Client.CODEX:
            root(ctx.home / ".agents/skills", kind=RootKind.SHARED)
            root(base / "skills", kind=RootKind.LEGACY, destination=False,
                 basis="Legacy Codex root; installed loader version must be checked")
            root(Path("/etc/codex/skills"), kind=RootKind.SYSTEM, destination=False)
        elif client in (Client.ANTIGRAVITY_APP, Client.ANTIGRAVITY_CLI, Client.ANTIGRAVITY_IDE):
            root(base / "config/skills", kind=RootKind.SHARED)
            if client is Client.ANTIGRAVITY_CLI:
                root(base / "antigravity-cli/skills", kind=RootKind.LEGACY, destination=False)
                if spec.client is not Client.T3:
                    root(base / "skills", kind=RootKind.SHARED, destination=False,
                         basis="Antigravity CLI compatibility source, also used by Gemini CLI")
            if client is Client.ANTIGRAVITY_IDE:
                root(base / "antigravity/skills", kind=RootKind.LEGACY, destination=False)
        elif client not in _MANUAL_CLIENTS:
            root(base / "skills")
        if client in (Client.PI, Client.OMP, Client.GEMINI, Client.OPENCODE, Client.CURSOR):
            root(ctx.home / ".agents/skills", kind=RootKind.SHARED, destination=False)
        if client in (Client.OMP, Client.OPENCODE, Client.CURSOR):
            root(ctx.home / ".claude/skills", kind=RootKind.SHARED, destination=False)
        if client in (Client.OMP, Client.CURSOR):
            root(ctx.codex / "skills", kind=RootKind.SHARED, destination=False)
        if client is Client.OMP:
            root(base / "managed-skills", destination=False,
                 basis="OMP 19.2.1 managed auto-learn catalog is discovered independently of write enablement")
            root(ctx.home / ".agent/skills", kind=RootKind.SHARED, destination=False)
            root(ctx.config / "opencode/skills", kind=RootKind.SHARED, destination=False,
                 basis="Optional OMP discovery provider; enablement unverified")
            overlays = env.get("PI_CONFIG_FILES", "").split(os.pathsep)
            if len(overlays) > 32:
                raise SkillError("OMP config overlays exceed the bounded probe limit")
            configs.extend(_env_path({"overlay": value}, "overlay", base / "config.yml", ctx)
                           for value in overlays if value)
        if client is Client.OPENCODE and env.get("OPENCODE_CONFIG"):
            configs.append(_env_path(env, "OPENCODE_CONFIG", base / "opencode.json", ctx))
    if ctx.project is not None and spec.scope is Scope.PROJECT:
        p = ctx.project
        folder = {Client.PI: ".pi", Client.OMP: ".omp", Client.CODEX: ".agents", Client.CLAUDE: ".claude",
                  Client.CURSOR: ".cursor", Client.OPENCODE: ".opencode", Client.GEMINI: ".gemini"}.get(client)
        if folder:
            if folder != ".agents":
                markers.append(p / folder)
            root(p / folder / "skills", Scope.PROJECT, RootKind.SHARED if client is Client.CODEX else RootKind.NATIVE)
        if client in (Client.PI, Client.OMP, Client.GEMINI, Client.OPENCODE, Client.CURSOR):
            root(p / ".agents/skills", Scope.PROJECT, RootKind.SHARED, False)
        if client in (Client.OMP, Client.OPENCODE, Client.CURSOR):
            root(p / ".claude/skills", Scope.PROJECT, RootKind.SHARED, False)
        if client is Client.OMP:
            root(p / ".agent/skills", Scope.PROJECT, RootKind.SHARED, False)
            root(p / ".github/skills", Scope.PROJECT, RootKind.SHARED, False)
            for ancestor in ctx.ancestors()[1:]:
                root(ancestor / ".omp/skills", Scope.PROJECT, RootKind.NATIVE, False)
                configs.extend(ancestor / ".omp" / name for name in ("config.yml", "config.yaml", "settings.json"))
        if client in (Client.OMP, Client.CURSOR):
            root(p / ".codex/skills", Scope.PROJECT, RootKind.SHARED, False)
        if client is Client.OMP:
            root(p / ".opencode/skills", Scope.PROJECT, RootKind.SHARED, False)
        if client in (Client.ANTIGRAVITY_APP, Client.ANTIGRAVITY_CLI, Client.ANTIGRAVITY_IDE):
            if spec.client is Client.T3:
                # Only the inspected T3 driver establishes this exact order.
                roots = [entry for entry in roots if entry[0] not in (base / "antigravity-cli/skills", base / "skills")]
                root(p / ".gemini/skills", Scope.PROJECT)
                root(base / "antigravity-cli/skills", kind=RootKind.LEGACY, destination=False)
                root(p / ".agents/skills", Scope.PROJECT, RootKind.SHARED)
                root(p / ".agent/skills", Scope.PROJECT, RootKind.LEGACY, False)
            else:
                root(p / ".agents/skills", Scope.PROJECT, RootKind.SHARED)
        project_configs = {Client.PI: (".pi/settings.json",), Client.OMP: (".omp/config.yml", ".omp/config.yaml", ".omp/settings.json"),
                           Client.CODEX: (".codex/config.toml",), Client.CLAUDE: (".claude/settings.json", ".claude/settings.local.json"),
                           Client.OPENCODE: ("opencode.json", "opencode.jsonc"), Client.GEMINI: (".gemini/settings.json",)}
        configs.extend(p / name for name in project_configs.get(client, ()))
        if spec.client is not Client.T3 and client in (Client.PI, Client.CODEX, Client.OPENCODE,
                                                       Client.ANTIGRAVITY_APP, Client.ANTIGRAVITY_CLI):
            ancestors = list(p.parents) if client is Client.OPENCODE else ctx.ancestors()[1:]
            for ancestor in ancestors:
                root(ancestor / ".agents/skills", Scope.PROJECT, RootKind.SHARED, False,
                     "Documented ancestor discovery input; effective precedence unverified")
                if client is Client.OPENCODE:
                    root(ancestor / ".opencode/skills", Scope.PROJECT, RootKind.NATIVE, False)
                    root(ancestor / ".claude/skills", Scope.PROJECT, RootKind.SHARED, False)
                    configs.extend(ancestor / name for name in ("opencode.json", "opencode.jsonc"))
    if spec.client is Client.T3:
        # Public source roots are candidates, never the private effective profile.
        markers = []
        configs = []
        roots = [(p, s, k, False, "T3 driver discovery candidate; effective profile needs supported host readback")
                 for p, s, k, _, _ in roots]
    roots.extend((path, spec.scope, RootKind.EXPLICIT, False, "Explicit instance discovery input; loader unverified") for path in spec.skill_roots)
    configs.extend(spec.config_files)
    return tuple(dict.fromkeys(roots)), tuple(dict.fromkeys(configs)), tuple(dict.fromkeys(markers))


def _runtime(ctx: Context, spec: InstanceSpec, env: Mapping[str, str], probe: _Probe) -> RuntimeContract | None:
    client = spec.execution_client or spec.client
    if client not in (Client.PI, Client.OMP):
        return None
    store = spec.policy_store or _env_path(env, "PI_WEBUI_SETTINGS_FILE", ctx.home / ".pi/webui/settings.json", ctx)
    observation = spec.runtime
    mode_ok = (spec.mode is Mode.TUI and spec.client is not Client.T3)
    if spec.client is Client.T3 and client is Client.PI and spec.mode is Mode.RPC:
        mode_ok = observation.process_id is not None and observation.ownership_marker == f"t3-v1:{observation.process_id}"
    reason, status = "Runtime mode is outside the inspected extension contract", Status.UNSUPPORTED
    if mode_ok:
        status = Status.UNVERIFIED
        reason = "Need active extension/utility versions, actual launcher store and combined native/runtime readback"
        if observation.extension in (Presence.ABSENT, Presence.DISABLED):
            status, reason = Status.UNSUPPORTED, "setup-skills extension is absent or disabled"
        elif (observation.extension is Presence.PRESENT and observation.extension_active is True and observation.extension_version == "0.3.1"
              and observation.utility_version == "0.3.3" and observation.launcher_store_verified):
            status, reason = Status.CANDIDATE, "Inspected runtime contract matches reported facts; live enforcement remains unverified"
    if spec.scope is Scope.PROJECT:
        status, reason = Status.UNSUPPORTED, "Runtime defaults have no project policy scope"
    if observation.native_no_skills is True:
        status, reason = Status.UNSUPPORTED, "Native --no-skills must not be bypassed by runtime selection"
    return RuntimeContract(
        probe.path(store, content=True), observation, status, reason,
        "host-qualified-name; native admitted catalog only" if client is Client.OMP else "declared-name; may collapse sources and rediscover native-excluded candidates",
        "External saves require supported refresh/acknowledgement or a fresh session" if spec.mode is Mode.TUI and client is Client.PI
        else "Policy reread before prompt/command/read in supported runtime; acknowledgement still required",
        "Separate native catalog reload/adoption required for newly linked skills",
    )


def _capabilities(spec: InstanceSpec, roots: tuple[Root, ...], runtime: RuntimeContract | None) -> tuple[Capability, ...]:
    client = spec.execution_client or spec.client
    native = {Client.CODEX: "skills.config path/name selectors; ordered matches and settings precedence",
              Client.CLAUDE: "skillOverrides for non-plugin names; plugin lifecycle separately",
              Client.PI: "native resource/package path filters; runtime rediscovery can conflict",
              Client.OMP: "native YAML discovery/exclusion controls; runtime host-admitted catalog",
              Client.GEMINI: "skills.disabled names with user/workspace precedence",
              Client.OPENCODE: "v1 name permissions; v2 ordered skill rules and path-derived IDs"}
    local = spec.scope is not Scope.ACCOUNT
    values = [
        Capability(Operation.DISCOVER, Status.CANDIDATE if roots else Status.UNVERIFIED, "bounded local root inventory",
                   "Roots are discovery inputs; package/plugin/configured-source expansion and effective reader precedence need separate adapters"),
        Capability(Operation.LINK, Status.CANDIDATE if any(root.destination_candidate for root in roots) else Status.UNVERIFIED,
                   "unchanged original source link", "Schema v2 and physical-root/consumer preflight are required before any new writes"),
        Capability(Operation.NATIVE_DISABLE, Status.CANDIDATE if client in native else Status.UNSUPPORTED,
                   native.get(client, "No established independent skill deny"),
                   "Exact installed version, settings precedence, source identity and combined policy must be verified",
                   ("Same-name collision and shared-reader preflight", "Preserve external restrictions", "Verify advertisement and explicit loading")),
        Capability(Operation.RUNTIME_PROFILE, runtime.candidate_status if runtime else Status.UNSUPPORTED,
                   "setup-skills whole profile via pi-utils locked writer" if runtime else "No inspected runtime profile adapter",
                   runtime.reason if runtime else "No runtime profile contract established",
                   ("Supported writer bridge and transaction compensation", "No per-name inheritance", "Preserve unavailable names and higher-priority selections")),
        Capability(Operation.POLICY_REFRESH, runtime.candidate_status if runtime else Status.UNVERIFIED,
                   runtime.policy_refresh if runtime else "Version-specific client refresh",
                   "Persistence is separate from active-session adoption"),
        Capability(Operation.CATALOG_REFRESH, Status.UNVERIFIED, "native resource reload",
                   "Policy refresh does not prove new skill catalog adoption"),
        Capability(Operation.ACCOUNT_SYNC, Status.UNSUPPORTED if local else Status.MANUAL,
                   "Supported product interface or explicit export/upload", "No account API or local-to-account synchronization is implemented"),
    ]
    if spec.client in _MANUAL_CLIENTS or spec.client in _ACCOUNT_CLIENTS:
        values = [Capability(item.operation, Status.MANUAL if item.operation is Operation.ACCOUNT_SYNC else Status.UNVERIFIED,
                             item.mechanism, "Independent app/account roots and controls require a supported interface") for item in values]
    return tuple(values)


def detect(ctx: Context, *, instances: tuple[InstanceSpec, ...] = (), environ: Mapping[str, str] | None = None,
           local_host: str = "local") -> RegistrySnapshot:
    """Inventory known surfaces plus explicit profiles without spawning processes.

    Context is authoritative for home/XDG/Pi/Codex paths. Other documented
    launcher overrides come from environ. Empty/relative PATH entries are ignored.
    Remote and account instances are retained without filesystem probes.
    """
    _text(local_host, "local host", limit=128)
    if not isinstance(instances, tuple) or len(instances) > MAX_INSTANCES or any(not isinstance(item, InstanceSpec) for item in instances):
        raise SkillError("Instances must be a bounded tuple of InstanceSpec records")
    if len({item.instance_id for item in instances}) != len(instances):
        raise SkillError("Duplicate environment instance ID")
    for value in (ctx.home, ctx.config, ctx.data, ctx.pi, ctx.codex):
        _path(value, "Context path")
    if ctx.project is not None:
        _path(ctx.project, "project")
    env = {key: value for key in _ENV_KEYS if (value := (os.environ if environ is None else environ).get(key)) is not None}
    if any(not isinstance(value, str) or len(value) > 16384 or "\0" in value for value in env.values()):
        raise SkillError("Invalid launcher environment evidence")
    path_entries = env.get("PATH", "").split(os.pathsep)
    if len(path_entries) > MAX_PATH_ENTRIES:
        raise SkillError("PATH exceeds the bounded client probe limit")
    paths = tuple(Path(value) for value in path_entries if value and Path(value).is_absolute() and ".." not in Path(value).parts)
    defaults = tuple(InstanceSpec(client.value, client, host=local_host,
                                 scope=Scope.ACCOUNT if client in _ACCOUNT_CLIENTS else Scope.PROJECT if ctx.project else Scope.USER)
                     for client in Client if client is not Client.T3)
    specs = {spec.instance_id: spec for spec in defaults}
    for spec in instances:
        if spec.scope is Scope.PROJECT and ctx.project is None:
            raise SkillError("Project instance requires Context.project")
        specs[spec.instance_id] = spec
    if len(specs) > MAX_INSTANCES:
        raise SkillError("Environment inventory exceeds instance limit")
    probe, results = _Probe(), []
    explicit = {spec.instance_id for spec in instances}
    for spec in sorted(specs.values(), key=lambda value: value.instance_id):
        local = spec.host == local_host and spec.scope is not Scope.ACCOUNT
        roots, configs, markers = _layout(ctx, spec, env) if local else ((), (), ())
        root_records = tuple(Root(probe.path(path), scope, kind, destination, basis)
                             for path, scope, kind, destination, basis in roots)
        config_records = tuple(probe.path(path, content=True) for path in configs)
        marker_records = tuple(probe.path(path) for path in markers)
        executable = None
        installed = False
        if local:
            candidates = (spec.executable,) if spec.executable else tuple(path / name for path in paths for name in _BINARIES.get(spec.client, ()))
            for candidate in candidates:
                evidence = probe.path(candidate)
                if evidence.kind == "file" and os.access(candidate, os.X_OK):
                    executable = evidence
                    installed = True
                    break
            if spec.executable and executable is None:
                executable = probe.path(spec.executable)
        reasons = []
        warnings = []
        if spec.instance_id in explicit:
            reasons.append("Explicitly selected or retained instance")
        if installed:
            reasons.append("Client executable found without running it")
        specific = (*marker_records, *config_records,
                    *(root.evidence for root in root_records if root.kind in (RootKind.NATIVE, RootKind.LEGACY, RootKind.EXPLICIT)))
        if any(record.kind not in ("missing", "unreadable") for record in specific):
            reasons.append("Client-specific configuration/root exists; runtime availability is separate")
        if any(record.error for record in (*marker_records, *config_records, *(root.evidence for root in root_records))):
            warnings.append("Some detection evidence is unreadable; effective configuration is unresolved")
        configured = bool(reasons)
        availability = Availability.CLOUD if spec.scope is Scope.ACCOUNT else Availability.MANUAL if spec.client in _MANUAL_CLIENTS else Availability.LOCAL if installed else Availability.UNAVAILABLE
        runtime = _runtime(ctx, spec, env, probe) if local else None
        client = spec.execution_client or spec.client
        identity = "path-derived-id in v2; declared-name in v1" if client is Client.OPENCODE else "host-qualified-name" if client is Client.OMP else "declared-name; path/source mapping requires verification"
        layers = ("Native discovery/exclusions and --no-skills", "setup-skills activation is unknown without supported host readback", "Pi WebUI may share the policy store") if runtime else ()
        if client in (Client.PI, Client.OMP, Client.CODEX, Client.CLAUDE, Client.GEMINI, Client.OPENCODE):
            layers += ("Configured/package/plugin/built-in sources and settings overlays need version-specific resolution; these roots are not an exhaustive effective catalog",)
        if spec.client is Client.T3:
            layers += ("Effective provider configuration requires supported host readback; private profiles are not inspected",)
            if client is Client.PI:
                layers += ("T3 Pi Context: path-keyed saved global/model/thread profiles and separate applied snapshot; Apply & reload required; ordering/readback unverified",)
        results.append(Environment(spec, _profile(spec, env) if local else spec.profile or "unknown", configured, availability, tuple(reasons), executable, marker_records, config_records,
                                   root_records, _capabilities(spec, root_records, runtime), identity, runtime, layers, tuple(warnings)))
    return RegistrySnapshot(local_host, tuple(str(path) if path is not None else None for path in
                            (ctx.home, ctx.config, ctx.data, ctx.project, ctx.pi, ctx.codex)),
                            tuple(sorted(env.items())), tuple(results))
