"""Pi admission regressions against an explicitly trusted installed 1.8.0 loader."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import unittest
from dataclasses import replace
from pathlib import Path

from test_native_activation import NativeSandbox
from omarchy_skills import activation, catalog, storage
from omarchy_skills.common import SkillError, snapshot

PI_PACKAGE = os.environ.get("SKILL_MANAGER_TEST_PI_PACKAGE")
NODE = shutil.which("node")


@unittest.skipUnless(PI_PACKAGE, "installed Pi discovery requires trusted SKILL_MANAGER_TEST_PI_PACKAGE")
class InstalledPiDiscoveryTests(NativeSandbox):
    def setUp(self):
        super().setUp()
        self.assertTrue(NODE, "node is required with SKILL_MANAGER_TEST_PI_PACKAGE")
        self.package = Path(PI_PACKAGE).resolve(strict=True)
        manifest = json.loads((self.package / "package.json").read_text())
        self.assertEqual((manifest["name"], manifest["version"]),
                         ("@earendil-works/pi-coding-agent", "1.8.0"))
        self.install("pi")  # Qualification fixture; the client entrypoint is never run.
        self.project = self.home / "project"
        self.project.mkdir()
        (self.project / ".git").mkdir()
        self.skills = self.ctx.pi / "skills"
        self.skills.mkdir(parents=True)

    def resolve(self):
        script = """
import {readFileSync, existsSync} from 'node:fs';
import {join} from 'node:path';
const {DefaultPackageManager} = await import(process.env.TRUSTED_PI_MANAGER);
const {loadSkillsFromDir, loadSkills} = await import(process.env.TRUSTED_PI_SKILLS);
const agentDir = join(process.env.HOME, '.pi/agent');
const cwd = process.env.PROBE_PROJECT;
const settings = path => existsSync(path) ? JSON.parse(readFileSync(path, 'utf8')) : {};
const settingsManager = {
  getGlobalSettings: () => settings(join(agentDir, 'settings.json')),
  getProjectSettings: () => settings(join(cwd, '.pi/settings.json')),
  isProjectTrusted: () => true,
};
const manager = new DefaultPackageManager({cwd, agentDir, settingsManager, builtinExtensions: []});
const resources = (await manager.resolve()).skills;
const discovered = loadSkillsFromDir({dir: join(agentDir, 'skills'), source: 'user'});
const loaded = loadSkills({cwd, agentDir, includeDefaults: false,
                          skillPaths: resources.filter(item => item.enabled).map(item => item.path)});
console.log(JSON.stringify({resources, discovered, loaded}));
"""
        result = subprocess.run(
            [NODE, "--input-type=module", "-e", script], cwd=self.project,
            env={"HOME": str(self.home), "PATH": os.defpath, "TMPDIR": str(self.root),
                 "PROBE_PROJECT": str(self.project),
                 "TRUSTED_PI_MANAGER": (self.package / "dist/core/package-manager.js").as_uri(),
                 "TRUSTED_PI_SKILLS": (self.package / "dist/core/skills.js").as_uri()},
            capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def assert_resources(self, expected):
        actual = self.resolve()
        self.assertEqual({item["path"]: item["enabled"] for item in actual["resources"]},
                         {str(path): enabled for path, enabled in expected.items()})
        self.assertEqual({item["filePath"] for item in actual["discovered"]["skills"]},
                         {str(path) for path in expected})
        self.assertEqual({item["filePath"] for item in actual["loaded"]["skills"]},
                         {str(path) for path, enabled in expected.items() if enabled})

    def test_grouped_skills_ignore_nested_markdown_and_keep_root_standalone(self):
        engineering = self.skills / "engineering"
        nested = self.skill(engineering / "design", "design")
        other = self.skill(self.skills / "testing/unit", "unit")
        self.save(engineering / "README.md", "# Engineering skills\nNo frontmatter.\n")
        # Even valid standalone frontmatter is not admitted below the root.
        self.save(engineering / "guide.md", "---\nname: guide\ndescription: Guide\n---\nGuide\n")
        # A declared skill root terminates discovery, including malformed children.
        self.save(nested / "resources/child/SKILL.md", "# Resource, not a discovered skill\n")
        standalone = self.save(self.skills / "review.md",
                               "---\nname: review\ndescription: Review code\n---\nReview\n")
        origins = [nested, other, standalone]
        ids = self.register(origins)
        records = catalog.load(self.ctx)["sources"]
        paths = {nested / "SKILL.md": True, other / "SKILL.md": True, standalone: True}
        self.assert_resources(paths)
        originals = snapshot(self.skills, links=True)
        for origin in origins:
            selected = origin / "SKILL.md" if origin.is_dir() else origin
            source_id = next(key for key in ids if records[key]["path"] == str(selected))
            with self.subTest(origin=origin):
                before = snapshot(self.home, links=True)
                plan = self.native([source_id], ["pi"], "off")
                self.assertEqual(snapshot(self.home, links=True), before)
                selectors = plan.preview()["activation"]["cells"][0]["nativeSelectors"]
                self.assertEqual(selectors, [{"kind": "path", "value": str(selected)}])
                storage.apply(plan)
                self.assert_resources({path: path != selected for path in paths})
                restrictions = catalog.load(self.ctx)["restrictions"]
                self.assertEqual([cell["source_id"] for record in restrictions for cell in record["cells"]],
                                 [source_id])
                self.assertEqual(snapshot(self.skills, links=True), originals)
                storage.apply(self.native([source_id], ["pi"], "inherit"))
                self.assert_resources(paths)
                self.assertEqual(snapshot(self.skills, links=True), originals)

    def test_nested_skill_aliases_keep_every_logical_exclusion(self):
        origin = self.skill(self.skills / "engineering/design", "design")
        alias = self.skills / "design-alias"
        alias.symlink_to(origin, target_is_directory=True)
        self.save(origin.parent / "README.md", "# Engineering\n")
        source_id = self.register([origin, alias])[0]
        paths = {origin / "SKILL.md": True, alias / "SKILL.md": True}
        actual = self.resolve()
        # The loader sees both routes; the package manager deduplicates physical files.
        self.assertEqual({item["filePath"] for item in actual["discovered"]["skills"]},
                         {str(path) for path in paths})
        self.assertEqual(len(actual["resources"]), 1)
        self.assertIn(actual["resources"][0]["path"], {str(path) for path in paths})
        self.assertTrue(actual["resources"][0]["enabled"])
        original = snapshot(self.skills, links=True)
        before = snapshot(self.home, links=True)
        plan = self.native([source_id], ["pi"], "off")
        self.assertEqual(snapshot(self.home, links=True), before)
        selectors = plan.preview()["activation"]["cells"][0]["nativeSelectors"]
        self.assertEqual({item["value"] for item in selectors}, {str(path) for path in paths})
        storage.apply(plan)
        actual = self.resolve()
        self.assertEqual(len(actual["resources"]), 1)
        self.assertIn(actual["resources"][0]["path"], {str(path) for path in paths})
        self.assertFalse(actual["resources"][0]["enabled"])
        self.assertEqual(actual["loaded"]["skills"], [])
        self.assertEqual(snapshot(self.skills, links=True), original)

    def test_project_off_refuses_inherited_shared_nested_markdown(self):
        source = self.save(self.home / ".agents/skills/engineering/design.md",
                           "---\nname: design\ndescription: Shared design\n---\nDesign\n")
        ctx = replace(self.ctx, project=self.project)
        storage.apply(catalog.initialize(ctx))
        source_id = self.register([source], ctx=ctx)[0]
        actual = self.resolve()
        self.assertEqual([item["name"] for item in actual["loaded"]["skills"]], ["design"])
        self.assertTrue(actual["resources"][0]["enabled"])
        before = snapshot(self.home, links=True)
        with self.assertRaisesRegex(SkillError, "do not govern inherited user resources"):
            activation.activate(ctx, [source_id], ["pi"], "off")
        self.assertEqual(snapshot(self.home, links=True), before)

    def test_shared_nested_file_alias_retains_logical_exclusion(self):
        source = self.save(self.home / "sources/design.md",
                           "---\nname: design\ndescription: Shared design\n---\nDesign\n")
        alias = self.home / ".agents/skills/engineering/design.md"
        alias.parent.mkdir(parents=True)
        alias.symlink_to(source)
        source_id = self.register([source, alias])[0]
        actual = self.resolve()
        self.assertEqual([item["name"] for item in actual["loaded"]["skills"]], ["design"])
        self.assertTrue(actual["resources"][0]["enabled"])
        before = snapshot(self.home, links=True)
        plan = self.native([source_id], ["pi"], "off")
        self.assertEqual(snapshot(self.home, links=True), before)
        selectors = plan.preview()["activation"]["cells"][0]["nativeSelectors"]
        self.assertEqual({item["value"] for item in selectors}, {str(source), str(alias)})
        original = source.read_bytes()
        storage.apply(plan)
        actual = self.resolve()
        self.assertFalse(actual["resources"][0]["enabled"])
        self.assertEqual(actual["loaded"]["skills"], [])
        self.assertEqual(source.read_bytes(), original)
        self.assertTrue(alias.is_symlink())

    def test_malformed_declared_nested_skill_still_refuses_without_writes(self):
        origin = self.skill(self.skills / "engineering/design", "design")
        self.save(self.skills / "engineering/broken/SKILL.md", "# Missing frontmatter\n")
        source_id = self.register([origin])[0]
        actual = self.resolve()
        self.assertEqual([item["name"] for item in actual["discovered"]["skills"]], ["design"])
        before = snapshot(self.home, links=True)
        with self.assertRaisesRegex(activation.ActivationBlocked, "bounded YAML frontmatter"):
            self.native([source_id], ["pi"], "off")
        self.assertEqual(snapshot(self.home, links=True), before)

    def test_nested_readme_drift_still_invalidates_approved_discovery(self):
        origin = self.skill(self.skills / "engineering/design", "design")
        readme = self.save(origin.parent / "README.md", "# Engineering\n")
        source_id = self.register([origin])[0]
        before = snapshot(self.home, links=True)
        plan = self.native([source_id], ["pi"], "off")
        self.assertEqual(snapshot(self.home, links=True), before)
        readme.write_text("# Changed after preview\n")
        before = snapshot(self.home, links=True)
        with self.assertRaises(SkillError):
            storage.apply(plan)
        self.assertEqual(snapshot(self.home, links=True), before)


class OmpDiscoveryUnchangedTests(NativeSandbox):
    def test_nested_markdown_is_still_inspected_for_omp(self):
        self.install("omp")
        origin = self.skill(self.home / ".omp/agent/skills/engineering/design", "design")
        self.save(origin.parent / "README.md", "# Engineering\n")
        source_id = self.register([origin])[0]
        before = snapshot(self.home, links=True)
        with self.assertRaisesRegex(activation.ActivationBlocked, "bounded YAML frontmatter"):
            self.native([source_id], ["omp"], "off")
        self.assertEqual(snapshot(self.home, links=True), before)
