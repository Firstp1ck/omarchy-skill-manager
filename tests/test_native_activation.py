from __future__ import annotations

import copy
import json
import os
import shutil
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from test_catalog_v2 import CatalogSandbox
from omarchy_skills import activation, catalog, environments, maintenance, native_qualification, storage
from omarchy_skills.common import SkillError, file_node, json_node, node_bytes, snapshot
from omarchy_skills.gui import Bridge


class NativeSandbox(CatalogSandbox):
    def install(self, client, version=None):
        package_name, exact = native_qualification.PACKAGES[client]
        package = self.home / "installed" / client
        package.mkdir(parents=True, exist_ok=True)
        entry = package / "bin/cli.js"
        entry.parent.mkdir(exist_ok=True)
        entry.write_text("#!/bin/sh\nexit 97\n")
        entry.chmod(0o755)
        (package / "package.json").write_text(json.dumps({"name": package_name, "version": version or exact or "2.1.337", "bin": {client: "bin/cli.js"}}))
        if client == "codex":
            import platform
            cpu, target = {"x86_64": ("x64", "x86_64-unknown-linux-musl"), "aarch64": ("arm64", "aarch64-unknown-linux-musl")}[platform.machine()]
            native = package / "node_modules" / f"@openai/codex-linux-{cpu}"
            payload = native / "vendor" / target
            (payload / "bin").mkdir(parents=True)
            (payload / "bin/codex").write_text("#!/bin/sh\nexit 97\n")
            (payload / "bin/codex").chmod(0o755)
            (native / "package.json").write_text(json.dumps({"name": "@openai/codex", "version": "0.174.0-linux-" + cpu, "os": ["linux"], "cpu": [cpu]}))
            (payload / "codex-package.json").write_text(json.dumps({"layoutVersion": 1, "version": "0.174.0", "target": target, "variant": "codex", "entrypoint": "bin/codex", "resourcesDir": "codex-resources", "pathDir": "codex-path"}))
        binaries = self.home / "bin"
        binaries.mkdir(exist_ok=True)
        binary = binaries / client
        if binary.is_symlink(): binary.unlink()
        binary.symlink_to(entry)
        os.environ["PATH"] = str(binaries)
        return package

    def native(self, ids, clients, intent, **kwargs):
        return activation.activate(self.ctx, ids, clients, intent, **kwargs)

    def save(self, path, text, mode=0o640):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        path.chmod(mode)
        return path


class NativeActivationTests(NativeSandbox):
    def test_aoff_boff_aon_preserves_originals_permissions_and_unrelated_config(self):
        self.install("gemini")
        other = self.skill(self.home / "sources/second", "second")
        ids = self.register([self.source, other])
        config = self.save(self.home / ".gemini/settings.json", '{ // keep\n "theme": "dark"\n}\n')
        before = [snapshot(self.source), snapshot(other)]
        storage.apply(self.native([ids[0]], ["gemini"], "off"))
        storage.apply(self.native([ids[1]], ["gemini"], "off"))
        plan = self.native([ids[0]], ["gemini"], "on")
        self.assertEqual(sum(change.path == config for change in plan.changes), 1)
        self.assertEqual(plan.preview()["activation"]["cells"][0]["freshness"], "refresh-pending")
        storage.apply(plan)
        self.assertNotIn('"demo"', config.read_text())
        self.assertIn('"second"', config.read_text())
        self.assertIn('// keep', config.read_text())
        self.assertIn('"theme": "dark"', config.read_text())
        self.assertEqual(config.stat().st_mode & 0o777, 0o640)
        self.assertEqual([snapshot(self.source), snapshot(other)], before)
        self.assertEqual(len(catalog.load(self.ctx)["restrictions"]), 1)

    def test_disable_retains_link_detach_retains_owned_off_recheck_never_reattaches(self):
        self.install("gemini")
        source_id = self.register(destinations=["gemini"])[0]
        link = self.home / ".gemini/skills/demo"
        storage.apply(self.native([source_id], ["gemini"], "off"))
        self.assertTrue(link.is_symlink())
        storage.apply(catalog.recheck(self.ctx, [source_id]))
        self.assertEqual(next(iter(catalog.load(self.ctx)["bindings"].values()))["intent"], "off")
        storage.apply(catalog.detach(self.ctx, [source_id], ["gemini"]))
        self.assertFalse(link.is_symlink())
        self.assertEqual(next(iter(catalog.load(self.ctx)["bindings"].values()))["intent"], "off")
        storage.apply(catalog.recheck(self.ctx, [source_id]))
        self.assertFalse(link.is_symlink())
        with self.assertRaisesRegex(SkillError, "owned native"):
            catalog.forget(self.ctx, [source_id])

    def test_missing_source_and_executable_inherit_then_forget(self):
        package = self.install("gemini")
        source_id = self.register()[0]
        storage.apply(self.native([source_id], ["gemini"], "off"))
        self.source.rename(self.home / "sources/renamed")
        shutil.rmtree(package)
        storage.apply(self.native([source_id], ["gemini"], "inherit"))
        self.assertEqual(catalog.load(self.ctx)["restrictions"], [])
        storage.apply(catalog.forget(self.ctx, [source_id]))
        self.assertTrue((self.home / "sources/renamed/SKILL.md").is_file())

    def test_external_native_deny_borrowed_disable_and_enable_refused_zero_writes(self):
        self.install("gemini")
        source_id = self.register()[0]
        config = self.save(self.home / ".gemini/settings.json", '{"skills":{"disabled":["demo"]},"other":1}\n')
        original = config.read_bytes()
        storage.apply(self.native([source_id], ["gemini"], "off"))
        self.assertFalse(catalog.load(self.ctx)["restrictions"][0]["entry"]["owned"])
        before = snapshot(self.home, links=True)
        with self.assertRaisesRegex(SkillError, "External"):
            self.native([source_id], ["gemini"], "on")
        self.assertEqual(snapshot(self.home, links=True), before)
        storage.apply(self.native([source_id], ["gemini"], "inherit"))
        self.assertEqual(config.read_bytes(), original)

    def test_origin_borrowed_shared_routes_codex_path_deny_and_release(self):
        self.install("codex")
        origin = self.skill(self.home / ".agents/skills/demo")
        legacy = self.home / ".codex/skills/demo"
        legacy.parent.mkdir(parents=True)
        legacy.symlink_to(origin)
        source_id = self.register([origin])[0]
        original = snapshot(origin)
        plan = self.native([source_id], ["codex"], "off")
        selectors = plan.preview()["activation"]["cells"][0]["nativeSelectors"]
        self.assertIn(str(legacy / "SKILL.md"), [item["value"] for item in selectors])
        self.assertIn(str(origin / "SKILL.md"), [item["value"] for item in selectors])
        storage.apply(plan)
        storage.apply(self.native([source_id], ["codex"], "on"))
        self.assertEqual(snapshot(origin), original)
        self.assertTrue(legacy.is_symlink())
        self.assertEqual(catalog.load(self.ctx)["restrictions"], [])

    def test_same_name_unselected_collateral_refuses_both_directions(self):
        self.install("gemini")
        other = self.skill(self.home / ".agents/skills/demo")
        ids = self.register([self.source, other])
        before = snapshot(self.home, links=True)
        with self.assertRaisesRegex(SkillError, "unselected distinct source"):
            self.native([ids[0]], ["gemini"], "off")
        self.assertEqual(snapshot(self.home, links=True), before)
        storage.apply(self.native(ids, ["gemini"], "off"))
        self.assertEqual(len(catalog.load(self.ctx)["restrictions"]), 1)
        with self.assertRaisesRegex(SkillError, "unselected distinct source|unselected off cell"):
            self.native([ids[0]], ["gemini"], "on")
        storage.apply(self.native(ids, ["gemini"], "inherit"))
        self.assertTrue(other.is_dir())

    def test_config_alias_consumers_cannot_hold_contrary_independent_state(self):
        self.install("gemini")
        source_id = self.register()[0]
        instances = (environments.InstanceSpec("gemini-second", environments.Client.GEMINI),)
        before = snapshot(self.home, links=True)
        with self.assertRaisesRegex(SkillError, "coupled consumers"):
            self.native([source_id], ["gemini"], "off", instances=instances)
        self.assertEqual(snapshot(self.home, links=True), before)
        storage.apply(self.native([source_id], ["gemini", "gemini-second"], "off", instances=instances))
        self.assertEqual(len(catalog.load(self.ctx)["restrictions"][0]["cells"]), 2)
        with self.assertRaises(SkillError):
            self.native([source_id], ["gemini"], "on")

    def test_config_file_alias_preserved_and_owned_by_physical_path(self):
        self.install("gemini")
        source_id = self.register()[0]
        physical = self.save(self.home / "shared/settings.json", '{}\n')
        logical = self.home / ".gemini/settings.json"
        logical.parent.mkdir(parents=True)
        logical.symlink_to(physical)
        storage.apply(self.native([source_id], ["gemini"], "off"))
        self.assertTrue(logical.is_symlink())
        self.assertEqual(catalog.load(self.ctx)["restrictions"][0]["config"], str(physical))
        storage.apply(self.native([source_id], ["gemini"], "inherit"))
        self.assertTrue(logical.is_symlink())

    def test_subset_leaves_intent_and_reports_incidental_shared_root(self):
        self.install("codex")
        (self.home / ".cursor").mkdir()
        source_id = self.register()[0]
        plan = self.native([source_id], ["codex"], "on")
        self.assertTrue(any("incidental" in value for value in plan.warnings))
        storage.apply(plan)
        bindings = catalog.load(self.ctx)["bindings"]
        self.assertEqual([item["environment_id"] for item in bindings.values()], ["codex"])

    def test_whole_batch_unsupported_all_and_only_are_zero_write(self):
        self.install("gemini")
        source_id = self.register(destinations=["cursor"])[0]
        before = snapshot(self.home, links=True)
        for clients, kwargs in ((["gemini", "cursor"], {}), ([], {"selection": "all-configured"}), (["gemini"], {"selection": "only"})):
            with self.subTest(kwargs=kwargs), self.assertRaises(SkillError):
                self.native([source_id], clients, "on", **kwargs)
            self.assertEqual(snapshot(self.home, links=True), before)

    def test_all_snapshot_rejects_later_membership_even_noop(self):
        self.install("gemini")
        source_id = self.register()[0]
        storage.apply(self.native([source_id], ["gemini"], "off", selection="all-configured"))
        plan = self.native([source_id], [], "off", selection="all-configured")
        self.assertEqual(plan.changes, [])
        (self.home / ".cursor").mkdir()
        with self.assertRaises(SkillError): storage.apply(plan)

    def test_stale_config_identity_same_bytes_and_executable_content_block(self):
        package = self.install("gemini")
        source_id = self.register()[0]
        config = self.save(self.home / ".gemini/settings.json", '{}\n')
        plan = self.native([source_id], ["gemini"], "off")
        replacement = config.with_name("new.json")
        replacement.write_bytes(config.read_bytes())
        replacement.chmod(0o640)
        replacement.replace(config)
        with self.assertRaises(SkillError): storage.apply(plan)
        plan = self.native([source_id], ["gemini"], "off")
        (package / "bin/cli.js").write_text("#!/bin/sh\nexit 96\n")
        with self.assertRaises(SkillError): storage.apply(plan)
        self.assertEqual(config.read_text(), '{}\n')

    def test_native_entry_drift_does_not_release_or_overwrite_ownership(self):
        self.install("gemini")
        source_id = self.register()[0]
        storage.apply(self.native([source_id], ["gemini"], "off"))
        config = self.home / ".gemini/settings.json"
        config.write_text('{}\n')
        before = snapshot(self.home, links=True)
        for intent in ("off", "on", "inherit"):
            with self.subTest(intent=intent), self.assertRaises(SkillError): self.native([source_id], ["gemini"], intent)
            self.assertEqual(snapshot(self.home, links=True), before)

    def test_pi_runtime_extension_and_omp_source_filters_refuse_without_writes(self):
        source_id = self.register()[0]
        for client, content in (("pi", '{"extensions":["setup-skills"]}'), ("omp", 'skills:\n  include:\n    - demo\n')):
            self.install(client)
            config = activation.default_config(self.ctx, environments.InstanceSpec(client, environments.Client(client)))
            self.save(config, content)
            before = snapshot(self.home, links=True)
            with self.subTest(client=client), self.assertRaises(SkillError): self.native([source_id], [client], "off")
            self.assertEqual(snapshot(self.home, links=True), before)
            config.unlink()

    def test_clean_pi_and_omp_default_edit_candidates_are_usable(self):
        source_id = self.register()[0]
        for client in ("pi", "omp"):
            self.install(client)
            storage.apply(self.native([source_id], [client], "off"))
            storage.apply(self.native([source_id], [client], "on"))
            self.assertTrue((activation.default_config(self.ctx, environments.InstanceSpec(client, environments.Client(client)))).is_file())

    def test_project_alias_into_user_settings_or_root_refuses(self):
        self.install("gemini")
        source_id = self.register()[0]
        project = self.home / "project"
        project.mkdir()
        ctx = replace(self.ctx, project=project)
        storage.apply(catalog.initialize(ctx))
        storage.apply(catalog.register(ctx, [self.source]))
        project_id = next(iter(catalog.load(ctx)["sources"]))
        user = self.save(self.home / ".gemini/settings.json", '{}\n')
        (project / ".gemini").mkdir()
        (project / ".gemini/settings.json").symlink_to(user)
        before = snapshot(self.home, links=True)
        with self.assertRaises(SkillError): activation.activate(ctx, [project_id], ["gemini"], "off")
        self.assertEqual(snapshot(self.home, links=True), before)

    def test_recovery_and_reconciliation_validate_resulting_native_entries(self):
        self.install("gemini")
        source_id = self.register()[0]
        storage.apply(self.native([source_id], ["gemini"], "off"))
        config = self.home / ".gemini/settings.json"
        plan = self.native([source_id], ["gemini"], "on")
        journal = {"version": 1, "status": "needs-recovery", "scope": self.ctx.scope,
                   "state": str(self.ctx.state), "changes": [change.record() for change in plan.changes]}
        for change in plan.changes: storage.replace(change.path, change.after, links=change.links)
        storage.replace(self.ctx.state / "transaction.json", json_node(journal))
        config.write_text('{"external":true}\n')
        with self.assertRaises(SkillError): storage.recovery_plan(self.ctx)
        preview = maintenance.reconcile(self.ctx)
        self.assertFalse(preview.details["ready"])
        corrections = preview.details["ownershipCorrections"]
        self.assertTrue(any(item["action"] == "release-native-entry-ownership" for item in corrections))
        storage.apply_reconciliation(maintenance.reconcile(self.ctx, {str(config): "preserve-external"}))
        self.assertEqual(catalog.load(self.ctx)["restrictions"], [])
        self.assertEqual(config.read_text(), '{"external":true}\n')

    def test_unchanged_native_entries_reverse_before_exact_v1_downgrade(self):
        self.install("gemini")
        from omarchy_skills import manager
        other_ctx = replace(self.ctx, data=self.home / "legacy-data")
        storage.apply(manager.share(other_ctx, [self.source], ["cursor"]))
        old = snapshot(other_ctx.state / "state.json")
        storage.apply(catalog.migrate(other_ctx))
        source_id = next(iter(catalog.load(other_ctx)["sources"]))
        storage.apply(activation.activate(other_ctx, [source_id], ["gemini"], "off"))
        plan = maintenance.downgrade(other_ctx)
        self.assertTrue(any("reverse unchanged" in change.reason for change in plan.changes))
        storage.apply(plan)
        self.assertEqual(snapshot(other_ctx.state / "state.json"), old)
        self.assertNotIn('"demo"', (self.home / ".gemini/settings.json").read_text())

    def test_catalog_rejects_orphan_cross_profile_native_records(self):
        self.install("gemini")
        source_id = self.register()[0]
        storage.apply(self.native([source_id], ["gemini"], "off"))
        saved = catalog.load(self.ctx)
        for mutation in (lambda d: d["restrictions"][0].update(profile="other"),
                         lambda d: d["restrictions"][0]["cells"][0].update(source_id="src_" + "0" * 32),
                         lambda d: d["restrictions"][0]["entry"].update(expected="allow"),
                         lambda d: d["restrictions"][0]["cells"][0].update(environment_id="codex")):
            data = copy.deepcopy(saved)
            mutation(data)
            with self.assertRaises(SkillError): catalog.validate(self.ctx, data)


class NativeBridgeTests(NativeSandbox):
    def setUp(self):
        super().setUp()
        self.bridge = Bridge(self.ctx)
        self.addCleanup(self.bridge.close)

    def test_real_plan_bridge_preview_token_cannot_replan(self):
        self.install("gemini")
        source_id = self.register()[0]
        before = snapshot(self.home, links=True)
        result = self.bridge.handle({"action": "preview", "operation": "native-activation", "sourceIds": [source_id],
                                     "environmentIds": ["gemini"], "intent": "off"})
        self.assertEqual(snapshot(self.home, links=True), before)
        self.assertEqual(result["preview"]["activation"]["cells"][0]["savedIntent"], "off")
        self.bridge.handle({"action": "apply", "token": result["token"], "intent": "on", "environmentIds": ["cursor"]})
        self.assertEqual(next(iter(catalog.load(self.ctx)["bindings"].values()))["intent"], "off")
        with self.assertRaises(SkillError): self.bridge.handle({"action": "apply", "token": result["token"]})

    def test_fabricated_caller_version_and_runtime_never_authorize(self):
        source_id = self.register()[0]
        for fields in ({"versionContract": {"client": "gemini", "version": "0.71.1"}},
                       {"instances": [{"instance_id": "gemini", "client": "gemini", "version": {"value": "0.71.1", "source": "trust me"}}]}):
            with self.subTest(fields=fields), self.assertRaises(SkillError):
                self.bridge.handle({"action": "preview", "operation": "native-activation", "sourceIds": [source_id],
                                    "environmentIds": ["gemini"], "intent": "off", **fields})
        self.assertEqual(catalog.load(self.ctx)["restrictions"], [])

    def test_unknown_package_version_and_bin_correspondence_refuse(self):
        source_id = self.register()[0]
        package = self.install("gemini", "0.71.2")
        with self.assertRaises(SkillError): self.native([source_id], ["gemini"], "off")
        data = json.loads((package / "package.json").read_text())
        data.update(version="0.71.1", bin={"gemini": "different.js"})
        (package / "package.json").write_text(json.dumps(data))
        with self.assertRaises(SkillError): self.native([source_id], ["gemini"], "off")

    def test_listing_and_preview_never_execute_package_client(self):
        self.install("claude")
        source_id = self.register()[0]
        with patch("subprocess.Popen", side_effect=AssertionError("must not execute")):
            self.bridge.handle({"action": "list"})
            result = self.bridge.handle({"action": "preview", "operation": "native-activation", "sourceIds": [source_id],
                                         "environmentIds": ["claude"], "intent": "off"})
        self.assertEqual(result["preview"]["activation"]["cells"][0]["version"], "2.1.337")


class NativeInspectionTests(NativeSandbox):
    @classmethod
    def setUpClass(cls):
        import subprocess
        import tempfile
        import unittest
        compiler = shutil.which("cc")
        if not compiler:
            raise unittest.SkipTest("Native executable inspection fixture requires a C compiler")
        cls.compiled = tempfile.TemporaryDirectory(prefix="native-inspection-fixture-")
        root = Path(cls.compiled.name)
        source = root / "client.c"
        source.write_text(r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
int main(int argc, char **argv) {
    if (argc != 2 || strcmp(argv[1], "--version") || !getenv("HOME") || !getenv("XDG_CACHE_HOME")) return 91;
    if (strstr(argv[0], "timeout")) { sleep(15); return 0; }
    if (strstr(argv[0], "noisy")) { for (int i=0;i<100000;i++) puts("too much output"); return 0; }
    char path[4096]; snprintf(path,sizeof path,"%s/inspection.marker",getenv("HOME"));
    FILE *out=fopen(path,"w"); if (!out) return 92; fputs("disposable",out); fclose(out);
    puts("2.1.337 (Claude Code)"); return 0;
}
''')
        cls.stub = root / "client"
        subprocess.run([compiler, str(source), "-o", str(cls.stub)], check=True, capture_output=True, timeout=30)

    @classmethod
    def tearDownClass(cls):
        cls.compiled.cleanup()

    def binary(self, kind="standalone"):
        directory = self.home / kind
        directory.mkdir()
        binary = directory / "claude"
        shutil.copy2(self.stub, binary)
        os.environ["PATH"] = str(directory)
        return binary

    def test_explicit_inspection_isolated_private_expiring_and_drift_guarded(self):
        binary = self.binary()
        source_id = self.register()[0]
        now = [0]
        bridge = Bridge(self.ctx, clock=lambda: now[0])
        self.addCleanup(bridge.close)
        request = {"action": "preview", "operation": "native-activation", "sourceIds": [source_id], "environmentIds": ["claude"], "intent": "off"}
        with self.assertRaisesRegex(SkillError, "inspect-native"): bridge.handle(request)
        before = snapshot(self.home, links=True)
        result = bridge.handle({"action": "inspect-native", "environmentIds": ["claude"]})
        self.assertEqual(result["nativeInspection"][0]["version"], "2.1.337")
        self.assertEqual(snapshot(self.home, links=True), before)
        preview = bridge.handle(request)
        bridge.handle({"action": "apply", "token": preview["token"]})
        self.assertEqual(catalog.load(self.ctx)["restrictions"][0]["entry"]["version"], "2.1.337")
        now[0] = 301
        with self.assertRaisesRegex(SkillError, "inspect-native"): bridge.handle(request)
        bridge.handle({"action": "inspect-native", "environmentIds": ["claude"]})
        preview = bridge.handle(request)
        binary.write_bytes(binary.read_bytes() + b"changed")
        with self.assertRaises(SkillError): bridge.handle({"action": "apply", "token": preview["token"]})

    def test_loud_or_timed_out_inspection_does_not_qualify(self):
        for kind in ("noisy", "timeout"):
            self.binary(kind)
            bridge = Bridge(self.ctx)
            self.addCleanup(bridge.close)
            with self.subTest(kind=kind), self.assertRaises(SkillError):
                bridge.handle({"action": "inspect-native", "environmentIds": ["claude"]})
            self.assertFalse(bridge.native_inspections)


class NativeBatchTests(NativeSandbox):
    def test_forty_sources_two_clients_one_config_change_each_and_only_intent(self):
        self.install("gemini")
        self.install("claude")
        # Both packages share one PATH directory; no package client is executed.
        sources = [self.skill(self.home / f"bulk/skill-{index}", f"skill-{index}") for index in range(40)]
        ids = self.register(sources)
        plan = self.native(ids, ["gemini", "claude"], "off")
        self.assertEqual(len(plan.preview()["activation"]["cells"]), 80)
        config_changes = [change for change in plan.changes if change.path.suffix == ".json" and change.path.name != "state.json"]
        self.assertEqual(len(config_changes), 2)
        storage.apply(plan)
        # Explicit only snapshots both configured clients and leaves all other
        # cells off; an added client later must still require a fresh preview.
        plan = self.native(ids, ["gemini"], "on", selection="only")
        storage.apply(plan)
        data = catalog.load(self.ctx)
        self.assertEqual({binding["intent"] for binding in data["bindings"].values() if binding["environment_id"] == "claude"}, {"off"})
        self.assertEqual({binding["intent"] for binding in data["bindings"].values() if binding["environment_id"] == "gemini"}, {"on"})
        self.assertEqual(len(data["restrictions"]), 40)

    def test_irregular_explicit_cells_and_invalid_combinations(self):
        self.install("gemini")
        self.install("claude")
        ids = self.register()
        cells = [{"sourceId": ids[0], "environmentId": "gemini", "intent": "off"},
                 {"sourceId": ids[0], "environmentId": "claude", "intent": "on"}]
        storage.apply(self.native(ids, [], "off", cells=cells))
        self.assertEqual({item["environment_id"]: item["intent"] for item in catalog.load(self.ctx)["bindings"].values()}, {"gemini": "off", "claude": "on"})
        for selection in ("all-configured", "only"):
            with self.assertRaises(SkillError): self.native(ids, [], "on", selection=selection, cells=cells)
        with self.assertRaises(SkillError): self.native(ids, ["gemini"], "off", selection="only")

    def test_stdio_unsupported_batch_retains_every_requested_cell_and_reason(self):
        import io
        from omarchy_skills.gui import serve
        self.install("gemini")
        source_id = self.register(destinations=["cursor"])[0]
        before = snapshot(self.home, links=True)
        request = {"id": 1, "action": "preview", "operation": "native-activation", "sourceIds": [source_id], "environmentIds": ["gemini", "cursor"], "intent": "off"}
        output = io.StringIO()
        bridge = Bridge(self.ctx)
        self.addCleanup(bridge.close)
        serve(bridge, io.BytesIO((json.dumps(request) + "\n").encode()), output)
        result = json.loads(output.getvalue())
        self.assertEqual({item["environmentId"] for item in result["nativeActivation"]["cells"]}, {"gemini", "cursor"})
        self.assertTrue(all(item["reasons"] for item in result["nativeActivation"]["cells"]))
        self.assertEqual(snapshot(self.home, links=True), before)

    def test_project_default_scope_can_deny_inherited_user_origin(self):
        self.install("gemini")
        origin = self.skill(self.home / ".agents/skills/inherited", "inherited")
        project = self.home / "project"
        project.mkdir()
        ctx = replace(self.ctx, project=project)
        storage.apply(catalog.initialize(ctx))
        storage.apply(catalog.register(ctx, [origin]))
        ids = list(catalog.load(ctx)["sources"])
        before = snapshot(origin)
        storage.apply(activation.activate(ctx, ids, ["gemini"], "off"))
        self.assertTrue((project / ".gemini/settings.json").is_file())
        self.assertFalse((self.home / ".gemini/settings.json").exists())
        self.assertEqual(snapshot(origin), before)

    def test_link_only_inventory_does_not_claim_configured_on(self):
        source_id = self.register(destinations=["gemini"])[0]
        result = Bridge(self.ctx)
        self.addCleanup(result.close)
        cells = result.handle({"action": "list"})["nativeActivation"]["cells"]
        self.assertEqual(cells[0]["savedIntent"], "on")
        self.assertFalse(cells[0]["configured"])
        self.assertEqual(cells[0]["runtimeVerification"], "not verified")


class NativeAdditionalBoundaries(NativeSandbox):
    def test_antigravity_products_detect_only_matching_executable_without_private_markers(self):
        binaries = self.home / "bin"
        binaries.mkdir()
        os.environ["PATH"] = str(binaries)
        for executable, matching, other in (("antigravity", "antigravity-app", "antigravity-ide"),
                                             ("antigravity-ide", "antigravity-ide", "antigravity-app")):
            binary = binaries / executable
            binary.write_text("#!/bin/sh\nexit 97\n")
            binary.chmod(0o755)
            registry = environments.detect(self.ctx)
            configured = {item.spec.instance_id for item in registry.configured_local}
            self.assertIn(matching, configured)
            self.assertNotIn(other, configured)
            self.assertFalse((self.home / ".gemini").exists())
            binary.unlink()
        shared = self.home / ".gemini/config/skills"
        shared.mkdir(parents=True)
        registry = environments.detect(self.ctx)
        self.assertFalse({"antigravity-app", "antigravity-ide"} & {item.spec.instance_id for item in registry.configured_local})

    def test_actual_interrupted_enable_preserves_external_conflict_and_releases_only_owned_entry(self):
        self.install("gemini")
        source_id = self.register()[0]
        storage.apply(self.native([source_id], ["gemini"], "off"))
        source_before = snapshot(self.source)
        config = self.home / ".gemini/settings.json"
        plan = self.native([source_id], ["gemini"], "on")
        original_replace = storage.replace
        failed = [False]
        def fail_catalog(path, node, **kwargs):
            if path == self.ctx.state / "state.json" and not failed[0]:
                failed[0] = True
                config.write_text('{"external":true}\n')
                raise OSError("simulated interrupted native transaction")
            return original_replace(path, node, **kwargs)
        with patch.object(storage, "replace", side_effect=fail_catalog), self.assertRaisesRegex(SkillError, "recovery needed"):
            storage.apply(plan)
        self.assertTrue(storage.recovery_status(self.ctx)["writes_blocked"])
        with self.assertRaises(SkillError): storage.recovery_plan(self.ctx)
        preview = maintenance.reconcile(self.ctx)
        self.assertFalse(preview.details["ready"])
        self.assertEqual(preview.details["requiredDispositions"], [str(config)])
        storage.apply_reconciliation(maintenance.reconcile(self.ctx, {str(config): "preserve-external"}))
        data = catalog.load(self.ctx)
        self.assertEqual(data["restrictions"], [])
        self.assertEqual(next(iter(data["bindings"].values()))["intent"], "inherit")
        self.assertEqual(config.read_text(), '{"external":true}\n')
        self.assertEqual(snapshot(self.source), source_before)

    def test_frontmatter_preference_and_inherited_policy_block_effective_enable(self):
        self.install("claude")
        source_id = self.register()[0]
        file = self.source / "SKILL.md"
        file.write_text(file.read_text().replace("description:", "disable-model-invocation: true\ndescription:"))
        before = snapshot(self.home, links=True)
        with self.assertRaisesRegex(SkillError, "frontmatter"):
            self.native([source_id], ["claude"], "on")
        self.assertEqual(snapshot(self.home, links=True), before)
        file.write_text(file.read_text().replace("disable-model-invocation: true\n", ""))
        project = self.home / "project"
        project.mkdir()
        ctx = replace(self.ctx, project=project)
        storage.apply(catalog.initialize(ctx))
        storage.apply(catalog.register(ctx, [self.source]))
        ids = list(catalog.load(ctx)["sources"])
        user = self.save(self.home / ".claude/settings.json", '{"skillOverrides":{"demo":"off"}}')
        before = snapshot(self.home, links=True)
        with self.assertRaisesRegex(SkillError, "Inherited"):
            activation.activate(ctx, ids, ["claude"], "on")
        self.assertEqual(snapshot(self.home, links=True), before)

    def test_omp_yaml_variant_and_opencode_jsonc_variant_use_existing_file(self):
        source_id = self.register()[0]
        for client, suffix, original in (("omp", ".yaml", "# preserve\n"), ("opencode", ".jsonc", "{ // preserve\n}\n")):
            self.install(client)
            config = activation.default_config(self.ctx, environments.InstanceSpec(client, environments.Client(client))).with_suffix(suffix)
            self.save(config, original)
            storage.apply(self.native([source_id], [client], "off"))
            self.assertIn("preserve", config.read_text())
            storage.apply(self.native([source_id], [client], "inherit"))
            self.assertIn("preserve", config.read_text())
            self.assertFalse(activation.default_config(self.ctx, environments.InstanceSpec(client, environments.Client(client))).exists())

    def test_apply_rejects_untracked_launcher_override_and_directory_identity_change(self):
        self.install("gemini")
        source_id = self.register()[0]
        config = self.save(self.home / ".gemini/settings.json", '{}\n')
        plan = self.native([source_id], ["gemini"], "off")
        os.environ["GEMINI_CLI_SYSTEM_SETTINGS_PATH"] = str(self.home / "other.json")
        with self.assertRaises(SkillError): storage.apply(plan)
        del os.environ["GEMINI_CLI_SYSTEM_SETTINGS_PATH"]
        plan = self.native([source_id], ["gemini"], "off")
        config.parent.rename(self.home / "old-gemini")
        config.parent.mkdir()
        shutil.copy2(self.home / "old-gemini/settings.json", config)
        with self.assertRaises(SkillError): storage.apply(plan)

    def test_new_same_name_route_since_preview_blocks_apply_without_writes(self):
        self.install("gemini")
        source_id = self.register()[0]
        plan = self.native([source_id], ["gemini"], "off")
        self.skill(self.home / ".agents/skills/demo")
        state = snapshot(self.ctx.state / "state.json")
        journal = snapshot(self.ctx.state / "transaction.json")
        with self.assertRaises(SkillError): storage.apply(plan)
        self.assertEqual(snapshot(self.ctx.state / "state.json"), state)
        self.assertEqual(snapshot(self.ctx.state / "transaction.json"), journal)
        self.assertFalse((self.home / ".gemini/settings.json").exists())

    def test_native_selector_cannot_be_rebound_to_different_source_in_saved_state(self):
        self.install("gemini")
        source_id = self.register()[0]
        storage.apply(self.native([source_id], ["gemini"], "off"))
        data = catalog.load(self.ctx)
        data["restrictions"][0]["entry"]["selector"]["value"] = "unrelated"
        data["restrictions"][0]["entry"]["expected"] = "unrelated"
        with self.assertRaises(SkillError): catalog.validate(self.ctx, data)

    def test_all_configured_does_not_silently_drop_supplied_cloud_selection(self):
        self.install("gemini")
        source_id = self.register()[0]
        before = snapshot(self.home, links=True)
        with self.assertRaises(activation.ActivationBlocked) as error:
            self.native([source_id], ["gemini", "chatgpt-account"], "off", selection="all-configured")
        self.assertEqual({item["environmentId"] for item in error.exception.details["cells"]}, {"gemini", "chatgpt-account"})
        self.assertEqual(snapshot(self.home, links=True), before)

    def test_preserved_native_config_retains_link_ownership_as_unqualified_link_intent(self):
        self.install("gemini")
        source_id = self.register(destinations=["gemini"])[0]
        storage.apply(self.native([source_id], ["gemini"], "off"))
        before_data = catalog.load(self.ctx)
        deployment_id = next(iter(before_data["deployments"]))
        config = self.home / ".gemini/settings.json"
        plan = self.native([source_id], ["gemini"], "on")
        journal = {"version": 1, "status": "needs-recovery", "scope": self.ctx.scope,
                   "state": str(self.ctx.state), "changes": [change.record() for change in plan.changes]}
        for change in plan.changes:
            storage.replace(change.path, change.after, links=change.links)
        storage.replace(self.ctx.state / "transaction.json", json_node(journal))
        config.write_text('{"external":true}\n')
        storage.apply_reconciliation(maintenance.reconcile(self.ctx, {str(config): "preserve-external"}))
        data = catalog.load(self.ctx)
        self.assertEqual(data["deployments"], before_data["deployments"])
        binding = next(iter(data["bindings"].values()))
        self.assertEqual(binding["deployment_id"], deployment_id)
        self.assertEqual(binding["intent"], "on")
        self.assertNotIn("activation", binding)
        self.assertTrue(Path(data["deployments"][deployment_id]["path"]).is_symlink())
        bridge = Bridge(self.ctx)
        self.addCleanup(bridge.close)
        cell = bridge.handle({"action": "list"})["nativeActivation"]["cells"][0]
        self.assertFalse(cell["configured"])
        self.assertEqual(cell["configuredState"], "unqualified")
        self.assertEqual(cell["runtimeVerification"], "not verified")

    def test_package_bin_with_exe_suffix_is_qualified_by_mapping_not_filename(self):
        package = self.install("claude")
        original = package / "bin/cli.js"
        executable = package / "bin/claude.exe"
        original.rename(executable)
        data = json.loads((package / "package.json").read_text())
        data["bin"]["claude"] = "bin/claude.exe"
        (package / "package.json").write_text(json.dumps(data))
        binary = self.home / "bin/claude"
        binary.unlink()
        binary.symlink_to(executable)
        source_id = self.register()[0]
        storage.apply(self.native([source_id], ["claude"], "off"))
        self.assertEqual(catalog.load(self.ctx)["restrictions"][0]["entry"]["version"], "2.1.337")

    def test_same_name_native_record_cannot_switch_opaque_source_owner(self):
        self.install("gemini")
        origin = self.skill(self.home / ".gemini/skills/demo")
        ids = self.register([self.source, origin])
        data = catalog.load(self.ctx)
        first = next(key for key, value in data["sources"].items() if value["canonical"] == str(self.source))
        second = next(key for key in ids if key != first)
        storage.apply(self.native([second], ["gemini"], "off"))
        data = catalog.load(self.ctx)
        old_key = catalog._binding_id(second, "gemini")
        binding = data["bindings"].pop(old_key)
        binding["source_id"] = first
        data["bindings"][catalog._binding_id(first, "gemini")] = binding
        data["restrictions"][0]["cells"][0]["source_id"] = first
        with self.assertRaises(SkillError): catalog.validate(self.ctx, data)


    def test_name_wide_off_cannot_override_unselected_saved_on_even_when_link_missing(self):
        self.install("gemini")
        first = self.register(destinations=["gemini"])[0]
        (self.home / ".gemini/skills/demo").unlink()
        other = self.skill(self.home / "other/demo")
        ids = self.register([other])
        second = next(key for key in ids if key != first)
        before = snapshot(self.home, links=True)
        with self.assertRaisesRegex(SkillError, "unselected saved on"):
            self.native([second], ["gemini"], "off")
        self.assertEqual(snapshot(self.home, links=True), before)


    def test_codex_native_payload_version_and_content_are_independently_guarded(self):
        package = self.install("codex")
        source_id = self.register()[0]
        native = next((package / "node_modules/@openai").iterdir())
        manifest = native / "package.json"
        data = json.loads(manifest.read_text())
        data["version"] = "0.173.0-linux-" + data["cpu"][0]
        manifest.write_text(json.dumps(data))
        with self.assertRaisesRegex(SkillError, "payload release/platform"):
            self.native([source_id], ["codex"], "off")
        data["version"] = "0.174.0-linux-" + data["cpu"][0]
        manifest.write_text(json.dumps(data))
        plan = self.native([source_id], ["codex"], "off")
        binary = next((native / "vendor").glob("*/bin/codex"))
        binary.write_text("#!/bin/sh\nexit 96\n")
        with self.assertRaisesRegex(SkillError, "executable changed"):
            storage.apply(plan)
        self.assertFalse((self.home / ".codex/config.toml").exists())
