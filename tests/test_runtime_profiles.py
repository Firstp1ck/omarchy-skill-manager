"""Real pi-utils integration, always with isolated settings and explicit inputs."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import copy
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import tomllib
import unittest
from unittest.mock import patch
import zipfile

from omarchy_skills.runtime_profiles import (
    FieldValue, Mutation, Profile, RuntimeBridge, RuntimeProfileError,
)

ROOT = Path(__file__).resolve().parents[1]
NODE = Path(shutil.which("node") or "/missing-node").resolve()
PACKAGE = os.environ.get("SKILL_MANAGER_TEST_PI_UTILS")
if not PACKAGE and NODE.is_file():
    probe = subprocess.run([str(NODE), "--input-type=module", "-e",
                            "console.log(import.meta.resolve('@firstpick/pi-utils/resource-management'))"],
                           cwd=ROOT, capture_output=True, text=True, timeout=5,
                           env={"PATH": os.defpath})
    if probe.returncode == 0:
        from urllib.parse import unquote, urlsplit
        PACKAGE = str(Path(unquote(urlsplit(probe.stdout.strip()).path)).resolve().parents[1])


def defaults():
    return {"version": 8, "privateSetting": {"secret": "not-for-bridge-output"}, "resourceDefaults": {
        "tools": {"enabledTools": ["read"], "unknownToolMetadata": {"keep": True}},
        "skills": {"enabledSkills": ["A", "unavailable"], "skillMetadata": "keep"},
        "unknownDefaults": {"keep": 1}, "modelProfiles": [
            {"provider": "p", "modelId": "one", "skills": {"enabledSkills": ["A"]},
             "tools": {"enabledTools": ["read"]}, "unknownProfile": {"keep": 2}},
            {"provider": "p", "modelId": "two", "skills": {"enabledSkills": []},
             "tools": {"enabledTools": None}},
        ]}}


class RuntimeProfileAPITests(unittest.TestCase):
    def test_exact_profile_scope_only(self):
        self.assertEqual(Profile("global").as_dict(), {"scope": "global"})
        for profile in (Profile("project"), Profile("session"), Profile("global", "p", "m"), Profile("model")):
            with self.subTest(profile=profile), self.assertRaises(RuntimeProfileError):
                profile.as_dict()

    def test_unsafe_executable_rejected_without_launch(self):
        with tempfile.TemporaryDirectory() as directory:
            link = Path(directory) / "node"
            link.symlink_to(NODE)
            with self.assertRaises(RuntimeProfileError) as error:
                RuntimeBridge(link)
            self.assertEqual(error.exception.reason, "unsafe-node")

    def test_packaged_helper_pattern(self):
        config = tomllib.loads((ROOT / "pyproject.toml").read_text())
        self.assertIn("*.mjs", config["tool"]["setuptools"]["package-data"]["omarchy_skills"])

    @unittest.skipUnless(importlib.util.find_spec("build"), "python-build required for isolated wheel check")
    def test_wheel_includes_private_bridge(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source"
            source.mkdir()
            for name in ("omarchy_skills", "packaging"):
                shutil.copytree(ROOT / name, source / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            for name in ("pyproject.toml", "README.md", "LICENSE"):
                shutil.copy2(ROOT / name, source / name)
            result = subprocess.run([os.sys.executable, "-m", "build", "--wheel", "--no-isolation",
                                     "--outdir", str(Path(directory) / "wheels")],
                                    cwd=source, capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            wheel, = (Path(directory) / "wheels").glob("*.whl")
            with zipfile.ZipFile(wheel) as archive:
                entry = "omarchy_skills/resource_defaults_bridge.mjs"
                self.assertEqual(archive.read(entry), (ROOT / entry).read_bytes())


@unittest.skipUnless(PACKAGE and NODE.is_file(),
                     "real pi-utils 0.3.3 required: set SKILL_MANAGER_TEST_PI_UTILS to trusted package root")
class RuntimeProfileIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="runtime-profiles-")
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name).resolve()
        self.store = self.base / "settings.json"
        self.package = Path(PACKAGE).resolve()
        self.bridge = RuntimeBridge(NODE, self.package)
        self.write(defaults())

    def write(self, value):
        self.store.write_text(json.dumps(value))

    def raw(self):
        return json.loads(self.store.read_text())

    def rejected(self, reason, function, *args, **kwargs):
        with self.assertRaises(RuntimeProfileError) as error:
            function(*args, **kwargs)
        self.assertEqual(error.exception.reason, reason)
        self.assertEqual(error.exception.outcome, "refused")

    def prepare(self, desired, profile=Profile("global"), **kwargs):
        return self.bridge.prepare(self.store, profile, desired, **kwargs)

    def holder(self, *, delay=400, selection=None):
        """Hold the REAL utility lock, optionally committing a competing edit."""
        ready = self.base / "ready"
        source = '''import {writeFile} from 'node:fs/promises';
import {pathToFileURL} from 'node:url';
const [entry, store, ready, delay, selection] = process.argv.slice(1);
const u = await import(pathToFileURL(entry).href);
await u.updateResourceDefaults(async current => {
 await writeFile(ready, 'ready');
 await new Promise(resolve => setTimeout(resolve, Number(delay)));
 return selection === 'undefined' ? undefined : {...current, skills: {...current.skills, enabledSkills: JSON.parse(selection)}};
}, store);
'''
        process = subprocess.Popen([str(NODE), "--input-type=module", "-e", source,
                                    str(self.package / "src/resource-management.mjs"), str(self.store),
                                    str(ready), str(delay), "undefined" if selection is None else json.dumps(selection)],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   env={"PATH": os.defpath})
        self.addCleanup(lambda: process.poll() is None and process.kill())
        deadline = time.monotonic() + 3
        while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(ready.exists(), "real utility holder failed to acquire lock")
        return process

    def finish_holder(self, process):
        stdout, stderr = process.communicate(timeout=5)
        self.assertEqual(process.returncode, 0, (stdout + stderr).decode())

    def test_observation_is_private_and_missing_store_read_creates_nothing(self):
        observation = self.bridge.inspect(self.store, Profile("model", "p", "one"))
        text = json.dumps(observation.as_dict())
        for secret in ("not-for-bridge-output", "privateSetting", "unknownProfile", "unknownToolMetadata"):
            self.assertNotIn(secret, text)
        self.assertEqual(observation.field.value, ("A",))
        missing = self.base / "does-not-exist" / "settings.json"
        result = self.bridge.inspect(missing, Profile("global"))
        self.assertFalse(result.details["route"]["exists"])
        self.assertFalse(missing.parent.exists())
        mutation = self.bridge.prepare(missing, Profile("global"), [])
        self.assertIn("existing-store-required", mutation.prerequisites)
        self.rejected("mutation-prerequisites", self.bridge.apply, mutation)
        self.assertFalse(missing.parent.exists())

    def test_unavailable_names_preserved_and_whole_empty_null_are_distinct(self):
        mutation = self.prepare([], visible_names=["A"])
        self.assertEqual(mutation.after.value, ("unavailable",))
        self.bridge.apply(mutation)
        empty = self.prepare([], allow_name_removal=True)
        self.assertEqual(empty.after.value, ())
        self.bridge.apply(empty)
        inherit = self.prepare(None)
        self.assertIsNone(inherit.after.value)
        self.bridge.apply(inherit)
        self.assertIsNone(self.raw()["resourceDefaults"]["skills"]["enabledSkills"])
        self.bridge.compensate(inherit)
        self.assertEqual(self.raw()["resourceDefaults"]["skills"]["enabledSkills"], [])

    def test_whole_removal_requires_explicit_scope_acknowledgement(self):
        self.rejected("name-removal-requires-scope", self.prepare, ["A"])
        self.rejected("invalid-selection", self.prepare, ["invisible"], visible_names=["A"])

    def test_round_trip_mutation_and_preservation_of_unrelated_fields(self):
        original = self.raw()
        observed = self.bridge.inspect(self.store, Profile("global"))
        mutation = self.prepare(["B"], visible_names=["A", "B"], observation=observed)
        serialized = mutation.as_dict()
        restored = Mutation.from_dict(json.loads(json.dumps(serialized)))
        self.assertEqual(restored, mutation)
        serialized["after"]["value"].append("not-owned")
        self.assertNotEqual(serialized, mutation.as_dict())
        result = self.bridge.apply(restored)
        self.assertEqual(result["outcome"], "saved-default")
        self.assertEqual(result["adoption"], "unknown")
        after = self.raw()
        after["resourceDefaults"]["skills"]["enabledSkills"] = original["resourceDefaults"]["skills"]["enabledSkills"]
        self.assertEqual(after, original)

    def test_two_processes_separate_profiles_preserve_both_saves(self):
        first = self.prepare(["first"], Profile("model", "p", "one"), allow_name_removal=True)
        second = self.prepare(["second"], Profile("model", "p", "two"))
        with ThreadPoolExecutor(2) as executor:
            results = list(executor.map(self.bridge.apply, [first, second]))
        self.assertEqual([r["outcome"] for r in results], ["saved-default"] * 2)
        profiles = self.raw()["resourceDefaults"]["modelProfiles"]
        self.assertEqual([p["skills"]["enabledSkills"] for p in profiles], [["first"], ["second"]])
        self.assertEqual(profiles[0]["unknownProfile"], {"keep": 2})

    def test_two_processes_same_field_only_one_succeeds(self):
        mutations = [self.prepare([name], allow_name_removal=True) for name in ("one", "two")]
        def apply(m):
            try:
                return self.bridge.apply(m)["outcome"]
            except RuntimeProfileError as error:
                return error.reason
        with ThreadPoolExecutor(2) as executor:
            results = list(executor.map(apply, mutations))
        self.assertCountEqual(results, ["saved-default", "field-drift"])

    def test_expected_value_is_checked_after_queued_writer_inside_real_lock(self):
        mutation = self.prepare(["ours"], allow_name_removal=True)
        holder = self.holder(delay=500, selection=["external"])
        self.rejected("field-drift", self.bridge.apply, mutation)
        self.finish_holder(holder)
        self.assertEqual(self.raw()["resourceDefaults"]["skills"]["enabledSkills"], ["external"])

    def test_real_lock_timeout_leaves_settings_unchanged(self):
        mutation = self.prepare(["ours"], allow_name_removal=True)
        before = self.store.read_bytes()
        holder = self.holder(delay=2600)
        self.rejected("utility-failed", self.bridge.apply, mutation)
        self.assertEqual(self.store.read_bytes(), before)
        self.finish_holder(holder)
        self.assertFalse(Path(str(self.store) + ".lock").exists())

    def test_timeout_is_unknown_even_when_utility_has_not_yet_written(self):
        mutation = self.prepare(["ours"], allow_name_removal=True)
        holder = self.holder(delay=600)
        impatient = RuntimeBridge(NODE, self.package, timeout=0.15)
        with self.assertRaises(RuntimeProfileError) as error:
            impatient.apply(mutation)
        self.assertEqual(error.exception.outcome, "unknown")
        self.assertEqual(error.exception.reason, "subprocess-timeout")
        self.finish_holder(holder)

    def test_timeout_after_actual_utility_write_is_unknown_and_recoverable(self):
        # Keep the real lock, updater and atomic writer. Slow pre-rename work
        # deliberately exceeds 400ms; the timeout must target the later rename.
        copied = self.base / "delayed-utility"
        shutil.copytree(self.package, copied, ignore=shutil.ignore_patterns("node_modules", ".git"))
        entry = copied / "src/resource-management.mjs"
        source = entry.read_text()
        needle = "  await rename(temporaryFile, storageFile);"
        self.assertEqual(source.count(needle), 1)
        committed = self.base / "committed"
        entry.write_text(source.replace(needle, "  await delay(600);\n" + needle + "\n  await mkdir(" + json.dumps(str(committed)) + ", {recursive: true, mode: 0o700});\n  await delay(2000);"))
        impatient = RuntimeBridge(NODE, copied, timeout=0.4)
        mutation = impatient.prepare(self.store, Profile("global"), ["written"], allow_name_removal=True)
        real_clock = time.monotonic
        started = real_clock()
        def timeout_after_commit():
            # Trigger the deadline at the injected boundary, independently of
            # Node startup/disk speed; a missing marker still fails within 10s.
            return started + 1 if committed.exists() or real_clock() - started > 10 else started
        with patch("omarchy_skills.runtime_profiles.time.monotonic", side_effect=timeout_after_commit), self.assertRaises(RuntimeProfileError) as error:
            impatient.apply(mutation)
        self.assertTrue(committed.exists(), "fault injection never reached the actual rename")
        self.assertEqual(error.exception.reason, "subprocess-timeout")
        self.assertEqual(error.exception.outcome, "unknown")
        self.assertEqual(self.raw()["resourceDefaults"]["skills"]["enabledSkills"], ["written"])
        recovered = RuntimeBridge(NODE, copied)
        self.assertEqual(recovered.inspect(self.store, Profile("global")).field, mutation.after)
        recovered.compensate(mutation)
        self.assertEqual(self.raw(), defaults())

    def test_invalid_utf8_refuses_without_replacement_characters(self):
        invalid = b'{"other":"\xff", "resourceDefaults":{"skills":{"enabledSkills":null}}}'
        self.store.write_bytes(invalid)
        self.rejected("invalid-encoding", self.bridge.inspect, self.store, Profile("global"))
        self.assertEqual(self.store.read_bytes(), invalid)

    def test_compensation_preserves_intervening_other_field_edits(self):
        mutation = self.prepare(["ours"], allow_name_removal=True)
        self.bridge.apply(mutation)
        external = self.raw()
        external["privateSetting"]["external"] = 3
        external["resourceDefaults"]["tools"]["enabledTools"] = ["write"]
        external["resourceDefaults"]["modelProfiles"][1]["skills"]["enabledSkills"] = ["new"]
        self.write(external)
        self.bridge.compensate(mutation)
        expected = copy.deepcopy(external)
        expected["resourceDefaults"]["skills"]["enabledSkills"] = ["A", "unavailable"]
        self.assertEqual(self.raw(), expected)
        self.bridge.apply(mutation)
        external = self.raw()
        external["resourceDefaults"]["skills"]["enabledSkills"] = ["later"]
        self.write(external)
        before = self.store.read_bytes()
        self.rejected("field-drift", self.bridge.compensate, mutation)
        self.assertEqual(self.store.read_bytes(), before)

    def test_model_creation_compensation_and_intervening_tools(self):
        profile = Profile("model", "new-provider", "new-model")
        mutation = self.prepare([], profile)
        self.assertFalse(mutation.before.profile_present)
        self.bridge.apply(mutation)
        self.bridge.compensate(mutation)
        self.assertEqual(self.raw(), defaults())
        self.bridge.apply(mutation)
        external = self.raw()
        external["resourceDefaults"]["modelProfiles"][-1]["tools"]["enabledTools"] = ["external"]
        self.write(external)
        self.rejected("unrepresentable-restoration", self.bridge.compensate, mutation)
        self.assertEqual(self.raw(), external)

    def test_inheritance_cannot_discard_unknown_profile_metadata(self):
        raw = self.raw()
        raw["resourceDefaults"]["modelProfiles"][0]["tools"]["enabledTools"] = None
        self.write(raw)
        self.rejected("profile-metadata-loss", self.prepare, None, Profile("model", "p", "one"))
        self.assertEqual(self.raw(), raw)

    def test_structural_effects_disclosed_and_not_falsely_rolled_back(self):
        raw = {"version": 6, "resourceDefaults": {"skills": {"enabledSkills": None}}, "external": 7}
        self.write(raw)
        mutation = self.prepare([])
        effects = mutation.details["structural_effects"]
        self.assertIn({"path": ["version"], "after": 8}, effects)
        self.assertIn({"path": ["resourceDefaults", "tools"], "after": {"enabledTools": None}}, effects)
        self.bridge.apply(mutation)
        result = self.bridge.compensate(mutation)
        self.assertTrue(result["structural_effects_may_remain"])
        self.assertEqual(self.raw()["version"], 8)
        self.assertIsNone(self.raw()["resourceDefaults"]["skills"]["enabledSkills"])
        self.assertEqual(self.raw()["external"], 7)

    def test_absence_cannot_be_faked_as_null_restoration(self):
        self.write({"version": 8, "resourceDefaults": {}})
        mutation = self.prepare([])
        self.assertFalse(mutation.before.present)
        self.assertIn("canonical-global-field-required", mutation.prerequisites)
        before = self.store.read_bytes()
        self.rejected("mutation-prerequisites", self.bridge.apply, mutation)
        self.assertEqual(self.store.read_bytes(), before)

    def test_malformed_normalized_away_and_duplicate_settings_refuse_unchanged(self):
        cases = ['{', '[]', '{"resourceDefaults":{"modelProfiles":[],"modelProfiles":[]}}']
        invalid = []
        for profiles in ([{}], [{"provider": "p", "modelId": "empty", "skills": {"enabledSkills": None}}],
                         [{"provider": "p", "modelId": "m", "skills": {"enabledSkills": []}}] * 2):
            raw = defaults()
            raw["resourceDefaults"]["modelProfiles"] = profiles
            invalid.append(json.dumps(raw))
        for names in ([" A"], ["A", "A"], [2], "all"):
            raw = defaults()
            raw["resourceDefaults"]["skills"]["enabledSkills"] = names
            invalid.append(json.dumps(raw))
        for text in cases + invalid:
            with self.subTest(text=text[:100]):
                self.store.write_text(text)
                with self.assertRaises(RuntimeProfileError):
                    self.bridge.inspect(self.store, Profile("global"))
                self.assertEqual(self.store.read_text(), text)
                self.assertFalse(Path(str(self.store) + ".lock").exists())

    def test_selection_and_scope_reject_normalization(self):
        for desired in ([" A"], ["A", "A"], ["x" * 257], "A", [1]):
            with self.subTest(desired=desired):
                self.rejected("invalid-selection", self.prepare, desired)
        self.rejected("invalid-profile", self.prepare, [], Profile("model", " p", "one"))

    def test_config_read_limit_and_special_or_redirected_store_refuse(self):
        before = self.store.read_bytes()
        for kind in ("file-link", "parent-link", "fifo", "hardlink", "directory", "oversized"):
            with self.subTest(kind=kind):
                target = self.base / kind
                if kind == "file-link":
                    target.symlink_to(self.store)
                elif kind == "parent-link":
                    target.symlink_to(self.base, target_is_directory=True)
                    target = target / "settings.json"
                elif kind == "fifo":
                    os.mkfifo(target)
                elif kind == "hardlink":
                    os.link(self.store, target)
                elif kind == "directory":
                    target.mkdir()
                else:
                    target.write_text(" " * 262145)
                with self.assertRaises(RuntimeProfileError):
                    self.bridge.inspect(target, Profile("global"))
                if kind == "hardlink":
                    target.unlink()
        self.assertEqual(self.store.read_bytes(), before)

    def test_pretty_print_expansion_refuses_before_prepare_or_locked_save(self):
        raw = defaults()
        raw["unrelated"] = [0] * 40000
        self.store.write_text(json.dumps(raw, separators=(",", ":")))
        before = self.store.read_bytes()
        self.rejected("projected-store-limit", self.prepare, ["wanted"], allow_name_removal=True)
        self.assertEqual(self.store.read_bytes(), before)
        self.write(defaults())
        mutation = self.prepare(["wanted"], allow_name_removal=True)
        self.store.write_bytes(before)
        self.rejected("projected-store-limit", self.bridge.apply, mutation)
        self.assertEqual(self.store.read_bytes(), before)

    def test_shrinking_selection_refuses_when_restoration_would_exceed_limit(self):
        raw = defaults()
        raw["resourceDefaults"]["skills"]["enabledSkills"] = [
            "name-" + str(i) + "x" * 240 for i in range(100)]
        raw["unrelated"] = [0] * 35000
        self.store.write_text(json.dumps(raw, separators=(",", ":")))
        before, identity = self.store.read_bytes(), self.store.stat().st_ino
        self.rejected("projected-store-limit", self.prepare, [], allow_name_removal=True)
        self.assertEqual((self.store.read_bytes(), self.store.stat().st_ino), (before, identity))
        del raw["unrelated"]
        self.write(raw)
        mutation = self.prepare([], allow_name_removal=True)
        raw["unrelated"] = [0] * 35000
        self.store.write_text(json.dumps(raw, separators=(",", ":")))
        before, identity = self.store.read_bytes(), self.store.stat().st_ino
        self.rejected("projected-store-limit", self.bridge.apply, mutation)
        self.assertEqual((self.store.read_bytes(), self.store.stat().st_ino), (before, identity))

    def test_exact_writer_size_limit_remains_compensatable(self):
        raw = defaults()
        raw["resourceDefaults"]["skills"]["enabledSkills"] = []
        raw["padding"] = ""
        projected = copy.deepcopy(raw)
        projected["resourceDefaults"]["skills"]["enabledSkills"] = ["A"]
        raw["padding"] = "x" * (262144 - len((json.dumps(projected, indent=2) + "\n").encode()))
        self.store.write_text(json.dumps(raw, separators=(",", ":")))
        mutation = self.prepare(["A"])
        self.bridge.apply(mutation)
        self.assertEqual(self.store.stat().st_size, 262144)
        self.bridge.compensate(mutation)
        self.assertEqual(self.raw(), raw)

    def test_queued_shrinking_save_checks_fresh_restoration_size(self):
        raw = defaults()
        raw["resourceDefaults"]["skills"]["enabledSkills"] = [
            "name-" + str(i) + "x" * 240 for i in range(100)]
        self.write(raw)
        mutation = self.prepare([], allow_name_removal=True)
        holder = self.holder(delay=500)
        with ThreadPoolExecutor(1) as executor:
            future = executor.submit(self.bridge.apply, mutation)
            deadline = time.monotonic() + 2
            lock = Path(str(self.store) + ".lock")
            while len(list(lock.glob("*.json"))) < 2 and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertGreaterEqual(len(list(lock.glob("*.json"))), 2)
            raw["unrelated"] = [0] * 35000
            self.store.write_text(json.dumps(raw, separators=(",", ":")))
            before, identity = self.store.read_bytes(), self.store.stat().st_ino
            self.rejected("projected-store-limit", future.result, timeout=4)
        self.finish_holder(holder)
        self.assertEqual((self.store.read_bytes(), self.store.stat().st_ino), (before, identity))

    def test_model_profile_capacity_refuses_new_selection_but_allows_existing(self):
        raw = defaults()
        raw["resourceDefaults"]["modelProfiles"] = [
            {"provider": "p", "modelId": str(i), "tools": {"enabledTools": None},
             "skills": {"enabledSkills": []}} for i in range(512)]
        self.store.write_text(json.dumps(raw, separators=(",", ":")))
        before = self.store.read_bytes()
        self.rejected("unrepresentable-selection", self.prepare, ["wanted"], Profile("model", "p", "new"))
        self.assertEqual(self.store.read_bytes(), before)
        mutation = self.prepare(["wanted"], Profile("model", "p", "511"))
        self.assertEqual(self.bridge.apply(mutation)["outcome"], "saved-default")
        self.assertEqual(self.bridge.inspect(self.store, mutation.profile).field.value, ("wanted",))
        self.bridge.compensate(mutation)
        self.assertEqual(self.raw(), raw)

        self.write(defaults())
        mutation = self.prepare(["wanted"], Profile("model", "p", "new"))
        self.store.write_text(json.dumps(raw, separators=(",", ":")))
        before = self.store.read_bytes()
        self.rejected("unrepresentable-restoration", self.bridge.apply, mutation)
        self.assertEqual(self.store.read_bytes(), before)

    def test_deleted_sparse_store_is_not_reprovisioned(self):
        self.write({})
        mutation = self.prepare(["wanted"], Profile("model", "p", "new"))
        self.assertFalse(mutation.prerequisites)
        self.store.unlink()
        self.rejected("existing-store-required", self.bridge.apply, mutation)
        self.assertFalse(self.store.exists())

    def test_queued_writer_rechecks_store_existence_size_and_numbers(self):
        for change, reason in (("deleted", "existing-store-required"),
                               ("expanded", "projected-store-limit"),
                               ("integer", "invalid-settings")):
            with self.subTest(change=change):
                self.write({} if change == "deleted" else defaults())
                profile = Profile("model", "p", "new") if change == "deleted" else Profile("global")
                mutation = self.prepare(["wanted"], profile, allow_name_removal=True)
                (self.base / "ready").unlink(missing_ok=True)
                holder = self.holder(delay=500)
                with ThreadPoolExecutor(1) as executor:
                    future = executor.submit(self.bridge.apply, mutation)
                    deadline = time.monotonic() + 2
                    lock = Path(str(self.store) + ".lock")
                    while len(list(lock.glob("*.json"))) < 2 and time.monotonic() < deadline:
                        time.sleep(0.01)
                    self.assertGreaterEqual(len(list(lock.glob("*.json"))), 2)
                    if change == "deleted":
                        self.store.unlink()
                    else:
                        raw = defaults()
                        raw["unrelated"] = [0] * 40000 if change == "expanded" else 9007199254740993
                        self.store.write_text(json.dumps(raw, separators=(",", ":")))
                    before = self.store.read_bytes() if self.store.exists() else None
                    self.rejected(reason, future.result, timeout=4)
                self.finish_holder(holder)
                self.assertEqual(self.store.read_bytes() if self.store.exists() else None, before)

    def test_unrepresentable_numeric_tokens_refuse_without_replacement(self):
        for token in ("9007199254740993", "9.007199254740993e15", "1e-400", "0.10000000000000001"):
            with self.subTest(token=token):
                raw = json.dumps(defaults())[:-1] + ', "unrelated": ' + token + '}'
                self.store.write_text(raw)
                self.rejected("invalid-settings", self.prepare, ["wanted"], allow_name_removal=True)
                self.assertEqual(self.store.read_text(), raw)
        for number in (42, 1.5, 0.1, 1e-7, 9007199254740991):
            with self.subTest(number=number):
                raw = defaults(); raw["unrelated"] = number
                self.write(raw)
                mutation = self.prepare(["wanted"], allow_name_removal=True)
                self.bridge.apply(mutation)
                self.assertEqual(self.raw()["unrelated"], number)
                self.bridge.compensate(mutation)
                self.assertEqual(self.raw(), raw)

    def test_lock_symlink_and_special_record_refuse(self):
        mutation = self.prepare([], allow_name_removal=True)
        lock = Path(str(self.store) + ".lock")
        other = self.base / "other"
        other.mkdir()
        lock.symlink_to(other, target_is_directory=True)
        self.rejected("unsafe-path", self.bridge.apply, mutation)
        lock.unlink()
        lock.mkdir()
        os.mkfifo(lock / "record.json")
        self.rejected("unsafe-path", self.bridge.apply, mutation)

    def test_package_version_export_identity_change_or_missing_blocks(self):
        copied = self.base / "package"
        shutil.copytree(self.package, copied, ignore=shutil.ignore_patterns("node_modules", ".git"))
        bridge = RuntimeBridge(NODE, copied)
        mutation = bridge.prepare(self.store, Profile("global"), [], allow_name_removal=True)
        manifest = copied / "package.json"
        original = manifest.read_text()
        metadata = json.loads(original)
        metadata["version"] = "0.3.4"
        manifest.write_text(json.dumps(metadata))
        self.rejected("unsupported-utility", bridge.apply, mutation)
        metadata["version"] = "0.3.3"
        metadata["exports"]["./resource-management"] = "./other.mjs"
        manifest.write_text(json.dumps(metadata))
        self.rejected("unsupported-utility", bridge.apply, mutation)
        manifest.write_text(original)
        entry = copied / "src/resource-management.mjs"
        entry.write_text(entry.read_text() + "\n// changed\n")
        self.rejected("utility-drift", bridge.apply, mutation)
        entry.unlink()
        self.rejected("unsafe-path", bridge.apply, mutation)

    def test_inherited_store_override_and_node_preload_are_not_used(self):
        decoy = self.base / "decoy.json"
        decoy.write_text('{}')
        with patch.dict(os.environ, {"PI_WEBUI_SETTINGS_FILE": str(decoy),
                                     "NODE_OPTIONS": "--require=/does/not/exist"}):
            mutation = self.prepare([], allow_name_removal=True)
            self.bridge.apply(mutation)
        self.assertEqual(decoy.read_text(), '{}')
        self.assertEqual(self.raw()["resourceDefaults"]["skills"]["enabledSkills"], [])

    def test_store_parent_replacement_refuses(self):
        directory = self.base / "parent"
        directory.mkdir()
        self.store = directory / "settings.json"
        self.write(defaults())
        mutation = self.prepare([], allow_name_removal=True)
        directory.rename(self.base / "old-parent")
        directory.mkdir()
        self.write(defaults())
        self.rejected("store-route-drift", self.bridge.apply, mutation)

    def test_malformed_changed_while_waiting_refuses_inside_callback(self):
        mutation = self.prepare([], allow_name_removal=True)
        holder = self.holder(delay=600)
        with ThreadPoolExecutor(1) as executor:
            future = executor.submit(self.bridge.apply, mutation)
            deadline = time.monotonic() + 2
            lock = Path(str(self.store) + ".lock")
            while len(list(lock.glob("*.json"))) < 2 and time.monotonic() < deadline:
                time.sleep(0.01)
            # The utility already accepted this valid document before calling
            # our updater. A raw ambiguous document must not be normalized away.
            raw = defaults()
            raw["resourceDefaults"]["modelProfiles"].append({"provider": "p", "modelId": "empty", "skills": {"enabledSkills": None}})
            self.write(raw)
            with self.assertRaises(RuntimeProfileError) as error:
                future.result(timeout=4)
            self.assertEqual(error.exception.reason, "normalization-loss")
        self.finish_holder(holder)
        self.assertEqual(self.raw(), raw)


if __name__ == "__main__":
    unittest.main()
