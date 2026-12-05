"""Private runtime coordinator against the installed writer and disposable homes."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import copy
import json
import os
from pathlib import Path
import shutil
import tempfile
import test_runtime_profiles as profiles
import unittest
from unittest.mock import patch

from test_runtime_profiles import NODE, PACKAGE, defaults
from omarchy_skills import activation, catalog, native_qualification, storage, runtime_transactions as tx
from omarchy_skills.common import Context, SkillError, file_node, json_node, snapshot, symlink_node
from omarchy_skills.environments import Client, InstanceSpec, Scope
from omarchy_skills.runtime_profiles import Profile, RuntimeBridge, RuntimeProfileError


class Crash(BaseException):
    pass


@unittest.skipUnless(PACKAGE and NODE.is_file(), "real pi-utils required")
class RuntimeTransactionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="runtime-transactions-")
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name).resolve()
        self.home = self.base / "home"
        self.home.mkdir()
        self.ctx = Context(self.home, self.home / ".config", self.home / ".local/share")
        self.store = self.home / ".pi/webui/settings.json"
        self.store.parent.mkdir(parents=True)
        self.store.write_text(json.dumps(defaults()))
        self.package = Path(PACKAGE).resolve()
        self.bridge = RuntimeBridge(NODE, self.package)
        self.environment = patch.dict(os.environ, {"PATH": ""}, clear=True)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        storage.apply(catalog.initialize(self.ctx))
        self.source = self.home / "source"
        self.source.mkdir()
        (self.source / "SKILL.md").write_text("---\nname: demo\ndescription: Example.\n---\nBody\n")
        self.link = self.ctx.target("cursor") / "demo"
        self.profile = Profile("global")

    def raw(self):
        return json.loads(self.store.read_text())

    def operation(self, *, bridge=None, plan=None):
        bridge = bridge or self.bridge
        if plan is None:
            plan = catalog.register(self.ctx, [self.source], ["cursor"],
                                    instances=(InstanceSpec("cursor", Client.CURSOR, scope=Scope.USER),))
        mutation = bridge.prepare(self.store, self.profile, ["ours"], allow_name_removal=True)
        return tx.prepare(plan, mutation)

    def record(self):
        return json.loads((self.ctx.state / "transaction.json").read_text())

    def crash(self, operation, predicate, bridge=None):
        real = tx._persist
        stopped = False
        def persist(plan, record):
            nonlocal stopped
            real(plan, record)
            if not stopped and predicate(record):
                stopped = True
                raise Crash()
        with patch.object(tx, "_persist", side_effect=persist), self.assertRaises(Crash):
            tx.apply(operation, bridge or self.bridge)
        self.assertTrue(stopped)
        self.assertTrue(storage.recovery_status(self.ctx)["writes_blocked"])

    def recover(self, field="restore-before", dispositions=None, bridge=None):
        bridge = bridge or self.bridge
        operation = tx.recovery_preview(self.ctx, bridge, field_disposition=field, dispositions=dispositions)
        result = tx.recovery_apply(operation, bridge)
        self.assertFalse(storage.recovery_status(self.ctx)["writes_blocked"])
        return result

    def test_retains_catalog_plan_and_catalog_last_after_real_save(self):
        operation = self.operation()
        self.assertIsInstance(operation.plan, catalog.CatalogPlan)
        real = storage.replace
        events = []
        def replace(path, node, **kwargs):
            if path in (self.link, self.ctx.state / "state.json"):
                events.append((path, self.raw()["resourceDefaults"]["skills"]["enabledSkills"]))
            return real(path, node, **kwargs)
        with patch.object(storage, "replace", side_effect=replace):
            result = tx.apply(operation, self.bridge)
        self.assertEqual(result["status"], "committed")
        self.assertEqual(events, [(self.link, ["A", "unavailable"]), (self.ctx.state / "state.json", ["ours"])])
        self.assertEqual(len(catalog.load(self.ctx)["deployments"]), 1)
        self.assertEqual(self.record()["version"], 3)
        self.assertEqual(storage.recovery_status(self.ctx)["status"], "completed")
        # Completed evidence is not a live guard against later independent edits.
        self.link.unlink()
        self.assertFalse(storage.recovery_status(self.ctx)["writes_blocked"])
        self.assertIsNone(storage.maintenance_record(self.ctx, snapshot(self.ctx.state / "transaction.json")))

    def test_forward_refuses_evidence_whose_unmodified_restoration_exceeds_journal_bound(self):
        path = self.home / "large-file"
        path.write_bytes(b"A" * 716800)
        plan = storage.Plan(self.ctx)
        plan.add(path, file_node(b"B" * 716800), "replace regular file")
        before = snapshot(self.home, links=True)
        with self.assertRaisesRegex(SkillError, "recovery.*limit"):
            self.operation(plan=plan)
        self.assertEqual(snapshot(self.home, links=True), before)

    def test_accepted_near_limit_replacement_can_restore_after_actual_utility_save(self):
        path = self.home / "near-limit-file"
        path.write_bytes(b"A" * 563200)
        plan = storage.Plan(self.ctx)
        plan.add(path, file_node(b"B" * 563200), "replace regular file")
        self.crash(self.operation(plan=plan), lambda r: r["progress"]["external"] == "saved")
        self.assertEqual(path.read_bytes(), b"B" * 563200)
        recovery = tx.recovery_preview(self.ctx, self.bridge, field_disposition="restore-before")
        self.assertLess(len(tx.node_bytes(json_node(recovery.record))), tx.MAX_JOURNAL)
        tx.recovery_apply(recovery, self.bridge)
        self.assertEqual(path.read_bytes(), b"A" * 563200)
        self.assertEqual(self.raw(), defaults())
        self.assertFalse(storage.recovery_status(self.ctx)["writes_blocked"])

    def test_regular_file_external_symlink_requires_choice_and_is_preserved_opaquely(self):
        path = self.home / "regular-config"
        path.write_text("before")
        plan = storage.Plan(self.ctx)
        plan.add(path, file_node(b"after"), "replace strict regular file", links=False)
        self.crash(self.operation(plan=plan), lambda r: r["progress"]["external"] == "saved")
        target = self.home / "external-config"
        target.write_text("external bytes")
        path.unlink()
        path.symlink_to(target)
        unready = tx.recovery_preview(self.ctx, self.bridge, field_disposition="restore-before")
        self.assertFalse(unready.preview()["ready"])
        with self.assertRaisesRegex(SkillError, "every filesystem conflict"):
            tx.recovery_apply(unready, self.bridge)
        self.recover(dispositions={str(path): "preserve-external"})
        self.assertEqual(path.readlink(), target)
        self.assertEqual(target.read_text(), "external bytes")
        self.assertEqual(self.raw(), defaults())

    def native_budget_plan(self, provenance_count, payload_size):
        from test_native_activation import NativeSandbox
        NativeSandbox.install(self, "gemini")
        storage.apply(catalog.register(self.ctx, [self.source]))
        source_id = next(iter(catalog.load(self.ctx)["sources"]))
        storage.apply(activation.activate(self.ctx, [source_id], ["gemini"], "off"))
        data = catalog.load(self.ctx)
        data["sources"][source_id]["provenance"].extend(
            str(self.home / "previous-source-aliases" / ("alias-%04d-" % i + "x" * 40) / "SKILL.md")
            for i in range(provenance_count))
        catalog.validate(self.ctx, data)
        storage.replace(self.ctx.state / "state.json", json_node(data))
        payload = self.home / "mixed-payload"
        payload.write_bytes(b"A" * payload_size)
        config = self.home / ".gemini/settings.json"
        plan = storage.Plan(self.ctx)
        plan.add(payload, file_node(b"B" * payload_size), "replace mixed payload")
        plan.add(config, file_node(b'{"skills":{"disabled":["demo"]},"temporary":true}'), "temporary native file")
        return plan, payload, config

    def test_mixed_ownership_release_budget_refuses_before_any_write(self):
        plan, _, _ = self.native_budget_plan(2048, 563200)
        before = snapshot(self.home, links=True)
        with self.assertRaisesRegex(SkillError, "recovery.*limit"):
            self.operation(plan=plan)
        self.assertEqual(snapshot(self.home, links=True), before)

    def test_admitted_mixed_recovery_releases_ownership_within_both_limits(self):
        plan, payload, config = self.native_budget_plan(256, 300000)
        self.crash(self.operation(plan=plan), lambda r: r["progress"]["external"] == "saved")
        target = self.home / "external-native"
        target.write_text('{"external":true}')
        config.unlink()
        config.symlink_to(target)
        recovery = tx.recovery_preview(self.ctx, self.bridge, field_disposition="restore-before",
                                       dispositions={str(config): "preserve-external"})
        self.assertLess(len(tx.node_bytes(json_node(recovery.record))), tx.MAX_JOURNAL)
        self.assertLess(len(tx.node_bytes(json_node(recovery.record["changes"]))), 2 * 1024 * 1024)
        tx.recovery_apply(recovery, self.bridge)
        self.assertEqual(payload.read_bytes(), b"A" * 300000)
        self.assertEqual(config.readlink(), target)
        self.assertEqual(target.read_text(), '{"external":true}')
        self.assertEqual(catalog.load(self.ctx)["restrictions"], [])
        self.assertEqual(self.raw(), defaults())
        self.assertFalse(storage.recovery_status(self.ctx)["writes_blocked"])

    def test_catalog_used_for_recovery_budget_cannot_change_after_prepare(self):
        plan, _, _ = self.native_budget_plan(0, 1024)
        operation = self.operation(plan=plan)
        data = catalog.load(self.ctx)
        source = next(iter(data["sources"].values()))
        source["provenance"].append(str(self.home / "new-alias" / "SKILL.md"))
        storage.replace(self.ctx.state / "state.json", json_node(data))
        before = snapshot(self.home, links=True)
        with self.assertRaises(SkillError):
            tx.apply(operation, self.bridge)
        self.assertEqual(snapshot(self.home, links=True), before)

    def test_recovery_path_limit_reserves_possible_catalog_correction(self):
        plan = storage.Plan(self.ctx)
        for index in range(tx.MAX_CHANGES):
            plan.add(self.home / ("entry-%03d" % index), file_node(b"value"), "create entry")
        before = snapshot(self.home, links=True)
        with self.assertRaisesRegex(SkillError, "recovery path limit"):
            self.operation(plan=plan)
        self.assertEqual(snapshot(self.home, links=True), before)

    def test_preserved_strict_native_file_symlink_releases_only_owned_restrictions(self):
        from test_native_activation import NativeSandbox
        NativeSandbox.install(self, "gemini")
        storage.apply(catalog.register(self.ctx, [self.source]))
        source_id = next(iter(catalog.load(self.ctx)["sources"]))
        storage.apply(activation.activate(self.ctx, [source_id], ["gemini"], "off"))
        config = self.home / ".gemini/settings.json"
        self.assertEqual(len(catalog.load(self.ctx)["restrictions"]), 1)
        original = snapshot(self.source)
        plan = storage.Plan(self.ctx)
        plan.add(config, file_node(b'{"skills":{"disabled":["demo"]},"temporary":true}'), "temporary native file")
        self.crash(self.operation(plan=plan), lambda r: r["progress"]["external"] == "saved")
        target = self.home / "user-native-config"
        target.write_text('{"external":true}')
        config.unlink()
        config.symlink_to(target)
        result = self.recover(dispositions={str(config): "preserve-external"})
        self.assertTrue(any(c["action"] == "release-native-entry-ownership" for c in result["ownershipCorrections"]))
        data = catalog.load(self.ctx)
        self.assertEqual(data["restrictions"], [])
        self.assertTrue(all(b["intent"] == "inherit" for b in data["bindings"].values()))
        self.assertEqual(config.readlink(), target)
        self.assertEqual(target.read_text(), '{"external":true}')
        self.assertEqual(snapshot(self.source), original)
        self.assertEqual(self.raw(), defaults())

    def test_opaque_conflict_inspection_still_refuses_symlink_ancestors(self):
        folder = self.home / "settings"
        folder.mkdir()
        path = folder / "config"
        path.write_text("before")
        plan = storage.Plan(self.ctx)
        plan.add(path, file_node(b"after"), "strict config")
        self.crash(self.operation(plan=plan), lambda r: r["progress"]["external"] == "saved")
        moved = self.home / "moved-settings"
        folder.rename(moved)
        folder.symlink_to(moved, target_is_directory=True)
        before = snapshot(self.home, links=True)
        with self.assertRaisesRegex(SkillError, "symlink"):
            tx.recovery_preview(self.ctx, self.bridge, field_disposition="restore-before", dispositions={str(path): "preserve-external"})
        self.assertEqual(snapshot(self.home, links=True), before)

    def test_retained_native_executable_stamp_is_checked_before_and_after_save(self):
        executable = self.home / "version-only-client"
        executable.write_text("#!/bin/sh\nexit 97\n")
        executable.chmod(0o755)
        plan = storage.Plan(self.ctx)
        plan.executables = {executable: native_qualification.executable_stamp(executable)}
        tx.apply(self.operation(plan=plan), self.bridge)
        plan = storage.Plan(self.ctx)
        plan.executables = {executable: native_qualification.executable_stamp(executable)}
        operation = self.operation(plan=plan)
        real = self.bridge.apply
        def drift(mutation):
            result = real(mutation)
            executable.write_text("#!/bin/sh\nexit 98\n")
            return result
        with patch.object(self.bridge, "apply", side_effect=drift):
            with self.assertRaisesRegex(SkillError, "Native executable changed"):
                tx.apply(operation, self.bridge)
        self.assertTrue(storage.recovery_status(self.ctx)["writes_blocked"])
        self.recover()

    def test_crash_boundaries_require_preview_and_restore_files_and_catalog(self):
        boundaries = [lambda r: not r["progress"]["written"] and r["progress"]["external"] == "not-started",
                      lambda r: len(r["progress"]["written"]) == 1,
                      lambda r: r["progress"]["external"] == "in-flight",
                      lambda r: r["progress"]["external"] == "saved" and len(r["progress"]["written"]) == 1,
                      lambda r: r["progress"]["external"] == "saved" and len(r["progress"]["written"]) == 2,
                      lambda r: r["status"] == "committed"]
        for predicate in boundaries:
            with self.subTest(boundary=boundaries.index(predicate)):
                operation = self.operation()
                self.crash(operation, predicate)
                self.assertRaises(SkillError, storage.apply, storage.Plan(self.ctx))
                self.assertRaises(SkillError, storage.recovery_plan, self.ctx)
                self.recover()
                self.assertFalse(self.link.is_symlink())
                self.assertEqual(catalog.load(self.ctx)["deployments"], {})
                self.assertEqual(self.raw(), defaults())
                self.assertEqual(self.record()["kind"], "runtime-reconciliation")

    def test_saved_failure_does_not_automatically_compensate(self):
        operation = self.operation()
        self.crash(operation, lambda r: r["progress"]["external"] == "saved")
        self.assertEqual(self.raw()["resourceDefaults"]["skills"]["enabledSkills"], ["ours"])
        recovery = tx.recovery_preview(self.ctx, self.bridge, field_disposition="restore-before")
        self.assertTrue(recovery.preview()["runtime"]["compensationRequired"])
        self.assertEqual(self.raw()["resourceDefaults"]["skills"]["enabledSkills"], ["ours"])
        tx.recovery_apply(recovery, self.bridge)
        self.assertEqual(self.raw(), defaults())

    def test_unknown_after_atomic_rename_stays_pending_even_when_after_matches(self):
        copied = self.home / "package"
        shutil.copytree(self.package, copied, ignore=shutil.ignore_patterns("node_modules", ".git"))
        entry = copied / "src/resource-management.mjs"
        source = entry.read_text()
        needle = "  await rename(temporaryFile, storageFile);"
        self.assertEqual(source.count(needle), 1)
        entry.write_text(source.replace(needle, needle + "\n  await delay(1200);"))
        impatient = RuntimeBridge(NODE, copied, timeout=0.4)
        operation = self.operation(bridge=impatient)
        with self.assertRaises(RuntimeProfileError) as caught:
            tx.apply(operation, impatient)
        self.assertEqual(caught.exception.outcome, "unknown")
        self.assertEqual(self.record()["progress"]["external"], "unknown")
        self.assertEqual(self.raw()["resourceDefaults"]["skills"]["enabledSkills"], ["ours"])
        status = storage.recovery_status(self.ctx)
        self.assertEqual(status["status"], "external-recovery")
        self.assertTrue(status["writes_blocked"])
        trusted = RuntimeBridge(NODE, copied)
        self.recover(bridge=trusted)
        self.assertEqual(self.raw(), defaults())

    def test_real_timeout_before_atomic_rename_retains_before_and_pending_evidence(self):
        copied = self.home / "package-before-rename"
        shutil.copytree(self.package, copied, ignore=shutil.ignore_patterns("node_modules", ".git"))
        entry = copied / "src/resource-management.mjs"
        source = entry.read_text()
        needle = "  await rename(temporaryFile, storageFile);"
        self.assertEqual(source.count(needle), 1)
        entry.write_text(source.replace(needle, "  await delay(1200);\n" + needle))
        impatient = RuntimeBridge(NODE, copied, timeout=0.4)
        operation = self.operation(bridge=impatient)
        before, identity = self.store.read_bytes(), self.store.stat().st_ino
        with self.assertRaises(RuntimeProfileError) as caught:
            tx.apply(operation, impatient)
        self.assertEqual(caught.exception.outcome, "unknown")
        self.assertEqual((self.store.read_bytes(), self.store.stat().st_ino), (before, identity))
        self.assertEqual(self.record()["progress"]["external"], "unknown")
        self.recover(bridge=RuntimeBridge(NODE, copied))
        self.assertEqual(self.raw(), defaults())

    def test_unknown_before_callback_requires_explicit_disposition(self):
        operation = self.operation()
        with patch.object(self.bridge, "apply", side_effect=RuntimeProfileError("subprocess-timeout", outcome="unknown")):
            with self.assertRaises(RuntimeProfileError):
                tx.apply(operation, self.bridge)
        self.assertEqual(self.record()["progress"]["external"], "unknown")
        with self.assertRaises(TypeError):
            tx.recovery_preview(self.ctx, self.bridge)
        self.recover()

    def test_selected_field_neither_can_only_be_explicitly_preserved(self):
        operation = self.operation()
        self.crash(operation, lambda r: r["progress"]["external"] == "saved")
        raw = self.raw()
        raw["resourceDefaults"]["skills"]["enabledSkills"] = ["external"]
        self.store.write_text(json.dumps(raw))
        with self.assertRaisesRegex(SkillError, "intervening"):
            tx.recovery_preview(self.ctx, self.bridge, field_disposition="restore-before")
        self.recover("preserve-external")
        self.assertEqual(self.raw(), raw)
        self.assertFalse(self.link.is_symlink())
        self.assertEqual(catalog.load(self.ctx)["deployments"], {})

    def test_compensation_preserves_other_fields_and_model_edits(self):
        operation = self.operation()
        self.crash(operation, lambda r: r["progress"]["external"] == "saved")
        raw = self.raw()
        raw["privateSetting"]["later"] = True
        raw["resourceDefaults"]["modelProfiles"][1]["skills"]["enabledSkills"] = ["later"]
        raw["resourceDefaults"]["tools"]["enabledTools"] = ["external"]
        self.store.write_text(json.dumps(raw))
        self.recover()
        raw["resourceDefaults"]["skills"]["enabledSkills"] = defaults()["resourceDefaults"]["skills"]["enabledSkills"]
        self.assertEqual(self.raw(), raw)

    def test_recovery_preview_guards_full_store_identity_and_journal(self):
        for target in ("store", "journal", "link"):
            with self.subTest(target=target):
                operation = self.operation()
                self.crash(operation, lambda r: r["progress"]["external"] == "saved")
                recovery = tx.recovery_preview(self.ctx, self.bridge, field_disposition="restore-before")
                path = self.store if target == "store" else self.ctx.state / "transaction.json" if target == "journal" else self.link
                node = snapshot(path, links=target == "link")
                storage.replace(path, node, links=target == "link")
                with self.assertRaises(SkillError):
                    tx.recovery_apply(recovery, self.bridge)
                if target == "link":
                    self.recover(dispositions={str(self.link): "preserve-external"})
                    self.assertTrue(self.link.is_symlink())
                    self.link.unlink()
                else:
                    self.recover()

    def test_preserved_filesystem_drift_releases_catalog_ownership(self):
        operation = self.operation()
        self.crash(operation, lambda r: r["progress"]["external"] == "saved" and len(r["progress"]["written"]) == 2)
        self.link.unlink()
        self.link.symlink_to(self.home / "external")
        external = snapshot(self.link, links=True)
        recovery = tx.recovery_preview(self.ctx, self.bridge, field_disposition="preserve-external")
        self.assertFalse(recovery.preview()["ready"])
        self.assertRaises(SkillError, tx.recovery_apply, recovery, self.bridge)
        self.recover("preserve-external", {str(self.link): "preserve-external"})
        self.assertEqual(snapshot(self.link, links=True), external)
        self.assertEqual(catalog.load(self.ctx)["deployments"], {})
        self.assertEqual(self.raw()["resourceDefaults"]["skills"]["enabledSkills"], ["ours"])

    def test_manual_exact_catalog_restoration_can_be_previewed_with_new_identity(self):
        operation = self.operation()
        self.crash(operation, lambda r: r["progress"]["external"] == "saved")
        state = self.ctx.state / "state.json"
        original = snapshot(state)
        state.write_text('{"invalid":true}')
        self.assertRaises(SkillError, tx.recovery_preview, self.ctx, self.bridge, field_disposition="restore-before")
        storage.replace(state, original)
        recovery = tx.recovery_preview(self.ctx, self.bridge, field_disposition="restore-before")
        observed = next(item for item in recovery.preview()["filesystemReadback"] if item["path"] == str(state))
        self.assertTrue(observed["identityDrift"])
        self.assertEqual(observed["state"], "before")
        tx.recovery_apply(recovery, self.bridge)
        self.assertEqual(catalog.load(self.ctx)["deployments"], {})
        self.assertFalse(storage.recovery_status(self.ctx)["writes_blocked"])

    def test_catalog_conflict_refuses_recovery(self):
        operation = self.operation()
        self.crash(operation, lambda r: r["progress"]["external"] == "saved")
        (self.ctx.state / "state.json").write_text('{}')
        with self.assertRaisesRegex(SkillError, "Catalog"):
            tx.recovery_preview(self.ctx, self.bridge, field_disposition="preserve-external")
        self.assertTrue(storage.recovery_status(self.ctx)["writes_blocked"])

    def test_immutable_evidence_survives_later_ordinary_transactions(self):
        operation = self.operation()
        self.crash(operation, lambda r: r["progress"]["external"] == "saved")
        original = (self.ctx.state / "transaction.json").read_bytes()
        result = self.recover()
        evidence = Path(result["evidencePath"])
        data = evidence.read_bytes()
        self.assertEqual(storage.node_bytes(json.loads(data)["original"]), original)
        self.assertEqual(evidence.stat().st_mode & 0o777, 0o600)
        plan = storage.Plan(self.ctx)
        plan.add(self.home / "ordinary", file_node(b"later"), "ordinary write")
        storage.apply(plan)
        self.assertEqual(evidence.read_bytes(), data)
        self.assertEqual(storage.recovery_status(self.ctx)["status"], "completed")

    def test_recovery_interruption_and_new_explicit_preview(self):
        for stage in ("approval", "compensation", "filesystem", "completion"):
            with self.subTest(stage=stage):
                operation = self.operation()
                self.crash(operation, lambda r: r["progress"]["external"] == "saved")
                recovery = tx.recovery_preview(self.ctx, self.bridge, field_disposition="restore-before")
                real = tx._persist
                fired = False
                def persist(plan, record):
                    nonlocal fired
                    real(plan, record)
                    predicate = {"approval": record["progress"]["external"] == "not-started",
                                 "compensation": record["progress"]["external"] == "compensated",
                                 "filesystem": bool(record["progress"]["written"]),
                                 "completion": record["status"] == "rolled-back"}[stage]
                    if not fired and predicate:
                        fired = True
                        raise Crash()
                with patch.object(tx, "_persist", side_effect=persist), self.assertRaises(Crash):
                    tx.recovery_apply(recovery, self.bridge)
                self.assertTrue(storage.recovery_status(self.ctx)["writes_blocked"])
                self.assertTrue(recovery.evidence_path.is_file())
                self.recover()
                self.assertEqual(self.raw(), defaults())
                self.assertFalse(self.link.is_symlink())

    def test_same_field_drift_blocks_before_filesystem_writes(self):
        operation = self.operation()
        other = self.bridge.prepare(self.store, self.profile, ["other"], allow_name_removal=True)
        self.bridge.apply(other)
        before = snapshot(self.ctx.state / "transaction.json")
        self.assertRaises(SkillError, tx.apply, operation, self.bridge)
        self.assertFalse(self.link.is_symlink())
        self.assertEqual(snapshot(self.ctx.state / "transaction.json"), before)

    def test_other_field_real_concurrent_writer_is_preserved(self):
        operation = self.operation()
        other = self.bridge.prepare(self.store, Profile("model", "p", "two"), ["concurrent"])
        with ThreadPoolExecutor(2) as executor:
            one = executor.submit(tx.apply, operation, self.bridge)
            two = executor.submit(self.bridge.apply, other)
            self.assertEqual(one.result()["status"], "committed")
            self.assertEqual(two.result()["outcome"], "saved-default")
        self.assertEqual(self.raw()["resourceDefaults"]["modelProfiles"][1]["skills"]["enabledSkills"], ["concurrent"])

    def test_queued_same_field_writer_refuses_inside_real_utility_lock(self):
        operation = self.operation()
        holder = profiles.RuntimeProfileIntegrationTests.holder(self, delay=700, selection=["competing"])
        with self.assertRaises(RuntimeProfileError) as caught:
            tx.apply(operation, self.bridge)
        profiles.RuntimeProfileIntegrationTests.finish_holder(self, holder)
        self.assertEqual(caught.exception.reason, "field-drift")
        self.assertEqual(self.record()["progress"]["external"], "refused")
        self.assertTrue(self.link.is_symlink())
        self.recover("preserve-external")
        self.assertEqual(self.raw()["resourceDefaults"]["skills"]["enabledSkills"], ["competing"])

    def test_real_lock_timeout_remains_pending_without_blind_retry(self):
        operation = self.operation()
        holder = profiles.RuntimeProfileIntegrationTests.holder(self, delay=2600)
        with self.assertRaises(RuntimeProfileError) as caught:
            tx.apply(operation, self.bridge)
        profiles.RuntimeProfileIntegrationTests.finish_holder(self, holder)
        self.assertEqual(caught.exception.reason, "utility-failed")
        self.assertEqual(self.record()["progress"]["external"], "refused")
        self.assertTrue(storage.recovery_status(self.ctx)["writes_blocked"])
        self.recover()
        self.assertEqual(self.raw(), defaults())

    def test_recovery_compensation_unknown_is_previewed_again(self):
        operation = self.operation()
        self.crash(operation, lambda r: r["progress"]["external"] == "saved")
        recovery = tx.recovery_preview(self.ctx, self.bridge, field_disposition="restore-before")
        actual = self.bridge.compensate
        def unknown(mutation):
            actual(mutation)
            raise RuntimeProfileError("invalid-response", outcome="unknown")
        with patch.object(self.bridge, "compensate", side_effect=unknown):
            self.assertRaises(RuntimeProfileError, tx.recovery_apply, recovery, self.bridge)
        self.assertEqual(self.raw(), defaults())
        self.assertEqual(self.record()["progress"]["external"], "unknown")
        self.assertTrue(storage.recovery_status(self.ctx)["writes_blocked"])
        self.recover()

    def test_preservation_recovery_resumes_after_corrected_catalog_write(self):
        operation = self.operation()
        self.crash(operation, lambda r: r["progress"]["external"] == "saved" and len(r["progress"]["written"]) == 2)
        self.link.unlink()
        self.link.symlink_to(self.home / "external")
        choices = {str(self.link): "preserve-external"}
        recovery = tx.recovery_preview(self.ctx, self.bridge, field_disposition="preserve-external", dispositions=choices)
        real, stopped = tx._persist, False
        def persist(plan, record):
            nonlocal stopped
            real(plan, record)
            if not stopped and record["progress"]["written"]:
                stopped = True
                raise Crash()
        with patch.object(tx, "_persist", side_effect=persist), self.assertRaises(Crash):
            tx.recovery_apply(recovery, self.bridge)
        self.assertEqual(catalog.load(self.ctx)["deployments"], {})
        self.recover("preserve-external", choices)
        self.assertEqual(self.link.readlink(), self.home / "external")

    def test_executable_replacement_refuses_without_starting_modified_binary(self):
        node = self.home / "node"
        shutil.copy2(NODE, node)
        trusted = RuntimeBridge(node, self.package)
        operation = self.operation(bridge=trusted)
        self.crash(operation, lambda r: r["progress"]["external"] == "saved", trusted)
        node.write_bytes(node.read_bytes() + b"changed")
        with patch("omarchy_skills.runtime_profiles._invoke", side_effect=AssertionError("no execution")):
            self.assertRaises(SkillError, tx.recovery_preview, self.ctx, trusted, field_disposition="restore-before")
            self.assertTrue(storage.recovery_status(self.ctx)["writes_blocked"])

    def test_model_compensation_preserves_new_tools_by_refusing_unsafe_profile_removal(self):
        self.profile = Profile("model", "p", "new")
        operation = self.operation()
        self.crash(operation, lambda r: r["progress"]["external"] == "saved")
        raw = self.raw()
        raw["resourceDefaults"]["modelProfiles"][-1]["tools"]["enabledTools"] = ["new-tool"]
        self.store.write_text(json.dumps(raw))
        recovery = tx.recovery_preview(self.ctx, self.bridge, field_disposition="restore-before")
        with self.assertRaises(RuntimeProfileError) as caught:
            tx.recovery_apply(recovery, self.bridge)
        self.assertEqual(caught.exception.reason, "unrepresentable-restoration")
        self.assertEqual(self.raw(), raw)
        self.recover("preserve-external")
        self.assertEqual(self.raw(), raw)

    def test_store_parent_replacement_refuses_recovery(self):
        operation = self.operation()
        self.crash(operation, lambda r: r["progress"]["external"] == "saved")
        old = self.store.parent
        old.rename(old.with_name("old-webui"))
        old.mkdir()
        self.store.write_text(json.dumps(defaults()))
        self.assertRaises(SkillError, tx.recovery_preview, self.ctx, self.bridge, field_disposition="restore-before")
        self.assertTrue(storage.recovery_status(self.ctx)["writes_blocked"])

    def test_original_guards_and_subclass_hooks_remain_live(self):
        class Guarded(storage.Plan):
            def __init__(self, ctx):
                super().__init__(ctx)
                self.live = True
                self.started = False
                self.writes = []
            def verify_roots(self):
                super().verify_roots()
                if not self.live:
                    raise SkillError("live guard")
            def begin_writes(self):
                self.started = True
            def record_written(self, path, node, identity, **kw):
                self.writes.append(path)
                if path == self.ctx.home / "first":
                    self.live = False
        plan = Guarded(self.ctx)
        plan.add(self.home / "first", file_node(b"one"), "first")
        plan.add(self.home / "second", file_node(b"two"), "second")
        operation = self.operation(plan=plan)
        with self.assertRaisesRegex(SkillError, "live guard"):
            tx.apply(operation, self.bridge)
        self.assertTrue(plan.started)
        self.assertIn(self.home / "first", plan.writes)
        self.assertFalse((self.home / "second").exists())
        self.assertEqual(self.raw(), defaults())
        self.recover()

    def test_retains_activation_subclass_and_continuous_native_observations(self):
        native = self.home / "native.json"
        native.write_text('{}')
        plan = activation.ActivationPlan(self.ctx, "composed activation", registry=False)
        plan.observe(native)
        plan.add(self.home / "native-output", file_node(b"configured"), "native output")
        operation = self.operation(plan=plan)
        self.assertIs(operation.plan, plan)
        real = self.bridge.apply
        def modify(mutation):
            result = real(mutation)
            native.write_text('{"external":true}')
            return result
        with patch.object(self.bridge, "apply", side_effect=modify):
            with self.assertRaisesRegex(SkillError, "Plan evidence"):
                tx.apply(operation, self.bridge)
        self.assertTrue(storage.recovery_status(self.ctx)["writes_blocked"])
        self.recover()
        self.assertEqual(native.read_text(), '{"external":true}')
        self.assertFalse((self.home / "native-output").exists())

    def test_application_operation_lock_is_held_during_utility_save(self):
        operation = self.operation()
        real = self.bridge.apply
        def locked_save(mutation):
            competing = storage.Plan(self.ctx)
            competing.add(self.home / "competing-write", file_node(b"blocked"), "competing")
            with self.assertRaisesRegex(SkillError, "Another skill-manager"):
                storage.apply(competing)
            return real(mutation)
        with patch.object(self.bridge, "apply", side_effect=locked_save):
            tx.apply(operation, self.bridge)
        self.assertFalse((self.home / "competing-write").exists())

    def test_immutable_approval_collision_refuses_before_compensation(self):
        operation = self.operation()
        self.crash(operation, lambda r: r["progress"]["external"] == "saved")
        recovery = tx.recovery_preview(self.ctx, self.bridge, field_disposition="restore-before")
        recovery.evidence_path.parent.mkdir(mode=0o700)
        recovery.evidence_path.write_text("collision")
        with self.assertRaises(SkillError):
            tx.recovery_apply(recovery, self.bridge)
        self.assertEqual(self.raw()["resourceDefaults"]["skills"]["enabledSkills"], ["ours"])
        self.assertEqual(recovery.evidence_path.read_text(), "collision")

    def test_original_change_and_source_identity_stale_refuse(self):
        operation = self.operation()
        (self.source / "SKILL.md").write_text("changed")
        with self.assertRaises(SkillError):
            tx.apply(operation, self.bridge)
        self.assertFalse(self.link.is_symlink())

    def test_mutated_operation_and_prerequisites_refuse(self):
        operation = self.operation()
        operation.plan.changes.pop()
        self.assertRaises(SkillError, tx.apply, operation, self.bridge)
        self.store.write_text('{}')
        mutation = self.bridge.prepare(self.store, Profile("global"), [])
        self.assertRaises(SkillError, tx.prepare, storage.Plan(self.ctx), mutation)
        self.assertEqual(self.store.read_text(), '{}')

    def test_store_overlap_and_directory_replacement_refuse_before_writes(self):
        mutation = self.bridge.prepare(self.store, self.profile, [], allow_name_removal=True)
        for path, node in ((self.store, file_node(b"raw")), (self.store.parent, None),
                           (self.home / "new-dir", {"kind": "dir", "mode": 0o700, "entries": {}})):
            with self.subTest(path=path):
                plan = storage.Plan(self.ctx)
                plan.add(path, node, "unsupported")
                self.assertRaises(SkillError, tx.prepare, plan, mutation)
        self.assertEqual(self.raw(), defaults())

    def test_unavailable_or_changed_installation_never_auto_resolved_from_journal(self):
        copied = self.home / "package"
        shutil.copytree(self.package, copied, ignore=shutil.ignore_patterns("node_modules", ".git"))
        trusted = RuntimeBridge(NODE, copied)
        operation = self.operation(bridge=trusted)
        self.crash(operation, lambda r: r["progress"]["external"] == "saved", trusted)
        self.assertRaises(SkillError, tx.recovery_preview, self.ctx, self.bridge, field_disposition="restore-before")
        entry = copied / "src/resource-management.mjs"
        marker = self.home / "must-not-execute"
        entry.write_text(entry.read_text() + "\nimport {writeFileSync} from 'node:fs';\nwriteFileSync(" + json.dumps(str(marker)) + ", 'unsafe');\n")
        self.assertRaises(SkillError, tx.recovery_preview, self.ctx, trusted, field_disposition="restore-before")
        self.assertFalse(marker.exists(), "Changed utility executed before identity refusal")
        shutil.rmtree(copied)
        self.assertRaises(SkillError, tx.recovery_preview, self.ctx, trusted, field_disposition="restore-before")
        with patch("omarchy_skills.runtime_profiles._invoke", side_effect=AssertionError("must not execute")):
            self.assertTrue(storage.recovery_status(self.ctx)["writes_blocked"])

    def test_malicious_unknown_and_external_fields_block_without_execution(self):
        operation = self.operation()
        self.crash(operation, lambda r: r["progress"]["external"] == "saved")
        valid = self.record()
        variants = []
        for key, value in (("version", 4), ("kind", "future"), ("external", {"node": "/tmp/evil"})):
            item = copy.deepcopy(valid)
            item[key] = value
            variants.append(item)
        item = copy.deepcopy(valid); item["mutation"]["node_identity"]["path"] = "../../evil"; variants.append(item)
        item = copy.deepcopy(valid); item["mutation"]["extra"] = "execute"; variants.append(item)
        item = copy.deepcopy(valid); item["changes"][0]["external"] = True; variants.append(item)
        item = copy.deepcopy(valid); item["progress"]["written"][0]["index"] = 22; variants.append(item)
        item = copy.deepcopy(valid); item["mutation"]["after"]["fingerprint"] = "0" * 64; variants.append(item)
        for path in (("progress", "written"), ("mutation", "installation"), ("mutation", "store_observation")):
            item = copy.deepcopy(valid)
            item[path[0]][path[1]] = ["malformed"]
            variants.append(item)
        item = copy.deepcopy(valid); item["status"] = "committed"; item["progress"]["external"] = "unknown"; variants.append(item)
        with patch("omarchy_skills.runtime_profiles._invoke", side_effect=AssertionError("must not execute")):
            for item in variants:
                with self.subTest(item=item):
                    storage._journal(self.ctx, item)
                    self.assertEqual(storage.recovery_status(self.ctx)["status"], "invalid")
                    self.assertRaises(SkillError, storage.apply, storage.Plan(self.ctx))
                    self.assertRaises(SkillError, tx.recovery_preview, self.ctx, self.bridge, field_disposition="restore-before")

    def test_malformed_json_blocks_all_writes_without_execution(self):
        for raw in (b"{", b"[]", b'{"version":3,"version":3}', b'{"version":3,"kind":"runtime-profile"}'):
            with self.subTest(raw=raw):
                (self.ctx.state / "transaction.json").write_bytes(raw)
                with patch("omarchy_skills.runtime_profiles._invoke", side_effect=AssertionError("must not execute")):
                    self.assertTrue(storage.recovery_status(self.ctx)["writes_blocked"])
                    self.assertRaises(SkillError, storage.apply, storage.Plan(self.ctx))
                    self.assertRaises(SkillError, tx.recovery_preview, self.ctx, self.bridge, field_disposition="restore-before")

    def test_old_filesystem_writer_blocks_and_recovery_refuses_v3(self):
        import importlib.util
        spec = __import__('importlib.util', fromlist=['']).spec_from_file_location(
            "omarchy_skills.old_storage_tx", Path(__file__).parent / "fixtures/storage_v053.py")
        old = importlib.util.module_from_spec(spec)
        import sys
        sys.modules[spec.name] = old
        self.addCleanup(sys.modules.pop, spec.name, None)
        spec.loader.exec_module(old)
        operation = self.operation()
        self.crash(operation, lambda r: r["progress"]["external"] == "saved")
        plan = old.Plan(self.ctx)
        plan.add(self.home / "old-write", file_node(b"no"), "old")
        self.assertRaises(SkillError, old.apply, plan)
        self.assertRaises(SkillError, old.recovery_plan, self.ctx)
        self.assertFalse((self.home / "old-write").exists())


if __name__ == "__main__":
    unittest.main()
