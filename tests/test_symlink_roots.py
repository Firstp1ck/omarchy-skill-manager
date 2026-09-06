from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from unittest.mock import patch

from test_manager import Sandbox
from omarchy_skills import manager, storage
from omarchy_skills.common import Context, SkillError, TOOLS, file_node, json_node, snapshot
from omarchy_skills.paths import resolve_skill_root


class SymlinkRootTests(Sandbox):
    def cursor_link(self):
        target = self.home / ".dotfiles/.cursor"
        target.mkdir(parents=True)
        link = self.home / ".cursor"
        link.symlink_to(".dotfiles/.cursor", target_is_directory=True)
        return link, target

    def test_cursor_dotfile_preview_is_read_only_and_shares_to_real_path(self):
        link, target = self.cursor_link()
        identity = (link.lstat().st_ino, os.readlink(link))
        before = snapshot(self.home, source=True)
        plan = manager.share(self.ctx, [self.source], ["cursor"])
        self.assertEqual(snapshot(self.home, source=True), before)
        self.assertFalse((target / "skills").exists())
        self.assertIn(str(target / "skills/demo"), [c["path"] for c in plan.preview()["changes"]])
        self.assertTrue(any("symlinks are preserved" in w for w in plan.warnings))
        storage.apply(plan)
        self.assertEqual((link.lstat().st_ino, os.readlink(link)), identity)
        self.assertTrue((target / "skills/demo/SKILL.md").is_file())
        self.assertEqual((target / "skills/demo/references/guide.md").read_text(), "Reference data\n")
        record = manager.state(self.ctx)["skills"]["demo"]
        self.assertEqual(record["destinations"]["cursor"], str(target / "skills/demo"))

    def test_update_sync_remove_preserve_dotfile_link(self):
        link, target = self.cursor_link()
        storage.apply(manager.share(self.ctx, [self.source], ["cursor"]))
        (self.source / "references/guide.md").write_text("updated")
        storage.apply(manager.update(self.ctx, ["demo"]))
        self.assertEqual((target / "skills/demo/references/guide.md").read_text(), "updated")
        storage.apply(manager.sync(self.ctx, ["demo"], ["cursor", "opencode"]))
        storage.apply(manager.remove(self.ctx, ["demo"]))
        self.assertTrue(link.is_symlink())
        self.assertEqual(os.readlink(link), ".dotfiles/.cursor")
        self.assertFalse((target / "skills/demo").exists())
        self.assertTrue(self.source.exists())

    def test_all_tool_root_symlinks_are_supported(self):
        for tool in TOOLS:
            root = self.ctx.target(tool)
            root.parent.mkdir(parents=True, exist_ok=True)
            actual = self.home / ".dotfiles" / (tool + "-skills")
            actual.mkdir(parents=True)
            root.symlink_to(actual, target_is_directory=True)
        storage.apply(manager.share(self.ctx, [self.source], list(TOOLS)))
        for tool in TOOLS:
            self.assertTrue(self.ctx.target(tool).is_symlink())
            self.assertTrue((self.ctx.target(tool) / "demo/SKILL.md").is_file())

    def test_retarget_after_preview_refused_before_any_write(self):
        link, target = self.cursor_link()
        plan = manager.share(self.ctx, [self.source], ["cursor"])
        other = self.home / "other-cursor"
        other.mkdir()
        link.unlink()
        link.symlink_to(other, target_is_directory=True)
        with self.assertRaisesRegex(SkillError, "changed since preview"):
            storage.apply(plan)
        self.assertFalse(self.ctx.state.exists())
        self.assertFalse((target / "skills").exists())
        self.assertFalse((other / "skills").exists())
        self.assertEqual(link.resolve(), other)

    def test_same_target_replaced_link_is_detected(self):
        link, target = self.cursor_link()
        plan = manager.share(self.ctx, [self.source], ["cursor"])
        held = self.home / "old-link"
        link.rename(held)
        link.symlink_to(".dotfiles/.cursor", target_is_directory=True)
        with self.assertRaisesRegex(SkillError, "changed since preview"):
            storage.apply(plan)
        self.assertFalse((target / "skills/demo").exists())

    def test_retarget_during_commit_rolls_back_physical_paths(self):
        link, target = self.cursor_link()
        other = self.home / "other-cursor"
        other.mkdir()
        marker = other / "keep.txt"
        marker.write_text("unrelated")
        plan = manager.share(self.ctx, [self.source], ["cursor"])
        actual_replace = storage.replace
        changed = False
        def retarget(path, node, **kwargs):
            nonlocal changed
            actual_replace(path, node, **kwargs)
            if path == target / "skills/demo" and node is not None and not changed:
                changed = True
                link.unlink()
                link.symlink_to(other, target_is_directory=True)
        with patch.object(storage, "replace", side_effect=retarget):
            with self.assertRaisesRegex(SkillError, "rolled back"):
                storage.apply(plan)
        self.assertFalse((target / "skills/demo").exists())
        self.assertFalse((other / "skills/demo").exists())
        self.assertEqual(marker.read_text(), "unrelated")
        self.assertEqual(manager.state(self.ctx)["skills"], {})
        self.assertEqual(link.resolve(), other)

    def test_retarget_after_last_write_still_rolls_back(self):
        link, target = self.cursor_link()
        other = self.home / "other-cursor"
        other.mkdir()
        plan = manager.share(self.ctx, [self.source], ["cursor"])
        actual_replace = storage.replace
        changed = False
        def retarget(path, node, **kwargs):
            nonlocal changed
            actual_replace(path, node, **kwargs)
            if path == self.ctx.state / "state.json" and node is not None and not changed:
                changed = True
                link.unlink()
                link.symlink_to(other, target_is_directory=True)
        with patch.object(storage, "replace", side_effect=retarget):
            with self.assertRaisesRegex(SkillError, "rolled back"):
                storage.apply(plan)
        self.assertFalse((target / "skills/demo").exists())
        self.assertEqual(manager.state(self.ctx)["skills"], {})

    def test_changed_root_cannot_adopt_identical_copy_as_owned(self):
        link, target = self.cursor_link()
        storage.apply(manager.share(self.ctx, [self.source], ["cursor"]))
        other = self.home / "other-cursor"
        shutil.copytree(target, other)
        link.unlink()
        link.symlink_to(other, target_is_directory=True)
        for operation in (lambda: manager.update(self.ctx, ["demo"]),
                          lambda: manager.sync(self.ctx, ["demo"], ["cursor"]),
                          lambda: manager.remove(self.ctx, ["demo"])):
            with self.assertRaisesRegex(SkillError, "Owned destination moved"):
                operation()
        self.assertTrue((target / "skills/demo/SKILL.md").exists())
        self.assertTrue((other / "skills/demo/SKILL.md").exists())

    def test_legacy_plain_destination_remains_usable(self):
        storage.apply(manager.share(self.ctx, [self.source], ["cursor"]))
        data = manager.state(self.ctx)
        del data["skills"]["demo"]["destinations"]
        storage.replace(self.ctx.state / "state.json", json_node(data))
        storage.apply(manager.update(self.ctx, ["demo"]))
        self.assertIn("cursor", manager.state(self.ctx)["skills"]["demo"]["destinations"])

    def test_legacy_destination_moved_into_dotfiles_requires_migration(self):
        storage.apply(manager.share(self.ctx, [self.source], ["cursor"]))
        data = manager.state(self.ctx)
        del data["skills"]["demo"]["destinations"]
        storage.replace(self.ctx.state / "state.json", json_node(data))
        actual = self.home / ".dotfiles/.cursor"
        actual.parent.mkdir()
        (self.home / ".cursor").rename(actual)
        (self.home / ".cursor").symlink_to(actual, target_is_directory=True)
        with self.assertRaisesRegex(SkillError, "Owned destination moved"):
            manager.remove(self.ctx, ["demo"])
        self.assertTrue((actual / "skills/demo/SKILL.md").exists())

    def test_two_tools_aliasing_one_root_use_one_change(self):
        common = self.home / "shared-skills"
        common.mkdir()
        for tool in ("cursor", "codex"):
            root = self.ctx.target(tool)
            root.parent.mkdir(parents=True)
            root.symlink_to(common, target_is_directory=True)
        plan = manager.share(self.ctx, [self.source], ["cursor", "codex"])
        self.assertEqual(sum(c.path == common / "demo" for c in plan.changes), 1)
        storage.apply(plan)
        storage.apply(manager.remove(self.ctx, ["demo"]))
        self.assertFalse((common / "demo").exists())
        self.assertTrue(self.ctx.target("cursor").is_symlink())
        self.assertTrue(self.ctx.target("codex").is_symlink())

    def test_borrowed_skill_link_below_root_link_is_not_owned(self):
        link, target = self.cursor_link()
        (target / "skills").mkdir()
        (target / "skills/demo").symlink_to(self.source, target_is_directory=True)
        storage.apply(manager.share(self.ctx, [self.source], ["cursor"]))
        self.assertNotIn("cursor", manager.state(self.ctx)["skills"]["demo"]["targets"])
        storage.apply(manager.remove(self.ctx, ["demo"]))
        self.assertTrue(link.is_symlink())
        self.assertTrue((target / "skills/demo").is_symlink())
        self.assertTrue(self.source.exists())

    def test_modified_owned_link_still_blocks_removal(self):
        _, target = self.cursor_link()
        storage.apply(manager.share(self.ctx, [self.source], ["cursor"]))
        link = target / "skills/demo"
        link.unlink()
        link.symlink_to(self.home, target_is_directory=True)
        with self.assertRaisesRegex(SkillError, "externally modified"):
            manager.remove(self.ctx, ["demo"])

    def test_dangling_root_link_refused(self):
        (self.home / ".cursor").symlink_to(self.home / "missing", target_is_directory=True)
        with self.assertRaises(SkillError):
            manager.share(self.ctx, [self.source], ["cursor"])
        self.assertFalse((self.home / "missing").exists())

    def test_outside_home_link_refused(self):
        outside = self.root / "outside"
        outside.mkdir()
        (self.home / ".cursor").symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(SkillError, "escapes the selected scope"):
            manager.share(self.ctx, [self.source], ["cursor"])

    def test_group_writable_target_refused(self):
        _, target = self.cursor_link()
        target.chmod(0o775)
        with self.assertRaisesRegex(SkillError, "without group/other write"):
            manager.share(self.ctx, [self.source], ["cursor"])

    def test_foreign_owned_link_refused(self):
        self.cursor_link()
        uid = os.getuid()
        with patch("omarchy_skills.paths.os.getuid", return_value=uid + 1):
            with self.assertRaisesRegex(SkillError, "not owned by you"):
                manager.share(self.ctx, [self.source], ["cursor"])

    def test_foreign_owned_target_refused(self):
        _, target = self.cursor_link()
        original = Path.lstat
        def foreign(path, *args, **kwargs):
            info = original(path, *args, **kwargs)
            if path == target:
                values = list(info)
                values[4] = os.getuid() + 1
                return os.stat_result(values)
            return info
        with patch.object(Path, "lstat", foreign):
            with self.assertRaisesRegex(SkillError, "user-owned directories"):
                manager.share(self.ctx, [self.source], ["cursor"])

    def test_nested_relative_links_are_pinned(self):
        actual = self.home / ".dotfiles/cursor"
        actual.mkdir(parents=True)
        self.ctx.config.mkdir()
        inner = self.ctx.config / "cursor-link"
        inner.symlink_to("../.dotfiles/cursor", target_is_directory=True)
        (self.home / ".cursor").symlink_to(".config/cursor-link", target_is_directory=True)
        plan = manager.share(self.ctx, [self.source], ["cursor"])
        self.assertEqual(len(plan.roots[0].links), 2)
        other = self.home / "other"
        other.mkdir()
        inner.unlink()
        inner.symlink_to(other, target_is_directory=True)
        with self.assertRaisesRegex(SkillError, "changed since preview"):
            storage.apply(plan)

    def test_symlink_cycle_is_refused(self):
        (self.home / ".cursor").symlink_to("cursor-loop")
        (self.home / "cursor-loop").symlink_to(".cursor")
        with self.assertRaises(SkillError):
            manager.share(self.ctx, [self.source], ["cursor"])

    def test_project_link_must_stay_inside_project(self):
        project = self.home / "project"
        actual = project / ".settings/cursor"
        actual.mkdir(parents=True)
        (project / ".cursor").symlink_to(".settings/cursor", target_is_directory=True)
        ctx = Context(self.home, self.ctx.config, self.ctx.data, project)
        storage.apply(manager.share(ctx, [self.source], ["cursor"]))
        self.assertTrue((actual / "skills/demo/SKILL.md").exists())
        (project / ".cursor").unlink()
        outside = self.home / ".dotfiles/cursor"
        outside.mkdir(parents=True)
        (project / ".cursor").symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(SkillError, "escapes the selected scope"):
            manager.share(ctx, [self.source], ["cursor"])

    def test_general_file_writes_still_refuse_symlink_ancestors(self):
        link, _ = self.cursor_link()
        plan = storage.Plan(self.ctx)
        with self.assertRaisesRegex(SkillError, "Refusing symlink"):
            plan.add(link / "unrelated.json", file_node(b"{}"), "not a native skill route")

    def test_recovery_uses_recorded_physical_paths_after_link_change(self):
        link, target = self.cursor_link()
        plan = manager.share(self.ctx, [self.source], ["cursor"])
        record = {"version": 1, "status": "applying", "state": str(self.ctx.state), "changes": [c.record() for c in plan.changes]}
        storage._journal(self.ctx, record)
        for change in plan.changes[:-1]:
            storage.replace(change.path, change.after, links=change.links)
        other = self.home / "other"
        other.mkdir()
        link.unlink()
        link.symlink_to(other, target_is_directory=True)
        recovery = storage.recovery_plan(self.ctx)
        storage.recover(self.ctx, recovery)
        self.assertFalse((target / "skills/demo").exists())
        self.assertFalse((other / "skills").exists())
        self.assertEqual(link.resolve(), other)
