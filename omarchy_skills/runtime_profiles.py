"""Private saved-default field edits; callers must own a journaled transaction.

This module grants no runtime capability. The installed Pi utility owns locking,
normalization and atomic replacement. Application qualification and retained
approval tokens live in runtime_policy and gui, outside this private bridge.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import copy
import hashlib
import json
import os
from pathlib import Path
import selectors
import stat
import subprocess
import time
from typing import Any, Literal

from .common import SkillError

MAX_BYTES = 262144
DEFAULT_TIMEOUT = 5.0
HELPER = Path(__file__).with_name("resource_defaults_bridge.mjs")


class RuntimeProfileError(SkillError):
    """A sanitized refusal or an uncertain write requiring journal recovery."""

    def __init__(self, reason: str, *, outcome: str = "refused"):
        self.reason = reason
        self.outcome = outcome
        super().__init__(f"Runtime profile bridge: {reason} ({outcome})")


@dataclass(frozen=True)
class Profile:
    scope: Literal["global", "model"]
    provider: str | None = None
    model_id: str | None = None

    def as_dict(self) -> dict:
        if self.scope == "global" and self.provider is None and self.model_id is None:
            return {"scope": "global"}
        if self.scope == "model" and self.provider and self.model_id:
            return asdict(self)
        raise RuntimeProfileError("invalid-profile")


@dataclass(frozen=True)
class FieldValue:
    profile_present: bool
    present: bool
    value: tuple[str, ...] | None
    fingerprint: str

    @classmethod
    def from_dict(cls, value: dict) -> FieldValue:
        return cls(value["profile_present"], value["present"],
                   None if value["value"] is None else tuple(value["value"]), value["fingerprint"])

    def as_dict(self) -> dict:
        result = asdict(self)
        result["value"] = None if self.value is None else list(self.value)
        return result


@dataclass(frozen=True)
class Observation:
    """Only selected/global skill fields and identity/version observations."""

    profile: Profile
    field: FieldValue
    details: dict[str, Any]

    def as_dict(self) -> dict:
        return {**copy.deepcopy(self.details), "profile": self.profile.as_dict(), "field": self.field.as_dict()}


@dataclass(frozen=True)
class Mutation:
    """Serializable journal payload. Structural effects are never byte rollback."""

    profile: Profile
    before: FieldValue
    after: FieldValue
    details: dict[str, Any]

    @property
    def prerequisites(self) -> tuple[str, ...]:
        return tuple(self.details["prerequisites"])

    def as_dict(self) -> dict:
        return {**copy.deepcopy(self.details), "profile": self.profile.as_dict(),
                "before": self.before.as_dict(), "after": self.after.as_dict()}

    @classmethod
    def from_dict(cls, data: dict) -> Mutation:
        try:
            payload = copy.deepcopy(data)
            p = Profile(**payload.pop("profile"))
            before, after = (FieldValue.from_dict(payload.pop(key)) for key in ("before", "after"))
            p.as_dict()
            if payload["protocol"] != 1 or not isinstance(payload["prerequisites"], list):
                raise ValueError()
            return cls(p, before, after, payload)
        except (TypeError, ValueError, KeyError) as error:
            raise RuntimeProfileError("invalid-mutation") from error


def _node_identity(node: Path) -> dict:
    if not node.is_absolute() or str(node) != os.path.normpath(node):
        raise RuntimeProfileError("unsafe-node")
    try:
        for ancestor in (*reversed(node.parents), node):
            info = ancestor.lstat()
            if stat.S_ISLNK(info.st_mode) or info.st_uid not in (0, os.getuid()) or info.st_mode & 0o022:
                raise RuntimeProfileError("unsafe-node")
        if not stat.S_ISREG(info.st_mode) or not os.access(node, os.X_OK) or info.st_size > 128 * 1024 * 1024:
            raise RuntimeProfileError("unsafe-node")
        with node.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        return {"path": str(node), "dev": info.st_dev, "ino": info.st_ino,
                "size": info.st_size, "sha256": digest}
    except OSError as error:
        raise RuntimeProfileError("unsafe-node") from error


def _invoke(node: Path, request: dict, timeout: float) -> dict:
    data = json.dumps(request, ensure_ascii=True, allow_nan=False).encode()
    if len(data) > MAX_BYTES:
        raise RuntimeProfileError("request-limit")
    mutating = request["operation"] in ("apply", "compensate")
    uncertain = "unknown" if mutating else "refused"
    # No NODE_OPTIONS/NODE_PATH preload, inherited store override or shell.
    environment = {"PATH": os.defpath, "LANG": "C.UTF-8"}
    try:
        process = subprocess.Popen([str(node), str(HELPER)], stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=environment)
    except OSError as error:
        raise RuntimeProfileError("node-start-failed") from error
    output = bytearray()
    deadline = time.monotonic() + timeout
    try:
        with selectors.DefaultSelector() as selector:
            for stream, mode in ((process.stdin, selectors.EVENT_WRITE),
                                 (process.stdout, selectors.EVENT_READ), (process.stderr, selectors.EVENT_READ)):
                os.set_blocking(stream.fileno(), False)
                selector.register(stream, mode)
            sent = 0
            stderr_bytes = 0
            while selector.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise RuntimeProfileError("subprocess-timeout", outcome=uncertain)
                for key, _ in selector.select(remaining):
                    stream = key.fileobj
                    if stream is process.stdin:
                        try:
                            sent += os.write(stream.fileno(), data[sent:sent + 8192])
                        except BrokenPipeError:
                            sent = len(data)
                        if sent == len(data):
                            selector.unregister(stream)
                            stream.close()
                    else:
                        chunk = os.read(stream.fileno(), 8192)
                        if not chunk:
                            selector.unregister(stream)
                            continue
                        if stream is process.stdout:
                            output.extend(chunk)
                        else:
                            stderr_bytes += len(chunk)
                        if len(output) > MAX_BYTES or stderr_bytes > MAX_BYTES:
                            raise RuntimeProfileError("response-limit", outcome=uncertain)
            process.wait(timeout=max(0.001, deadline - time.monotonic()))
        if process.returncode != 0:
            raise RuntimeProfileError("subprocess-failed", outcome=uncertain)
        try:
            response = json.loads(output)
            if not isinstance(response, dict) or type(response.get("ok")) is not bool:
                raise ValueError()
            if not response["ok"]:
                reason = response.get("reason", "invalid-response")
                if not isinstance(reason, str) or not reason.replace("-", "").isalnum() or len(reason) > 80:
                    reason = "invalid-response"
                raise RuntimeProfileError(reason, outcome=response.get("outcome", uncertain))
            if not isinstance(response["result"], dict):
                raise ValueError()
            return response["result"]
        except (ValueError, KeyError) as error:
            raise RuntimeProfileError("invalid-response", outcome=uncertain) from error
    except subprocess.TimeoutExpired as error:
        raise RuntimeProfileError("subprocess-timeout", outcome=uncertain) from error
    finally:
        if process.poll() is None:
            process.kill()
        process.wait()
        for stream in (process.stdin, process.stdout, process.stderr):
            if not stream.closed:
                stream.close()


class RuntimeBridge:
    """Explicit verified integration inputs, never a skill command resolver.

    A None package_root uses ordinary installed Node package resolution from the
    packaged helper. A supplied root must be an absolute physical package root.
    Validation/identity checks are repeated before import and inside the lock.
    """

    def __init__(self, node: Path, package_root: Path | None = None, *, timeout: float = DEFAULT_TIMEOUT):
        if not 0 < timeout <= 15:
            raise RuntimeProfileError("invalid-timeout")
        self.node = Path(node)
        self.package_root = None if package_root is None else str(package_root)
        self.timeout = timeout
        self.node_identity = _node_identity(self.node)

    def _call(self, operation: str, store: Path, profile: Profile, **kwargs) -> dict:
        if _node_identity(self.node) != self.node_identity:
            raise RuntimeProfileError("node-drift")
        result = _invoke(self.node, {"protocol": 1, "operation": operation, "store": str(store),
                                    "profile": profile.as_dict(), "package_root": self.package_root, **kwargs}, self.timeout)
        return result

    def inspect(self, store: Path, profile: Profile) -> Observation:
        result = self._call("inspect", store, profile)
        result["node_identity"] = copy.deepcopy(self.node_identity)
        result.pop("profile")
        field = FieldValue.from_dict(result.pop("field"))
        return Observation(profile, field, result)

    def prepare(self, store: Path, profile: Profile, desired: list[str] | None, *,
                visible_names: list[str] | None = None, allow_name_removal: bool = False,
                observation: Observation | None = None) -> Mutation:
        """Prepare only. visible_names preserves saved names outside that catalog.

        Without a catalog, removing saved names requires allow_name_removal=True
        following the coordinator's full-scope confirmation. null resets the
        entire selection and always requires profile-level confirmation upstream.
        """
        options: dict[str, Any] = {"desired": desired, "allow_name_removal": allow_name_removal}
        if visible_names is not None:
            options["visible_names"] = visible_names
        if observation is not None:
            if observation.profile != profile or observation.details["store"] != str(store):
                raise RuntimeProfileError("observation-mismatch")
            options["expected_installation"] = observation.details["installation"]
        result = self._call("prepare", store, profile, **options)
        result["node_identity"] = copy.deepcopy(self.node_identity)
        mutation = Mutation.from_dict(result)
        if observation is not None and mutation.before != observation.field:
            raise RuntimeProfileError("field-drift")
        return mutation

    def _mutate(self, operation: str, mutation: Mutation) -> dict:
        if mutation.details.get("node_identity") != self.node_identity:
            raise RuntimeProfileError("node-drift")
        if mutation.prerequisites:
            raise RuntimeProfileError("mutation-prerequisites")
        return self._call(operation, Path(mutation.details["store"]), mutation.profile,
                          mutation=mutation.as_dict(), expected_installation=mutation.details["installation"])

    def apply(self, mutation: Mutation) -> dict:
        """Caller MUST durably journal this payload before invoking; no auto retry."""
        return self._mutate("apply", mutation)

    def compensate(self, mutation: Mutation) -> dict:
        """Restore owned fields only while equal to after; residual effects remain."""
        return self._mutate("compensate", mutation)
