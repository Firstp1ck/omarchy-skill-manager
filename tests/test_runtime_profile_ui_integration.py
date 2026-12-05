"""Shared QML + actual QProcess/Bridge + real utility writer in disposable homes.

Installed client fixtures are inert and must never execute. Profile saves,
compensation, locks and durable recovery evidence use the supported utility.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import sys
import unittest
from unittest.mock import patch

import test_maintenance_ui as ui
import test_runtime_policy as policy_tests
from test_runtime_profiles import NODE, defaults
import test_runtime_profile_ui as draft_ui
from omarchy_skills import catalog, storage, runtime_transactions as tx
from omarchy_skills.common import file_node, snapshot
from omarchy_skills.runtime_profiles import Profile, RuntimeBridge, RuntimeProfileError

if ui.HAS_QT:
    from PySide6.QtCore import QObject, QUrl
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtTest import QTest
    from omarchy_skills.desktop import qml_directory
    from omarchy_skills.desktop_transport import DesktopBackend, QProcess


@unittest.skipUnless(ui.HAS_QT and policy_tests.PACKAGE and policy_tests.PI_PACKAGE
    and policy_tests.EXTENSION_SOURCE and policy_tests.EXTENSION_SOURCE.is_dir(),
    "Qt and explicit installed utility/Pi/setup-skills sources required")
class RuntimeProfileRealUITests(unittest.TestCase):
    setUpClass = classmethod(ui.MaintenanceUITests.setUpClass.__func__)
    tearDown = ui.MaintenanceUITests.tearDown
    wait = ui.MaintenanceUITests.wait
    js = ui.MaintenanceUITests.js
    item = ui.MaintenanceUITests.item
    click = ui.MaintenanceUITests.click
    request = ui.MaintenanceUITests.request
    apply = ui.MaintenanceUITests.apply
    choose_context = draft_ui.RuntimeProfileUITests.choose_context
    begin = draft_ui.RuntimeProfileUITests.begin
    inspect = draft_ui.RuntimeProfileUITests.inspect
    confirm = draft_ui.RuntimeProfileUITests.confirm
    screenshots = draft_ui.RuntimeProfileUITests.screenshots

    def setUp(self):
        evidence = os.environ.get("SKILL_MANAGER_RUNTIME_EVIDENCE")
        self.fixture = policy_tests.RuntimePolicyTests("test_real_utility_profile_only_save_and_stdio_preview")
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.ctx = self.fixture.ctx
        values = {"HOME": str(self.ctx.home), "XDG_CONFIG_HOME": str(self.ctx.config),
            "XDG_DATA_HOME": str(self.ctx.data), "XDG_CACHE_HOME": str(self.ctx.home / ".cache"),
            "QML_DISABLE_DISK_CACHE": "1"}
        if evidence:
            values["SKILL_MANAGER_RUNTIME_EVIDENCE"] = evidence
        environment = patch.dict(os.environ, values)
        environment.start()
        self.addCleanup(environment.stop)
        self.backends, self.engines, self.diagnostics = [], [], []

    def window(self, command=None):
        command = command or [sys.executable, str(Path(__file__).resolve().parents[1] / "bin/sync-agent-skills-backend")]
        backend = DesktopBackend(command=command)
        environment = backend._process.processEnvironment()
        for key, value in {"HOME": str(self.ctx.home), "XDG_CONFIG_HOME": str(self.ctx.config),
                "XDG_DATA_HOME": str(self.ctx.data), "PATH": str(self.ctx.home / "bin")}.items():
            environment.insert(key, value)
        backend._process.setProcessEnvironment(environment)
        self.backends.append(backend)
        engine = QQmlApplicationEngine()
        self.engines.append(engine)
        engine.warnings.connect(lambda warnings: self.diagnostics.extend(w.toString() for w in warnings))
        engine.setInitialProperties({"backend": backend})
        engine.load(QUrl.fromLocalFile(str(qml_directory() / "Desktop.qml")))
        self.assertTrue(engine.rootObjects(), self.diagnostics)
        window = engine.rootObjects()[0]
        content = window.findChild(QObject, "skillContent")
        engine.globalObject().setProperty("workspace", engine.newQObject(content))
        engine.globalObject().setProperty("editor", engine.newQObject(content.findChild(QObject, "runtimeEditor")))
        self.wait(lambda: not backend.busy and content.property("protocolReady"))
        content.navigate(4)
        QTest.qWait(20)
        return window, content, backend

    def preview_profile(self, window, content, backend):
        if not self.js("editor.wholeConfirmed"):
            self.click(window, "confirmWholeRuntimeProfile")
        if not self.js("editor.impactConfirmed"):
            self.click(window, "confirmRuntimeSharedImpact")
        self.click(window, "previewRuntimeProfile")
        self.wait(lambda: not backend.busy)
        self.assertFalse(content.property("messageError"), content.property("message"))
        self.assertTrue(content.property("canApprovePreview"))
        self.assertEqual(self.js("workspace.preview.changes"), [])
        self.assertTrue(self.js("workspace.preview.externalChange && workspace.preview.requiresApproval && workspace.preview.ready"))
        self.assertFalse(self.item(window, "nativePreviewReview").isVisible())
        return content.property("token")

    def lost_save(self):
        preview = self.fixture.preview()
        bridge = self.fixture.bridge.pending["trusted_bridge"]
        real = bridge.apply
        def lost(mutation):
            real(mutation)
            raise RuntimeProfileError("subprocess-timeout", outcome="unknown")
        with patch.object(bridge, "apply", side_effect=lost), self.assertRaises(RuntimeProfileError):
            self.fixture.apply(preview)
        self.assertEqual(self.fixture.saved(), ["demo", "A", "unavailable"])
        self.assertTrue(storage.recovery_status(self.ctx)["writes_blocked"])

    def test_real_readonly_inspection_cancel_exact_zero_file_token_save_and_replay(self):
        original = snapshot(self.fixture.source, links=True)
        catalog_bytes = (self.ctx.state / "state.json").read_bytes()
        before = snapshot(self.ctx.home, links=True)
        window, content, backend = self.window()
        self.begin(window, content)
        self.assertEqual(snapshot(self.ctx.home, links=True), before)
        self.inspect(window, backend)
        self.assertEqual(snapshot(self.ctx.home, links=True), before)
        self.assertEqual(self.js("editor.inspection.before.value"), ["A", "unavailable"])
        self.assertEqual(self.js("editor.inspection.visible[0].sourceIds"), self.fixture.ids)
        self.screenshots(window, content, "real-inspection")
        self.click(window, "runtimeName-demo")
        token = self.preview_profile(window, content, backend)
        self.assertEqual(self.js("workspace.preview.runtimeProfile.after.value"), ["demo", "A", "unavailable"])
        self.assertEqual(self.fixture.saved(), ["A", "unavailable"])
        self.screenshots(window, content, "real-whole-profile-preview", scroll="previewScroll")
        self.js("workspace.returnFromPreview()")
        self.wait(lambda: not backend.busy)
        _, errors = self.request(backend, {"action": "apply", "token": token})
        self.assertTrue(errors)
        self.assertEqual(self.fixture.saved(), ["A", "unavailable"])
        # A refusal keeps the draft but never reuses the canceled token.
        token = self.preview_profile(window, content, backend)
        self.apply(window, content, backend)
        self.assertEqual(self.fixture.saved(), ["demo", "A", "unavailable"])
        self.assertEqual(snapshot(self.fixture.source, links=True), original)
        self.assertEqual((self.ctx.state / "state.json").read_bytes(), catalog_bytes)
        self.assertIn("saved-default", content.property("message"))
        self.assertIn("unknown", content.property("message"))
        _, errors = self.request(backend, {"action": "apply", "token": token})
        self.assertTrue(errors)
        self.assertEqual(json.loads((self.ctx.state / "transaction.json").read_text())["changes"], [])

    def test_real_null_empty_and_exact_model_saved_fields(self):
        window, content, backend = self.window()
        for selection, expected in (("none", []), ("inherit", None)):
            self.fixture.write(self.fixture.store, defaults())
            self.begin(window, content); self.inspect(window, backend)
            self.js("editor.selection=" + json.dumps(selection))
            self.assertFalse(self.item(window, "previewRuntimeProfile").property("enabled"))
            self.click(window, "removeUnavailableRuntimeNames")
            self.preview_profile(window, content, backend)
            self.assertEqual(self.js("workspace.preview.runtimeProfile.removedNames"), ["A", "unavailable"])
            self.apply(window, content, backend)
            self.assertEqual(self.fixture.saved(), expected)
        self.fixture.write(self.fixture.store, defaults())
        self.begin(window, content)
        self.js("editor.scope='model'; editor.provider='p'; editor.modelId='gui-exact'")
        self.assertFalse(self.js("editor.inspected"))
        self.inspect(window, backend)
        self.assertFalse(self.js("editor.inspection.before.profile_present"))
        self.assertEqual(self.js("editor.inspection.global.value"), ["A", "unavailable"])
        self.assertEqual(self.js("editor.inspection.modelOverrides.map(item => item.modelId)"), ["one", "two"])
        self.js("editor.selection='none'")
        self.preview_profile(window, content, backend)
        self.assertEqual(self.js("workspace.preview.runtimeProfile.profile"), {"scope": "model", "provider": "p", "modelId": "gui-exact"})
        self.screenshots(window, content, "real-exact-model-preview", scroll="previewScroll")
        self.apply(window, content, backend)
        raw = json.loads(self.fixture.store.read_text())
        self.assertEqual(raw["resourceDefaults"]["modelProfiles"][-1]["skills"]["enabledSkills"], [])
        self.assertEqual(self.fixture.saved(), ["A", "unavailable"])

    def test_real_shared_consumers_need_explicit_selection_and_webui_stays_blocked(self):
        self.fixture.install("omp")
        config = self.ctx.home / ".omp/agent/config.yml"
        config.parent.mkdir(parents=True)
        config.write_text("extensions:\n  - " + str(self.fixture.extension / "omp.ts") + "\n")
        window, content, backend = self.window()
        self.begin(window, content)
        self.click(window, "inspectRuntimeProfile")
        self.wait(lambda: not backend.busy)
        self.assertFalse(self.js("editor.inspected"))
        self.assertIn("shared-store consumers", " ".join(self.js("editor.refusalReasons")))
        self.assertFalse(content.property("token"))
        self.click(window, "runtimeConsumer-omp")
        self.assertFalse(self.js("editor.inspected"))
        self.inspect(window, backend)
        self.assertEqual(set(self.js("editor.inspection.consumers.map(item=>item.environmentId)")), {"pi", "omp"})
        self.assertTrue(self.js("editor.inspection.consumers.every(item=>item.selected)"))
        self.assertFalse(self.item(window, "runtimeName-demo").property("enabled"))
        self.assertTrue(self.js("editor.inspection.visible[0].reasons.length > 0"))
        self.screenshots(window, content, "real-shared-consumers", "runtimeSelection")
        self.js("editor.selection='none'")
        self.click(window, "removeUnavailableRuntimeNames")
        self.click(window, "confirmWholeRuntimeProfile")
        self.assertFalse(self.item(window, "previewRuntimeProfile").property("enabled"))
        self.click(window, "confirmRuntimeSharedImpact")
        self.click(window, "previewRuntimeProfile")
        self.wait(lambda: not backend.busy)
        self.assertTrue(content.property("canApprovePreview"), content.property("message"))
        self.assertEqual(set(self.js("workspace.preview.runtimeProfile.environmentIds")), {"pi", "omp"})
        self.apply(window, content, backend)
        self.assertEqual(self.fixture.saved(), [])
        self.fixture.write(self.ctx.home / ".npm-global/lib/node_modules/@firstpick/pi-package-webui/package.json",
            {"name": "@firstpick/pi-package-webui", "version": "1"})
        content.refresh(False)
        self.wait(lambda: not backend.busy)
        self.begin(window, content)
        self.click(window, "runtimeConsumer-omp")
        self.click(window, "runtimeConsumer-pi-webui")
        before = snapshot(self.ctx.home, links=True)
        self.click(window, "inspectRuntimeProfile")
        self.wait(lambda: not backend.busy)
        self.assertFalse(self.js("editor.inspected"))
        self.assertFalse(content.property("token"))
        self.assertIn("WebUI", " ".join(self.js("editor.refusalReasons")))
        self.assertEqual(snapshot(self.ctx.home, links=True), before)
        self.screenshots(window, content, "real-webui-blocked")

    def test_real_native_ignore_files_refuse_without_readopting_hidden_skills(self):
        window, content, backend = self.window()
        for name in (".gitignore", ".ignore", ".fdignore"):
            with self.subTest(name=name):
                ignore = self.fixture.source / name
                ignore.write_text("SKILL.md\n")
                try:
                    self.begin(window, content)
                    before = snapshot(self.ctx.home, links=True)
                    self.click(window, "inspectRuntimeProfile")
                    self.wait(lambda: not backend.busy)
                    self.assertFalse(self.js("editor.inspected"))
                    self.assertFalse(content.property("token"))
                    self.assertTrue(self.js("editor.refusalReasons.length > 0"))
                    self.assertEqual(snapshot(self.ctx.home, links=True), before)
                finally:
                    ignore.unlink()
                content.cancelDialog()

    def test_real_same_name_mapping_and_unsupported_mode_remain_blocked(self):
        other = self.fixture.skill(self.ctx.home / ".agents/skills/demo")
        self.fixture.register([other])
        source_ids = set(catalog.load(self.ctx)["sources"])
        window, content, backend = self.window()
        self.begin(window, content); self.inspect(window, backend)
        self.assertEqual(set(self.js("editor.inspection.visible[0].sourceIds")), source_ids)
        self.assertFalse(self.item(window, "runtimeName-demo").property("enabled"))
        self.assertIn("ambiguous", " ".join(self.js("editor.inspection.visible[0].reasons")))
        before = snapshot(self.ctx.home, links=True)
        self.js("editor.toggleName('demo')")
        self.assertNotIn("demo", self.js("editor.names"))
        self.screenshots(window, content, "real-ambiguous-mapping", "runtimeName-demo")
        self.assertEqual(snapshot(self.ctx.home, links=True), before)
        content.cancelDialog()
        data = catalog.load(self.ctx)
        data["instances"]["pi"]["mode"] = "rpc"
        self.fixture.write(self.ctx.state / "state.json", data)
        content.refresh(False)
        self.wait(lambda: not backend.busy)
        self.begin(window, content)
        self.click(window, "inspectRuntimeProfile")
        self.wait(lambda: not backend.busy)
        self.assertFalse(self.js("editor.inspected"))
        self.assertTrue(self.js("editor.refusalReasons.length > 0"))
        self.assertFalse(content.property("token"))
        self.assertEqual(self.fixture.saved(), ["A", "unavailable"])

    def test_real_approved_preview_refuses_source_helper_and_configuration_drift(self):
        window, content, backend = self.window()
        for path in (self.fixture.source / "SKILL.md", self.fixture.utility / "src/resource-management.mjs", self.fixture.settings):
            with self.subTest(path=path):
                self.begin(window, content); self.inspect(window, backend)
                self.click(window, "runtimeName-demo")
                token = self.preview_profile(window, content, backend)
                original = path.read_bytes()
                path.write_bytes(original + b"\n")
                try:
                    self.click(window, "applyChanges")
                    self.wait(lambda: not backend.busy)
                    self.assertTrue(content.property("messageError"))
                    self.assertFalse(content.property("token"))
                    self.assertEqual(self.fixture.saved(), ["A", "unavailable"])
                    self.assertFalse(storage.recovery_status(self.ctx)["writes_blocked"])
                    _, errors = self.request(backend, {"action": "apply", "token": token})
                    self.assertTrue(errors)
                finally:
                    path.write_bytes(original)
                content.cancelDialog()

    def test_real_zero_file_recovery_without_original_client_extension_or_source(self):
        self.lost_save()
        shutil.rmtree(self.fixture.extension)
        shutil.rmtree(self.fixture.source)
        (self.ctx.home / "bin/pi").unlink()
        window, content, backend = self.window()
        self.assertFalse(content.property("canWrite"))
        self.assertFalse((self.ctx.home / "bin/pi").exists())
        self.assertTrue(self.js("workspace.runtimeProfiles.recovery.available"))
        self.assertFalse(self.item(window, "previewRecovery").property("enabled"))
        self.begin(window, content, recovering=True)
        self.js("workspace.changeRuntimeField('restore-before')")
        self.click(window, "previewRuntimeProfile")
        self.wait(lambda: not backend.busy)
        self.assertTrue(content.property("canApprovePreview"), content.property("message"))
        self.assertEqual(self.js("workspace.preview.changes"), [])
        self.assertTrue(self.js("workspace.runtimeRecovery.compensationRequired"))
        self.assertFalse(self.item(window, "nativePreviewReview").isVisible())
        self.screenshots(window, content, "real-zero-file-recovery", scroll="previewScroll")
        evidence = Path(self.js("workspace.runtimeRecovery.evidencePath"))
        self.assertFalse(evidence.exists())
        self.apply(window, content, backend)
        self.assertTrue(evidence.is_file())
        self.assertEqual(self.fixture.saved(), ["A", "unavailable"])
        self.assertFalse(storage.recovery_status(self.ctx)["writes_blocked"])
        self.assertIn("unknown", content.property("message"))

    def test_real_conflict_preservation_interrupted_recovery_and_fresh_resume(self):
        conflict = self.ctx.home / ".cursor/skills/recovery-note"
        conflict.parent.mkdir(parents=True)
        plan = storage.Plan(self.ctx, title="Disposable mixed recovery boundary")
        plan.add(conflict, file_node(b"after\n"), "record disposable recovery file")
        bridge = RuntimeBridge(NODE, self.fixture.utility)
        mutation = bridge.prepare(self.fixture.store, Profile("global"), ["demo", "A", "unavailable"], allow_name_removal=True)
        operation = tx.prepare(plan, mutation)
        real_persist = tx._persist
        class Crash(BaseException):
            pass
        def crash_after_save(plan, record):
            real_persist(plan, record)
            if record["progress"]["external"] == "saved":
                raise Crash()
        with patch.object(tx, "_persist", side_effect=crash_after_save), self.assertRaises(Crash):
            tx.apply(operation, bridge)
        conflict.unlink(); conflict.write_bytes(b"external replacement must survive\n")
        external = snapshot(conflict)
        marker = self.fixture.root / "recovery-interrupted-once"
        code = ("import os; from pathlib import Path; from omarchy_skills import runtime_transactions as tx; "
            "from omarchy_skills.gui import Bridge,serve; original=tx._persist; marker=Path(" + repr(str(marker)) + ")\n"
            "def persist(plan,record):\n original(plan,record)\n if record['kind']=='runtime-reconciliation' and record['progress']['external']=='compensated' and not marker.exists():\n  marker.touch(); os._exit(98)\n"
            "tx._persist=persist\nb=Bridge(); serve(b); b.close()")
        command = [sys.executable, "-u", "-c", code]
        window, content, backend = self.window(command)
        self.begin(window, content, recovering=True)
        self.js("workspace.changeRuntimeField('restore-before')")
        self.click(window, "previewRuntimeProfile")
        self.wait(lambda: not backend.busy)
        self.assertFalse(content.property("canApprovePreview"))
        self.assertEqual(self.js("workspace.runtimeDispositions"), {})
        self.assertIn(str(conflict), self.js("workspace.runtimeRecovery.requiredDispositions"))
        self.click(window, "preserveRuntime-" + str(conflict))
        self.assertFalse(content.property("token"))
        self.click(window, "updateRuntimeRecoveryPreview")
        self.wait(lambda: not backend.busy)
        self.assertTrue(content.property("canApprovePreview"), content.property("message"))
        self.screenshots(window, content, "real-conflict-recovery", scroll="previewScroll")
        self.click(window, "applyChanges")
        self.wait(lambda: not backend.busy and backend._process.state() == QProcess.ProcessState.NotRunning)
        self.assertTrue(content.property("messageError"))
        self.assertTrue(marker.exists())
        self.assertTrue(storage.recovery_status(self.ctx)["writes_blocked"])
        self.assertEqual(self.fixture.saved(), ["A", "unavailable"])
        self.assertEqual(snapshot(conflict), external)
        backend.shutdown()
        window.setProperty("readyToClose", True)
        window.close()
        window, content, backend = self.window(command)
        self.begin(window, content, recovering=True)
        self.assertEqual(self.js("workspace.runtimeDispositions"), {str(conflict): "preserve-external"})
        self.assertFalse(content.property("token"))
        self.screenshots(window, content, "real-retained-choices", "runtimeRetainedPaths")
        self.js("workspace.changeRuntimeField('restore-before')")
        self.click(window, "previewRuntimeProfile")
        self.wait(lambda: not backend.busy)
        self.assertTrue(self.js("!!workspace.preview"), content.property("message"))
        self.assertEqual(self.js("workspace.runtimeRecovery.requiredDispositions"), [])
        self.assertFalse(self.item(window, "nativePreviewReview").isVisible())
        self.assertTrue(content.property("canApprovePreview"), content.property("message"))
        self.screenshots(window, content, "real-resumed-recovery", scroll="previewScroll")
        self.screenshots(window, content, "real-resumed-paths", "preserveRuntime-" + str(conflict), scroll="previewScroll")
        self.apply(window, content, backend)
        self.assertEqual(snapshot(conflict), external)
        self.assertFalse(storage.recovery_status(self.ctx)["writes_blocked"])
        self.assertEqual(json.loads((self.ctx.state / "transaction.json").read_text())["status"], "rolled-back")
