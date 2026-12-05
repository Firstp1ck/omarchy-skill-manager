from __future__ import annotations

import json
import os
from unittest.mock import patch

from test_manager import Sandbox
from omarchy_skills import catalog, manager, policy, storage
from omarchy_skills.common import SkillError, digest, json_node, node_bytes, snapshot


class MigrationTests(Sandbox):
    def setUp(self):
        super().setUp()
        environment = patch.dict(os.environ, {"PATH": ""}, clear=True)
        environment.start(); self.addCleanup(environment.stop)

    def test_migration_guard_and_exact_v1_backup_use_the_same_catalog_read(self):
        storage.apply(manager.share(self.ctx, [self.source], ["cursor"]))
        other = self.skill(self.home / "other/second", name="second")
        earlier = manager.share(self.ctx, [other], ["claude"])
        real_validate = manager.validate_legacy
        committed = {}
        def interleaved(data):
            result = real_validate(data)
            if not committed:
                committed["started"] = True
                storage.apply(earlier)
                committed["home"] = snapshot(self.home, links=True)
                committed["node"] = snapshot(self.ctx.state / "state.json")
            return result
        with patch.object(manager, "validate_legacy", side_effect=interleaved):
            stale = catalog.migrate(self.ctx)
        with self.assertRaisesRegex(SkillError, "changed since preview"):
            storage.apply(stale)
        self.assertEqual(snapshot(self.home, links=True), committed["home"])
        self.assertEqual(set(manager.state(self.ctx)["skills"]), {"demo", "second"})
        storage.apply(catalog.migrate(self.ctx))
        data = catalog.load(self.ctx)
        self.assertEqual(data["legacy_v1"]["node"], committed["node"])
        self.assertEqual(data["legacy_v1"]["data"], json.loads(node_bytes(committed["node"])))
        self.assertEqual({value["name"] for value in data["sources"].values()}, {"demo", "second"})
        self.assertEqual(len(data["deployments"]), 2)


    def test_fresh_initialization_explicit_read_only_and_stale_state_guard(self):
        before = snapshot(self.home)
        listing = manager.inventory(self.ctx)
        self.assertIsNone(listing["schemaVersion"])
        self.assertTrue(listing["initializationRequired"])
        plan = catalog.initialize(self.ctx)
        self.assertEqual(snapshot(self.home), before)
        with self.assertRaisesRegex(SkillError, "Initialize"):
            catalog.register(self.ctx, [self.source])
        storage.apply(plan)
        self.assertEqual(catalog.load(self.ctx)["sources"], {})
        with self.assertRaises(SkillError): storage.apply(plan)

    def test_migration_is_metadata_only_preserves_exact_v1_snapshot_and_links(self):
        storage.apply(manager.share(self.ctx, [self.source], ["cursor", "claude"]))
        old_node = snapshot(self.ctx.state / "state.json")
        before_links = [snapshot(self.ctx.target(tool) / "demo", links=True) for tool in ("cursor", "claude")]
        before_source = snapshot(self.source)
        listing = manager.inventory(self.ctx)
        self.assertEqual(listing["schemaVersion"], 1)
        self.assertTrue(listing["migrationRequired"])
        plan = catalog.migrate(self.ctx)
        self.assertEqual([change.path for change in plan.changes], [self.ctx.state / "state.json"])
        self.assertEqual(snapshot(self.ctx.state / "state.json"), old_node)
        storage.apply(plan)
        data = catalog.load(self.ctx)
        self.assertEqual(data["legacy_v1"]["node"], old_node)
        self.assertEqual(data["legacy_v1"]["data"], json.loads(node_bytes(old_node)))
        self.assertEqual([snapshot(self.ctx.target(tool) / "demo", links=True) for tool in ("cursor", "claude")], before_links)
        self.assertEqual(snapshot(self.source), before_source)
        self.assertEqual(len(data["sources"]), 1)
        self.assertEqual(len(data["deployments"]), 2)

    def test_migrated_standalone_keeps_adapter_path_and_can_repair(self):
        file = self.source / "extra.md"
        file.write_bytes((self.source / "SKILL.md").read_bytes())
        storage.apply(manager.share(self.ctx, [file], ["cursor"]))
        adapter = self.ctx.state / "adapters/demo"
        before = snapshot(adapter, links=True)
        storage.apply(catalog.migrate(self.ctx))
        data = catalog.load(self.ctx)
        source_id = next(iter(data["sources"]))
        self.assertEqual(data["sources"][source_id]["adapter"]["path"], str(adapter))
        self.assertEqual(snapshot(adapter, links=True), before)
        (self.ctx.target("cursor") / "demo").unlink()
        storage.apply(catalog.recheck(self.ctx, [source_id]))
        self.assertEqual(os.readlink(self.ctx.target("cursor") / "demo"), str(adapter))

    def legacy_copy(self):
        tree = snapshot(self.source)
        destination = self.ctx.target("cursor") / "demo"
        storage.replace(destination, tree)
        storage.replace(self.ctx.state / "library/demo", tree)
        state = {"version": 1, "skills": {"demo": {"source": str(self.source / "SKILL.md"), "hash": digest(tree), "targets": {"cursor": digest(tree)}, "destinations": {"cursor": str(destination)}}}, "policies": []}
        storage.replace(self.ctx.state / "state.json", json_node(state))
        return destination

    def test_migration_preserves_legacy_copies_then_cleanup_still_protects_user_edits(self):
        destination = self.legacy_copy()
        before = snapshot(destination)
        storage.apply(catalog.migrate(self.ctx))
        data = catalog.load(self.ctx)
        source_id = next(iter(data["sources"]))
        self.assertEqual(snapshot(destination), before)
        self.assertEqual(data["sources"][source_id]["kind"], "legacy-copy")
        (destination / "SKILL.md").write_text("user edit")
        with self.assertRaisesRegex(SkillError, "modified"):
            catalog.legacy_cleanup(self.ctx, [source_id])
        storage.replace(destination, before)
        storage.apply(catalog.legacy_cleanup(self.ctx, [source_id]))
        self.assertFalse(destination.exists())
        self.assertTrue(self.source.is_dir())
        self.assertFalse(catalog.load(self.ctx)["sources"])

    def test_modified_copy_blocks_migration_without_changing_state(self):
        destination = self.legacy_copy()
        (destination / "SKILL.md").write_text("user edit")
        before = snapshot(self.home)
        with self.assertRaisesRegex(SkillError, "modified"):
            catalog.migrate(self.ctx)
        self.assertEqual(snapshot(self.home), before)

    def test_exact_old_whole_file_policy_restoration_survives_migration(self):
        storage.apply(manager.share(self.ctx, [self.source], ["claude"]))
        config = self.ctx.config_path("claude")
        config.write_text('{\n // retain comment\n "unrelated": true\n}\n')
        before = snapshot(config)
        storage.apply(policy.disable(self.ctx, "claude", ["demo"]))
        operation = manager.state(self.ctx)["policies"][0]
        storage.apply(catalog.migrate(self.ctx))
        data = catalog.load(self.ctx)
        self.assertEqual(data["legacy_policies"], [operation])
        source_id = next(iter(data["sources"]))
        storage.apply(catalog.detach(self.ctx, [source_id], ["claude"]))
        with self.assertRaisesRegex(SkillError, "restrictions"):
            catalog.forget(self.ctx, [source_id])
        storage.apply(catalog.legacy_restore(self.ctx, operation["id"]))
        self.assertEqual(snapshot(config), before)
        self.assertFalse(catalog.load(self.ctx)["legacy_policies"])

    def test_pending_journal_blocks_direct_migration_and_initialization(self):
        storage.apply(manager.share(self.ctx, [self.source], ["cursor"]))
        journal = {"version": 1, "status": "needs-recovery", "state": str(self.ctx.state), "scope": "user", "changes": []}
        storage.replace(self.ctx.state / "transaction.json", json_node(journal))
        before = snapshot(self.home, links=True)
        for operation in (catalog.migrate, catalog.initialize):
            with self.assertRaisesRegex(SkillError, "Pending"):
                operation(self.ctx)
        self.assertEqual(snapshot(self.home, links=True), before)
        self.assertTrue(manager.inventory(self.ctx)["readOnly"])

    def test_ambiguous_physical_ownership_or_root_retarget_blocks_migration(self):
        storage.apply(manager.share(self.ctx, [self.source], ["cursor"]))
        previous = manager.state(self.ctx)
        root = self.ctx.target("cursor")
        relocated = self.home / "relocated"; root.rename(relocated)
        root.symlink_to(relocated, target_is_directory=True)
        before = snapshot(self.home, links=True)
        with self.assertRaisesRegex(SkillError, "moved"):
            catalog.migrate(self.ctx)
        self.assertEqual(snapshot(self.home, links=True), before)
        root.unlink(); relocated.rename(root)
        previous["skills"]["different"] = dict(previous["skills"]["demo"])
        previous["skills"]["different"]["source"] = str(self.home / "other/SKILL.md")
        previous["skills"]["different"]["destinations"] = {"cursor": str(root / "demo")}
        storage.replace(self.ctx.state / "state.json", json_node(previous))
        with self.assertRaises(SkillError): catalog.migrate(self.ctx)

    def test_interrupted_migration_rolls_back_and_journal_recovers_exact_metadata(self):
        storage.apply(manager.share(self.ctx, [self.source], ["cursor"]))
        before = snapshot(self.ctx.state / "state.json")
        plan = catalog.migrate(self.ctx)
        original = storage._journal
        def fail_commit(ctx, record):
            if record["status"] == "committed":
                raise OSError("injected commit interruption")
            original(ctx, record)
        with patch.object(storage, "_journal", side_effect=fail_commit):
            with self.assertRaisesRegex(SkillError, "rolled back"):
                storage.apply(plan)
        self.assertEqual(snapshot(self.ctx.state / "state.json"), before)
        # Simulate process death after the metadata replacement, before journal completion.
        storage.replace(self.ctx.state / "state.json", plan.changes[0].after)
        storage.replace(self.ctx.state / "transaction.json", json_node({"version": 1, "status": "applying", "state": str(self.ctx.state), "scope": "user", "changes": [change.record() for change in plan.changes]}))
        self.assertEqual(manager.inventory(self.ctx)["schemaVersion"], 2)
        storage.recover(self.ctx, storage.recovery_plan(self.ctx))
        self.assertEqual(snapshot(self.ctx.state / "state.json"), before)

    def test_migration_deduplicates_proven_aliases_without_inventing_ownership(self):
        root = self.home / "shared/skills"; root.mkdir(parents=True)
        for tool in ("cursor", "claude"):
            logical = self.ctx.target(tool)
            logical.parent.mkdir(parents=True)
            logical.symlink_to(root, target_is_directory=True)
        storage.apply(manager.share(self.ctx, [self.source], ["cursor", "claude"]))
        storage.apply(catalog.migrate(self.ctx))
        data = catalog.load(self.ctx)
        self.assertEqual(len(data["deployments"]), 1)
        source_id = next(iter(data["sources"]))
        storage.apply(catalog.detach(self.ctx, [source_id], ["cursor"]))
        self.assertTrue((root / "demo").is_symlink())
        storage.apply(catalog.detach(self.ctx, [source_id], ["claude"]))
        self.assertFalse((root / "demo").exists())

    def test_unreadable_journal_still_allows_readonly_inventory_and_blocks_direct_writes(self):
        storage.replace(self.ctx.state / "transaction.json", json_node({"status": "needs-recovery"}))
        # A malformed JSON journal must be reported as blocked without resetting it.
        (self.ctx.state / "transaction.json").write_text("{invalid")
        before = snapshot(self.home)
        listing = manager.inventory(self.ctx)
        self.assertTrue(listing["readOnly"])
        self.assertTrue(listing["recovery"]["writes_blocked"])
        with self.assertRaisesRegex(SkillError, "Pending recovery"):
            catalog.initialize(self.ctx)
        self.assertEqual(snapshot(self.home), before)
