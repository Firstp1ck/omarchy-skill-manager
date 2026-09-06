from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import shutil
from unittest.mock import patch

from test_manager import Sandbox
from omarchy_skills import manager, storage
from omarchy_skills.common import SkillError, TOOLS, digest, json_node, snapshot, symlink_node
from omarchy_skills.gui import Bridge
from omarchy_skills.skills import inspect_source


class SourceLinkTests(Sandbox):
    def test_links_all_targets_without_copying_source_content(self):
        marker = b"ONLY-IN-ORIGINAL-SKILL-DO-NOT-COPY"
        (self.source / "marker.txt").write_bytes(marker)
        original = snapshot(self.source)
        storage.apply(manager.share(self.ctx, [self.source], list(TOOLS)))
        for tool in TOOLS:
            link = self.ctx.target(tool) / "demo"
            self.assertTrue(link.is_symlink())
            self.assertEqual(os.readlink(link), str(self.source))
        self.assertFalse((self.ctx.state / "library").exists())
        self.assertEqual(snapshot(self.source), original)
        journal = (self.ctx.state / "transaction.json").read_text()
        self.assertNotIn(base64.b64encode(marker).decode(), journal)
        self.assertNotIn(marker.decode(), journal)
        self.assertEqual(manager.state(self.ctx)["skills"]["demo"]["mode"], "link")

    def test_source_edits_and_new_resources_are_live_without_recheck(self):
        storage.apply(manager.share(self.ctx, [self.source], list(TOOLS)))
        (self.source / "references/guide.md").write_text("live update")
        (self.source / "new-resource.txt").write_text("new resource")
        for tool in TOOLS:
            root = self.ctx.target(tool) / "demo"
            self.assertEqual((root / "references/guide.md").read_text(), "live update")
            self.assertEqual((root / "new-resource.txt").read_text(), "new resource")
        self.assertEqual(manager.inventory(self.ctx)["library"][0]["integrity"], "source changed")
        storage.apply(manager.update(self.ctx, ["demo"]))
        self.assertEqual(manager.inventory(self.ctx)["library"][0]["integrity"], "linked")

    def test_unlink_after_source_disappears_never_recreates_or_deletes_source(self):
        storage.apply(manager.share(self.ctx, [self.source], list(TOOLS)))
        shutil.rmtree(self.source)
        self.assertEqual(manager.inventory(self.ctx)["library"][0]["integrity"], "needs attention")
        storage.apply(manager.remove(self.ctx, ["demo"]))
        for tool in TOOLS:
            self.assertFalse(os.path.lexists(self.ctx.target(tool) / "demo"))
        self.assertFalse(self.source.exists())

    def test_unlink_live_sources_does_not_change_content(self):
        storage.apply(manager.share(self.ctx, [self.source], list(TOOLS)))
        (self.source / "references/guide.md").write_text("new source content")
        before = snapshot(self.source)
        storage.apply(manager.remove(self.ctx, ["demo"]))
        self.assertEqual(snapshot(self.source), before)

    def test_missing_managed_link_can_be_repaired_after_preview(self):
        storage.apply(manager.share(self.ctx, [self.source], ["cursor"]))
        link = self.ctx.target("cursor") / "demo"
        link.unlink()
        plan = manager.sync(self.ctx, ["demo"], ["cursor"])
        self.assertFalse(link.exists())
        self.assertEqual(plan.preview()["changes"][0]["action"], "link")
        storage.apply(plan)
        self.assertTrue(link.is_symlink())

    def test_retargeted_managed_link_is_not_overwritten_or_removed(self):
        storage.apply(manager.share(self.ctx, [self.source], ["cursor"]))
        link = self.ctx.target("cursor") / "demo"
        other = self.home / "other"
        other.mkdir()
        link.unlink()
        link.symlink_to(other, target_is_directory=True)
        for operation in (lambda: manager.sync(self.ctx, ["demo"], ["cursor"]), lambda: manager.update(self.ctx, ["demo"]), lambda: manager.remove(self.ctx, ["demo"])):
            with self.assertRaisesRegex(SkillError, "externally modified"):
                operation()
        self.assertEqual(link.resolve(), other)

    def test_equivalent_replaced_link_after_preview_is_detected(self):
        storage.apply(manager.share(self.ctx, [self.source], ["cursor"]))
        link = self.ctx.target("cursor") / "demo"
        plan = manager.remove(self.ctx, ["demo"])
        link.rename(link.with_name("held-original-link"))
        link.symlink_to(self.source, target_is_directory=True)
        with self.assertRaisesRegex(SkillError, "changed since preview"):
            storage.apply(plan)
        self.assertTrue(link.is_symlink())
        self.assertTrue(self.source.exists())

    def test_failed_symlink_stage_cleanup_does_not_traverse_source(self):
        before = snapshot(self.source)
        plan = manager.share(self.ctx, [self.source], ["cursor"])
        original = storage.os.replace
        def fail_link(src, dst):
            if Path(dst) == self.ctx.target("cursor") / "demo":
                raise OSError("injected rename failure")
            return original(src, dst)
        with patch.object(storage.os, "replace", side_effect=fail_link):
            with self.assertRaisesRegex(SkillError, "rolled back"):
                storage.apply(plan)
        self.assertEqual(snapshot(self.source), before)
        self.assertFalse(any(self.ctx.target("cursor").glob(".omarchy-skills-*")))

    def test_same_name_different_original_is_rejected_even_with_equal_content(self):
        other = self.skill(self.home / "other/demo")
        with self.assertRaisesRegex(SkillError, "Different sources"):
            manager.share(self.ctx, [self.source, other], ["cursor"])
        storage.apply(manager.share(self.ctx, [self.source], ["cursor"]))
        with self.assertRaisesRegex(SkillError, "another original source"):
            manager.share(self.ctx, [other], ["opencode"])

    def test_existing_identical_directory_is_not_adopted_as_a_live_link(self):
        existing = self.skill(self.ctx.target("cursor") / "demo")
        plan = manager.share(self.ctx, [self.source], ["cursor"])
        self.assertTrue(any("will not receive live source edits" in w for w in plan.warnings))
        storage.apply(plan)
        self.assertFalse(existing.is_symlink())
        self.assertNotIn("cursor", manager.state(self.ctx)["skills"]["demo"]["targets"])

    def test_standalone_adapter_contains_links_only_and_preserves_name(self):
        parent = self.ctx.target("pi")
        parent.mkdir(parents=True)
        file = parent / "different-file-name.md"
        original = (self.source / "SKILL.md").read_bytes()
        file.write_bytes(original)
        (parent / "reference.txt").write_text("reference")
        storage.apply(manager.share(self.ctx, [file], list(TOOLS)))
        adapter = self.ctx.state / "adapters/demo"
        self.assertTrue(adapter.is_dir())
        self.assertTrue(all(path.is_symlink() for path in adapter.iterdir()))
        self.assertEqual((adapter / "SKILL.md").read_bytes(), original)
        self.assertEqual(file.read_bytes(), original)
        self.assertFalse((parent / "demo").exists())
        self.assertTrue((self.ctx.target("cursor") / "demo").is_symlink())
        self.assertEqual((self.ctx.target("cursor") / "demo/reference.txt").read_text(), "reference")
        (parent / "new-reference.txt").write_text("new")
        storage.apply(manager.update(self.ctx, ["demo"]))
        self.assertTrue((adapter / "new-reference.txt").is_symlink())
        storage.apply(manager.share(self.ctx, [self.ctx.target("cursor") / "demo/SKILL.md"], ["cursor"]))
        file.unlink()
        storage.apply(manager.remove(self.ctx, ["demo"]))
        self.assertFalse(adapter.exists())
        self.assertEqual((parent / "reference.txt").read_text(), "reference")

    def test_standalone_adapter_user_edit_blocks_cleanup(self):
        file = self.source / "extra.md"
        file.write_bytes((self.source / "SKILL.md").read_bytes())
        storage.apply(manager.share(self.ctx, [file], ["cursor"]))
        adapter = self.ctx.state / "adapters/demo"
        (adapter / "added-by-user.txt").write_text("keep")
        with self.assertRaisesRegex(SkillError, "externally modified"):
            manager.remove(self.ctx, ["demo"])
        self.assertTrue(file.exists())

    def test_compatibility_warnings_do_not_rewrite_instructions(self):
        file = self.source / "SKILL.md"
        file.write_text(file.read_text() + "\nUse archwiki_search and questionnaire.\n")
        before = file.read_bytes()
        plan = manager.share(self.ctx, [self.source], ["opencode"])
        self.assertTrue(any("Named Pi integrations" in w and "opencode" in w for w in plan.warnings))
        self.assertTrue(any("Named Pi integrations" in w for w in plan.preview()["compatibilityWarnings"]))
        self.assertTrue(any("Later source edits" in w for w in plan.warnings))
        storage.apply(plan)
        self.assertEqual(file.read_bytes(), before)
        self.assertEqual((self.ctx.target("opencode") / "demo/SKILL.md").read_bytes(), before)

    def test_resource_link_is_not_dereferenced_by_inspection(self):
        outside = self.home / "outside"
        outside.mkdir()
        (outside / "unread.txt").write_text("external data")
        (self.source / "outside").symlink_to(outside, target_is_directory=True)
        source = inspect_source(self.source)
        self.assertEqual(source.tree["entries"]["outside"], symlink_node(outside))
        self.assertTrue(any("Resource symlinks" in w for w in source.warnings))

    def test_skill_named_all_is_not_a_bulk_operation(self):
        other = self.skill(self.home / "sources/all", "all")
        storage.apply(manager.share(self.ctx, [self.source, other], ["cursor"]))
        storage.apply(manager.remove(self.ctx, ["all"]))
        self.assertTrue((self.ctx.target("cursor") / "demo").is_symlink())
        self.assertFalse((self.ctx.target("cursor") / "all").is_symlink())
        self.assertEqual(list(manager.state(self.ctx)["skills"]), ["demo"])
        self.assertTrue(other.exists())

    def test_gui_alias_request_fails_instead_of_rewriting(self):
        bridge = Bridge(self.ctx)
        self.addCleanup(bridge.close)
        before = (self.source / "SKILL.md").read_bytes()
        with self.assertRaisesRegex(SkillError, "Aliases are not supported"):
            bridge.handle({"action": "preview", "operation": "share", "paths": [str(self.source)], "alias": "renamed"})
        self.assertEqual((self.source / "SKILL.md").read_bytes(), before)
        self.assertFalse(self.ctx.state.exists())


class LegacyCopyTests(Sandbox):
    def legacy_copy(self):
        tree = snapshot(self.source)
        destination = self.ctx.target("cursor") / "demo"
        storage.replace(destination, tree)
        storage.replace(self.ctx.state / "library/demo", tree)
        data = {"version": 1, "skills": {"demo": {"source": str(self.source / "SKILL.md"), "hash": digest(tree), "targets": {"cursor": digest(tree)}, "destinations": {"cursor": str(destination)}}}, "policies": []}
        storage.replace(self.ctx.state / "state.json", json_node(data))
        return destination

    def test_legacy_copy_not_automatically_migrated(self):
        destination = self.legacy_copy()
        for operation in (lambda: manager.share(self.ctx, [self.source], ["opencode"]), lambda: manager.sync(self.ctx, ["demo"], ["cursor"]), lambda: manager.update(self.ctx, ["demo"])):
            with self.assertRaisesRegex(SkillError, "legacy copied entry"):
                operation()
        self.assertFalse(destination.is_symlink())
        self.assertEqual(manager.inventory(self.ctx)["library"][0]["mode"], "copy")

    def test_explicit_legacy_cleanup_preserves_original(self):
        destination = self.legacy_copy()
        before = snapshot(self.source)
        storage.apply(manager.remove(self.ctx, ["demo"]))
        self.assertFalse(destination.exists())
        self.assertEqual(snapshot(self.source), before)

    def test_modified_legacy_copy_is_not_deleted(self):
        destination = self.legacy_copy()
        (destination / "SKILL.md").write_text("user edit")
        with self.assertRaisesRegex(SkillError, "externally modified"):
            manager.remove(self.ctx, ["demo"])
        self.assertEqual((destination / "SKILL.md").read_text(), "user edit")
        self.assertTrue(self.source.exists())
