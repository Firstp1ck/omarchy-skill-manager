from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from omarchy_skills import jsonc, manager, policy, storage
from omarchy_skills.common import Context, SkillError, TOOLS, digest, file_node, snapshot
from omarchy_skills.skills import discover, metadata, skill_snapshot, validate


class Sandbox(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.ctx = Context(self.home, self.home / ".config", self.home / ".local/share")
        self.source = self.skill(self.home / "sources/demo")

    def skill(self, folder, name="demo", extra=""):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "SKILL.md").write_text(f"---\nname: {name}\ndescription: |\n  A useful local skill.\n{extra}---\n\n# Instructions\nRead references/guide.md and run scripts/check.sh only when asked.\n")
        (folder / "references").mkdir(exist_ok=True)
        (folder / "references/guide.md").write_text("Reference data\n")
        (folder / "scripts").mkdir(exist_ok=True)
        script = folder / "scripts/check.sh"
        script.write_text("#!/bin/sh\necho NEVER_EXECUTE_DURING_IMPORT\n")
        script.chmod(0o755)
        return folder

    def share(self, tools=None):
        return storage.apply(manager.share(self.ctx, [self.source], tools or list(TOOLS)))


class SharingTests(Sandbox):
    def test_share_all_full_tree_without_source_changes(self):
        before = snapshot(self.source)
        self.share()
        self.assertEqual(snapshot(self.source), before)
        for tool in TOOLS:
            path = self.ctx.target(tool) / "demo"
            self.assertEqual((path / "references/guide.md").read_bytes(), (self.source / "references/guide.md").read_bytes())
            self.assertEqual((path / "SKILL.md").read_bytes(), (self.source / "SKILL.md").read_bytes())
            self.assertTrue(os.access(path / "scripts/check.sh", os.X_OK))
        self.assertEqual(set(manager.state(self.ctx)["skills"]["demo"]["targets"]), set(TOOLS))

    def test_preview_has_no_writes(self):
        before = snapshot(self.home)
        plan = manager.share(self.ctx, [self.source], list(TOOLS))
        self.assertGreater(len(plan.preview()["changes"]), 5)
        self.assertEqual(snapshot(self.home), before)
        self.assertFalse(self.ctx.state.exists())

    def test_idempotent(self):
        self.share()
        plan = manager.share(self.ctx, [self.source], list(TOOLS))
        self.assertEqual(plan.changes, [])
        self.assertEqual(storage.apply(plan)["status"], "unchanged")

    def test_project_scope_isolated(self):
        project = self.home / "project with spaces"
        project.mkdir()
        ctx = Context(self.home, self.ctx.config, self.ctx.data, project)
        storage.apply(manager.share(ctx, [self.source], list(TOOLS)))
        for tool in TOOLS:
            self.assertTrue((ctx.target(tool) / "demo/SKILL.md").is_file())
            self.assertFalse((self.ctx.target(tool) / "demo").exists())

    def test_update_owned_copies_and_keep_source(self):
        self.share()
        (self.source / "references/guide.md").write_text("Updated\n")
        storage.apply(manager.update(self.ctx, ["demo"]))
        for tool in TOOLS:
            self.assertEqual((self.ctx.target(tool) / "demo/references/guide.md").read_text(), "Updated\n")
        storage.apply(manager.remove(self.ctx, ["demo"]))
        self.assertTrue(self.source.exists())
        self.assertEqual(manager.state(self.ctx)["skills"], {})
        for tool in TOOLS:
            self.assertFalse((self.ctx.target(tool) / "demo").exists())

    def test_edit_through_link_changes_source_and_unlink_preserves_it(self):
        self.share()
        target = self.ctx.target("cursor") / "demo/SKILL.md"
        target.write_text("User changes")
        self.assertEqual((self.source / "SKILL.md").read_text(), "User changes")
        with self.assertRaises(SkillError):
            manager.update(self.ctx, ["demo"])
        storage.apply(manager.remove(self.ctx, ["demo"]))
        self.assertEqual((self.source / "SKILL.md").read_text(), "User changes")
        self.assertFalse((self.ctx.target("cursor") / "demo").is_symlink())

    def test_collision_preflight_is_all_or_nothing(self):
        other = self.skill(self.ctx.target("cursor") / "demo")
        (other / "references/guide.md").write_text("different")
        with self.assertRaises(SkillError):
            manager.share(self.ctx, [self.source], list(TOOLS))
        self.assertFalse(self.ctx.state.exists())
        self.assertFalse((self.ctx.target("pi") / "demo").exists())

    def test_identical_existing_is_borrowed_never_removed(self):
        existing = self.skill(self.ctx.target("pi") / "demo")
        before = snapshot(existing)
        self.share()
        self.assertNotIn("pi", manager.state(self.ctx)["skills"]["demo"]["targets"])
        storage.apply(manager.remove(self.ctx, ["demo"]))
        self.assertEqual(snapshot(existing), before)

    def test_duplicate_names_different_contents_refused(self):
        other = self.skill(self.home / "other/demo")
        (other / "references/guide.md").write_text("different")
        with self.assertRaisesRegex(SkillError, "Different sources"):
            manager.share(self.ctx, [self.source, other], list(TOOLS))

    def test_alias_is_rejected_without_touching_the_source(self):
        before = snapshot(self.source)
        with self.assertRaisesRegex(SkillError, "Aliases are not supported"):
            manager.share(self.ctx, [self.source], list(TOOLS), "demo-alias")
        self.assertEqual(snapshot(self.source), before)
        self.assertFalse(self.ctx.state.exists())

    def test_alias_rejects_multiple_sources(self):
        with self.assertRaises(SkillError):
            manager.share(self.ctx, [self.source, self.source], list(TOOLS), "alias")

    def test_sync_new_target(self):
        self.share(["pi"])
        storage.apply(manager.sync(self.ctx, ["demo"], ["cursor", "codex"]))
        self.assertTrue((self.ctx.target("cursor") / "demo/SKILL.md").exists())

    def test_create_and_validate(self):
        folder = self.home / "new-skill"
        storage.apply(manager.create(self.ctx, folder, "new-skill", 'Use for "quoted" work.'))
        self.assertEqual(validate(folder)["errors"], [])
        with self.assertRaises(SkillError):
            manager.create(self.ctx, folder, "new-skill", "again")

    def test_standalone_pi_markdown_does_not_copy_itself_on_update(self):
        folder = self.ctx.target("pi")
        folder.mkdir(parents=True)
        file = folder / "demo.md"
        file.write_bytes((self.source / "SKILL.md").read_bytes())
        (folder / "reference.txt").write_text("helper")
        storage.apply(manager.share(self.ctx, [file], list(TOOLS)))
        file.write_text(file.read_text() + "Updated instructions\n")
        storage.apply(manager.update(self.ctx, ["demo"]))
        self.assertFalse((self.ctx.target("pi") / "demo/demo").exists())
        self.assertEqual((self.ctx.target("cursor") / "demo/reference.txt").read_text(), "helper")

    def test_source_name_change_blocks_update(self):
        self.share()
        p = self.source / "SKILL.md"
        p.write_text(p.read_text().replace("name: demo", "name: renamed"))
        with self.assertRaises(SkillError):
            manager.update(self.ctx, ["demo"])


class SafetyTests(Sandbox):
    def test_identical_destination_symlink_reused_read_only(self):
        self.ctx.target("pi").mkdir(parents=True)
        link = self.ctx.target("pi") / "demo"
        link.symlink_to(self.source, target_is_directory=True)
        self.share(["pi"])
        self.assertTrue(link.is_symlink())
        self.assertNotIn("pi", manager.state(self.ctx)["skills"]["demo"]["targets"])

    def test_conflicting_destination_symlink_refused(self):
        other = self.skill(self.home / "other/demo")
        (other / "references/guide.md").write_text("different")
        self.ctx.target("pi").mkdir(parents=True)
        (self.ctx.target("pi") / "demo").symlink_to(other, target_is_directory=True)
        with self.assertRaises(SkillError):
            manager.share(self.ctx, [self.source], ["pi"])

    def test_owned_root_link_borrows_identical_source_read_only(self):
        self.ctx.target("pi").parent.mkdir(parents=True)
        self.ctx.target("pi").symlink_to(self.home / "sources", target_is_directory=True)
        before = snapshot(self.source)
        self.share(["pi"])
        self.assertTrue(self.ctx.target("pi").is_symlink())
        self.assertNotIn("pi", manager.state(self.ctx)["skills"]["demo"]["targets"])
        self.assertEqual(snapshot(self.source), before)

    def test_internal_source_link_is_preserved(self):
        (self.source / "alias.md").symlink_to("references/guide.md")
        self.share(["pi"])
        path = self.ctx.target("pi") / "demo/alias.md"
        self.assertTrue(path.is_symlink())
        self.assertEqual(path.read_text(), "Reference data\n")

    def test_external_source_link_warns_without_following_or_rewriting(self):
        (self.source / "outside").symlink_to(self.home)
        plan = manager.share(self.ctx, [self.source], ["pi"])
        self.assertTrue(any("Resource symlinks" in warning for warning in plan.warnings))
        self.assertTrue((self.source / "outside").is_symlink())
        self.assertFalse(self.ctx.state.exists())

    def test_resource_cycle_is_recorded_opaquely_with_warning(self):
        (self.source / "cycle").symlink_to(self.source)
        plan = manager.share(self.ctx, [self.source], ["pi"])
        self.assertTrue(any("cyclic" in warning for warning in plan.warnings))
        self.assertFalse(self.ctx.state.exists())

    def test_fifo_refused_without_blocking(self):
        os.mkfifo(self.source / "pipe")
        with self.assertRaises(SkillError):
            manager.share(self.ctx, [self.source], ["pi"])

    def test_source_edit_after_preview_refused(self):
        plan = manager.share(self.ctx, [self.source], ["pi"])
        (self.source / "references/guide.md").write_text("new")
        with self.assertRaisesRegex(SkillError, "changed since preview"):
            storage.apply(plan)
        self.assertFalse((self.ctx.target("pi") / "demo").exists())

    def test_destination_edit_after_preview_refused(self):
        plan = manager.share(self.ctx, [self.source], ["pi"])
        self.skill(self.ctx.target("pi") / "demo")
        with self.assertRaises(SkillError):
            storage.apply(plan)

    def test_failure_rolls_back_all_writes(self):
        plan = manager.share(self.ctx, [self.source], list(TOOLS))
        real = storage.replace
        failed = False
        def fail_once(path, node, **kwargs):
            nonlocal failed
            if path == self.ctx.target("claude") / "demo" and not failed:
                failed = True
                raise OSError("injected disk failure")
            return real(path, node, **kwargs)
        with patch.object(storage, "replace", side_effect=fail_once):
            with self.assertRaisesRegex(SkillError, "rolled back"):
                storage.apply(plan)
        for tool in TOOLS:
            self.assertFalse((self.ctx.target(tool) / "demo").exists())
        self.assertEqual(manager.state(self.ctx)["skills"], {})

    def test_lock_conflict(self):
        plan = manager.share(self.ctx, [self.source], ["pi"])
        with storage.locked(self.ctx):
            with self.assertRaisesRegex(SkillError, "running"):
                storage.apply(plan)

    def test_recovery_removes_interrupted_link_without_deleting_source(self):
        plan = manager.share(self.ctx, [self.source], ["pi"])
        record = {"version": 1, "status": "applying", "state": str(self.ctx.state),
                  "changes": [c.record() for c in plan.changes]}
        storage._journal(self.ctx, record)
        first = plan.changes[0]
        storage.replace(first.path, first.after, links=first.links)
        recovery = storage.recovery_plan(self.ctx)
        storage.recover(self.ctx, recovery)
        self.assertFalse(first.path.exists())
        self.assertTrue(self.source.exists())

    def test_recovery_refuses_intervening_edits(self):
        plan = manager.share(self.ctx, [self.source], ["pi"])
        storage._journal(self.ctx, {"version": 1, "status": "applying", "state": str(self.ctx.state), "changes": [c.record() for c in plan.changes]})
        first = plan.changes[0]
        storage.replace(first.path, first.after, links=first.links)
        first.path.unlink()
        first.path.write_text("User edit replaces the managed link")
        with self.assertRaises(SkillError):
            storage.recovery_plan(self.ctx)

    def test_invalid_name(self):
        for name in ("../escape", "-bad", "A", "a--b", "a" * 65):
            with self.assertRaises(SkillError):
                manager.create(self.ctx, self.home / "destination", name, "Description")


class DiscoveryTests(Sandbox):
    def test_shared_root_maps_to_four_tools(self):
        self.skill(self.home / ".agents/skills/demo")
        item = discover(self.ctx).skills[0]
        self.assertEqual(set(item["tools"]), {"pi", "opencode", "cursor", "codex"})
        self.assertEqual(item["runtime_status"], "not verified")

    def test_extra_root_and_duplicate_names_retained(self):
        self.skill(self.home / "other/demo")
        found = discover(self.ctx, [self.home / "sources", self.home / "other"])
        self.assertEqual(len(found.skills), 2)
        self.assertNotEqual(found.skills[0]["id"], found.skills[1]["id"])

    def test_symlink_cycles_do_not_loop_discovery(self):
        (self.source / "loop").symlink_to(self.source)
        self.assertEqual(len(discover(self.ctx, [self.home / "sources"]).skills), 1)

    def test_pi_installed_package_manifest(self):
        package = self.ctx.pi / "npm/node_modules/@test/skills"
        self.skill(package / "resources/demo")
        (package / "package.json").write_text(json.dumps({"pi": {"skills": ["resources/*"]}}))
        found = discover(self.ctx)
        self.assertEqual(len(found.skills), 1)
        self.assertEqual(found.skills[0]["locations"][0]["source"], "installed Pi package")

    def test_ancestor_stops_at_git_root(self):
        parent = self.home / "repo"
        child = parent / "sub"
        child.mkdir(parents=True)
        (parent / ".git").mkdir()
        self.skill(parent / ".agents/skills/demo")
        self.skill(self.home / ".pi/skills/outside", "outside")
        ctx = Context(self.home, self.ctx.config, self.ctx.data, child)
        self.assertEqual([i["name"] for i in discover(ctx).skills], ["demo"])

    def test_yaml_block_and_boolean_like_name(self):
        folder = self.skill(self.home / "on", "on")
        self.assertEqual(validate(folder)["name"], "on")
        self.assertIn("A useful", validate(folder)["description"])

    def test_duplicate_yaml_names_refused(self):
        path = self.source / "SKILL.md"
        path.write_text(path.read_text().replace("name: demo", "name: demo\nname: other"))
        self.assertTrue(validate(self.source)["errors"])

    def test_invalid_yaml_is_visible(self):
        folder = self.ctx.target("pi") / "bad"
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text("---\nname: [\n---\n")
        self.assertTrue(discover(self.ctx).skills[0]["errors"])

    def test_tool_specific_fields_warn_not_rewrite(self):
        p = self.source / "SKILL.md"
        p.write_text(p.read_text().replace("description: |", "disable-model-invocation: true\ncontext: fork\ndescription: |"))
        name, tree, warnings = skill_snapshot(self.source)
        self.assertTrue(any("manual" in w for w in warnings))
        self.assertIn("context: fork", p.read_text())


class PolicyTests(Sandbox):
    def setUp(self):
        super().setUp()
        self.share()

    def test_cursor_disable_refused_without_writes(self):
        before = snapshot(self.ctx.state)
        with self.assertRaisesRegex(SkillError, "Cursor"):
            policy.disable(self.ctx, "cursor", ["demo"])
        self.assertEqual(snapshot(self.ctx.state), before)

    def test_pi_disable_inherited_paths_and_restore(self):
        config = self.ctx.config_path("pi")
        config.write_text('{\n// retained comment\n"theme":"dark", "skills": ["extra",],\n}\n')
        before = config.read_bytes()
        storage.apply(policy.disable(self.ctx, "pi", ["demo"]))
        data = jsonc.loads(config.read_text())
        self.assertEqual(data["theme"], "dark")
        self.assertIn("extra", data["skills"])
        self.assertTrue(any(".agents/skills" in p for p in data["skills"]))
        self.assertIn("// retained comment", config.read_text())
        operation = manager.state(self.ctx)["policies"][-1]["id"]
        storage.apply(policy.enable(self.ctx, operation))
        self.assertEqual(config.read_bytes(), before)

    def test_claude_disable_does_not_edit_shared_skill(self):
        original = snapshot(self.ctx.target("claude") / "demo", links=True)
        storage.apply(policy.disable(self.ctx, "claude", ["demo"]))
        self.assertEqual(jsonc.loads(self.ctx.config_path("claude").read_text())["skillOverrides"]["demo"], "off")
        self.assertEqual(snapshot(self.ctx.target("claude") / "demo", links=True), original)

    def test_opencode_comments_preserved(self):
        p = self.ctx.config_path("opencode")
        p.write_text('{"permission": {"skill": {\n// keep\n"other": "ask",\n}}}\n')
        storage.apply(policy.disable(self.ctx, "opencode", ["demo"]))
        self.assertIn("// keep", p.read_text())
        self.assertEqual(jsonc.loads(p.read_text())["permission"]["skill"], {"other": "ask", "demo": "deny"})

    def test_opencode_agent_override_refused(self):
        self.ctx.config_path("opencode").write_text('{"agent":{"plan":{"permission":{"skill":"allow"}}}}')
        with self.assertRaisesRegex(SkillError, "agent overrides"):
            policy.disable(self.ctx, "opencode", ["demo"])

    def test_codex_toml_preserves_text(self):
        p = self.ctx.config_path("codex")
        p.parent.mkdir(parents=True, exist_ok=True)
        before = '# keep this comment\nmodel = "example"\n'
        p.write_text(before)
        storage.apply(policy.disable(self.ctx, "codex", ["demo"]))
        self.assertTrue(p.read_text().startswith(before))
        self.assertIn("enabled = false", p.read_text())

    def test_restore_does_not_clobber_user_edit(self):
        storage.apply(policy.disable(self.ctx, "claude", ["demo"]))
        record = manager.state(self.ctx)["policies"][-1]
        self.ctx.config_path("claude").write_text('{"user":"changed"}')
        with self.assertRaises(SkillError):
            policy.enable(self.ctx, record["id"])


class JsoncTests(unittest.TestCase):
    def test_comments_strings_and_trailing_commas(self):
        text = '{// comment\n"url":"https://example.test", "skills":["a", /* retained */],}'
        changed = jsonc.set_value(text, ["skills"], ["b", "c"], append=True)
        self.assertEqual(jsonc.loads(changed)["skills"], ["a", "b", "c"])
        self.assertIn("/* retained */", changed)
        self.assertIn("https://example.test", changed)

    def test_duplicate_key_refused(self):
        with self.assertRaises(SkillError):
            jsonc.loads('{"x":1,"x":2}')

    def test_missing_comma_refused(self):
        with self.assertRaises(SkillError):
            jsonc.loads('{"x":1 "y":2}')


if __name__ == "__main__":
    unittest.main()
