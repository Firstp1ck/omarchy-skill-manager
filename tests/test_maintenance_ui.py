"""Maintenance through shared QML and the actual private QProcess bridge.

All filesystem effects use isolated homes. Optional screenshot output is retained
only when SKILL_MANAGER_MAINTENANCE_EVIDENCE names a contributor evidence folder.
"""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from omarchy_skills import catalog, maintenance, storage
from omarchy_skills.common import Context, SkillError, file_node, snapshot
from omarchy_skills.gui import Bridge

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("QT_QUICK_BACKEND", "software")
HAS_QT = importlib.util.find_spec("PySide6") is not None
if HAS_QT:
    from PySide6.QtCore import QObject, QPointF, QUrl, Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuick import QQuickWindow
    from PySide6.QtTest import QTest
    from omarchy_skills.desktop import qml_directory
    from omarchy_skills.desktop_transport import DesktopBackend, QProcess


class MaintenanceHome:
    def __init__(self, home):
        self.home = home
        home.mkdir()
        self.ctx = Context(home, home / ".config", home / ".local/share")
        self.bridge = Bridge(self.ctx)
        self.source = home / "original"
        self.source.mkdir()
        (self.source / "SKILL.md").write_bytes(b"---\nname: review\ndescription: Review changes.\n---\nOriginal instructions.\n")

    def apply(self, operation, **fields):
        preview = self.bridge.handle({"action": "preview", "operation": operation, **fields})
        return self.bridge.handle({"action": "apply", "token": preview["token"]})

    def journal(self, path, before, after, links=False):
        self.ctx.state.mkdir(parents=True, mode=0o700, exist_ok=True)
        storage._journal(self.ctx, {"version": 1, "state": str(self.ctx.state), "scope": "user",
            "status": "needs-recovery", "changes": [{"path": str(path), "before": before, "after": after,
                "links": links, "reason": "interrupted acceptance operation"}]})

    def conflicted(self):
        self.apply("initialize")
        self.apply("register", paths=[str(self.source)], environmentIds=["cursor"],
                   instances=[{"instance_id": "cursor", "client": "cursor"}])
        path = self.home / ".cursor/skills/review"
        before = snapshot(path, links=True)
        self.journal(path, before, None, True)
        path.unlink()
        path.write_bytes(b"External replacement: keep these exact bytes.\n")
        path.chmod(0o640)
        return path


class MaintenanceUIBridgeTests(unittest.TestCase):
    def test_unready_and_stale_choices_consume_tokens_without_writes(self):
        with tempfile.TemporaryDirectory(prefix="maintenance-ui-bridge-") as folder:
            fixture = MaintenanceHome(Path(folder) / "home")
            self.addCleanup(fixture.bridge.close)
            path = fixture.conflicted()
            before = snapshot(fixture.home, links=True)
            response = fixture.bridge.handle({"action": "preview", "operation": "reconcile"})
            self.assertFalse(response["preview"]["ready"])
            self.assertEqual(response["preview"]["requiredDispositions"], [str(path)])
            self.assertEqual(snapshot(fixture.home, links=True), before)
            with self.assertRaisesRegex(SkillError, "every recovery conflict"):
                fixture.bridge.handle({"action": "apply", "token": response["token"]})
            with self.assertRaisesRegex(SkillError, "no longer valid"):
                fixture.bridge.handle({"action": "apply", "token": response["token"]})
            response = fixture.bridge.handle({"action": "preview", "operation": "reconcile",
                "dispositions": {str(path): "preserve-external"}})
            self.assertTrue(response["preview"]["ready"])
            path.write_bytes(b"A newer external replacement.\n")
            changed = snapshot(fixture.home, links=True)
            with self.assertRaisesRegex(SkillError, "changed since preview"):
                fixture.bridge.handle({"action": "apply", "token": response["token"]})
            self.assertEqual(snapshot(fixture.home, links=True), changed)
            with self.assertRaisesRegex(SkillError, "no longer valid"):
                fixture.bridge.handle({"action": "apply", "token": response["token"]})
            self.assertTrue(catalog.load(fixture.ctx)["deployments"])


@unittest.skipUnless(HAS_QT, "Install optional GUI dependencies for maintenance UI checks")
class MaintenanceUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="maintenance-ui-")
        self.addCleanup(self.temp.cleanup)
        self.fixture = MaintenanceHome(Path(self.temp.name) / "home")
        self.addCleanup(self.fixture.bridge.close)
        self.ctx = self.fixture.ctx
        runtime = Path(self.temp.name) / "run"
        runtime.mkdir(mode=0o700)
        self.environment = patch.dict(os.environ, {"HOME": str(self.ctx.home),
            "XDG_CONFIG_HOME": str(self.ctx.config), "XDG_DATA_HOME": str(self.ctx.data),
            "XDG_CACHE_HOME": str(self.ctx.home / ".cache"), "XDG_RUNTIME_DIR": str(runtime),
            "QML_DISABLE_DISK_CACHE": "1"})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.backends = []
        self.engines = []
        self.diagnostics = []

    def wait(self, predicate):
        end = time.monotonic() + 5
        while not predicate() and time.monotonic() < end:
            QTest.qWait(10)
        self.assertTrue(predicate(), "Timed out waiting for real maintenance bridge")

    def window(self):
        code = ("import sys; from pathlib import Path; from omarchy_skills.common import Context; "
                "from omarchy_skills.gui import Bridge, serve; h=Path(sys.argv[1]); "
                "b=Bridge(Context(h,h/'.config',h/'.local/share')); serve(b); b.close()")
        backend = DesktopBackend(command=[sys.executable, "-u", "-c", code, str(self.ctx.home)])
        environment = backend._process.processEnvironment()
        environment.insert("PATH", str(self.ctx.home / "empty-bin"))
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
        self.wait(lambda: not backend.busy and content.property("protocolReady"))
        QTest.qWait(20)
        return window, content, backend

    def js(self, expression):
        result = self.engines[-1].evaluate(expression)
        self.assertFalse(result.isError(), result.toString())
        return result.toVariant()

    def item(self, window, name):
        def visit(item):
            if item.objectName() == name:
                return item
            for child in item.childItems():
                found = visit(child)
                if found is not None:
                    return found
            return None
        found = visit(window.contentItem())
        self.assertIsNotNone(found, name)
        return found

    def click(self, window, name):
        item = self.item(window, name)
        self.assertTrue(item.isVisible(), name)
        self.assertTrue(item.property("enabled"), name)
        item.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_Space)
        QTest.qWait(15)

    def preview(self, window, content, backend, name):
        self.click(window, name)
        self.wait(lambda: not backend.busy and bool(content.property("token")))
        QTest.qWait(20)

    def apply(self, window, content, backend):
        self.click(window, "applyChanges")
        self.wait(lambda: not backend.busy and not content.property("token") and not self.js("!!workspace.preview"))
        self.assertFalse(content.property("messageError"), content.property("message"))

    def request(self, backend, request):
        results, errors = [], []
        backend.completed.connect(results.append)
        backend.failed.connect(errors.append)
        self.assertTrue(backend.send(request))
        self.wait(lambda: not backend.busy)
        backend.completed.disconnect(results.append)
        backend.failed.disconnect(errors.append)
        return results, errors

    def screenshots(self, window, content, state, scroll_to=None):
        destination = os.environ.get("SKILL_MANAGER_MAINTENANCE_EVIDENCE")
        if not destination:
            return
        folder = Path(destination)
        folder.mkdir(parents=True, exist_ok=True)
        theme = content.property("theme")
        for light in (False, True):
            theme.setProperty("light", light)
            for width, height in ((1120, 760), (760, 640)):
                window.setWidth(width)
                window.setHeight(height)
                QTest.qWait(60)
                if scroll_to:
                    target = self.item(window, scroll_to)
                    flick = self.item(window, "recoveryScroll").property("contentItem")
                    y = target.mapToItem(flick.property("contentItem"), QPointF(0, 0)).y()
                    flick.setProperty("contentY", max(0, min(y - 150, flick.property("contentHeight") - flick.height())))
                    QTest.qWait(20)
                image = window.grabWindow()
                self.assertFalse(image.isNull())
                self.assertTrue(image.save(str(folder / f"{state}-{'light' if light else 'dark'}-{width}x{height}.png")))
        window.setWidth(1120)
        window.setHeight(760)
        theme.setProperty("light", False)
        QTest.qWait(20)

    def tearDown(self):
        for backend in self.backends:
            self.wait(lambda: not backend.busy)
            backend.shutdown()
            self.wait(lambda: backend._process.state() == QProcess.ProcessState.NotRunning)
        for engine in self.engines:
            for window in engine.rootObjects():
                window.setProperty("readyToClose", True)
                window.close()
            engine.deleteLater()
        self.app.processEvents()
        self.assertFalse(self.diagnostics, "\n".join(self.diagnostics))

    def test_explicit_choice_requires_new_preview_then_preserves_bytes_and_releases_ownership(self):
        path = self.fixture.conflicted()
        original = snapshot(self.fixture.source)
        external = snapshot(path)
        window, content, backend = self.window()
        self.assertFalse(content.property("canWrite"))
        self.click(window, "inspectRecovery")
        self.assertFalse(self.item(window, "previewRecovery").property("enabled"))
        self.screenshots(window, content, "recovery")
        self.preview(window, content, backend, "reviewRecoveryConflicts")
        old_token = content.property("token")
        self.assertFalse(self.item(window, "applyChanges").property("enabled"))
        self.assertFalse(self.item(window, "updateRecoveryPreview").property("enabled"))
        choice = self.item(window, "preserveRecovery-" + str(path))
        self.assertFalse(choice.property("primary"))
        self.screenshots(window, content, "review-unready")
        # Tab navigation reaches the real checkbox without requiring a pointer.
        found = False
        for _ in range(12):
            QTest.keyClick(window, Qt.Key.Key_Tab)
            if choice.hasActiveFocus():
                found = True
                break
        self.assertTrue(found, "Preservation must be reachable by Tab")
        QTest.keyClick(window, Qt.Key.Key_Space)
        self.assertTrue(choice.property("primary"))
        content.approve()
        self.assertEqual(content.property("token"), old_token)
        self.assertFalse(self.item(window, "applyChanges").property("enabled"))
        self.assertEqual(snapshot(path), external)
        self.preview(window, content, backend, "updateRecoveryPreview")
        self.assertNotEqual(content.property("token"), old_token)
        self.assertTrue(self.js("workspace.preview.ready"))
        self.assertEqual(self.js("workspace.preview.ownershipCorrections[0].path"), str(path))
        evidence = Path(self.js("workspace.preview.evidencePath"))
        self.assertFalse(evidence.exists())
        self.screenshots(window, content, "review-ready")
        self.apply(window, content, backend)
        self.assertEqual(snapshot(path), external)
        self.assertEqual(snapshot(self.fixture.source), original)
        self.assertFalse(catalog.load(self.ctx)["deployments"])
        self.assertTrue(evidence.is_file())
        self.assertEqual(evidence.stat().st_mode & 0o777, 0o600)
        self.assertTrue(content.property("canWrite"))
        self.assertIn("reconciled", content.property("message"))
        self.screenshots(window, content, "recovered")

    def test_cancel_has_zero_writes_and_returns_focus_to_recovery_opener(self):
        path = self.fixture.conflicted()
        window, content, backend = self.window()
        content.navigate(4)
        before = snapshot(self.ctx.home, links=True)
        self.preview(window, content, backend, "reviewRecoveryConflicts")
        self.click(window, "preserveRecovery-" + str(path))
        self.preview(window, content, backend, "updateRecoveryPreview")
        token = content.property("token")
        QTest.keyClick(window, Qt.Key.Key_Escape)
        self.wait(lambda: not backend.busy)
        self.assertFalse(self.js("!!workspace.preview"))
        self.assertEqual(snapshot(self.ctx.home, links=True), before)
        self.wait(lambda: self.item(window, "reviewRecoveryConflicts").hasActiveFocus())
        _, errors = self.request(backend, {"action": "apply", "token": token})
        self.assertIn("no longer valid", errors[0])
        self.assertEqual(snapshot(self.ctx.home, links=True), before)

    def test_missing_choice_and_stale_preview_cannot_apply_in_qprocess(self):
        path = self.fixture.conflicted()
        window, content, backend = self.window()
        content.navigate(4)
        before = snapshot(self.ctx.home, links=True)
        self.preview(window, content, backend, "reviewRecoveryConflicts")
        token = content.property("token")
        content.approve()
        self.assertEqual(content.property("token"), token)
        _, errors = self.request(backend, {"action": "apply", "token": token})
        self.assertIn("every recovery conflict", errors[0])
        self.assertEqual(snapshot(self.ctx.home, links=True), before)
        self.preview(window, content, backend, "reviewRecoveryConflicts")
        self.click(window, "preserveRecovery-" + str(path))
        self.preview(window, content, backend, "updateRecoveryPreview")
        token = content.property("token")
        path.write_bytes(b"Newer external bytes.\n")
        changed = snapshot(self.ctx.home, links=True)
        self.click(window, "applyChanges")
        self.wait(lambda: not backend.busy)
        self.assertTrue(content.property("messageError"))
        self.assertIn("changed since preview", content.property("message"))
        self.assertEqual(snapshot(self.ctx.home, links=True), changed)
        _, errors = self.request(backend, {"action": "apply", "token": token})
        self.assertIn("no longer valid", errors[0])

    def test_changing_ready_choices_requires_another_backend_preview(self):
        path = self.fixture.conflicted()
        window, content, backend = self.window()
        content.navigate(4)
        self.preview(window, content, backend, "reviewRecoveryConflicts")
        self.click(window, "preserveRecovery-" + str(path))
        self.preview(window, content, backend, "updateRecoveryPreview")
        self.assertTrue(self.item(window, "applyChanges").property("enabled"))
        self.click(window, "preserveRecovery-" + str(path))
        self.assertFalse(self.item(window, "applyChanges").property("enabled"))
        self.assertFalse(self.item(window, "updateRecoveryPreview").property("enabled"))
        self.click(window, "preserveRecovery-" + str(path))
        self.assertFalse(self.item(window, "applyChanges").property("enabled"))
        self.preview(window, content, backend, "updateRecoveryPreview")
        self.assertTrue(self.item(window, "applyChanges").property("enabled"))

    def test_each_conflict_needs_a_choice_and_keyboard_focus_scrolls_into_view(self):
        self.fixture.apply("initialize")
        paths = [self.ctx.home / ("external-" + str(n)) for n in range(8)]
        changes = []
        for path in paths:
            path.write_bytes(b"External bytes\n")
            changes.append({"path": str(path), "before": file_node(b"Before\n"),
                "after": file_node(b"After\n"), "reason": "interrupted operation", "links": False})
        storage._journal(self.ctx, {"version": 1, "state": str(self.ctx.state), "scope": "user",
            "status": "needs-recovery", "changes": changes})
        window, content, backend = self.window()
        window.setWidth(760)
        window.setHeight(640)
        content.navigate(4)
        self.preview(window, content, backend, "reviewRecoveryConflicts")
        first = self.item(window, "preserveRecovery-" + str(paths[0]))
        last = self.item(window, "preserveRecovery-" + str(paths[-1]))
        self.click(window, first.objectName())
        self.assertFalse(self.item(window, "updateRecoveryPreview").property("enabled"))
        token = content.property("token")
        content.reviewRecoveryChoices()
        self.assertEqual(content.property("token"), token)
        for _ in range(7):
            QTest.keyClick(window, Qt.Key.Key_Tab)
            QTest.keyClick(window, Qt.Key.Key_Space)
        QTest.qWait(20)
        self.assertTrue(last.hasActiveFocus(), window.activeFocusItem().objectName())
        y = last.mapToScene(QPointF(0, 0)).y()
        self.assertGreater(y, 100)
        self.assertLess(y + last.height(), window.height() - 85,
            "Tab-focused preservation must scroll above the fixed approval controls")
        self.assertTrue(self.item(window, "updateRecoveryPreview").property("enabled"))
        self.assertFalse(self.item(window, "applyChanges").property("enabled"))
        self.preview(window, content, backend, "updateRecoveryPreview")
        self.assertEqual(self.js("workspace.preview.preservedPaths"), [str(path) for path in paths])
        self.apply(window, content, backend)
        self.assertTrue(all(path.read_bytes() == b"External bytes\n" for path in paths))

    def test_zero_path_changes_still_finalize_reconciliation_evidence(self):
        self.fixture.apply("initialize")
        path = self.ctx.home / "restored"
        path.write_bytes(b"Already restored\n")
        self.fixture.journal(path, snapshot(path), file_node(b"Interrupted value\n"))
        window, content, backend = self.window()
        content.navigate(4)
        self.preview(window, content, backend, "reviewRecoveryConflicts")
        self.assertEqual(self.js("workspace.preview.changes.length"), 0)
        self.assertTrue(self.js("workspace.preview.ready"))
        self.assertTrue(self.item(window, "applyChanges").property("enabled"))
        evidence = Path(self.js("workspace.preview.evidencePath"))
        token = content.property("token")
        self.screenshots(window, content, "evidence-only")
        self.apply(window, content, backend)
        self.assertEqual(path.read_bytes(), b"Already restored\n")
        self.assertTrue(evidence.exists())
        self.assertFalse(storage.recovery_status(self.ctx)["writes_blocked"])
        _, errors = self.request(backend, {"action": "apply", "token": token})
        self.assertIn("no longer valid", errors[0])

    def test_ordinary_zero_change_preview_keeps_apply_disabled(self):
        self.fixture.apply("initialize")
        self.fixture.apply("register", paths=[str(self.fixture.source)])
        source_id = next(iter(catalog.load(self.ctx)["sources"]))
        window, content, backend = self.window()
        content.navigate(1)
        before = snapshot(self.ctx.home, links=True)
        self.js("workspace.requestPreview({operation:'recheck',sourceIds:[" + json.dumps(source_id) + "]})")
        self.wait(lambda: not backend.busy and bool(content.property("token")))
        self.assertEqual(self.js("workspace.preview.changes.length"), 0)
        token = content.property("token")
        self.assertFalse(self.item(window, "applyChanges").property("enabled"))
        content.approve()
        self.assertEqual(content.property("token"), token)
        self.assertEqual(snapshot(self.ctx.home, links=True), before)

    def test_interrupted_reconciliation_resumes_approved_preservation(self):
        path = self.fixture.conflicted()
        external = snapshot(path)
        plan = maintenance.reconcile(self.ctx, {str(path): "preserve-external"})
        real_journal = storage._journal
        def interrupted(ctx, record):
            if record["status"] == "rolled-back":
                raise OSError("injected finalization interruption")
            return real_journal(ctx, record)
        with patch.object(storage, "_journal", side_effect=interrupted):
            with self.assertRaises(OSError):
                storage.apply_reconciliation(plan)
        window, content, backend = self.window()
        content.navigate(4)
        self.assertEqual(self.item(window, "reviewRecoveryConflicts").property("text"), "Resume reconciliation…")
        self.assertFalse(self.item(window, "previewRecovery").property("enabled"))
        self.preview(window, content, backend, "reviewRecoveryConflicts")
        self.assertTrue(self.js("workspace.preview.resuming"))
        self.assertEqual(self.js("workspace.preview.preservedPaths"), [str(path)])
        self.assertEqual(self.js("workspace.preview.evidenceAction"), "reuse")
        self.screenshots(window, content, "resume")
        self.apply(window, content, backend)
        self.assertEqual(snapshot(path), external)
        self.assertFalse(storage.recovery_status(self.ctx)["writes_blocked"])

    def test_strict_recovery_uses_exact_preview_and_refuses_intervening_edit(self):
        self.fixture.apply("initialize")
        path = self.ctx.home / "recover-me"
        path.write_bytes(b"After\n")
        self.fixture.journal(path, file_node(b"Before\n"), snapshot(path))
        window, content, backend = self.window()
        content.navigate(4)
        self.preview(window, content, backend, "previewRecovery")
        self.assertEqual(self.item(window, "applyChanges").property("text"), "Apply strict recovery")
        self.screenshots(window, content, "strict-recovery")
        self.apply(window, content, backend)
        self.assertEqual(path.read_bytes(), b"Before\n")
        self.assertIn("Strict recovery completed", content.property("message"))
        self.fixture.journal(path, file_node(b"Before\n"), file_node(b"After\n"))
        path.write_bytes(b"Intervening edit\n")
        before = snapshot(self.ctx.home, links=True)
        self.js("workspace.requestPreview({operation:'recover'})")
        self.wait(lambda: not backend.busy)
        self.assertIn("Review recovery conflicts", content.property("message"))
        self.assertEqual(snapshot(self.ctx.home, links=True), before)

    def test_downgrade_confirmation_exact_catalog_restore_and_v1_gate(self):
        state = self.ctx.state / "state.json"
        state.parent.mkdir(mode=0o700, parents=True)
        baseline = b'{ "version": 1, "skills": {}, "policies": [] }\n'
        state.write_bytes(baseline)
        state.chmod(0o640)
        self.fixture.apply("migrate")
        self.fixture.apply("register", paths=[str(self.fixture.source)], environmentIds=["cursor"],
            instances=[{"instance_id": "cursor", "client": "cursor"}])
        source_before = snapshot(self.fixture.source)
        window, content, backend = self.window()
        content.navigate(4)
        self.preview(window, content, backend, "prepareDowngrade")
        self.assertEqual(self.js("workspace.preview.targetVersion"), "0.5.3")
        self.assertTrue(self.js("workspace.preview.changes.some(c => c.action === 'unlink')"))
        self.assertFalse(self.item(window, "applyChanges").property("enabled"))
        before_confirmation = snapshot(state)
        content.approve()
        self.assertEqual(snapshot(state), before_confirmation)
        self.screenshots(window, content, "downgrade-unconfirmed")
        self.click(window, "confirmDowngrade")
        self.screenshots(window, content, "downgrade-confirmed")
        self.apply(window, content, backend)
        self.assertEqual(state.read_bytes(), baseline)
        self.assertEqual(state.stat().st_mode & 0o777, 0o640)
        self.assertEqual(snapshot(self.fixture.source), source_before)
        self.assertFalse((self.ctx.home / ".cursor/skills/review").exists())
        self.assertTrue(self.js("workspace.inventoryData.migrationRequired"))
        self.assertFalse(content.property("canWrite"))
        self.assertEqual(self.item(window, "setupCatalog").property("text"), "Preview migration…")
        self.assertIn("Downgrade prepared", content.property("message"))
        self.screenshots(window, content, "downgraded-v1")

    def test_downgrade_disabled_reason_and_active_standalone_cleanup_refusal(self):
        self.fixture.apply("initialize")
        window, content, backend = self.window()
        content.navigate(4)
        self.assertFalse(self.item(window, "prepareDowngrade").property("enabled"))
        self.assertIn("No retained v1", self.js("workspace.downgrade.reason"))
        self.screenshots(window, content, "downgrade-disabled", "prepareDowngrade")
        # Build the independently documented released empty v1 catalog, then migrate.
        storage.replace(self.ctx.state / "state.json", file_node(b'{"version":1,"skills":{},"policies":[]}\n'))
        self.fixture.apply("migrate")
        standalone = self.ctx.home / "standalone/instructions.md"
        standalone.parent.mkdir()
        standalone.write_bytes(b"---\nname: standalone\ndescription: Standalone.\n---\nOriginal.\n")
        self.fixture.apply("register", paths=[str(standalone)], environmentIds=["cursor"],
            instances=[{"instance_id": "cursor", "client": "cursor"}])
        content.refresh(False)
        self.wait(lambda: not backend.busy)
        before = snapshot(self.ctx.home, links=True)
        self.click(window, "prepareDowngrade")
        self.wait(lambda: not backend.busy)
        self.assertTrue(content.property("messageError"))
        self.assertIn("Detach its managed bindings first", content.property("message"))
        self.assertFalse(content.property("token"))
        self.assertEqual(snapshot(self.ctx.home, links=True), before)

    def test_malformed_pending_catalog_stays_inspectable_without_initialize(self):
        state = self.ctx.state / "state.json"
        state.parent.mkdir(mode=0o700, parents=True)
        state.write_bytes(b"{broken catalog")
        self.fixture.journal(self.ctx.home / "interrupted", None, file_node(b"after"))
        window, content, backend = self.window()
        self.assertTrue(self.js("workspace.inventoryData.readOnly"))
        self.assertTrue(self.js("workspace.inventoryData.schemaVersion == null"))
        self.assertTrue(self.js("workspace.inventoryData.environments == null"))
        self.assertFalse(self.js("workspace.inventoryData.initializationRequired"))
        self.assertFalse(self.js("workspace.inventoryData.migrationRequired"))
        self.assertFalse(self.item(window, "setupCatalog").isVisible())
        self.click(window, "inspectRecovery")
        self.assertEqual(content.property("tab"), 4)
        self.assertFalse(content.property("canWrite"))
        self.assertFalse(self.item(window, "prepareDowngrade").property("enabled"))
        self.screenshots(window, content, "invalid-catalog")
