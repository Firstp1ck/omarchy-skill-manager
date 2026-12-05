"""Saved-profile policy at the real utility/stdio boundary; no client launches."""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
import shutil
import select
import subprocess
import sys
import unittest
from unittest.mock import patch
from dataclasses import replace

from test_catalog_v2 import CatalogSandbox
from test_runtime_profiles import defaults
from omarchy_skills import catalog, environments, runtime_policy as policy, runtime_transactions as tx, storage
from omarchy_skills.common import SkillError, file_node, snapshot
from omarchy_skills.gui import Bridge, serve

PACKAGE = os.environ.get("SKILL_MANAGER_TEST_PI_UTILS")
PI_PACKAGE = os.environ.get("SKILL_MANAGER_TEST_PI_PACKAGE")
EXTENSION_SOURCE = (Path(os.environ.get("SKILL_MANAGER_TEST_SETUP_SKILLS",
                                      Path(PACKAGE).resolve().parent / "pi-extension-setup-skills")) if PACKAGE else None)


@unittest.skipUnless(PACKAGE and PI_PACKAGE and EXTENSION_SOURCE and EXTENSION_SOURCE.is_dir(), "explicit installed utility, Pi package and setup-skills sources required")
class RuntimePolicyTests(CatalogSandbox):
    def setUp(self):
        super().setUp()
        self.extension = self.home / "installed/setup"
        self.extension.mkdir(parents=True)
        for name in ("package.json", "index.ts", "omp.ts", "omp-skills.ts"):
            shutil.copy2(EXTENSION_SOURCE / name, self.extension / name)
        self.utility = self.home / "installed/node_modules/@firstpick/pi-utils"
        shutil.copytree(Path(PACKAGE).resolve(), self.utility, ignore=shutil.ignore_patterns("node_modules", ".git"))
        self.install("pi")
        self.settings = self.ctx.pi / "settings.json"
        self.write(self.settings, {"packages": [str(self.extension)]})
        self.store = self.home / ".pi/webui/settings.json"
        self.write(self.store, defaults())
        self.ids = self.register(destinations=["pi"])
        self.bridge = Bridge(self.ctx)
        self.addCleanup(self.bridge.close)

    def write(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))
        path.chmod(0o600)
        return path

    def install(self, client):
        package = self.home / "client-packages" / client
        package.mkdir(parents=True, exist_ok=True)
        manifest = json.loads((Path(PI_PACKAGE).resolve() / "package.json").read_text())
        if client == "omp":
            manifest = {"name": "@oh-my-pi/pi-coding-agent", "version": "19.2.1", "bin": {"omp": "dist/cli.js"}}
        entry = package / manifest["bin"][client]
        entry.parent.mkdir(parents=True)
        # Match the supported installed entrypoint shape. It is never executed.
        entry.write_text("#!/usr/bin/env node\nthrow Error('CLIENT MUST NEVER EXECUTE');\n")
        entry.chmod(0o755)
        self.write(package / "package.json", manifest)
        binaries = self.home / "bin"
        binaries.mkdir(exist_ok=True)
        (binaries / client).symlink_to(entry)
        os.environ["PATH"] = str(binaries)
        return package

    def inspect(self, ids=None, profile=None):
        return self.bridge.handle({"action": "inspect-runtime-profile", "environmentIds": ids or ["pi"], "profile": profile or {"scope": "global"}})["runtimeProfile"]

    def request(self, desired=..., **changes):
        request = {"action": "preview", "operation": "runtime-profile", "environmentIds": ["pi"],
                   "profile": {"scope": "global"}, "desired": ["demo"] if desired is ... else desired,
                   "wholeProfileConfirmed": True, "sharedImpactConfirmed": True}
        request.update(changes)
        return request

    def preview(self, desired=..., **changes):
        return self.bridge.handle(self.request(desired, **changes))

    def apply(self, preview):
        return self.bridge.handle({"action": "apply", "token": preview["token"]})["applied"]

    def saved(self):
        return json.loads(self.store.read_text())["resourceDefaults"]["skills"]["enabledSkills"]

    def wire(self, request):
        output = io.StringIO()
        serve(self.bridge, io.BytesIO((json.dumps({"id": 9, **request}) + "\n").encode()), output)
        return json.loads(output.getvalue())

    def test_real_utility_profile_only_save_and_stdio_preview(self):
        before_source = snapshot(self.source, links=True)
        before_catalog = (self.ctx.state / "state.json").read_bytes()
        reply = self.wire(self.request())
        self.assertNotIn("error", reply, reply)
        preview = reply["result"]
        self.assertEqual(preview["preview"]["changes"], [])
        details = preview["preview"]["runtimeProfile"]
        self.assertTrue(preview["preview"]["externalChange"])
        self.assertTrue(preview["preview"]["requiresApproval"])
        self.assertEqual(details["after"]["value"], ["demo", "A", "unavailable"])
        self.assertEqual(details["preservedNames"], ["A", "unavailable"])
        result = self.apply(preview)
        self.assertEqual((result["status"], result["outcome"]), ("committed", "saved-default"))
        self.assertEqual(self.saved(), ["demo", "A", "unavailable"])
        self.assertEqual(snapshot(self.source, links=True), before_source)
        self.assertEqual((self.ctx.state / "state.json").read_bytes(), before_catalog)
        self.assertEqual(result["runtimeProfile"]["effective"], "unknown")
        self.assertTrue(result["runtimeProfile"]["refreshPending"])
        self.assertEqual(json.loads((self.ctx.state / "transaction.json").read_text())["changes"], [])
        with self.assertRaisesRegex(SkillError, "no longer valid"):
            self.apply(preview)

    def test_profile_qualification_binds_the_catalog_read_before_a_concurrent_commit(self):
        other = self.skill(self.home / "other/second", name="second")
        earlier = catalog.register(self.ctx, [other])
        real_validate = catalog.validate
        committed = {}
        def interleaved(ctx, data):
            result = real_validate(ctx, data)
            if not committed:
                committed["started"] = True
                storage.apply(earlier)
                committed["home"] = snapshot(self.home, links=True)
            return result
        with patch.object(catalog, "validate", side_effect=interleaved):
            preview = self.preview()
        with self.assertRaisesRegex(SkillError, "changed"):
            self.apply(preview)
        self.assertEqual(snapshot(self.home, links=True), committed["home"])
        self.assertEqual({value["name"] for value in catalog.load(self.ctx)["sources"].values()}, {"demo", "second"})

    def test_readonly_list_does_not_execute_helper_or_clients(self):
        before = snapshot(self.home, links=True)
        with patch("subprocess.Popen", side_effect=AssertionError("inventory executed a process")):
            result = self.bridge.handle({"action": "list"})
        self.assertIn("pi", [row["environmentId"] for row in result["runtimeProfiles"]["candidates"]])
        self.assertEqual(snapshot(self.home, links=True), before)

    def test_real_private_process_stdio_cancel_apply_and_relaunch(self):
        environment = {**os.environ, "HOME": str(self.home), "XDG_CONFIG_HOME": str(self.ctx.config), "XDG_DATA_HOME": str(self.ctx.data)}
        command = [sys.executable, str(Path(__file__).resolve().parents[1] / "bin/sync-agent-skills-backend")]
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True, env=environment) as process:
            def send(request):
                process.stdin.write(json.dumps({"id": 1, **request}) + "\n")
                process.stdin.flush()
                self.assertTrue(select.select([process.stdout], [], [], 10)[0], "stdio response timed out")
                return json.loads(process.stdout.readline())
            first = send(self.request())["result"]
            self.assertTrue(send({"action": "cancel"})["result"]["cancelled"])
            self.assertIn("error", send({"action": "apply", "token": first["token"]}))
            second = send(self.request())["result"]
            self.assertEqual(send({"action": "apply", "token": second["token"]})["result"]["applied"]["outcome"], "saved-default")
            process.stdin.close()
            process.wait(timeout=5)
            self.assertEqual(process.returncode, 0, process.stderr.read())
        result = subprocess.run(command, input=json.dumps({"id": 2, "action": "apply", "token": second["token"]}) + "\n",
                                env=environment, text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("no longer valid", json.loads(result.stdout)["error"])

    def test_inspection_is_readonly_exact_saved_fields_and_mapping(self):
        before = snapshot(self.home, links=True)
        details = self.inspect()
        self.assertEqual(details["before"]["value"], ["A", "unavailable"])
        self.assertEqual(details["visible"][0]["sourceIds"], self.ids)
        self.assertEqual(details["visible"][0]["name"], "demo")
        self.assertTrue(details["visible"][0]["selectable"])
        self.assertEqual(details["consumers"], [{"environmentId": "pi", "label": "pi", "client": "pi", "selected": True}])
        self.assertEqual(details["modelOverrides"][0]["modelId"], "one")
        self.assertEqual(details["sessionPins"], "unknown")
        self.assertEqual(snapshot(self.home, links=True), before)
        self.assertIsNone(self.bridge.pending)

    def test_explicit_removal_null_empty_global_and_exact_model(self):
        removed = ["A", "unavailable"]
        with self.assertRaisesRegex(policy.ProfileBlocked, "confirm every removed"):
            self.preview(**{"desired": None})
        for desired in ([], None, ["demo"]):
            with self.subTest(desired=desired):
                self.write(self.store, defaults())
                preview = self.preview(removeUnavailable=True, removedNamesConfirmed=removed, **{"desired": desired})
                self.apply(preview)
                self.assertEqual(self.saved(), desired)
        self.write(self.store, defaults())
        model = {"scope": "model", "provider": "p", "modelId": "new-model"}
        inspected = self.inspect(profile=model)
        self.assertFalse(inspected["before"]["profile_present"])
        preview = self.preview([], profile=model)
        self.assertEqual(preview["preview"]["runtimeProfile"]["profile"], model)
        self.apply(preview)
        raw = json.loads(self.store.read_text())
        self.assertEqual(raw["resourceDefaults"]["skills"]["enabledSkills"], ["A", "unavailable"])
        self.assertEqual(raw["resourceDefaults"]["modelProfiles"][-1]["skills"]["enabledSkills"], [])

    def test_unavailable_removal_requires_exact_separate_choice(self):
        for changes in ({"removeUnavailable": True}, {"removeUnavailable": True, "removedNamesConfirmed": ["A"]},
                        {"removeUnavailable": "yes"}, {"removedNamesConfirmed": ["A"]}):
            with self.subTest(changes=changes), self.assertRaises(policy.ProfileBlocked):
                self.preview([], **changes)
        preview = self.preview([])
        self.assertEqual(preview["preview"]["runtimeProfile"]["after"]["value"], ["A", "unavailable"])

    def test_managed_extension_alias_resolves_physical_node_dependency_ancestry(self):
        managed = self.ctx.pi / "npm/node_modules/@firstpick/pi-extension-setup-skills"
        managed.parent.mkdir(parents=True)
        managed.symlink_to(self.extension)
        self.write(self.settings, {"packages": ["npm:@firstpick/pi-extension-setup-skills"]})
        decoy = managed.parent / "pi-utils"
        decoy.mkdir()
        self.write(decoy / "package.json", {"name": "@firstpick/pi-utils", "version": "0.0.0"})
        # Default Node imports resolve relative to the physical package; the
        # logical alias's different utility must not authorize or block it.
        self.assertTrue(self.inspect()["ready"])
        self.apply(self.preview())
        preview = self.preview([])
        trusted = self.bridge.pending["trusted_bridge"]
        real = trusted.apply
        from omarchy_skills.runtime_profiles import RuntimeProfileError
        def uncertain(mutation):
            real(mutation)
            raise RuntimeProfileError("subprocess-timeout", outcome="unknown")
        with patch.object(trusted, "apply", side_effect=uncertain), self.assertRaises(RuntimeProfileError):
            self.apply(preview)
        recovery = self.bridge.handle({"action": "preview", "operation": "runtime-recovery", "environmentIds": ["pi"],
                                       "fieldDisposition": "restore-before", "dispositions": {}})
        self.apply(recovery)
        self.assertEqual(self.saved(), ["demo", "A", "unavailable"])
        manifest = json.loads((self.utility / "package.json").read_text())
        manifest["version"] = "0.3.2"
        self.write(self.utility / "package.json", manifest)
        with self.assertRaisesRegex(policy.ProfileBlocked, "exactly 0.3.3"):
            self.preview()

    def test_missing_store_or_noncanonical_fields_are_upstream_prerequisites(self):
        self.store.unlink()
        details = self.inspect()
        self.assertIn("existing-store-required", details["prerequisites"])
        self.assertFalse(self.store.exists())
        with self.assertRaisesRegex(policy.ProfileBlocked, "upstream"):
            self.preview()
        self.write(self.store, {"version": 8, "resourceDefaults": {}})
        details = self.inspect()
        self.assertIn("canonical-global-field-required", details["prerequisites"])
        self.assertFalse(details["ready"])
        before = self.store.read_bytes()
        with self.assertRaises(policy.ProfileBlocked):
            self.preview()
        self.assertEqual(self.store.read_bytes(), before)

    def test_whole_scope_and_shared_confirmation_and_claims_never_authorize(self):
        cases = [{"wholeProfileConfirmed": False}, {"sharedImpactConfirmed": False}, {"runtime": {"extension_active": True}},
                 {"version": "1.8.0"}, {"packageRoot": str(self.utility)}, {"store": str(self.store)},
                 {"profile": {"scope": "session"}}, {"profile": {"scope": "model", "provider": "p", "model_id": "a"}},
                 {"desired": ["demo", "demo"]}, {"desired": [" demo"]}, {"desired": "demo"}]
        before = snapshot(self.home, links=True)
        for changes in cases:
            with self.subTest(changes=changes), self.assertRaises(policy.ProfileBlocked):
                self.preview(**changes)
            self.assertIsNone(self.bridge.pending)
        self.assertEqual(snapshot(self.home, links=True), before)

    def test_same_name_current_source_conflicts_block_without_writes(self):
        other = self.skill(self.home / ".agents/skills/demo")
        self.register([other])
        before = snapshot(self.home, links=True)
        details = self.inspect()
        self.assertFalse(details["visible"][0]["selectable"])
        reply = self.wire(self.request())
        self.assertIn("Same-name", reply["error"])
        self.assertFalse(reply["runtimeProfile"]["ready"])
        self.assertNotIn("token", reply)
        self.assertEqual(snapshot(self.home, links=True), before)

    def test_external_native_exclusion_cannot_be_bypassed_or_preserved(self):
        target = self.ctx.pi / "skills/demo/SKILL.md"
        self.write(self.settings, {"packages": [str(self.extension)], "skills": ["-" + str(target)]})
        with self.assertRaisesRegex(policy.ProfileBlocked, "native-excluded"):
            self.preview()
        self.apply(self.preview([], removeUnavailable=True, removedNamesConfirmed=["A", "unavailable"]))
        data = defaults()
        data["resourceDefaults"]["skills"]["enabledSkills"] = ["demo"]
        self.write(self.store, data)
        with self.assertRaisesRegex(policy.ProfileBlocked, "native-excluded"):
            self.preview([])
        self.assertEqual(self.saved(), ["demo"])

    def test_cancel_expiry_context_list_and_retained_operation(self):
        preview = self.preview()
        self.bridge.handle({"action": "cancel"})
        with self.assertRaises(SkillError):
            self.apply(preview)
        preview = self.preview()
        expired = self.bridge.pending["created"] + 301
        self.bridge.clock = lambda: expired
        with self.assertRaisesRegex(SkillError, "expired"):
            self.apply(preview)
        import time
        self.bridge.clock = time.monotonic
        preview = self.preview()
        self.bridge.handle({"action": "list"})
        with self.assertRaises(SkillError):
            self.apply(preview)
        preview = self.preview()
        with patch.object(policy, "prepare", side_effect=AssertionError("apply replanned")):
            self.apply(preview)

    def test_qualification_drift_before_and_after_external_save_keeps_recovery(self):
        mutations = [lambda: (self.extension / "index.ts").write_text("// changed"),
                     lambda: (self.source / "SKILL.md").write_text("changed source"),
                     lambda: self.write(self.settings, {"packages": [str(self.extension)], "skills": ["-/**"]}),
                     lambda: self.write(self.utility / "package.json", {"name": "changed"}),
                     lambda: (self.utility / "src/resource-management.mjs").write_text("// changed helper"),
                     lambda: (self.home / ".claude").mkdir()]
        for mutate in mutations:
            preview = self.preview()
            # Restore these isolated small fixtures after each drift probe.
            before = {path: path.read_bytes() for path in (self.extension / "index.ts", self.source / "SKILL.md", self.settings, self.utility / "package.json", self.utility / "src/resource-management.mjs")}
            mutate()
            with self.subTest(mutate=mutations.index(mutate)), self.assertRaises(SkillError):
                self.apply(preview)
            self.assertEqual(self.saved(), ["A", "unavailable"])
            for path, content in before.items():
                path.write_bytes(content)
            if (self.home / ".claude").exists():
                (self.home / ".claude").rmdir()
        preview = self.preview()
        trusted = self.bridge.pending["trusted_bridge"]
        real = trusted.apply
        def save_then_drift(mutation):
            result = real(mutation)
            (self.home / ".claude").mkdir()
            return result
        with patch.object(trusted, "apply", side_effect=save_then_drift), self.assertRaises(SkillError):
            self.apply(preview)
        self.assertTrue(storage.recovery_status(self.ctx)["writes_blocked"])
        self.assertEqual(self.saved(), ["demo", "A", "unavailable"])
        self.assertTrue(self.bridge.handle({"action": "list"})["runtimeProfiles"]["recovery"]["available"])

    def test_unrelated_utility_save_survives_registry_guard(self):
        preview = self.preview()
        bridge = self.bridge.pending["trusted_bridge"]
        from omarchy_skills.runtime_profiles import Profile
        other = bridge.prepare(self.store, Profile("model", "p", "parallel"), ["unrelated"], allow_name_removal=True)
        bridge.apply(other)
        self.apply(preview)
        raw = json.loads(self.store.read_text())
        self.assertEqual(raw["resourceDefaults"]["modelProfiles"][-1]["skills"]["enabledSkills"], ["unrelated"])

    def test_shared_pi_omp_and_webui_consumers_are_disclosed_and_selected(self):
        self.install("omp")
        config = self.home / ".omp/agent/config.yml"
        config.parent.mkdir(parents=True)
        config.write_text("extensions:\n  - " + str(self.extension / "omp.ts") + "\n")
        with self.assertRaisesRegex(policy.ProfileBlocked, "pi, omp|omp, pi") as error:
            self.inspect()
        self.assertEqual({row["environmentId"] for row in error.exception.details["consumers"]}, {"pi", "omp"})
        details = self.inspect(["pi", "omp"])
        self.assertTrue(details["crossProject"])
        with self.assertRaisesRegex(policy.ProfileBlocked, "OMP new names"):
            self.preview(environmentIds=["pi", "omp"])
        self.apply(self.preview([], environmentIds=["pi", "omp"]))
        self.assertEqual(self.saved(), ["A", "unavailable"])
        self.write(self.home / ".npm-global/lib/node_modules/@firstpick/pi-package-webui/package.json", {"name": "@firstpick/pi-package-webui", "version": "1"})
        with self.assertRaises(policy.ProfileBlocked) as error:
            self.inspect(["pi", "omp"])
        self.assertIn("pi-webui", [row["environmentId"] for row in error.exception.details["consumers"]])
        before = snapshot(self.home, links=True)
        with self.assertRaisesRegex(policy.ProfileBlocked, "consumer/version contract is unsupported"):
            self.inspect(["pi", "omp", "pi-webui"])
        with self.assertRaises(policy.ProfileBlocked):
            self.preview([], environmentIds=["pi", "omp", "pi-webui"])
        self.assertEqual(snapshot(self.home, links=True), before)
        candidates = self.bridge.handle({"action": "list"})["runtimeProfiles"]["candidates"]
        self.assertIn("pi-webui", [row["environmentId"] for row in candidates])

    def test_native_ignore_files_block_extension_rediscovery_against_installed_pi(self):
        node = shutil.which("node", path=os.defpath)
        module = Path(PI_PACKAGE).resolve() / "dist/core/package-manager.js"
        script = """
const {DefaultPackageManager} = await import(process.env.TRUSTED_PI_MODULE);
const settingsManager = {getGlobalSettings: () => ({}), getProjectSettings: () => ({}), isProjectTrusted: () => true};
const manager = new DefaultPackageManager({cwd: process.env.HOME, agentDir: process.env.HOME+'/.pi/agent', settingsManager, builtinExtensions: []});
console.log(JSON.stringify((await manager.resolve()).skills));
"""
        def admitted():
            result = subprocess.run([node, "--input-type=module", "-e", script],
                                    env={"HOME": str(self.home), "PATH": os.defpath, "TMPDIR": str(self.home),
                                         "TRUSTED_PI_MODULE": module.as_uri()},
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)
        self.assertTrue(any(value["path"].endswith("/demo/SKILL.md") for value in admitted()))
        for folder, pattern in ((self.ctx.pi / "skills", "demo/\n"),
                                (self.ctx.pi / "skills/demo", "SKILL.md\n")):
            for filename in (".gitignore", ".ignore", ".fdignore"):
                ignore = folder / filename
                ignore.write_text(pattern)
                with self.subTest(folder=str(folder), filename=filename):
                    self.assertFalse(any(value["path"].endswith("/demo/SKILL.md") for value in admitted()))
                    before = snapshot(self.home, links=True)
                    with self.assertRaisesRegex(policy.ProfileBlocked, "native ignore files"):
                        self.preview(["demo"])
                    self.assertIsNone(self.bridge.pending)
                    self.assertEqual(snapshot(self.home, links=True), before)
                ignore.unlink()
        self.apply(self.preview(["demo"]))
        self.assertIn("demo", self.saved())

    def test_unknown_webui_version_cannot_authorize_shared_profile_save(self):
        self.write(self.home / ".npm-global/lib/node_modules/@firstpick/pi-package-webui/package.json",
                   {"name": "@firstpick/pi-package-webui", "version": "999.0.0"})
        before = snapshot(self.home, links=True)
        with self.assertRaisesRegex(policy.ProfileBlocked, "consumer/version contract is unsupported") as error:
            self.preview(["demo"], environmentIds=["pi", "pi-webui"])
        self.assertEqual({row["environmentId"] for row in error.exception.details["consumers"]}, {"pi", "pi-webui"})
        self.assertIsNone(self.bridge.pending)
        self.assertEqual(snapshot(self.home, links=True), before)

    def test_omp_existing_saved_names_are_opaque_and_new_names_refuse(self):
        self.install("omp")
        # Remove Pi detection while leaving the shared store and extension files.
        (self.home / "bin/pi").unlink()
        shutil.rmtree(self.ctx.pi)
        data = catalog.load(self.ctx)
        data["instances"].pop("pi", None)
        self.write(self.ctx.state / "state.json", data)
        config = self.home / ".omp/agent/config.yml"
        config.parent.mkdir(parents=True)
        config.write_text("extensions:\n  - " + str(self.extension / "omp.ts") + "\n")
        self.assertTrue(self.inspect(["omp"])["ready"])
        self.apply(self.preview(["A"], environmentIds=["omp"]))
        self.assertEqual(self.saved(), ["A", "unavailable"])
        with self.assertRaisesRegex(policy.ProfileBlocked, "admitted catalog"):
            self.preview(["new-namespace/name"], environmentIds=["omp"])

    def shared_omp(self):
        self.install("omp")
        config = self.home / ".omp/agent/config.yml"
        config.parent.mkdir(parents=True)
        config.write_text("extensions:\n  - " + str(self.extension / "omp.ts") + "\n")
        saved = defaults()
        saved["resourceDefaults"]["skills"]["enabledSkills"] = ["demo", "A", "unavailable"]
        self.write(self.store, saved)

    def test_shared_omp_preserves_saved_local_names_and_removes_only_confirmed_names(self):
        self.shared_omp()
        details = self.inspect(["pi", "omp"])
        self.assertEqual(details["before"]["value"], ["demo", "A", "unavailable"])
        before = snapshot(self.home, links=True)
        preview = self.preview(details["before"]["value"], environmentIds=["pi", "omp"])
        self.assertEqual(preview["preview"]["runtimeProfile"]["after"]["value"], details["before"]["value"])
        self.bridge.handle({"action": "cancel"})
        self.assertEqual(snapshot(self.home, links=True), before)
        preview = self.preview(["demo"], environmentIds=["pi", "omp"],
                               removeUnavailable=True, removedNamesConfirmed=["A", "unavailable"])
        self.assertEqual(snapshot(self.home, links=True), before)
        self.apply(preview)
        self.assertEqual(self.saved(), ["demo"])
        new = self.skill(self.ctx.pi / "skills/new-skill", name="new-skill")
        self.register([new])
        before = snapshot(self.home, links=True)
        with self.assertRaisesRegex(policy.ProfileBlocked, "OMP new names"):
            self.preview(["demo", "new-skill"], environmentIds=["pi", "omp"])
        self.assertIsNone(self.bridge.pending)
        self.assertEqual(snapshot(self.home, links=True), before)

    def test_shared_omp_saved_native_exclusion_still_blocks_without_writes(self):
        self.shared_omp()
        target = self.ctx.pi / "skills/demo/SKILL.md"
        self.write(self.settings, {"packages": [str(self.extension)], "skills": ["-" + str(target)]})
        before = snapshot(self.home, links=True)
        with self.assertRaisesRegex(policy.ProfileBlocked, "native-excluded"):
            self.preview(["demo"], environmentIds=["pi", "omp"])
        self.assertIsNone(self.bridge.pending)
        self.assertEqual(snapshot(self.home, links=True), before)

    def test_shared_omp_saved_ambiguous_source_still_blocks_without_writes(self):
        self.shared_omp()
        other = self.skill(self.ctx.pi / "skills/another-demo", name="demo")
        self.register([other])
        before = snapshot(self.home, links=True)
        with self.assertRaisesRegex(policy.ProfileBlocked, "ambiguous"):
            self.preview(["demo"], environmentIds=["pi", "omp"])
        self.assertIsNone(self.bridge.pending)
        self.assertEqual(snapshot(self.home, links=True), before)

    def test_custom_launcher_override_mode_project_and_extensions_block(self):
        for key in ("PI_WEBUI_SETTINGS_FILE", "NODE_OPTIONS", "T3_PI_RESOURCE_PROFILES"):
            with patch.dict(os.environ, {key: "untrusted"}), self.subTest(key=key), self.assertRaises(policy.ProfileBlocked):
                self.preview()
        self.write(self.settings, {"packages": [str(self.extension)], "extensions": ["/unsupported/launcher.ts"]})
        with self.assertRaises(policy.ProfileBlocked):
            self.preview()
        self.write(self.settings, {"packages": [str(self.extension)]})
        for mode in (environments.Mode.RPC, environments.Mode.ACP, environments.Mode.PRINT, environments.Mode.JSON):
            data = catalog.load(self.ctx)
            data["instances"]["pi"] = catalog._spec_dict(environments.InstanceSpec("pi", environments.Client.PI, mode=mode))
            self.write(self.ctx.state / "state.json", data)
            with self.subTest(mode=mode), self.assertRaises(policy.ProfileBlocked):
                self.preview()
        project = self.home / "project"
        project.mkdir()
        with self.assertRaises(policy.ProfileBlocked):
            self.preview(project=str(project))

    def test_recovery_uses_independent_helper_without_old_skill_extension_or_client(self):
        preview = self.preview()
        trusted = self.bridge.pending["trusted_bridge"]
        real = trusted.apply
        from omarchy_skills.runtime_profiles import RuntimeProfileError
        def uncertain(mutation):
            real(mutation)
            raise RuntimeProfileError("subprocess-timeout", outcome="unknown")
        with patch.object(trusted, "apply", side_effect=uncertain), self.assertRaises(RuntimeProfileError):
            self.apply(preview)
        self.assertEqual(storage.recovery_status(self.ctx)["external_progress"], "unknown")
        shutil.rmtree(self.extension)
        shutil.rmtree(self.source)
        (self.home / "bin/pi").unlink()
        request = {"action": "preview", "operation": "runtime-recovery", "environmentIds": ["pi"], "fieldDisposition": "restore-before", "dispositions": {}}
        recovery = self.bridge.handle(request)
        self.assertTrue(recovery["preview"]["runtimeRecovery"]["compensationRequired"])
        self.assertTrue(recovery["preview"]["ready"])
        self.apply(recovery)
        self.assertEqual(self.saved(), ["A", "unavailable"])
        self.assertFalse(storage.recovery_status(self.ctx)["writes_blocked"])

    def test_recovery_preserve_external_and_unknown_helper_blocks(self):
        preview = self.preview()
        trusted = self.bridge.pending["trusted_bridge"]
        from omarchy_skills.runtime_profiles import RuntimeProfileError
        with patch.object(trusted, "apply", side_effect=RuntimeProfileError("subprocess-timeout", outcome="unknown")), self.assertRaises(RuntimeProfileError):
            self.apply(preview)
        data = defaults()
        data["resourceDefaults"]["skills"]["enabledSkills"] = ["external"]
        self.write(self.store, data)
        request = {"action": "preview", "operation": "runtime-recovery", "environmentIds": ["pi"], "fieldDisposition": "restore-before", "dispositions": {}}
        with self.assertRaisesRegex(policy.ProfileBlocked, "intervening"):
            self.bridge.handle(request)
        request["fieldDisposition"] = "preserve-external"
        recovery = self.bridge.handle(request)
        self.apply(recovery)
        self.assertEqual(self.saved(), ["external"])
        self.assertFalse(storage.recovery_status(self.ctx)["writes_blocked"])
        shutil.rmtree(self.utility)
        with self.assertRaisesRegex(policy.ProfileBlocked, "missing"):
            self.bridge.handle(request)

    def test_relaunched_recovery_discloses_validated_prior_preservation_after_compensation(self):
        preview = self.preview()
        trusted = self.bridge.pending["trusted_bridge"]
        path = self.home / "strict-config"
        path.write_text("before")
        plan = storage.Plan(self.ctx)
        plan.add(path, file_node(b"after"), "strict fixture file")
        operation = tx.prepare(plan, trusted.prepare(self.store, policy.Profile("global"), ["demo"], allow_name_removal=True))
        class Interrupted(BaseException):
            pass
        real = tx._persist
        def stop_when(state):
            def persist(plan, record):
                real(plan, record)
                if record["progress"]["external"] == state:
                    raise Interrupted()
            return persist
        with patch.object(tx, "_persist", side_effect=stop_when("saved")), self.assertRaises(Interrupted):
            tx.apply(operation, trusted)
        external = self.home / "external-config"
        external.write_text("external")
        path.unlink()
        path.symlink_to(external)
        choices = {str(path): "preserve-external"}
        recovery = tx.recovery_preview(self.ctx, trusted, field_disposition="restore-before", dispositions=choices)
        with patch.object(tx, "_persist", side_effect=stop_when("compensated")), self.assertRaises(Interrupted):
            tx.recovery_apply(recovery, trusted)
        self.bridge.close()
        self.bridge = Bridge(self.ctx)
        self.addCleanup(self.bridge.close)
        before = snapshot(self.home, links=True)
        with patch("omarchy_skills.runtime_profiles._invoke", side_effect=AssertionError("list started helper")):
            details = self.bridge.handle({"action": "list"})["runtimeProfiles"]["recovery"]
        self.assertEqual(snapshot(self.home, links=True), before)
        self.assertFalse(details["ready"])
        self.assertEqual(details["retainedDispositions"], choices)
        details["retainedDispositions"].clear()
        self.assertEqual(storage.recovery_status(self.ctx)["retainedDispositions"], choices)
        request = {"action": "preview", "operation": "runtime-recovery", "environmentIds": ["pi"],
                   "fieldDisposition": "restore-before", "dispositions": choices}
        self.apply(self.bridge.handle(request))
        self.assertEqual(path.readlink(), external)
        self.assertEqual(external.read_text(), "external")
        self.assertEqual(self.saved(), ["A", "unavailable"])
        self.assertEqual(storage.recovery_status(self.ctx)["retainedDispositions"], {})


class DemoRuntimePolicyTests(unittest.TestCase):
    def test_demo_never_calls_qualification_or_helper(self):
        with BridgeContext() as bridge, patch.object(policy, "_qualify", side_effect=AssertionError("demo accessed host")):
            for request in ({"action": "inspect-runtime-profile", "environmentIds": ["pi"], "profile": {"scope": "global"}},
                            {"action": "preview", "operation": "runtime-profile"},
                            {"action": "preview", "operation": "runtime-recovery"}):
                with self.assertRaisesRegex(policy.ProfileBlocked, "Demo"):
                    bridge.handle(request)
            with patch("subprocess.Popen", side_effect=AssertionError("demo executed helper")):
                self.assertIn("Demo", bridge.handle({"action": "list"})["runtimeProfiles"]["reasons"][0])


class BridgeContext:
    def __enter__(self):
        self.bridge = Bridge(demo=True)
        return self.bridge

    def __exit__(self, *args):
        self.bridge.close()
