"""R1 scope/route regressions; installed Pi resolution requires explicit trusted input."""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import unittest
from dataclasses import replace
from pathlib import Path

from test_native_activation import NativeSandbox
from omarchy_skills import activation, catalog, storage
from omarchy_skills.common import SkillError, json_node, snapshot
from omarchy_skills.gui import Bridge, serve

PI_PACKAGE = os.environ.get("SKILL_MANAGER_TEST_PI_PACKAGE")
NODE = shutil.which("node")


class OnlyRefusalTests(NativeSandbox):
    def test_only_unsupported_members_retain_explicit_and_configured_off_cells(self):
        self.install("gemini")
        source_id = self.register(destinations=["cursor"])[0]
        bridge = Bridge(self.ctx)
        self.addCleanup(bridge.close)
        for unsupported in ("gemini-web", "chatgpt-account", "pi"):
            request = {"id": 7, "action": "preview", "operation": "native-activation",
                       "sourceIds": [source_id], "environmentIds": ["gemini", unsupported],
                       "selection": "only", "intent": "on"}
            before = snapshot(self.home, links=True)
            with self.subTest(unsupported=unsupported):
                with self.assertRaises(activation.ActivationBlocked) as error:
                    self.native([source_id], request["environmentIds"], "on", selection="only")
                output = io.StringIO()
                serve(bridge, io.BytesIO((json.dumps(request) + "\n").encode()), output)
                reply = json.loads(output.getvalue())
                details = reply["nativeActivation"]
                self.assertEqual(details, error.exception.details)
                self.assertEqual(details["configuredLocalSnapshot"], ["cursor", "gemini"])
                self.assertEqual({(cell["sourceId"], cell["environmentId"], cell["savedIntent"])
                                  for cell in details["cells"]},
                                 {(source_id, "gemini", "on"), (source_id, unsupported, "on"),
                                  (source_id, "cursor", "off")})
                self.assertTrue(all(cell["reasons"] and not cell["configured"]
                                    and cell["configuredState"] == "blocked" for cell in details["cells"]))
                self.assertFalse(details["ready"])
                self.assertNotIn("token", reply)
                self.assertIsNone(bridge.pending)
                self.assertEqual(snapshot(self.home, links=True), before)

    def test_only_wrong_intent_remains_an_envelope_error(self):
        source_id = self.register()[0]
        with self.assertRaises(SkillError) as error:
            self.native([source_id], ["gemini-web"], "off", selection="only")
        self.assertNotIsInstance(error.exception, activation.ActivationBlocked)


class NativeAttachmentGuardTests(NativeSandbox):
    def test_codex_off_cannot_attach_uncovered_route_but_native_on_can(self):
        self.install("codex")
        source_id = self.register()[0]
        storage.apply(self.native([source_id], ["codex"], "off"))
        before = snapshot(self.home, links=True)
        with self.assertRaisesRegex(SkillError, "native off.*logical loading path"):
            catalog.attach(self.ctx, [source_id], ["codex"])
        self.assertEqual(snapshot(self.home, links=True), before)
        storage.apply(self.native([source_id], ["codex"], "on"))
        self.assertTrue((self.home / ".agents/skills/demo").is_symlink())
        self.assertEqual(catalog.load(self.ctx)["restrictions"], [])


@unittest.skipUnless(PI_PACKAGE, "installed Pi resolver test requires explicit trusted SKILL_MANAGER_TEST_PI_PACKAGE")
class InstalledPiGuardTests(NativeSandbox):
    def setUp(self):
        super().setUp()
        self.assertTrue(NODE, "node is required when SKILL_MANAGER_TEST_PI_PACKAGE is supplied")
        package = Path(PI_PACKAGE).resolve(strict=True)
        manifest = json.loads((package / "package.json").read_text())
        self.assertEqual((manifest["name"], manifest["version"]),
                         ("@earendil-works/pi-coding-agent", "1.8.0"))
        self.module = package / "dist/core/package-manager.js"
        self.assertTrue(self.module.is_file())
        self.install("pi")  # Never executed; only the installed library proves filter behavior.
        self.project = self.home / "project"
        self.project.mkdir()
        (self.project / ".git").mkdir()

    def resolve(self):
        script = """
import {readFileSync, existsSync} from 'node:fs';
import {join} from 'node:path';
const {DefaultPackageManager} = await import(process.env.TRUSTED_PI_MODULE);
const home = process.env.HOME, cwd = process.env.PROBE_PROJECT;
const agentDir = join(home, '.pi/agent');
const settings = path => existsSync(path) ? JSON.parse(readFileSync(path, 'utf8')) : {};
const settingsManager = {
  getGlobalSettings: () => settings(join(agentDir, 'settings.json')),
  getProjectSettings: () => settings(join(cwd, '.pi/settings.json')),
  isProjectTrusted: () => true,
};
const manager = new DefaultPackageManager({cwd, agentDir, settingsManager, builtinExtensions: []});
console.log(JSON.stringify((await manager.resolve()).skills));
"""
        result = subprocess.run([NODE, "--input-type=module", "-e", script], cwd=self.project,
                                env={"HOME": str(self.home), "PATH": os.defpath,
                                     "TMPDIR": str(self.root), "PROBE_PROJECT": str(self.project),
                                     "TRUSTED_PI_MODULE": self.module.as_uri()},
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def assert_resource(self, path, enabled):
        resources = [item for item in self.resolve() if item["path"] == str(path)]
        self.assertEqual(len(resources), 1, resources)
        self.assertIs(resources[0]["enabled"], enabled)

    def inherited_project_off(self, relative):
        origin = self.skill(self.home / relative / "demo")
        ctx = replace(self.ctx, project=self.project)
        storage.apply(catalog.initialize(ctx))
        source_id = self.register([origin], ctx=ctx)[0]
        skill = origin / "SKILL.md"
        config = self.project / ".pi/settings.json"
        # Negative control: the former candidate does not filter inherited resources.
        self.save(config, json.dumps({"skills": ["-" + str(skill)]}))
        self.assert_resource(skill, True)
        config.unlink()
        before = snapshot(self.home, links=True)
        with self.assertRaisesRegex(activation.ActivationBlocked, "inherited user resources"):
            activation.activate(ctx, [source_id], ["pi"], "off")
        self.assertEqual(snapshot(self.home, links=True), before)
        self.assertFalse((self.ctx.pi / "settings.json").exists())
        self.assert_resource(skill, True)

    def test_project_off_refuses_inherited_pi_user_root(self):
        self.inherited_project_off(".pi/agent/skills")

    def test_project_off_refuses_inherited_agents_user_root(self):
        self.inherited_project_off(".agents/skills")

    def test_project_local_filter_is_effective_and_remains_supported(self):
        origin = self.skill(self.project / ".pi/skills/demo")
        ctx = replace(self.ctx, project=self.project)
        storage.apply(catalog.initialize(ctx))
        source_id = self.register([origin], ctx=ctx)[0]
        self.assert_resource(origin / "SKILL.md", True)
        storage.apply(activation.activate(ctx, [source_id], ["pi"], "off"))
        self.assert_resource(origin / "SKILL.md", False)
        self.assertFalse((self.ctx.pi / "settings.json").exists())

    def test_off_before_first_attachment_refuses_uncovered_logical_route(self):
        source_id = self.register()[0]
        storage.apply(self.native([source_id], ["pi"], "off"))
        link = self.ctx.pi / "skills/demo"
        config = self.ctx.pi / "settings.json"
        old_config = config.read_bytes()
        # Negative control: Pi preserves the link's logical filename, so an
        # original-only exclusion leaves the new route enabled.
        link.parent.mkdir(parents=True)
        link.symlink_to(self.source)
        self.assert_resource(link / "SKILL.md", True)
        link.unlink()
        before = snapshot(self.home, links=True)
        with self.assertRaisesRegex(SkillError, "native off.*logical loading path"):
            catalog.attach(self.ctx, [source_id], ["pi"])
        self.assertEqual(snapshot(self.home, links=True), before)
        self.assertEqual(config.read_bytes(), old_config)
        self.assertEqual(self.resolve(), [])
        storage.apply(catalog.recheck(self.ctx, [source_id]))
        self.assertFalse(link.exists())  # Deliberately detached remains detached.

    def test_existing_covered_repair_and_recheck_keep_resolver_disabled(self):
        source_id = self.register(destinations=["pi"])[0]
        storage.apply(self.native([source_id], ["pi"], "off"))
        link = self.ctx.pi / "skills/demo"
        self.assert_resource(link / "SKILL.md", False)
        for operation in (lambda: catalog.attach(self.ctx, [source_id], ["pi"]),
                          lambda: catalog.recheck(self.ctx, [source_id])):
            link.unlink()
            storage.apply(operation())
            self.assert_resource(link / "SKILL.md", False)
            self.assertEqual(catalog.load(self.ctx)["bindings"][catalog._binding_id(source_id, "pi")]["intent"], "off")

    def test_recheck_refuses_older_uncovered_record_without_writes(self):
        source_id = self.register(destinations=["pi"])[0]
        storage.apply(self.native([source_id], ["pi"], "off"))
        link = self.ctx.pi / "skills/demo"
        data = catalog.load(self.ctx)
        data["restrictions"] = [record for record in data["restrictions"]
                                if record["entry"]["selector"]["value"] == str(self.source / "SKILL.md")]
        storage.replace(self.ctx.state / "state.json", json_node(data))
        self.save(self.ctx.pi / "settings.json", json.dumps({"skills": ["-" + str(self.source / "SKILL.md")]}))
        self.assert_resource(link / "SKILL.md", True)
        before = snapshot(self.home, links=True)
        with self.assertRaisesRegex(SkillError, "native off.*logical loading path"):
            catalog.recheck(self.ctx, [source_id])
        self.assertEqual(snapshot(self.home, links=True), before)
        link.unlink()
        before = snapshot(self.home, links=True)
        with self.assertRaisesRegex(SkillError, "native off.*logical loading path"):
            catalog.recheck(self.ctx, [source_id])
        self.assertEqual(snapshot(self.home, links=True), before)
        self.assertEqual(self.resolve(), [])

    def test_covered_repair_rejects_config_drift_at_preview_and_apply(self):
        source_id = self.register(destinations=["pi"])[0]
        storage.apply(self.native([source_id], ["pi"], "off"))
        link = self.ctx.pi / "skills/demo"
        link.unlink()
        config = self.ctx.pi / "settings.json"
        original = config.read_bytes()
        plan = catalog.recheck(self.ctx, [source_id])
        config.write_text('{}\n')
        before = snapshot(self.home, links=True)
        with self.assertRaises(SkillError):
            storage.apply(plan)
        for operation in (lambda: catalog.attach(self.ctx, [source_id], ["pi"]),
                          lambda: catalog.recheck(self.ctx, [source_id])):
            with self.assertRaises(SkillError):
                operation()
        self.assertEqual(snapshot(self.home, links=True), before)
        config.write_bytes(original)
        storage.apply(catalog.recheck(self.ctx, [source_id]))
        self.assert_resource(link / "SKILL.md", False)

    def test_qualified_native_on_atomically_attaches_and_releases_owned_denies(self):
        source_id = self.register()[0]
        storage.apply(self.native([source_id], ["pi"], "off"))
        before = snapshot(self.home, links=True)
        plan = self.native([source_id], ["pi"], "on")
        self.assertEqual(snapshot(self.home, links=True), before)
        self.assertTrue(any(change.path == self.ctx.pi / "settings.json" for change in plan.changes))
        self.assertTrue(any(change.path == self.ctx.pi / "skills/demo" for change in plan.changes))
        storage.apply(plan)
        self.assertEqual(catalog.load(self.ctx)["restrictions"], [])
        self.assert_resource(self.ctx.pi / "skills/demo/SKILL.md", True)

    def test_alias_root_requires_covered_logical_filename(self):
        root = self.home / "shared/skills"
        root.mkdir(parents=True)
        logical = self.ctx.pi / "skills"
        logical.parent.mkdir(parents=True)
        logical.symlink_to(root)
        source_id = self.register(destinations=["pi"])[0]
        storage.apply(self.native([source_id], ["pi"], "off"))
        self.assert_resource(logical / "demo/SKILL.md", False)
        (root / "demo").unlink()
        storage.apply(catalog.recheck(self.ctx, [source_id]))
        self.assert_resource(logical / "demo/SKILL.md", False)

    def test_standalone_origin_recheck_uses_its_actual_filename(self):
        root = self.ctx.pi / "skills"
        root.mkdir(parents=True)
        origin = root / "review.md"
        origin.write_bytes((self.source / "SKILL.md").read_bytes())
        source_id = self.register([origin], destinations=["pi"])[0]
        storage.apply(self.native([source_id], ["pi"], "off"))
        self.assert_resource(origin, False)
        storage.apply(catalog.recheck(self.ctx, [source_id]))
        self.assert_resource(origin, False)
