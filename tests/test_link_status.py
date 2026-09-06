from dataclasses import replace
from pathlib import Path

from test_manager import Sandbox
from omarchy_skills import manager, storage
from omarchy_skills.common import TOOLS, digest, json_node, snapshot


class LinkStatusTests(Sandbox):
    def inventory(self, *sources):
        return manager.inventory(self.ctx, list(sources) or [self.source])

    def source_row(self, result, source=None):
        identity = ((source or self.source) / "SKILL.md").resolve()
        return next(row for row in result["skills"] if Path(row["path"]).resolve() == identity)

    def test_discovery_is_not_a_managed_link(self):
        self.skill(self.ctx.target("pi") / "native", "native")
        result = self.inventory()
        self.assertTrue(result["skills"])
        self.assertTrue(all(row["linked_targets"] == [] and row["link_issues"] == {} for row in result["skills"]))

    def test_all_linked_targets_are_reported_read_only_in_both_views(self):
        self.share()
        before = snapshot(self.home, links=True)
        result = self.inventory()
        for row in (result["library"][0], self.source_row(result)):
            self.assertEqual(row["linked_targets"], sorted(TOOLS))
            self.assertEqual(row["link_issues"], {})
            self.assertEqual(row["link_integrity"], "linked")
        self.assertEqual(snapshot(self.home, links=True), before)

    def test_one_missing_link_does_not_hide_healthy_harnesses(self):
        self.share()
        (self.ctx.target("cursor") / "demo").unlink()
        result = self.inventory()
        for row in (result["library"][0], self.source_row(result)):
            self.assertEqual(row["linked_targets"], sorted(set(TOOLS) - {"cursor"}))
            self.assertEqual(set(row["link_issues"]), {"cursor"})
            self.assertEqual(row["link_integrity"], "needs attention")
        storage.apply(manager.update(self.ctx, ["demo"]))
        self.assertEqual(self.source_row(self.inventory())["linked_targets"], sorted(TOOLS))

    def test_replaced_link_is_not_highlighted(self):
        self.share(["cursor", "opencode"])
        link = self.ctx.target("cursor") / "demo"
        other = self.skill(self.home / "other/demo")
        link.unlink()
        link.symlink_to(other, target_is_directory=True)
        row = self.source_row(self.inventory())
        self.assertEqual(row["linked_targets"], ["opencode"])
        self.assertIn("cursor", row["link_issues"])
        self.assertTrue(any("cursor:" in note for note in row["warnings"]))

    def test_invalid_source_blocks_healthy_badges(self):
        self.share(["cursor"])
        (self.source / "SKILL.md").write_text("not a valid definition")
        result = self.inventory()
        for row in (result["library"][0], self.source_row(result)):
            self.assertEqual(row["linked_targets"], [])
            self.assertIn("cursor", row["link_issues"])

    def test_missing_source_blocks_healthy_badges(self):
        self.share(["cursor"])
        self.source.rename(self.home / "moved-source")
        row = self.inventory()["library"][0]
        self.assertEqual(row["linked_targets"], [])
        self.assertIn("cursor", row["link_issues"])

    def test_live_source_changes_keep_intact_link_badges(self):
        self.share(["cursor"])
        (self.source / "references/guide.md").write_text("Live edit")
        result = self.inventory()
        for row in (result["library"][0], self.source_row(result)):
            self.assertEqual(row["linked_targets"], ["cursor"])
            self.assertEqual(row["link_integrity"], "source changed")

    def test_same_name_other_source_does_not_inherit_highlighting(self):
        other = self.skill(self.home / "other/demo")
        self.share(["cursor"])
        result = self.inventory(self.source, other)
        self.assertEqual(self.source_row(result)["linked_targets"], ["cursor"])
        self.assertEqual(self.source_row(result, other)["linked_targets"], [])

    def test_source_directory_alias_matches_canonical_identity(self):
        alias = self.home / "source-alias"
        alias.symlink_to(self.source, target_is_directory=True)
        storage.apply(manager.share(self.ctx, [alias], ["cursor"]))
        self.assertEqual(self.source_row(self.inventory(alias))["linked_targets"], ["cursor"])

    def test_standalone_adapter_matches_original_definition(self):
        folder = self.ctx.target("pi")
        folder.mkdir(parents=True)
        original = folder / "notes.md"
        original.write_bytes((self.source / "SKILL.md").read_bytes())
        storage.apply(manager.share(self.ctx, [original], ["pi", "cursor"]))
        result = manager.inventory(self.ctx)
        row = next(row for row in result["skills"] if Path(row["path"]).resolve() == original)
        self.assertEqual(row["linked_targets"], ["cursor"])
        adapter = self.ctx.state / "adapters/demo"
        (adapter / "unexpected.txt").write_text("external edit")
        result = manager.inventory(self.ctx)
        self.assertEqual(result["library"][0]["linked_targets"], [])
        self.assertIn("cursor", result["library"][0]["link_issues"])

    def test_borrowed_link_is_not_claimed_as_managed(self):
        target = self.ctx.target("cursor") / "demo"
        target.parent.mkdir(parents=True)
        target.symlink_to(self.source, target_is_directory=True)
        self.share(["cursor"])
        result = self.inventory()
        self.assertEqual(result["library"][0]["owned_targets"], [])
        self.assertEqual(self.source_row(result)["linked_targets"], [])

    def test_legacy_copies_are_not_link_badges(self):
        tree = snapshot(self.source)
        target = self.ctx.target("cursor") / "demo"
        storage.replace(target, tree)
        storage.replace(self.ctx.state / "library/demo", tree)
        record = {"source": str(self.source / "SKILL.md"), "hash": digest(tree), "targets": {"cursor": digest(tree)}, "destinations": {"cursor": str(target)}}
        storage.replace(self.ctx.state / "state.json", json_node({"version": 1, "skills": {"demo": record}, "policies": []}))
        result = self.inventory()
        self.assertEqual(result["library"][0]["linked_targets"], [])
        self.assertEqual(result["library"][0]["link_integrity"], "legacy copy")
        self.assertTrue(all(not row["linked_targets"] for row in result["skills"]))

    def test_unlink_removes_highlight_on_next_scan(self):
        self.share(["cursor"])
        storage.apply(manager.remove(self.ctx, ["demo"]))
        self.assertEqual(self.source_row(self.inventory())["linked_targets"], [])

    def test_project_links_do_not_appear_as_user_owned_links(self):
        project = self.home / "project"
        project.mkdir()
        ctx = replace(self.ctx, project=project)
        storage.apply(manager.share(ctx, [self.source], ["cursor"]))
        self.assertEqual(self.source_row(self.inventory())["linked_targets"], [])
        result = manager.inventory(ctx, [self.source])
        self.assertEqual(self.source_row(result)["linked_targets"], ["cursor"])
