from __future__ import annotations

import copy
import json
import os
import types
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from test_manager import Sandbox
from omarchy_skills import catalog, maintenance, manager, storage
from omarchy_skills.common import SkillError, digest, file_node, json_node, snapshot, symlink_node
from omarchy_skills.environments import Client, InstanceSpec, Scope
from omarchy_skills.gui import Bridge


class MaintenanceSandbox(Sandbox):
    def setUp(self):
        super().setUp()
        self.env = patch.dict(os.environ, {"PATH": ""}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)

    def write(self, path, node, links=False):
        storage.replace(path, node, links=links)

    def journal(self, changes):
        self.ctx.state.mkdir(mode=0o700, parents=True, exist_ok=True)
        record = {"version": 1, "state": str(self.ctx.state), "scope": self.ctx.scope,
                  "status": "needs-recovery", "changes": changes}
        storage._journal(self.ctx, record)
        return snapshot(self.ctx.state / "transaction.json")

    def change(self, path, before, after, links=False):
        return {"path": str(path), "before": before, "after": after,
                "links": links, "reason": "interrupted test operation"}

    def migrate(self, standalone=False):
        source = self.source
        if standalone:
            source = self.home / "standalone/instructions.md"
            source.parent.mkdir()
            source.write_bytes((self.source / "SKILL.md").read_bytes())
            (source.parent / "resource").write_text("resource")
        storage.apply(manager.share(self.ctx, [source], ["cursor"]))
        original = snapshot(self.ctx.state / "state.json")
        storage.apply(catalog.migrate(self.ctx))
        return original

    def v2(self):
        storage.apply(catalog.initialize(self.ctx))
        spec = InstanceSpec("cursor", Client.CURSOR, scope=Scope.USER)
        storage.apply(catalog.register(self.ctx, [self.source], ["cursor"], instances=(spec,)))
        return catalog.load(self.ctx)

    def conflict_deployment(self):
        data = self.v2()
        path = self.ctx.target("cursor") / "demo"
        before = snapshot(path, links=True)
        original = self.journal([self.change(path, before, None, True)])
        self.write(path, symlink_node(self.home / "external"), True)
        return path, before, original


class ReconciliationTests(MaintenanceSandbox):
    def test_explicit_all_conflict_dispositions_and_release_ownership(self):
        path, before, original = self.conflict_deployment()
        bridge = Bridge(self.ctx)
        preview = bridge.handle({"action": "preview", "operation": "reconcile"})
        self.assertEqual(preview["preview"]["requiredDispositions"], [str(path)])
        with self.assertRaisesRegex(SkillError, "every recovery conflict"):
            bridge.handle({"action": "apply", "token": preview["token"]})
        with self.assertRaisesRegex(SkillError, "no longer valid"):
            bridge.handle({"action": "apply", "token": preview["token"]})
        plan = maintenance.reconcile(self.ctx, {str(path): "preserve-external"})
        external = snapshot(path, links=True)
        storage.apply_reconciliation(plan)
        self.assertEqual(snapshot(path, links=True), external)
        data = catalog.load(self.ctx)
        self.assertFalse(data["deployments"])
        self.assertEqual(next(iter(data["bindings"].values()))["exposure"], "detached")
        record = json.loads((self.ctx.state / "transaction.json").read_bytes())
        self.assertEqual(record["maintenance"]["original"], original)
        self.assertFalse(storage.recovery_status(self.ctx)["writes_blocked"])
        storage.apply(catalog.recheck(self.ctx, list(data["sources"])))
        self.assertEqual(snapshot(path, links=True), external)

    def test_restores_unchanged_partial_paths_and_preserves_settings_edits(self):
        a, b = self.home / "one", self.ctx.config_path("claude")
        before, after, external = file_node(b"before"), file_node(b"after"), file_node(b"external")
        self.write(a, after)
        self.write(b, external)
        self.journal([self.change(a, before, after), self.change(b, before, after)])
        plan = maintenance.reconcile(self.ctx, {str(b): "preserve-external"})
        self.assertEqual(len(plan.changes), 1)
        storage.apply_reconciliation(plan)
        self.assertEqual(snapshot(a), before)
        self.assertEqual(snapshot(b), external)

    def test_legacy_policy_conflict_releases_entire_file_ownership_chain(self):
        path = self.ctx.config_path("claude")
        before, after = file_node(b"{}"), file_node(b'{"deny": true}')
        state = {"version": 1, "skills": {}, "policies": [
            {"id": "a" * 12, "tool": "claude", "names": ["demo"],
             "path": str(path), "before": before, "after_hash": digest(after)}]}
        self.write(self.ctx.state / "state.json", json_node(state))
        self.ctx.state.chmod(0o700)
        self.write(path, file_node(b"user settings"))
        self.journal([self.change(path, after, before)])
        storage.apply_reconciliation(maintenance.reconcile(self.ctx, {str(path): "preserve-external"}))
        self.assertEqual(manager.state(self.ctx)["policies"], [])
        self.assertEqual(snapshot(path), file_node(b"user settings"))

    def test_v1_deployment_conflict_releases_target_without_removing_source(self):
        self.share(["cursor"])
        path = self.ctx.target("cursor") / "demo"
        before = snapshot(path, links=True)
        self.journal([self.change(path, before, None, True)])
        self.write(path, symlink_node(self.home / "external"), True)
        storage.apply_reconciliation(maintenance.reconcile(self.ctx, {str(path): "preserve-external"}))
        self.assertFalse(manager.state(self.ctx)["skills"]["demo"]["targets"])
        self.assertTrue(self.source.exists())

    def test_stale_noop_same_bytes_identity_and_cancel_expiry(self):
        path = self.home / "entry"
        node = file_node(b"same")
        self.write(path, node)
        self.journal([self.change(path, node, file_node(b"after"))])
        plan = maintenance.reconcile(self.ctx)
        self.assertFalse(plan.changes)
        self.write(path, node)
        with self.assertRaisesRegex(SkillError, "changed since preview"):
            storage.apply_reconciliation(plan)
        bridge = Bridge(self.ctx, clock=lambda: 0)
        token = bridge.handle({"action": "preview", "operation": "reconcile"})["token"]
        bridge.clock = lambda: 301
        with self.assertRaisesRegex(SkillError, "expired"):
            bridge.handle({"action": "apply", "token": token})
        bridge.clock = lambda: 0
        token = bridge.handle({"action": "preview", "operation": "reconcile"})["token"]
        bridge.handle({"action": "cancel"})
        with self.assertRaisesRegex(SkillError, "no longer valid"):
            bridge.handle({"action": "apply", "token": token})

    def test_journal_identity_stale_and_concurrency_block_without_writes(self):
        path = self.home / "entry"
        self.write(path, file_node(b"after"))
        node = self.journal([self.change(path, file_node(b"before"), snapshot(path))])
        plan = maintenance.reconcile(self.ctx)
        self.write(self.ctx.state / "transaction.json", node)
        with self.assertRaisesRegex(SkillError, "changed since preview"):
            storage.apply_reconciliation(plan)
        plan = maintenance.reconcile(self.ctx)
        with storage.locked(self.ctx):
            with self.assertRaisesRegex(SkillError, "Another"):
                storage.apply_reconciliation(plan)
        self.assertEqual(snapshot(path), file_node(b"after"))

    def test_reconciliation_interruptions_resume_at_every_write_boundary(self):
        # Evidence persistence, journal, two restores and journal finalization.
        for fail_at in range(1, 6):
            with self.subTest(fail_at=fail_at):
                a, b = self.home / f"one-{fail_at}", self.home / f"two-{fail_at}"
                before, after = file_node(b"before"), file_node(b"after")
                self.write(a, after)
                self.write(b, after)
                original = self.journal([self.change(a, before, after), self.change(b, before, after)])
                plan = maintenance.reconcile(self.ctx)
                real = storage.replace
                calls = 0
                def interrupt(*args, **kwargs):
                    nonlocal calls
                    calls += 1
                    if calls == fail_at:
                        raise OSError("injected interruption")
                    return real(*args, **kwargs)
                with patch.object(storage, "replace", side_effect=interrupt):
                    with self.assertRaisesRegex(OSError, "injected"):
                        storage.apply_reconciliation(plan)
                self.assertTrue(storage.recovery_status(self.ctx)["writes_blocked"])
                resumed = maintenance.reconcile(self.ctx)
                storage.apply_reconciliation(resumed)
                self.assertEqual(snapshot(a), before)
                self.assertEqual(snapshot(b), before)
                complete = json.loads((self.ctx.state / "transaction.json").read_bytes())
                self.assertEqual(complete["maintenance"]["original"], original)

    def test_interrupted_ownership_correction_resumes_before_finalization(self):
        path, before, original = self.conflict_deployment()
        plan = maintenance.reconcile(self.ctx, {str(path): "preserve-external"})
        real = storage._journal
        calls = 0
        def interrupt(ctx, record):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("finalization failed")
            return real(ctx, record)
        with patch.object(storage, "_journal", side_effect=interrupt):
            with self.assertRaises(OSError):
                storage.apply_reconciliation(plan)
        self.assertFalse(catalog.load(self.ctx)["deployments"])
        self.assertTrue(storage.recovery_status(self.ctx)["writes_blocked"])
        storage.apply_reconciliation(maintenance.reconcile(self.ctx))
        self.assertFalse(storage.recovery_status(self.ctx)["writes_blocked"])

    def test_resume_refuses_new_intervening_edit(self):
        a, b = self.home / "one", self.home / "two"
        before, after = file_node(b"before"), file_node(b"after")
        self.write(a, after)
        self.write(b, after)
        self.journal([self.change(a, before, after), self.change(b, before, after)])
        plan = maintenance.reconcile(self.ctx)
        real = storage.replace
        def interrupt(path, node, **kwargs):
            if path == b:
                raise OSError("stop")
            return real(path, node, **kwargs)
        with patch.object(storage, "replace", side_effect=interrupt):
            with self.assertRaises(OSError):
                storage.apply_reconciliation(plan)
        self.write(a, file_node(b"new user edit"))
        with self.assertRaisesRegex(SkillError, str(a)):
            maintenance.reconcile(self.ctx)
        self.assertEqual(snapshot(a), file_node(b"new user edit"))

    def test_bad_dispositions_catalog_conflict_and_malformed_saved_catalog_refuse(self):
        path, before, original = self.conflict_deployment()
        for choices in ({str(path): "adopt"}, {str(path): before}, {"/wrong": "preserve-external"}):
            with self.assertRaises(SkillError):
                maintenance.reconcile(self.ctx, choices)
        state_path = self.ctx.state / "state.json"
        state = snapshot(state_path)
        self.journal([self.change(state_path, state, json_node({"version": 2}))])
        self.write(state_path, json_node({"version": 2, "user-edit": True}))
        with self.assertRaisesRegex(SkillError, "Catalog itself"):
            maintenance.reconcile(self.ctx, {str(state_path): "preserve-external"})
        self.write(state_path, state)
        self.journal([self.change(state_path, json_node({"version": 2}), state)])
        with self.assertRaises(SkillError):
            maintenance.reconcile(self.ctx)

    def test_invalid_journals_unknown_versions_and_project_user_paths_stay_blocked(self):
        path = self.home / "entry"
        self.journal([self.change(path, None, file_node(b"after"))])
        journal = self.ctx.state / "transaction.json"
        for record in ({"version": 8}, {"version": True}, [], {"version": 2, "status": "applying"}):
            self.write(journal, json_node(record))
            with self.assertRaises(SkillError):
                maintenance.reconcile(self.ctx)
            self.assertTrue(storage.recovery_status(self.ctx)["writes_blocked"])
        project = self.home / "project"
        project.mkdir()
        ctx = replace(self.ctx, project=project)
        ctx.state.mkdir(mode=0o700)
        storage._journal(ctx, {"version": 1, "status": "applying", "state": str(ctx.state),
                              "scope": "project", "changes": [self.change(path, None, file_node(b"after"))]})
        with self.assertRaises(SkillError):
            maintenance.reconcile(ctx)

    def test_retained_unrelated_drift_refuses_finalization(self):
        data = self.v2()
        entry = self.home / "entry"
        self.journal([self.change(entry, None, file_node(b"after"))])
        deployment = Path(next(iter(data["deployments"].values()))["path"])
        self.write(deployment, symlink_node(self.home / "external"), True)
        with self.assertRaisesRegex(SkillError, str(deployment)):
            maintenance.reconcile(self.ctx)
        self.assertTrue(storage.recovery_status(self.ctx)["writes_blocked"])

    def test_root_retarget_and_physical_hardlink_alias_refuse(self):
        path, before, original = self.conflict_deployment()
        plan = maintenance.reconcile(self.ctx, {str(path): "preserve-external"})
        parent = path.parent
        parent.rename(parent.with_name("old-skills"))
        parent.symlink_to(parent.with_name("old-skills"), target_is_directory=True)
        with self.assertRaises(SkillError):
            storage.apply_reconciliation(plan)
        parent.unlink()
        parent.with_name("old-skills").rename(parent)
        self.write(path, before, True)
        a, b = self.home / "hard-a", self.home / "hard-b"
        self.write(a, file_node(b"same"))
        os.link(a, b)
        self.journal([self.change(a, snapshot(a), None), self.change(b, snapshot(b), None)])
        with self.assertRaisesRegex(SkillError, "alias"):
            storage.apply_reconciliation(maintenance.reconcile(self.ctx))

    def test_bridge_inventory_and_apply_uses_retained_plan(self):
        path, before, original = self.conflict_deployment()
        bridge = Bridge(self.ctx)
        listing = bridge.handle({"action": "list"})
        self.assertTrue(listing["maintenance"]["reconciliation"]["available"])
        token = bridge.handle({"action": "preview", "operation": "reconcile",
                               "dispositions": {str(path): "preserve-external"}})["token"]
        bridge.handle({"action": "apply", "token": token, "dispositions": {str(path): "adopt"},
                       "operation": "prepare-downgrade", "path": "/not/authorized"})
        self.assertTrue(path.is_symlink())
        self.assertFalse(catalog.load(self.ctx)["deployments"])


class DowngradeTests(MaintenanceSandbox):
    def test_clean_exact_bytes_and_mode_restore(self):
        self.share(["cursor"])
        state = self.ctx.state / "state.json"
        raw = json.dumps(manager.state(self.ctx), separators=(",", ":")).encode()
        self.write(state, file_node(raw, 0o640))
        original = snapshot(state)
        storage.apply(catalog.migrate(self.ctx))
        plan = maintenance.downgrade(self.ctx)
        self.assertEqual(plan.preview()["targetVersion"], "0.5.3")
        storage.apply(plan)
        self.assertEqual(snapshot(state), original)
        self.assertEqual(manager.state(self.ctx)["version"], 1)
        self.assertTrue((self.ctx.target("cursor") / "demo").is_symlink())

    def test_after_register_attach_detach_and_source_retirement(self):
        original = self.migrate()
        other = self.skill(self.home / "other/extra", name="extra")
        specs = (InstanceSpec("claude", Client.CLAUDE, scope=Scope.USER),)
        storage.apply(catalog.register(self.ctx, [other], ["claude"], instances=specs))
        data = catalog.load(self.ctx)
        extra = next(key for key, source in data["sources"].items() if source["name"] == "extra")
        storage.apply(catalog.detach(self.ctx, [extra], ["claude"]))
        storage.apply(catalog.attach(self.ctx, [extra], ["claude"], instances=specs))
        storage.apply(maintenance.downgrade(self.ctx))
        self.assertFalse((self.ctx.target("claude") / "extra").exists())
        self.assertTrue(other.exists())
        self.assertEqual(snapshot(self.ctx.state / "state.json"), original)

    def test_original_source_drift_and_missing_v1_deployment_refuse(self):
        self.migrate()
        (self.source / "references/guide.md").write_text("edited")
        with self.assertRaisesRegex(SkillError, "Original source changed"):
            maintenance.downgrade(self.ctx)
        (self.source / "references/guide.md").write_text("Reference data\n")
        data = catalog.load(self.ctx)
        source_id = next(iter(data["sources"]))
        storage.apply(catalog.detach(self.ctx, [source_id], ["cursor"]))
        with self.assertRaisesRegex(SkillError, "consistent ownership"):
            maintenance.downgrade(self.ctx)

    def test_drift_settings_nonrepresentable_and_new_catalog_refuse(self):
        storage.apply(catalog.initialize(self.ctx))
        with self.assertRaisesRegex(SkillError, "No retained v1"):
            maintenance.downgrade(self.ctx)
        state = catalog.load(self.ctx)
        state["legacy_v1"] = {"node": json_node({"version": 1, "skills": {}, "policies": []}),
                              "data": {"version": 1, "skills": {}, "policies": []}}
        state["legacy_v1"]["hash"] = digest(state["legacy_v1"]["node"])
        self.write(self.ctx.state / "state.json", json_node(state))
        state["restrictions"] = [{"unexpected": True}]
        self.write(self.ctx.state / "state.json", json_node(state))
        with self.assertRaises(SkillError):
            maintenance.downgrade(self.ctx)

    def test_legacy_policy_drift_and_changed_restriction_records_refuse(self):
        path = self.ctx.config_path("claude")
        self.write(path, file_node(b"saved settings"))
        old = {"version": 1, "skills": {}, "policies": [{"id": "a" * 12,
            "tool": "claude", "path": str(path), "names": ["demo"], "before": None,
            "after_hash": digest(snapshot(path))}]}
        self.write(self.ctx.state / "state.json", json_node(old))
        self.ctx.state.chmod(0o700)
        storage.apply(catalog.migrate(self.ctx))
        self.write(path, file_node(b"edited settings"))
        with self.assertRaisesRegex(SkillError, str(path)):
            maintenance.downgrade(self.ctx)
        data = catalog.load(self.ctx)
        data["legacy_policies"] = []
        self.write(self.ctx.state / "state.json", json_node(data))
        with self.assertRaisesRegex(SkillError, "restrictions changed"):
            maintenance.downgrade(self.ctx)

    def test_newly_detected_borrowed_adapter_reader_invalidates_downgrade(self):
        self.write(self.ctx.state / "state.json", json_node({"version": 1, "skills": {}, "policies": []}))
        storage.apply(catalog.migrate(self.ctx))
        original = self.home / "input/instructions.md"
        original.parent.mkdir()
        original.write_bytes((self.source / "SKILL.md").read_bytes())
        storage.apply(catalog.register(self.ctx, [original], ["cursor"],
                                      instances=(InstanceSpec("cursor", Client.CURSOR),)))
        data = catalog.load(self.ctx)
        source_id = next(iter(data["sources"]))
        adapter = Path(data["sources"][source_id]["adapter"]["path"])
        storage.apply(catalog.detach(self.ctx, [source_id], ["cursor"]))
        plan = maintenance.downgrade(self.ctx)
        borrowed = self.home / ".gemini/skills/late-reader/SKILL.md"
        borrowed.parent.mkdir(parents=True)
        borrowed.symlink_to(adapter / "SKILL.md")
        state = snapshot(self.ctx.state, links=True)
        with self.assertRaisesRegex(SkillError, "Environment evidence changed"):
            storage.apply(plan)
        self.assertEqual(snapshot(self.ctx.state, links=True), state)
        self.assertTrue(borrowed.exists())
        self.assertTrue(adapter.exists())

    def test_borrowed_adapter_dependency_refuses_and_immediate_standalone_succeeds(self):
        original = self.migrate(standalone=True)
        storage.apply(maintenance.downgrade(self.ctx))
        self.assertEqual(snapshot(self.ctx.state / "state.json"), original)
        storage.apply(catalog.migrate(self.ctx))
        standalone = self.home / "new/other.md"
        standalone.parent.mkdir()
        standalone.write_text("---\nname: other\ndescription: Other.\n---\nBody\n")
        spec = InstanceSpec("claude", Client.CLAUDE, scope=Scope.USER)
        storage.apply(catalog.register(self.ctx, [standalone], ["claude"], instances=(spec,)))
        data = catalog.load(self.ctx)
        source_id = next(key for key, source in data["sources"].items() if source["name"] == "other")
        adapter = Path(data["sources"][source_id]["adapter"]["path"])
        storage.apply(catalog.detach(self.ctx, [source_id], ["claude"]))
        borrowed = self.ctx.target("claude") / "borrowed"
        borrowed.symlink_to(adapter, target_is_directory=True)
        with self.assertRaisesRegex(SkillError, "Borrowed adapter dependency"):
            maintenance.downgrade(self.ctx)
        borrowed.unlink()
        storage.apply(maintenance.downgrade(self.ctx))
        self.assertFalse(adapter.exists())
        self.assertTrue(standalone.exists())

    def test_preview_same_byte_replacement_root_scope_and_pending_refuse(self):
        self.migrate()
        plan = maintenance.downgrade(self.ctx)
        path = self.ctx.target("cursor") / "demo"
        self.write(path, snapshot(path, links=True), True)
        with self.assertRaisesRegex(SkillError, "changed since preview"):
            storage.apply(plan)
        self.journal([self.change(self.home / "entry", None, file_node(b"after"))])
        with self.assertRaisesRegex(SkillError, "pending recovery"):
            maintenance.downgrade(self.ctx)

    def test_saved_catalog_validation_has_no_writes_and_refuses_malformed_snapshot(self):
        self.migrate()
        data = catalog.load(self.ctx)
        before = snapshot(self.home, links=True)
        self.assertEqual(catalog.validate(self.ctx, copy.deepcopy(data)), data)
        self.assertEqual(snapshot(self.home, links=True), before)
        malformed = copy.deepcopy(data)
        malformed["deployments"][next(iter(malformed["deployments"]))]["source_id"] = "src_" + "f" * 32
        with self.assertRaises(SkillError):
            catalog.validate(self.ctx, malformed)
        data["legacy_v1"]["node"] = json_node({"version": 1, "skills": []})
        data["legacy_v1"]["hash"] = digest(data["legacy_v1"]["node"])
        self.write(self.ctx.state / "state.json", json_node(data))
        with self.assertRaises(SkillError):
            maintenance.downgrade(self.ctx)


class MaintenanceBoundaryTests(MaintenanceSandbox):
    def test_strict_recover_refuses_conflicts_without_releasing_ownership(self):
        path, before, original = self.conflict_deployment()
        bridge = Bridge(self.ctx)
        before_state = snapshot(self.ctx.state / "state.json")
        with self.assertRaisesRegex(SkillError, "Review recovery conflicts"):
            bridge.handle({"action": "preview", "operation": "recover"})
        self.assertEqual(snapshot(self.ctx.state / "state.json"), before_state)
        self.assertEqual(snapshot(self.ctx.state / "transaction.json"), original)
        with self.assertRaisesRegex(SkillError, "retained strict"):
            storage.recover(self.ctx, storage.Plan(self.ctx))

    def test_strict_recover_observes_same_byte_identity_and_restores_unchanged(self):
        path = self.home / "entry"
        before, after = file_node(b"before"), file_node(b"after")
        self.write(path, after)
        self.journal([self.change(path, before, after)])
        plan = storage.recovery_plan(self.ctx)
        self.write(path, after)
        with self.assertRaisesRegex(SkillError, "changed since preview"):
            storage.recover(self.ctx, plan)
        result = storage.recover(self.ctx, storage.recovery_plan(self.ctx))
        self.assertEqual(result["status"], "rolled-back")
        self.assertEqual(snapshot(path), before)
        self.assertEqual(storage.recover(self.ctx, storage.recovery_plan(self.ctx))["status"], "unchanged")

    def test_readonly_inventory_survives_corrupted_pending_catalog(self):
        self.v2()
        path = self.ctx.state / "state.json"
        previous = snapshot(path)
        self.journal([self.change(path, previous, json_node({"version": 2}))])
        self.write(path, json_node({"version": 2, "unknown": True}))
        bridge = Bridge(self.ctx)
        before = snapshot(self.home, links=True)
        listing = bridge.handle({"action": "list"})
        self.assertTrue(listing["readOnly"])
        self.assertTrue(listing["recovery"]["writes_blocked"])
        self.assertTrue(listing["warnings"])
        self.assertEqual(snapshot(self.home, links=True), before)
        with self.assertRaises(SkillError):
            bridge.handle({"action": "preview", "operation": "reconcile"})

    def test_unknown_future_steps_and_journal_fields_are_not_silently_dropped(self):
        path = self.home / "entry"
        self.journal([self.change(path, None, file_node(b"after"))])
        record = json.loads((self.ctx.state / "transaction.json").read_bytes())
        for updated in ({**record, "kind": "runtime-writer"},
                        {**record, "external_steps": [{"apply": True}]},
                        {**record, "changes": [{**record["changes"][0], "kind": "external"}]}):
            self.write(self.ctx.state / "transaction.json", json_node(updated))
            before = snapshot(self.home, links=True)
            with self.assertRaisesRegex(SkillError, "Invalid maintenance journal"):
                maintenance.reconcile(self.ctx)
            self.assertEqual(snapshot(self.home, links=True), before)

    def test_after_write_interruptions_preserve_original_and_resume(self):
        for failed_path_name in ("one", "two"):
            with self.subTest(path=failed_path_name):
                a, b = self.home / "one", self.home / "two"
                before, after = file_node(b"before"), file_node(b"after")
                self.write(a, after)
                self.write(b, after)
                original = self.journal([self.change(a, before, after), self.change(b, before, after)])
                real = storage.replace
                def interrupt(path, node, **kwargs):
                    result = real(path, node, **kwargs)
                    if path.name == failed_path_name:
                        raise OSError("after successful write")
                    return result
                with patch.object(storage, "replace", side_effect=interrupt):
                    with self.assertRaisesRegex(OSError, "after successful"):
                        storage.apply_reconciliation(maintenance.reconcile(self.ctx))
                storage.apply_reconciliation(maintenance.reconcile(self.ctx))
                self.assertEqual(snapshot(a), before)
                self.assertEqual(snapshot(b), before)
                self.assertEqual(json.loads((self.ctx.state / "transaction.json").read_bytes())["maintenance"]["original"], original)

    def test_reconciliation_restores_missing_parents_and_refuses_route_replacement(self):
        path = self.home / "missing/deep/entry"
        before, after = file_node(b"before"), file_node(b"after")
        self.journal([self.change(path, before, after)])
        storage.apply_reconciliation(maintenance.reconcile(self.ctx))
        self.assertEqual(snapshot(path), before)
        self.journal([self.change(path, before, after)])
        plan = maintenance.reconcile(self.ctx)
        parent = path.parent
        parent.rename(parent.with_name("old"))
        parent.mkdir()
        os.link(parent.with_name("old") / "entry", path)
        with self.assertRaisesRegex(SkillError, "route changed"):
            storage.apply_reconciliation(plan)

    def test_active_v2_journal_refused_by_actual_053_writers_and_recovery(self):
        import sys
        # Exact v0.5.3 source fixture also works in a source release without Git.
        source = (Path(__file__).parent / "fixtures/storage_v053.py").read_text()
        module = types.ModuleType("omarchy_skills._storage_053_maintenance_test")
        module.__package__ = "omarchy_skills"
        with patch.dict(sys.modules, {module.__name__: module}):
            exec(compile(source, "v0.5.3/omarchy_skills/storage.py", "exec"), module.__dict__)
        path = self.home / "entry"
        before, after = file_node(b"before"), file_node(b"after")
        self.write(path, after)
        self.journal([self.change(path, before, after)])
        real = storage.replace
        def interrupt(destination, node, **kwargs):
            if destination == path:
                raise OSError("stop after v2 evidence")
            return real(destination, node, **kwargs)
        with patch.object(storage, "replace", side_effect=interrupt):
            with self.assertRaises(OSError):
                storage.apply_reconciliation(maintenance.reconcile(self.ctx))
        self.assertEqual(module._pending(self.ctx)["version"], 2)
        old_plan = module.Plan(self.ctx)
        old_plan.add(self.home / "old-write", file_node(b"must not write"), "old writer")
        with self.assertRaisesRegex(SkillError, "interrupted transaction"):
            module.apply(old_plan)
        with self.assertRaisesRegex(SkillError, "different context or version"):
            module.recovery_plan(self.ctx)
        self.assertFalse((self.home / "old-write").exists())
        # 0.5.3 returns unchanged before its pending check for an empty plan;
        # that pre-existing path writes nothing and cannot clear this journal.
        self.assertEqual(module.apply(module.Plan(self.ctx))["status"], "unchanged")
        self.assertEqual(module._pending(self.ctx)["version"], 2)
        storage.apply_reconciliation(maintenance.reconcile(self.ctx))
        self.assertIsNone(module._pending(self.ctx))

    def test_downgrade_midwrite_edit_blocks_v1_restoration_and_preserves_edit(self):
        original = self.migrate()
        extra = self.skill(self.home / "extra/other", name="other")
        spec = InstanceSpec("claude", Client.CLAUDE, scope=Scope.USER)
        storage.apply(catalog.register(self.ctx, [extra], ["claude"], instances=(spec,)))
        plan = maintenance.downgrade(self.ctx)
        retained = self.ctx.target("cursor") / "demo"
        extra_link = self.ctx.target("claude") / "other"
        external = symlink_node(self.home / "user-external")
        real = storage.replace
        def edit_during_write(path, node, **kwargs):
            result = real(path, node, **kwargs)
            if path == extra_link and node is None:
                real(retained, external, links=True)
            return result
        with patch.object(storage, "replace", side_effect=edit_during_write):
            with self.assertRaisesRegex(SkillError, "Retained resource changed"):
                storage.apply(plan)
        self.assertEqual(catalog.schema(self.ctx), 2)
        self.assertEqual(snapshot(retained, links=True), external)
        self.assertTrue(extra_link.is_symlink())

    def test_downgrade_changed_original_adapter_refuses(self):
        self.migrate(standalone=True)
        adapter = self.ctx.state / "adapters/demo"
        self.write(adapter / "resource", symlink_node(self.home / "external"), True)
        before = snapshot(self.home, links=True)
        with self.assertRaisesRegex(SkillError, str(adapter)):
            maintenance.downgrade(self.ctx)
        self.assertEqual(snapshot(self.home, links=True), before)

    def test_downgrade_retained_source_same_bytes_inode_change_refuses(self):
        self.migrate()
        plan = maintenance.downgrade(self.ctx)
        original = self.source
        original.rename(original.with_name("old-original"))
        storage.replace(original, snapshot(original.with_name("old-original"), links=True), links=True)
        with self.assertRaisesRegex(SkillError, "changed since preview"):
            storage.apply(plan)

    def test_catalog_consistency_uses_restored_ancestor_tree_before_writes(self):
        data = self.v2()
        root = self.ctx.target("cursor")
        current = snapshot(root, links=True)
        before = copy.deepcopy(current)
        before["entries"]["demo"] = symlink_node(self.home / "wrong-original")
        original = self.journal([self.change(root, before, current, True)])
        with self.assertRaisesRegex(SkillError, "consistent ownership"):
            maintenance.reconcile(self.ctx)
        self.assertEqual(snapshot(root, links=True), current)
        self.assertEqual(snapshot(self.ctx.state / "transaction.json"), original)

    def test_maintenance_observation_budget_refuses_without_writes(self):
        a, b = self.home / "one", self.home / "two"
        self.write(a, file_node(b"first"))
        self.write(b, file_node(b"second"))
        plan = maintenance.MaintenancePlan(self.ctx, "bounded maintenance")
        before = snapshot(self.home)
        with patch.object(storage, "MAX_FILES", 1):
            plan.observe(a)
            with self.assertRaisesRegex(SkillError, "budget exhausted"):
                plan.observe(b)
        self.assertEqual(snapshot(self.home), before)

    def test_forged_newer_journal_fields_and_dispositions_refuse(self):
        path = self.home / "entry"
        before, after = file_node(b"before"), file_node(b"after")
        self.write(path, after)
        original = self.journal([self.change(path, before, after)])
        record = {"version": 2, "kind": "reconciliation", "status": "applying", "scope": "user",
                  "state": str(self.ctx.state), "changes": [self.change(path, after, before)],
                  "original": original, "dispositions": {}}
        for forged in ({**record, "kind": "runtime"},
                       {**record, "changes": [self.change(self.home / "new-path", None, after)]},
                       {**record, "dispositions": {str(path): "adopt"}},
                       {**record, "external_steps": []}):
            self.write(self.ctx.state / "transaction.json", json_node(forged))
            with self.assertRaisesRegex(SkillError, "Invalid maintenance journal"):
                maintenance.reconcile(self.ctx)
        self.write(self.ctx.state / "transaction.json", json_node(record))
        with self.assertRaisesRegex(SkillError, "recorded approved dispositions"):
            maintenance.reconcile(self.ctx, {str(path): "preserve-external"})

    def test_preview_discloses_all_conflicts_but_cannot_apply_partial_dispositions(self):
        paths = [self.home / "one", self.home / "two"]
        before, after = file_node(b"before"), file_node(b"after")
        self.journal([self.change(path, before, after) for path in paths])
        for path in paths:
            self.write(path, file_node(b"external"))
        plan = maintenance.reconcile(self.ctx, {str(paths[0]): "preserve-external"})
        self.assertEqual(plan.preview()["requiredDispositions"], [str(paths[1])])
        original = snapshot(self.home, links=True)
        with self.assertRaisesRegex(SkillError, "every recovery conflict"):
            storage.apply_reconciliation(plan)
        self.assertEqual(snapshot(self.home, links=True), original)

    def test_persistent_evidence_survives_later_transactions_and_has_private_modes(self):
        import hashlib
        path = self.home / "entry"
        before, after = file_node(b"before"), file_node(b"after")
        self.write(path, after)
        original = self.journal([self.change(path, before, after)])
        plan = maintenance.reconcile(self.ctx)
        evidence = Path(plan.preview()["evidencePath"])
        self.assertFalse(evidence.exists())
        storage.apply_reconciliation(plan)
        node = snapshot(evidence)
        payload = json.loads(evidence.read_bytes())
        self.assertEqual(payload["original"], original)
        self.assertEqual(evidence.name, hashlib.sha256(evidence.read_bytes()).hexdigest() + ".json")
        self.assertNotIn("evidencePath", payload)
        self.assertEqual(evidence.stat().st_mode & 0o777, 0o600)
        self.assertEqual(evidence.parent.stat().st_mode & 0o777, 0o700)
        ordinary = storage.Plan(self.ctx)
        ordinary.add(self.home / "later", file_node(b"later transaction"), "ordinary later write")
        storage.apply(ordinary)
        self.assertEqual(snapshot(evidence), node)
        self.assertNotIn("maintenance", json.loads((self.ctx.state / "transaction.json").read_bytes()))

    def test_evidence_collision_symlink_fifo_and_wrong_modes_refuse_without_overwrite(self):
        path = self.home / "entry"
        before, after = file_node(b"before"), file_node(b"after")
        self.write(path, after)
        original = self.journal([self.change(path, before, after)])
        plan = maintenance.reconcile(self.ctx)
        evidence = Path(plan.preview()["evidencePath"])
        expected = storage.reconciliation_evidence(self.ctx, storage.reconciliation_record(plan))[1]
        self.write(evidence, file_node(b"collision"))
        collision = snapshot(evidence)
        with self.assertRaisesRegex(SkillError, "collision"):
            maintenance.reconcile(self.ctx)
        self.assertEqual(snapshot(evidence), collision)
        evidence.unlink()
        outside = self.home / "private-file"
        self.write(outside, file_node(b"do not read through symlink"))
        evidence.symlink_to(outside)
        with self.assertRaises(SkillError):
            maintenance.reconcile(self.ctx)
        self.assertTrue(evidence.is_symlink())
        evidence.unlink()
        os.mkfifo(evidence, 0o600)
        with self.assertRaises(SkillError):
            maintenance.reconcile(self.ctx)
        evidence.unlink()
        self.write(evidence, {**expected, "mode": 0o644})
        with self.assertRaisesRegex(SkillError, "collision"):
            maintenance.reconcile(self.ctx)
        evidence.unlink()
        evidence.parent.chmod(0o755)
        with self.assertRaisesRegex(SkillError, "mode 0700"):
            maintenance.reconcile(self.ctx)
        evidence.parent.chmod(0o700)
        self.assertEqual(snapshot(self.ctx.state / "transaction.json"), original)
        self.assertEqual(snapshot(path), after)

    def test_stale_evidence_and_same_byte_resume_identity_refuse(self):
        path = self.home / "entry"
        before, after = file_node(b"before"), file_node(b"after")
        self.write(path, after)
        self.journal([self.change(path, before, after)])
        plan = maintenance.reconcile(self.ctx)
        evidence = Path(plan.preview()["evidencePath"])
        expected = storage.reconciliation_evidence(self.ctx, storage.reconciliation_record(plan))[1]
        self.write(evidence, expected)
        with self.assertRaisesRegex(SkillError, "route changed|changed since preview"):
            storage.apply_reconciliation(plan)
        plan = maintenance.reconcile(self.ctx)
        self.assertEqual(plan.preview()["evidenceAction"], "reuse")
        real = storage.replace
        def interrupt(destination, node, **kwargs):
            if destination == path:
                raise OSError("interrupted after evidence")
            return real(destination, node, **kwargs)
        with patch.object(storage, "replace", side_effect=interrupt):
            with self.assertRaises(OSError):
                storage.apply_reconciliation(plan)
        resume = maintenance.reconcile(self.ctx)
        self.write(evidence, expected)
        with self.assertRaisesRegex(SkillError, "changed since preview"):
            storage.apply_reconciliation(resume)
        storage.apply_reconciliation(maintenance.reconcile(self.ctx))
        self.assertEqual(snapshot(path), before)

    def test_persistence_interruptions_keep_original_pending_and_retry_exact_artifact(self):
        path = self.home / "entry"
        before, after = file_node(b"before"), file_node(b"after")
        self.write(path, after)
        original = self.journal([self.change(path, before, after)])
        plan = maintenance.reconcile(self.ctx)
        evidence = Path(plan.preview()["evidencePath"])
        real = storage.replace
        def before_persistence(destination, node, **kwargs):
            if destination == evidence:
                raise OSError("before evidence")
            return real(destination, node, **kwargs)
        with patch.object(storage, "replace", side_effect=before_persistence):
            with self.assertRaisesRegex(OSError, "before evidence"):
                storage.apply_reconciliation(plan)
        self.assertEqual(snapshot(self.ctx.state / "transaction.json"), original)
        self.assertEqual(snapshot(path), after)
        def after_persistence(destination, node, **kwargs):
            result = real(destination, node, **kwargs)
            if destination == evidence:
                raise OSError("after evidence")
            return result
        with patch.object(storage, "replace", side_effect=after_persistence):
            with self.assertRaisesRegex(OSError, "after evidence"):
                storage.apply_reconciliation(maintenance.reconcile(self.ctx))
        self.assertEqual(snapshot(self.ctx.state / "transaction.json"), original)
        self.assertTrue(evidence.exists())
        retained = snapshot(evidence)
        retry = maintenance.reconcile(self.ctx)
        self.assertEqual(retry.preview()["evidencePath"], str(evidence))
        self.assertEqual(retry.preview()["evidenceAction"], "reuse")
        storage.apply_reconciliation(retry)
        self.assertEqual(snapshot(evidence), retained)
        self.assertEqual(snapshot(path), before)

    def test_downgrade_never_readopts_equivalent_unowned_replacement(self):
        self.migrate()
        data = catalog.load(self.ctx)
        source_id = next(iter(data["sources"]))
        path = self.ctx.target("cursor") / "demo"
        original = snapshot(path, links=True)
        storage.apply(catalog.detach(self.ctx, [source_id], ["cursor"]))
        self.write(path, original, True)
        spec = InstanceSpec("cursor", Client.CURSOR, scope=Scope.USER)
        storage.apply(catalog.attach(self.ctx, [source_id], ["cursor"], instances=(spec,)))
        self.assertFalse(catalog.load(self.ctx)["deployments"])
        before = snapshot(self.home, links=True)
        with self.assertRaisesRegex(SkillError, "no longer manager-owned"):
            maintenance.downgrade(self.ctx)
        self.assertEqual(snapshot(self.home, links=True), before)

    def test_all_ordinary_writes_block_unknown_or_malformed_completed_journals(self):
        self.ctx.state.mkdir(parents=True, mode=0o700)
        for record in ({"version": 99, "status": "committed", "state": str(self.ctx.state), "changes": []},
                       {"version": 1, "status": "committed", "state": str(self.ctx.state), "changes": [{}]},
                       {"version": 2, "status": "rolled-back", "state": str(self.ctx.state), "changes": []}):
            storage._journal(self.ctx, record)
            journal = snapshot(self.ctx.state / "transaction.json")
            plan = storage.Plan(self.ctx)
            plan.add(self.home / "ordinary", file_node(b"must stay blocked"), "ordinary authoring write")
            with self.assertRaisesRegex(SkillError, "interrupted transaction"):
                storage.apply(plan)
            self.assertFalse((self.home / "ordinary").exists())
            self.assertEqual(snapshot(self.ctx.state / "transaction.json"), journal)

    def test_valid_completed_journal_allows_later_external_edits_and_new_transaction(self):
        path = self.home / "completed"
        plan = storage.Plan(self.ctx)
        plan.add(path, file_node(b"committed"), "initial ordinary write")
        storage.apply(plan)
        self.write(path, file_node(b"external later edit"))
        self.assertFalse(storage.recovery_status(self.ctx)["writes_blocked"])
        later = storage.Plan(self.ctx)
        later.add(self.home / "later", file_node(b"allowed"), "later ordinary write")
        storage.apply(later)
        self.assertEqual(snapshot(path), file_node(b"external later edit"))
        self.assertFalse(storage.recovery_status(self.ctx)["writes_blocked"])

    def test_generated_journals_fit_scope_and_inspector_before_any_mutation(self):
        project = self.home / "project"
        project.mkdir()
        contexts = (replace(self.ctx, config=self.root / "external-config", data=self.root / "external-data"),
                    replace(self.ctx, project=project))
        for ctx in contexts:
            with self.subTest(scope=ctx.scope):
                path = ctx.project / "local" if ctx.project else ctx.config / "settings"
                plan = storage.Plan(ctx)
                plan.add(path, file_node(b"valid scoped write"), "scoped transaction")
                storage.apply(plan)
                self.assertEqual(storage.recovery_status(ctx)["status"], "completed")
                self.assertFalse(storage.recovery_status(ctx)["writes_blocked"])
        ctx = contexts[1]
        before = snapshot(ctx.state / "transaction.json")
        forbidden = self.home / "user-scope-escape"
        plan = storage.Plan(ctx)
        plan.add(forbidden, file_node(b"must not write"), "invalid project authoring write")
        with self.assertRaises(SkillError):
            storage.apply(plan)
        self.assertFalse(forbidden.exists())
        self.assertEqual(snapshot(ctx.state / "transaction.json"), before)
