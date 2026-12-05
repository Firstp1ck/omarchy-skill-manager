"""Pure, bounded native exclusion edits. This module never establishes enforcement."""
from __future__ import annotations

import copy
import hashlib
import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import PurePosixPath, PureWindowsPath
from typing import Any, Iterable

from . import jsonc
from .common import SkillError

MAX_TEXT_BYTES = 1_048_576
MAX_ENTRIES = 4096
MAX_SELECTORS = 128
FORMAT_REVISION = "2026-12-05"
FORMATS = {
    "codex": "codex-skills-config",
    "claude": "claude-skill-overrides",
    "pi": "pi-resource-exclusions",
    "gemini": "gemini-disabled-skills",
    "omp": "omp-ignored-skills",
    "opencode-v1": "opencode-v1-permission",
    "opencode-v2": "opencode-v2-permissions",
}


class NativeSettingsError(SkillError):
    """A rejected edit with a stable reason for the future policy planner."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


def _fail(reason: str, message: str):
    raise NativeSettingsError(reason, message)


@dataclass(frozen=True)
class VersionContract:
    """Planner assertion binding an exact release to an inspected format revision.

    The planner must independently verify this mapping for its actual executable.
    Supplying this object is not installed-version detection or release validation.
    """

    client: str
    version: str
    format_id: str
    evidence: str
    revision: str = FORMAT_REVISION


@dataclass(frozen=True)
class Selector:
    kind: str
    value: str


@dataclass(frozen=True)
class EditResult:
    text: str | None
    records: tuple[dict, ...]
    impacts: tuple[dict, ...]
    warnings: tuple[str, ...]
    conditions: tuple[str, ...]
    local_policy: dict

    def as_dict(self) -> dict:
        return copy.deepcopy({"text": self.text, "records": list(self.records),
                              "impacts": list(self.impacts), "warnings": list(self.warnings),
                              "conditions": list(self.conditions), "local_policy": self.local_policy})


def _string(value: Any, label: str, *, limit=4096) -> str:
    if (not isinstance(value, str) or not value or len(value) > limit
            or any(ord(c) < 32 or ord(c) == 127 for c in value)):
        _fail("invalid-input", f"Invalid {label}")
    try:
        value.encode("utf-8")
    except UnicodeError:
        _fail("invalid-input", f"Invalid Unicode in {label}")
    return value


def _contract(contract: VersionContract):
    if not isinstance(contract, VersionContract):
        _fail("unsupported-version", "An explicit version/format contract is required")
    if not isinstance(contract.client, str) or not isinstance(contract.format_id, str):
        _fail("invalid-input", "Client and format identity must be strings")
    if contract.client not in FORMATS:
        _fail("unsupported-client", "No native editor for this client")
    if contract.format_id != FORMATS[contract.client] or contract.revision != FORMAT_REVISION:
        _fail("unsupported-format", "Unknown native format contract")
    if not isinstance(contract.version, str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,5})\.(?:0|[1-9][0-9]{0,5})\.(?:0|[1-9][0-9]{0,5})", contract.version):
        _fail("unsupported-version", "An exact release version is required; unknown versions fail closed")
    version = tuple(int(v) for v in contract.version.split("."))
    if contract.client == "opencode-v1" and version[0] != 1:
        _fail("unsupported-version", "OpenCode v1 format requires a v1 release contract")
    if contract.client == "opencode-v2" and version[0] != 2:
        _fail("unsupported-version", "OpenCode v2 format requires a v2 release contract")
    if contract.client == "claude" and (version[0] != 2 or version < (2, 1, 260)):
        _fail("unsupported-version", "Claude's inspected alias contract requires 2.1.260 or later in major 2")
    if contract.client in ("pi", "codex", "gemini", "omp"):
        inspected = {"pi": (1, 8, 0), "codex": (0, 174, 0), "gemini": (0, 71, 1), "omp": (19, 2, 1)}
        if version != inspected[contract.client]:
            _fail("unsupported-version", "Release is outside the inspected format fixture contract")
    _string(contract.evidence, "version contract evidence", limit=2048)


def _selector(client: str, selector: Selector):
    if not isinstance(selector, Selector):
        _fail("invalid-selector", "Expected an explicit native selector")
    value = _string(selector.value, "selector")
    allowed = {"codex": {"path", "name"}, "claude": {"name"}, "pi": {"path"},
               "gemini": {"name"}, "omp": {"name"}, "opencode-v1": {"name"}, "opencode-v2": {"id"}}
    if not isinstance(selector.kind, str) or selector.kind not in allowed[client]:
        _fail("invalid-selector", "Selector kind is not supported; Pi package exclusions and Claude plugin selectors need separate adapters")
    if selector.kind == "path":
        path = PureWindowsPath(value) if PureWindowsPath(value).is_absolute() else PurePosixPath(value)
        if not path.is_absolute() or ".." in path.parts or any(c in value for c in "*?[]${}"):
            _fail("invalid-selector", "An exact absolute path without expansion or glob syntax is required")
        if client == "codex" and path.name != "SKILL.md":
            _fail("invalid-selector", "Codex path selectors identify an absolute SKILL.md file")
    elif any(c in value for c in "*?[]\\${}") or value.startswith(("-", "+", "!", "~")):
        _fail("invalid-selector", "Names/IDs must be exact literal selectors")
    if client == "omp" and (value != value.strip() or any(c in value for c in "()|")):
        _fail("invalid-selector", "OMP requires an exact literal native name without glob syntax")


def _bound(text: str | None):
    if text is not None:
        if not isinstance(text, str):
            _fail("invalid-input", "Configuration text must be text or None for a missing file")
        try:
            size = len(text.encode("utf-8"))
        except UnicodeError:
            _fail("invalid-input", "Configuration text is not valid Unicode")
        if size > MAX_TEXT_BYTES:
            _fail("too-large", "Native settings exceed the 1 MiB edit limit")


def _expected(client: str, selector: Selector):
    if client == "codex":
        return {selector.kind: selector.value, "enabled": False}
    if client == "claude":
        return "off"
    if client == "pi":
        return "-" + selector.value
    if client in ("gemini", "omp"):
        return selector.value
    if client == "opencode-v1":
        return "deny"
    return {"action": "skill", "resource": selector.value, "effect": "deny"}


def _record(contract, profile, selector, prior_present, prior, owned):
    return {"revision": 1, "profile": profile, "client": contract.client,
            "version": contract.version, "format_id": contract.format_id,
            "selector": {"kind": selector.kind, "value": selector.value},
            "prior_present": prior_present, "prior": copy.deepcopy(prior),
            "expected": _expected(contract.client, selector), "owned": owned}


def _valid_prior(client, value):
    if client == "claude":
        return value in ("on", "name-only", "user-invocable-only", "off")
    if client == "opencode-v1":
        return value in ("allow", "ask", "deny")
    return False


def validate_records(contract: VersionContract, profile: str, records: Iterable[dict]) -> tuple[dict, ...]:
    """Validate serialized entry ownership; reject cross-profile/version replay."""
    _contract(contract)
    _string(profile, "profile/configuration identity", limit=1024)
    if not isinstance(records, (list, tuple)) or len(records) > MAX_ENTRIES:
        _fail("invalid-record", "Ownership records must be a bounded list or tuple")
    seen, result = set(), []
    fields = {"revision", "profile", "client", "version", "format_id", "selector", "prior_present", "prior", "expected", "owned"}
    for record in records:
        if not isinstance(record, dict) or set(record) != fields or type(record["revision"]) is not int or record["revision"] != 1:
            _fail("invalid-record", "Malformed native entry ownership record")
        if any(record[key] != value for key, value in (("profile", profile), ("client", contract.client),
               ("version", contract.version), ("format_id", contract.format_id))):
            _fail("record-context", "Ownership belongs to another profile, version or format")
        raw = record["selector"]
        if not isinstance(raw, dict) or set(raw) != {"kind", "value"}:
            _fail("invalid-record", "Malformed ownership selector")
        selector = Selector(raw["kind"], raw["value"])
        _selector(contract.client, selector)
        identity = (selector.kind, selector.value)
        if identity in seen:
            _fail("duplicate-record", "Several owners claim the same native entry")
        seen.add(identity)
        if type(record["owned"]) is not bool or type(record["prior_present"]) is not bool:
            _fail("invalid-record", "Ownership flags must be booleans")
        expected = _expected(contract.client, selector)
        # JSON equality is intentionally typed: False and 0 are not interchangeable.
        if _canonical(record["expected"]) != _canonical(expected):
            _fail("invalid-record", "Ownership expected value is not the native exclusion")
        prior = record["prior"]
        if not record["prior_present"]:
            if prior is not None or not record["owned"]:
                _fail("invalid-record", "An absent prior value requires an owned insertion")
        elif not record["owned"]:
            if _canonical(prior) != _canonical(expected):
                _fail("invalid-record", "Borrowed exclusions must retain their original value")
        elif contract.client == "opencode-v2":
            if not isinstance(prior, dict) or set(prior) != {"action", "resource", "effect"} or prior.get("action") != "skill" or prior.get("resource") != selector.value or prior.get("effect") not in ("allow", "ask"):
                _fail("invalid-record", "Invalid prior ordered permission rule")
        elif not _valid_prior(contract.client, prior) or prior == expected:
            _fail("invalid-record", "Invalid prior native entry value")
        result.append(copy.deepcopy(record))
    return tuple(result)


def _canonical(value):
    try:
        rendered = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        _fail("invalid-record", "Entry values must be JSON serializable")
    if len(rendered) > 16384:
        _fail("invalid-record", "Entry value exceeds its bound")
    return rendered


def _object(data, key):
    if not isinstance(data, dict):
        _fail("unsupported-shape", "Expected a settings object")
    value = data.get(key, {})
    if not isinstance(value, dict):
        _fail("unsupported-shape", f"{key} must be an object; scalar policies are not rewritten")
    return value


def _array(data, key):
    value = data.get(key, [])
    if not isinstance(value, list) or len(value) > MAX_ENTRIES:
        _fail("unsupported-shape", f"{key} must be a bounded array")
    return value


def _json_data(text, client):
    data = jsonc.loads(text)
    if client == "claude":
        entries = _object(data, "skillOverrides")
        if len(entries) > MAX_ENTRIES or any(not _valid_prior(client, v) for v in entries.values()):
            _fail("unsupported-shape", "Invalid Claude skillOverrides states")
        for key in entries:
            _selector(client, Selector("name", key))
        return data, entries
    if client == "opencode-v1":
        if "permissions" in data:
            _fail("version-shape-conflict", "Native v2 permissions are present; a legacy v1 edit cannot control them")
        entries = _object(_object(data, "permission"), "skill")
        if len(entries) > MAX_ENTRIES or any(not _valid_prior(client, v) for v in entries.values()):
            _fail("unsupported-shape", "Invalid OpenCode skill permissions")
        for key in entries:
            _string(key, "permission selector")
        return data, entries
    if client in ("pi", "gemini"):
        entries = _array(data if client == "pi" else _object(data, "skills"), "skills" if client == "pi" else "disabled")
        if any(not isinstance(item, str) or not item for item in entries) or len(set(entries)) != len(entries):
            _fail("ambiguous-entry", "Exclusion arrays must contain unique nonempty strings")
        for item in entries:
            _string(item, "resource entry")
        return data, entries
    if "permissions" not in data and ("permission" in data or "tools" in data):
        _fail("version-shape-conflict", "Creating native v2 permissions could shadow legacy restrictions; explicit lossless migration is required")
    entries = _array(data, "permissions")
    identities = set()
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"action", "resource", "effect"}:
            _fail("unsupported-shape", "Unknown OpenCode v2 ordered permission rule shape")
        if any(not isinstance(entry[k], str) or not entry[k] for k in entry) or entry["effect"] not in ("allow", "ask", "deny"):
            _fail("unsupported-shape", "Invalid OpenCode v2 permission fields")
        _string(entry["action"], "permission action")
        _string(entry["resource"], "permission resource")
        identity = (entry["action"], entry["resource"])
        if identity in identities:
            _fail("ambiguous-entry", "Duplicate ordered permission selectors require explicit resolution")
        identities.add(identity)
    return data, entries


def _location(client, entries, selector):
    if client == "claude":
        return ["skillOverrides", selector.value], selector.value in entries, entries.get(selector.value)
    if client == "opencode-v1":
        return ["permission", "skill", selector.value], selector.value in entries, entries.get(selector.value)
    base = {"pi": ["skills"], "gemini": ["skills", "disabled"], "opencode-v2": ["permissions"]}[client]
    for i, item in enumerate(entries):
        if (client == "opencode-v2" and item["action"] == "skill" and item["resource"] == selector.value) or (client != "opencode-v2" and item == _expected(client, selector)):
            return base + [i], True, item
    return base, False, None


def _replace_scalar(text, keys, value):
    node = jsonc.parse(text)
    for key in keys:
        node = node.children[key]
    if isinstance(node.value, (dict, list)):
        _fail("unsupported-shape", "Expected a scalar native entry")
    return text[:node.start] + json.dumps(value, ensure_ascii=False) + text[node.end:]


def _json_edit(text, client, selector, enabled, record):
    _, entries = _json_data(text, client)
    keys, present, current = _location(client, entries, selector)
    expected = _expected(client, selector)
    if record and (not present or _canonical(current) != _canonical(record["expected"])):
        _fail("entry-drift", "The targeted native exclusion changed; its ownership cannot be applied")
    if enabled:
        if not record or not record["owned"]:
            return text, None, present, current
        if record["prior_present"]:
            field = keys + ["effect"] if client == "opencode-v2" else keys
            prior = record["prior"]["effect"] if client == "opencode-v2" else record["prior"]
            return _replace_scalar(text, field, prior), None, present, current
        return jsonc.remove_value(text, keys), None, present, current
    if record:
        return text, record, present, current
    borrowed = present and _canonical(current) == _canonical(expected)
    if borrowed:
        return text, False, present, current
    if client in ("claude", "opencode-v1"):
        result = jsonc.set_value(text, keys, expected)
    elif client == "opencode-v2" and present:
        result = _replace_scalar(text, keys + ["effect"], "deny")
    else:
        result = jsonc.set_value(text, keys, [expected], append=True) if not present else text
    _json_data(result, client)
    return result, True, present, current


def _local_policy(text, client):
    """Expose competing local selectors without interpreting other config layers."""
    if client == "codex":
        _, entries = _toml_data(text)
        return {"ordered_entries": copy.deepcopy(entries), "cross_name_path_matching": "requires-catalog-identity"}
    data, entries = _json_data(text, client)
    result = {"entries": copy.deepcopy(entries)}
    if client == "opencode-v2":
        result["legacy_permission_present"] = "permission" in data
        result["agent_overrides_present"] = "agents" in data or "agent" in data or "mode" in data
    elif client == "opencode-v1":
        result["agent_overrides_present"] = "agent" in data or "mode" in data
    elif client == "pi":
        result["packages_present"] = "packages" in data
    return result


def _toml_data(text):
    data = tomllib.loads(text)
    entries = _array(_object(data, "skills"), "config")
    identities = set()
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) not in ({"path", "enabled"}, {"name", "enabled"}) or type(entry.get("enabled")) is not bool:
            _fail("unsupported-shape", "Codex entries need exactly one selector and a boolean enabled field")
        kind = "path" if "path" in entry else "name"
        selector = Selector(kind, entry[kind])
        _selector("codex", selector)
        identity = (kind, selector.value)
        if identity in identities:
            _fail("ambiguous-entry", "Duplicate Codex selectors require explicit ordered-policy resolution")
        identities.add(identity)
    return data, entries


def _block(profile, selector):
    identity = json.dumps([profile, selector.kind, selector.value], ensure_ascii=False)
    token = hashlib.sha256(identity.encode()).hexdigest()
    return (f"# skill-manager native {token} begin\n[[skills.config]]\n"
            f"{selector.kind} = {json.dumps(selector.value, ensure_ascii=False)}\nenabled = false\n"
            f"# skill-manager native {token} end\n")


def _toml_edit(text, profile, selector, enabled, record):
    data, entries = _toml_data(text)
    matches = [entry for entry in entries if entry.get(selector.kind) == selector.value]
    current = matches[0] if matches else None
    if record and (current is None or current != record["expected"]):
        _fail("entry-drift", "The targeted Codex entry changed")
    block = _block(profile, selector)
    if record and record["owned"] and text.count(block) != 1:
        _fail("entry-drift", "The manager-owned Codex block changed or is ambiguous")
    if enabled:
        if not record or not record["owned"]:
            return text, None, bool(matches), current
        result = text.replace(block, "", 1)
        after, _ = _toml_data(result)
        wanted = copy.deepcopy(data)
        wanted["skills"]["config"].remove(current)
        if not wanted["skills"]["config"]:
            del wanted["skills"]["config"]
            if not wanted["skills"]:
                del wanted["skills"]
        # Implicit tables may remain when removing the last array table.
        normalized = copy.deepcopy(after)
        if normalized.get("skills") == {}:
            del normalized["skills"]
        if normalized != wanted:
            _fail("unsupported-format", "Removing this TOML block changes another table's meaning")
        return result, None, bool(matches), current
    if record:
        return text, record, bool(matches), current
    if current is not None:
        if current["enabled"] is False:
            return text, False, True, current
        _fail("entry-conflict", "A user-authored Codex enable entry needs explicit resolution; no lossless TOML replacement is available")
    if block in text:
        _fail("entry-conflict", "A native block marker collides with this entry")
    result = text + ("\n" if text and not text.endswith("\n") else "") + block
    after, _ = _toml_data(result)
    wanted = copy.deepcopy(data)
    wanted.setdefault("skills", {}).setdefault("config", []).append(_expected("codex", selector))
    if after != wanted:
        _fail("unsupported-format", "Cannot append a Codex array table without changing existing settings")
    return result, True, False, None


def plan_edit(contract: VersionContract, text: str | None, selectors: Iterable[Selector], *,
              enabled: bool, profile: str, records: Iterable[dict] = ()) -> EditResult:
    """Plan independent exclusions, or release unchanged owned entries.

    ``None`` means a missing file. ``profile`` is an opaque configuration identity
    chosen by the planner. Results are candidate text, never write authorization.
    Enable restores an owned prior scalar or removes an owned insertion; it does
    not add allows, clear other denies, or imply that the client now loads a skill.
    All records supplied must belong to this exact profile/version/format.
    """
    _contract(contract)
    _bound(text)
    if type(enabled) is not bool:
        _fail("invalid-input", "enabled must be a boolean")
    if not isinstance(selectors, (tuple, list)) or not 1 <= len(selectors) <= MAX_SELECTORS:
        _fail("invalid-input", "Select between 1 and 128 exact native selectors")
    owned = list(validate_records(contract, profile, records))
    identities = set()
    for selector in selectors:
        _selector(contract.client, selector)
        identity = (selector.kind, selector.value)
        if identity in identities:
            _fail("duplicate-selector", "Duplicate requested selectors are ambiguous")
        identities.add(identity)
    original = text
    text = text if text is not None else ("" if contract.client in ("codex", "omp") else "{}\n")
    impacts, conditions = [], {"verify-effective-version", "verify-identities-and-collisions", "verify-scopes-and-precedence", "verify-runtime-overrides"}
    client = contract.client
    if client in ("codex", "opencode-v1", "opencode-v2"):
        conditions.add("verify-ordered-selector-impact")
    if client == "pi":
        conditions.update(("package-exclusions-unsupported", "check-runtime-rediscovery"))
    if client == "claude":
        conditions.update(("non-plugin-skills-only", "resolve-qualified-names-and-aliases"))
    if client == "gemini":
        conditions.add("verify-disabled-list-scope-merging")
    if client == "omp":
        from . import omp_settings
        conditions.update(("resolve-omp-glob-and-collision-impact",
                           "verify-omp-inherited-filters-and-list-replacement",
                           "resolve-omp-include-source-and-extension-filters",
                           "verify-omp-mode-and-adoption"))
    try:
        # Validate even a no-op. Unsupported shapes never become enable successes.
        if client == "omp":
            local_policy = omp_settings.local_policy(text)
        else:
            _toml_data(text) if client == "codex" else _json_data(text, client)
            local_policy = _local_policy(text, client)
        if local_policy.get("agent_overrides_present"):
            conditions.add("resolve-agent-permission-overrides")
        if local_policy.get("legacy_permission_present"):
            conditions.add("v2-permissions-win-over-legacy")
        if client == "codex" and any("name" in e for e in local_policy["ordered_entries"]):
            conditions.add("resolve-codex-name-path-overlap")
        for selector in selectors:
            record = next((r for r in owned if r["selector"] == {"kind": selector.kind, "value": selector.value}), None)
            args = (text, profile, selector, enabled, record) if client == "codex" else (text, client, selector, enabled, record)
            before = text
            if client == "omp":
                text, disposition, present, prior = omp_settings.edit(text, selector, enabled, record)
            else:
                text, disposition, present, prior = _toml_edit(*args) if client == "codex" else _json_edit(*args)
            if record:
                owned.remove(record)
            if not enabled:
                owned.append(disposition if isinstance(disposition, dict) else _record(contract, profile, selector, present, prior, disposition))
            impacts.append({"selector": {"kind": selector.kind, "value": selector.value},
                            "mechanism": contract.format_id, "changed": before != text,
                            "entry_ownership": "released" if enabled and record and record["owned"] else "unmanaged" if enabled else "owned" if (disposition is True or isinstance(disposition, dict) and disposition["owned"]) else "borrowed",
                            "match_scope": "path" if selector.kind == "path" else "all-matching-native-identities",
                            "remaining_unmanaged_exclusion": enabled and present and (not record or not record["owned"]) and prior == _expected(client, selector)})
        _bound(text)
        validated = validate_records(contract, profile, owned)
    except NativeSettingsError:
        raise
    except (SkillError, ValueError, TypeError, RecursionError) as exc:
        raise NativeSettingsError("unsupported-format", f"Cannot safely edit native settings: {exc}") from exc
    if original is None and enabled and all(not impact["changed"] for impact in impacts):
        text = None
    return EditResult(text, validated, tuple(impacts),
                      ("Inspected format candidate only; no client enforcement or runtime adoption has been verified.",),
                      tuple(sorted(conditions)), local_policy)
