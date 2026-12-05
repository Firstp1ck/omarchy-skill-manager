"""Accepted maintenance review regressions at real filesystem boundaries."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from unittest.mock import patch

from test_maintenance import MaintenanceSandbox
from omarchy_skills import catalog, maintenance, storage
from omarchy_skills.common import SkillError, file_node, json_node, snapshot
from omarchy_skills.environments import Client, InstanceSpec


class MaintenanceR1Tests(MaintenanceSandbox):
    def pending_registration(self):
        if catalog.schema(self.ctx) is None:
            storage.apply(catalog.initialize(self.ctx))
        original = self.home / "input/instructions.md"
        original.parent.mkdir(exist_ok=True)
        original.write_bytes((self.source / "SKILL.md").read_bytes())
        plan = catalog.register(self.ctx, [original], ["cursor"],
                                instances=(InstanceSpec("cursor", Client.CURSOR),))
        self.journal([change.record() for change in plan.changes])
        for change in plan.changes:
            if change.path != self.ctx.state / "state.json":
                self.write(change.path, change.after, change.links)
        adapter = next(change.path for change in plan.changes
                       if change.path.parent == self.ctx.state / "adapters")
        return adapter

    def borrowed(self, adapter):
        path = self.ctx.target("cursor") / "borrowed/SKILL.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.symlink_to(adapter / "SKILL.md")
        return path

    def downgrade_adapter(self):
        self.migrate()
        original = self.home / "input/other.md"
        original.parent.mkdir()
        original.write_text("---\nname: other\ndescription: Other.\n---\nBody\n")
        storage.apply(catalog.register(self.ctx, [original], ["cursor"],
                                      instances=(InstanceSpec("cursor", Client.CURSOR),)))
        data = catalog.load(self.ctx)
        source_id = next(key for key, value in data["sources"].items() if value["name"] == "other")
        adapter = Path(data["sources"][source_id]["adapter"]["path"])
        storage.apply(catalog.detach(self.ctx, [source_id], ["cursor"]))
        return adapter

    def test_reconcile_refuses_existing_borrowed_adapter_child(self):
        adapter = self.pending_registration()
        borrowed = self.borrowed(adapter)
        before = snapshot(self.home, links=True)
        with self.assertRaisesRegex(SkillError, "[Dd]ependency"):
            maintenance.reconcile(self.ctx)
        self.assertEqual(snapshot(self.home, links=True), before)
        self.assertTrue(borrowed.exists())

    def test_reconcile_refuses_late_borrowed_adapter_child(self):
        adapter = self.pending_registration()
        plan = maintenance.reconcile(self.ctx)
        borrowed = self.borrowed(adapter)
        with self.assertRaises(SkillError):
            storage.apply_reconciliation(plan)
        self.assertTrue(borrowed.exists())
        self.assertTrue(storage.recovery_status(self.ctx)["writes_blocked"])

    def test_reconcile_removes_only_unchanged_own_readers(self):
        adapter = self.pending_registration()
        storage.apply_reconciliation(maintenance.reconcile(self.ctx))
        self.assertFalse(adapter.exists())
        self.assertFalse((self.ctx.target("cursor") / "demo").is_symlink())
        self.assertFalse(storage.recovery_status(self.ctx)["writes_blocked"])

    def test_resume_refuses_borrowed_adapter_child(self):
        adapter = self.pending_registration()
        real = storage._journal
        def stop(ctx, record):
            real(ctx, record)
            if record["version"] == 2:
                raise OSError("before adapter restore")
        with patch.object(storage, "_journal", side_effect=stop):
            with self.assertRaises(OSError):
                storage.apply_reconciliation(maintenance.reconcile(self.ctx))
        borrowed = self.borrowed(adapter)
        with self.assertRaisesRegex(SkillError, "[Dd]ependency"):
            maintenance.reconcile(self.ctx)
        self.assertTrue(borrowed.exists())

    def test_downgrade_refuses_reader_added_after_journal_persistence(self):
        adapter = self.downgrade_adapter()
        plan = maintenance.downgrade(self.ctx)
        real = storage._journal
        borrowed = []
        def inject(ctx, record):
            real(ctx, record)
            if record["status"] == "applying" and not borrowed:
                borrowed.append(self.borrowed(adapter))
        with patch.object(storage, "_journal", side_effect=inject):
            with self.assertRaisesRegex(SkillError, "[Dd]ependency|[Ee]nvironment"):
                storage.apply(plan)
        self.assertTrue(adapter.exists())
        self.assertTrue(borrowed[0].exists())
        self.assertEqual(catalog.schema(self.ctx), 2)

    def test_downgrade_refuses_same_byte_source_route_replaced_midwrite(self):
        # The definition's extra hop lies outside the observed source directory.
        main = self.source / "SKILL.md"
        relay = self.home / "relay.md"
        target = self.home / "target.md"
        main.rename(target)
        relay.symlink_to(target)
        main.symlink_to(relay)
        self.migrate()
        plan = maintenance.downgrade(self.ctx)
        real = storage._journal
        def inject(ctx, record):
            real(ctx, record)
            if record["status"] == "applying":
                relay.rename(relay.with_name("old-relay.md"))
                relay.symlink_to(target)
        with patch.object(storage, "_journal", side_effect=inject):
            with self.assertRaisesRegex(SkillError, "[Rr]oute|changed since preview"):
                storage.apply(plan)
        self.assertEqual(catalog.schema(self.ctx), 2)

    def test_directory_restore_resumes_between_removal_and_install(self):
        path = self.home / "entry"
        before = {"kind": "dir", "mode": 0o750, "entries": {"old": file_node(b"old")}}
        after = {"kind": "dir", "mode": 0o750, "entries": {"new": file_node(b"new")}}
        self.write(path, after)
        original = self.journal([self.change(path, before, after)])
        real = storage.os.replace
        def stop(source, destination):
            if destination == path:
                raise OSError("between removal and install")
            return real(source, destination)
        with patch.object(storage.os, "replace", side_effect=stop):
            with self.assertRaisesRegex(OSError, "between removal"):
                storage.apply_reconciliation(maintenance.reconcile(self.ctx))
        self.assertFalse(path.exists())
        self.assertTrue(storage.recovery_status(self.ctx)["writes_blocked"])
        storage.apply_reconciliation(maintenance.reconcile(self.ctx))
        self.assertEqual(snapshot(path), before)
        self.assertEqual(json.loads((self.ctx.state / "transaction.json").read_bytes())["maintenance"]["original"], original)

    def test_v2_change_extras_refuse_before_destination_read_or_evidence_write(self):
        path = self.home / "entry"
        before, after = file_node(b"before"), file_node(b"after")
        self.write(path, after)
        original = self.journal([self.change(path, before, after)])
        base = {"version": 2, "kind": "reconciliation", "status": "applying", "scope": "user",
                "state": str(self.ctx.state), "changes": [self.change(path, after, before)],
                "original": original, "dispositions": {}}
        real = maintenance.snapshot
        for field in ("external_steps", "kind", "runtime", "unexpected"):
            for completed in (False, True):
                with self.subTest(field=field, completed=completed):
                    envelope = copy.deepcopy(base)
                    envelope["changes"][0][field] = []
                    record = ({**json.loads(storage.node_bytes(original)), "status": "rolled-back", "maintenance": envelope}
                              if completed else envelope)
                    self.write(self.ctx.state / "transaction.json", json_node(record))
                    def guard(destination, **kwargs):
                        if destination == path:
                            self.fail("unsupported change reached destination inspection")
                        return real(destination, **kwargs)
                    with patch.object(maintenance, "snapshot", side_effect=guard):
                        with self.assertRaises(SkillError):
                            maintenance.reconcile(self.ctx)
                    self.assertTrue(storage.recovery_status(self.ctx)["writes_blocked"])
                    self.assertFalse((self.ctx.state / "recovery-evidence").exists())

    def test_directory_protocol_crashes_before_and_after_each_durable_boundary(self):
        before = {"kind": "dir", "mode": 0o750, "entries": {"old": file_node(b"old")}}
        after = {"kind": "dir", "mode": 0o750, "entries": {"new": file_node(b"new")}}
        for boundary in ("active-journal", "move-journal", "move", "install", "completed-journal"):
            for when in ("before", "after"):
                with self.subTest(boundary=boundary, when=when):
                    path = self.home / (boundary + "-" + when)
                    self.write(path, after)
                    original = self.journal([self.change(path, before, after)])
                    plan = maintenance.reconcile(self.ctx)
                    evidence_path = Path(plan.details["evidencePath"])
                    real_journal, real_move, real_install = storage._journal, storage.os.rename, storage.os.replace
                    fired = False
                    def interrupt(real, matches, *args):
                        nonlocal fired
                        stop = matches and not fired
                        if stop:
                            fired = True
                            if when == "before":
                                raise OSError("injected crash")
                        result = real(*args)
                        if stop:
                            raise OSError("injected crash")
                        return result
                    def journal(ctx, record):
                        phase = ("completed-journal" if record["version"] == 1 else
                                 "move-journal" if record.get("directory_moves") else "active-journal")
                        return interrupt(real_journal, phase == boundary, ctx, record)
                    def move(source, destination):
                        return interrupt(real_move, boundary == "move" and source == path, source, destination)
                    def install(source, destination):
                        return interrupt(real_install, boundary == "install" and destination == path, source, destination)
                    with patch.object(storage, "_journal", side_effect=journal), patch.object(storage.os, "rename", side_effect=move), patch.object(storage.os, "replace", side_effect=install):
                        with self.assertRaisesRegex(OSError, "injected crash"):
                            storage.apply_reconciliation(plan)
                    self.assertTrue(fired)
                    immutable = snapshot(evidence_path)
                    self.assertEqual(json.loads(evidence_path.read_bytes())["original"], original)
                    self.assertNotIn("directory_moves", json.loads(evidence_path.read_bytes()))
                    if storage.recovery_status(self.ctx)["writes_blocked"]:
                        resume = maintenance.reconcile(self.ctx)
                        self.assertEqual(resume.details["evidencePath"], str(evidence_path))
                        storage.apply_reconciliation(resume)
                    self.assertEqual(snapshot(path), before)
                    self.assertEqual(snapshot(evidence_path), immutable)
                    wrapper = json.loads((self.ctx.state / "transaction.json").read_bytes())
                    self.assertEqual(wrapper["maintenance"]["original"], original)
                    # Only a crash after durable completion may leave redundant
                    # backups; later ordinary writes must not re-open destinations.
                    if boundary == "completed-journal" and when == "after":
                        pending_backup = Path(wrapper["maintenance"]["directory_moves"][0]["backup"])
                        self.assertEqual(snapshot(pending_backup), after)
                    else:
                        self.assertFalse(list(path.parent.glob(".omarchy-skills-recovery-*")))

    def interrupted_directory(self):
        path = self.home / "entry"
        before = {"kind": "dir", "mode": 0o750, "entries": {"old": file_node(b"old")}}
        after = {"kind": "dir", "mode": 0o750, "entries": {"new": file_node(b"new")}}
        self.write(path, after)
        self.journal([self.change(path, before, after)])
        real = storage.os.replace
        def stop(source, destination):
            if destination == path:
                raise OSError("stop after move")
            return real(source, destination)
        with patch.object(storage.os, "replace", side_effect=stop):
            with self.assertRaises(OSError):
                storage.apply_reconciliation(maintenance.reconcile(self.ctx))
        record = json.loads((self.ctx.state / "transaction.json").read_bytes())
        return path, Path(record["directory_moves"][0]["backup"]), before, after

    def test_directory_backup_same_bytes_inode_replacement_refuses(self):
        path, backup, _, after = self.interrupted_directory()
        backup.rename(backup.with_name("saved-external-backup"))
        self.write(backup, after)
        before = snapshot(self.home, links=True)
        with self.assertRaisesRegex(SkillError, "backup changed"):
            maintenance.reconcile(self.ctx)
        self.assertEqual(snapshot(self.home, links=True), before)
        self.assertFalse(path.exists())

    def test_directory_backup_partial_edit_or_deletion_refuses(self):
        path, backup, _, _ = self.interrupted_directory()
        (backup / "new").unlink()
        with self.assertRaisesRegex(SkillError, "backup changed"):
            maintenance.reconcile(self.ctx)
        storage.shutil.rmtree(backup)
        with self.assertRaisesRegex(SkillError, "route changed"):
            maintenance.reconcile(self.ctx)
        self.assertFalse(path.exists())

    def test_directory_external_destination_after_move_refuses(self):
        path, backup, _, _ = self.interrupted_directory()
        self.write(path, {"kind": "dir", "mode": 0o750, "entries": {"mine": file_node(b"external")}})
        before = snapshot(self.home, links=True)
        with self.assertRaisesRegex(SkillError, "route changed"):
            maintenance.reconcile(self.ctx)
        self.assertEqual(snapshot(self.home, links=True), before)
        self.assertTrue(backup.exists())

    def test_directory_backup_or_destination_replacement_after_resume_preview_refuses(self):
        path, backup, before, after = self.interrupted_directory()
        plan = maintenance.reconcile(self.ctx)
        backup.rename(backup.with_name("saved-external-backup"))
        self.write(backup, after)
        with self.assertRaisesRegex(SkillError, "changed since preview"):
            storage.apply_reconciliation(plan)
        self.assertFalse(path.exists())
        backup.rename(backup.with_name("second-external-backup"))
        backup.with_name("saved-external-backup").rename(backup)
        plan = maintenance.reconcile(self.ctx)
        self.write(path, before)
        with self.assertRaisesRegex(SkillError, "changed since preview"):
            storage.apply_reconciliation(plan)

    def test_legacy_v2_missing_directory_without_move_proof_still_refuses(self):
        path = self.home / "entry"
        before = {"kind": "dir", "mode": 0o750, "entries": {"old": file_node(b"old")}}
        after = {"kind": "dir", "mode": 0o750, "entries": {"new": file_node(b"new")}}
        original = self.journal([self.change(path, before, after)])
        record = {"version": 2, "kind": "reconciliation", "status": "applying", "scope": "user",
                  "state": str(self.ctx.state), "changes": [self.change(path, after, before)],
                  "original": original, "dispositions": {}}
        self.write(self.ctx.state / "transaction.json", json_node(record))
        with self.assertRaisesRegex(SkillError, "new edits"):
            maintenance.reconcile(self.ctx)
        self.write(path, after)
        storage.apply_reconciliation(maintenance.reconcile(self.ctx))
        self.assertEqual(snapshot(path), before)

    def test_forged_move_routes_and_fields_refuse_before_backup_inspection(self):
        path, backup, _, _ = self.interrupted_directory()
        base = json.loads((self.ctx.state / "transaction.json").read_bytes())
        for update in ({"backup": str(self.root / backup.name)},
                       {"backup": str(path)}, {"path": str(self.home / "unapproved")},
                       {"identity": [True, 1]}, {"external_steps": []}):
            with self.subTest(update=update):
                record = copy.deepcopy(base)
                record["directory_moves"][0].update(update)
                self.write(self.ctx.state / "transaction.json", json_node(record))
                real = maintenance.snapshot
                def guard(destination, **kwargs):
                    if destination in (backup, path):
                        self.fail("invalid progress reached filesystem inspection")
                    return real(destination, **kwargs)
                with patch.object(maintenance, "snapshot", side_effect=guard):
                    with self.assertRaisesRegex(SkillError, "Invalid maintenance journal"):
                        maintenance.reconcile(self.ctx)

    def test_downgrade_final_checks_reject_reader_after_catalog_write(self):
        adapter = self.downgrade_adapter()
        plan = maintenance.downgrade(self.ctx)
        real = storage.replace
        borrowed = []
        def late(path, node, **kwargs):
            result = real(path, node, **kwargs)
            if path == self.ctx.state / "state.json" and json.loads(storage.node_bytes(node))["version"] == 1:
                borrowed.append(self.borrowed(adapter))
            return result
        with patch.object(storage, "replace", side_effect=late):
            with self.assertRaisesRegex(SkillError, "[Dd]ependency|[Ee]nvironment"):
                storage.apply(plan)
        self.assertEqual(catalog.schema(self.ctx), 2)
        self.assertTrue(adapter.exists())
        self.assertTrue(borrowed[0].exists())


    def test_pending_adapter_resumes_move_journal_before_rename(self):
        adapter = self.pending_registration()
        real = storage._journal
        def stop(ctx, record):
            real(ctx, record)
            if record.get("directory_moves"):
                raise OSError("after move journal before rename")
        with patch.object(storage, "_journal", side_effect=stop):
            with self.assertRaisesRegex(OSError, "before rename"):
                storage.apply_reconciliation(maintenance.reconcile(self.ctx))
        self.assertTrue(adapter.exists())
        storage.apply_reconciliation(maintenance.reconcile(self.ctx))
        self.assertFalse(adapter.exists())
        self.assertFalse(storage.recovery_status(self.ctx)["writes_blocked"])

    def test_resume_preview_refuses_later_borrowed_reader(self):
        adapter = self.pending_registration()
        real = storage._journal
        def stop(ctx, record):
            real(ctx, record)
            if record["version"] == 2:
                raise OSError("after initial journal")
        with patch.object(storage, "_journal", side_effect=stop):
            with self.assertRaises(OSError):
                storage.apply_reconciliation(maintenance.reconcile(self.ctx))
        plan = maintenance.reconcile(self.ctx)
        borrowed = self.borrowed(adapter)
        with self.assertRaises(SkillError):
            storage.apply_reconciliation(plan)
        self.assertTrue(adapter.exists())
        self.assertTrue(borrowed.exists())

    def test_borrowed_reader_of_directory_backup_blocks_cleanup(self):
        adapter = self.pending_registration()
        real = storage.replace
        borrowed = []
        def inject(path, node, **kwargs):
            result = real(path, node, **kwargs)
            if path == adapter and node is None:
                record = json.loads((self.ctx.state / "transaction.json").read_bytes())
                backup = Path(record["directory_moves"][0]["backup"])
                borrowed.append(self.borrowed(backup))
            return result
        with patch.object(storage, "replace", side_effect=inject):
            with self.assertRaises(SkillError):
                storage.apply_reconciliation(maintenance.reconcile(self.ctx))
        self.assertTrue(borrowed[0].exists())
        self.assertTrue(storage.recovery_status(self.ctx)["writes_blocked"])
        with self.assertRaisesRegex(SkillError, "[Dd]ependency"):
            maintenance.reconcile(self.ctx)
        borrowed[0].unlink()
        storage.apply_reconciliation(maintenance.reconcile(self.ctx))
        self.assertFalse(storage.recovery_status(self.ctx)["writes_blocked"])

    def test_directory_install_over_file_and_symlink_resumes_gap(self):
        after = {"kind": "dir", "mode": 0o750, "entries": {"old": file_node(b"old")}}
        for before in (file_node(b"file"), storage.symlink_node(self.source)):
            with self.subTest(kind=before["kind"]):
                path = self.home / before["kind"]
                self.write(path, before, True)
                self.journal([self.change(path, after, before, True)])
                real = storage.os.replace
                def stop(source, destination):
                    if destination == path:
                        raise OSError("installation gap")
                    return real(source, destination)
                with patch.object(storage.os, "replace", side_effect=stop):
                    with self.assertRaises(OSError):
                        storage.apply_reconciliation(maintenance.reconcile(self.ctx))
                self.assertFalse(storage.exists(path))
                storage.apply_reconciliation(maintenance.reconcile(self.ctx))
                self.assertEqual(snapshot(path), after)

    def test_backup_outside_selected_scope_refuses_before_evidence(self):
        from dataclasses import replace
        project = self.home / "project"
        project.mkdir()
        ctx = replace(self.ctx, project=project)
        path = project / "entry"
        before = {"kind": "dir", "mode": 0o750, "entries": {}}
        self.write(path, before)
        self.ctx = ctx
        original = self.journal([self.change(path, before, None)])
        record = {"version": 2, "kind": "reconciliation", "status": "applying", "scope": "project",
                  "state": str(ctx.state), "changes": [self.change(path, before, None)],
                  "original": original, "dispositions": {}, "directory_moves": [
                      {"path": str(path), "backup": str(self.home / (".omarchy-skills-recovery-" + "a" * 32)),
                       "identity": list(storage.entry_identity(path))}]}
        self.write(ctx.state / "transaction.json", json_node(record))
        unchanged = snapshot(self.home, links=True)
        with self.assertRaisesRegex(SkillError, "Invalid maintenance journal"):
            maintenance.reconcile(ctx)
        self.assertEqual(snapshot(self.home, links=True), unchanged)
        self.assertFalse((ctx.state / "recovery-evidence").exists())
