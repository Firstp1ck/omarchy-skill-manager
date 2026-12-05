"""Shared QML protocol/interaction tests with registry-derived UI fixtures.

These fixtures verify requests and presentation, not backend mutation safety.
Real Bridge integration checks remain in test_desktop.py and test_migration_ui.py.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("QT_QUICK_BACKEND", "software")
HAS_QT = importlib.util.find_spec("PySide6") is not None
if HAS_QT:
    from PySide6.QtCore import QObject, Property, QTimer, QUrl, Signal, Slot, Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuick import QQuickWindow
    from PySide6.QtTest import QTest
    from omarchy_skills.desktop import qml_directory

from omarchy_skills.common import Context
from omarchy_skills.environments import Client, InstanceSpec, Mode, detect


def inventory_fixture(home: Path, version=2):
    ctx = Context(home, home / ".config", home / ".local/share")
    registry = detect(ctx, instances=(
        InstanceSpec("codex-work", Client.CODEX, profile="work", mode=Mode.TUI),
        InstanceSpec("pi-work", Client.PI, profile="work", mode=Mode.TUI),
    ), environ={"PATH": str(home / "empty-bin")})
    skills = [{"id": str(home / f"original-{n}/SKILL.md"), "path": str(home / f"original-{n}/SKILL.md"),
               "name": "same-name", "description": f"Independent original {n}", "tools": [], "locations": [], "errors": []}
              for n in (1, 2)]
    library = [{"id": f"src_{n}", "source_id": f"src_{n}", "name": "same-name", "source": skill["path"],
                "description": skill["description"], "mode": "link", "source_kind": "directory", "legacy_copy": False,
                "integrity": "valid", "link_integrity": "valid", "warnings": [], "provenance": [skill["path"]],
                "owned_targets": [], "linked_targets": [], "link_issues": {}, "bindings": [],
                "runtime_status": "not verified", "exposure": "unverified"}
               for n, skill in enumerate(skills, 1)]
    if version == 1:
        library = library[:1]
        for row in library:
            row.pop("source_id", None)
            row.pop("id")
    return {"schemaVersion": version, "initializationRequired": version is None, "migrationRequired": version == 1,
            "readOnly": version != 2, "home": str(home), "project": "", "skills": skills, "library": library if version else [],
            "environments": registry.as_dict(), "environmentFingerprint": registry.fingerprint,
            "configuredLocal": [entry.spec.instance_id for entry in registry.configured_local],
            "policy_operations": [], "warnings": [], "bindings": [], "deployments": [],
            "recovery": {"status": "absent", "pending": False, "writes_blocked": False,
                         "write_block_reason": None, "conflicts": [], "paths": []}}


if HAS_QT:
    class FixtureBackend(QObject):
        completed = Signal("QVariantMap")
        failed = Signal(str)
        busyChanged = Signal()
        stopped = Signal()

        def __init__(self, inventory):
            super().__init__()
            self.inventory = copy.deepcopy(inventory)
            self.requests = []
            self.is_busy = False

        @Property(bool, notify=busyChanged)
        def busy(self):
            return self.is_busy

        @Slot(result=bool)
        def reset(self):
            return not self.busy

        @Slot(result=bool)
        def shutdown(self):
            return not self.busy

        @Slot("QVariantMap", result=bool)
        def send(self, request):
            if self.busy:
                return False
            self.requests.append(copy.deepcopy(request))
            if request["action"] == "list":
                self.is_busy = True
                self.busyChanged.emit()
                QTimer.singleShot(0, self.finish_list)
            return True

        def finish_list(self):
            self.is_busy = False
            self.busyChanged.emit()
            self.completed.emit(self.inventory)


@unittest.skipUnless(HAS_QT, "Install optional GUI dependencies for QML interaction checks")
class V2DesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="skill-manager-v2-ui-")
        cls.home = Path(cls.temp.name)
        runtime = cls.home / "run"
        runtime.mkdir(mode=0o700)
        cls.env = patch.dict(os.environ, {"HOME": str(cls.home), "XDG_CONFIG_HOME": str(cls.home / ".config"),
            "XDG_DATA_HOME": str(cls.home / ".local/share"), "XDG_CACHE_HOME": str(cls.home / ".cache"),
            "XDG_RUNTIME_DIR": str(runtime), "QML_DISABLE_DISK_CACHE": "1"})
        cls.env.start()
        cls.app = QGuiApplication.instance() or QGuiApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    @classmethod
    def tearDownClass(cls):
        cls.app.processEvents()
        cls.env.stop()
        cls.temp.cleanup()

    def setUp(self):
        self.engines = []
        self.backends = []
        self.diagnostics = []

    def wait(self, predicate):
        end = time.monotonic() + 3
        while not predicate() and time.monotonic() < end:
            QTest.qWait(10)
        self.assertTrue(predicate(), "Timed out waiting for fixture QML")

    def window(self, version=2, inventory=None):
        backend = FixtureBackend(inventory or inventory_fixture(self.home, version))
        self.backends.append(backend)
        engine = QQmlApplicationEngine()
        engine.warnings.connect(lambda warnings: self.diagnostics.extend(item.toString() for item in warnings))
        self.engines.append(engine)
        engine.setInitialProperties({"backend": backend, "demo": True})
        engine.load(QUrl.fromLocalFile(str(qml_directory() / "Desktop.qml")))
        self.assertTrue(engine.rootObjects(), self.diagnostics)
        window = engine.rootObjects()[0]
        content = window.findChild(QObject, "skillContent")
        engine.globalObject().setProperty("workspace", engine.newQObject(content))
        self.wait(lambda: not backend.busy and json.loads(content.captureState(""))["skills"] == 2)
        QTest.qWait(30)
        return window, content, backend

    def js(self, expression):
        value = self.engines[-1].evaluate(expression)
        self.assertFalse(value.isError(), value.toString())
        return value.toVariant()

    def click(self, window, name):
        def visual(item):
            if item.objectName() == name:
                return item
            for child in item.childItems():
                result = visual(child)
                if result is not None:
                    return result
            return None
        item = visual(window.contentItem())
        self.assertIsNotNone(item, name)
        self.assertTrue(item.property("enabled"), name)
        QTest.qWait(10)
        item.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_Space)
        QTest.qWait(15)

    def tearDown(self):
        for engine in self.engines:
            for window in engine.rootObjects():
                window.setProperty("readyToClose", True)
                window.close()
            engine.deleteLater()
        self.app.processEvents()
        self.assertFalse(self.diagnostics, "\n".join(self.diagnostics))

    def test_fresh_and_v1_start_read_only_until_explicit_setup_preview(self):
        for version, operation in ((None, "initialize"), (1, "migrate")):
            with self.subTest(version=version):
                window, content, backend = self.window(version)
                self.assertEqual([request["action"] for request in backend.requests], ["list"])
                self.assertFalse(content.property("canWrite"))
                content.beginShare(True, "attach")
                self.assertEqual(content.property("dialog"), "")
                self.assertIn("before", content.property("writeBlockReason"))
                self.click(window, "setupCatalog")
                self.assertEqual(backend.requests[-1], {"action": "preview", "operation": operation, "project": ""})
                self.assertFalse(any(request["action"] == "apply" for request in backend.requests))
                backend.completed.emit({"preview": {"title": operation, "changes": [{"action": "write", "path": str(self.home / "catalog.json"), "reason": operation}], "warnings": []}, "token": "exact-setup-token"})
                self.click(window, "applyChanges")
                self.assertEqual(backend.requests[-1], {"action": "apply", "token": "exact-setup-token", "project": ""})
                self.assertEqual(content.property("token"), "")

    def test_cancel_preview_discards_exact_token_and_failure_keeps_input(self):
        window, content, backend = self.window()
        content.beginShare(True, "attach")
        content.setProperty("importPath", str(self.home / "original-1/SKILL.md"))
        content.toggleEnvironment("codex-work")
        self.click(window, "previewSharing")
        backend.completed.emit({"preview": {"title": "Register", "changes": [{"action": "link", "path": "/fixture/destination", "reason": "requested"}], "warnings": ["Shared roots"]}, "token": "cancel-me"})
        QTest.keyClick(window, Qt.Key.Key_Escape)
        self.assertEqual(backend.requests[-1]["action"], "cancel")
        self.assertEqual(content.property("token"), "")
        self.assertFalse(any(request["action"] == "apply" for request in backend.requests))
        content.beginShare(True, "attach")
        content.toggleEnvironment("codex-work")
        content.submitShare()
        backend.failed.emit("Destination conflict: /fixture/destination")
        self.assertEqual(content.property("importPath"), str(self.home / "original-1/SKILL.md"))
        self.assertEqual(content.property("dialog"), "import")
        self.assertTrue(content.property("messageError"))

    def test_registry_selection_subset_and_all_preserve_unsupported_entries(self):
        window, content, backend = self.window()
        content.beginShare(True, "attach")
        content.setProperty("importPath", str(self.home / "original-1/SKILL.md"))
        self.click(window, "environment-codex-work")
        content.toggleEnvironment("chatgpt-account")
        self.click(window, "previewSharing")
        self.assertEqual(backend.requests[-1], {"action": "preview", "operation": "register", "project": "",
            "paths": [str(self.home / "original-1/SKILL.md")], "environmentIds": ["codex-work", "chatgpt-account"]})
        content.cancelDialog()
        content.beginShare(True, "attach")
        self.click(window, "allConfiguredLocal")
        content.submitShare()
        self.assertEqual(backend.requests[-1]["environmentIds"], backend.inventory["configuredLocal"])
        self.assertEqual(backend.inventory["configuredLocal"], ["codex-work", "pi-work"])

    def test_catalog_only_registration_omits_environment_ids(self):
        window, content, backend = self.window()
        content.beginShare(True, "attach")
        content.setProperty("importPath", str(self.home / "original-1/SKILL.md"))
        self.click(window, "catalogOnly")
        self.click(window, "previewSharing")
        self.assertEqual(backend.requests[-1], {"action": "preview", "operation": "register", "project": "", "paths": [str(self.home / "original-1/SKILL.md")]})

    def test_same_name_sources_remain_independent_for_all_catalog_actions(self):
        window, content, backend = self.window()
        content.navigate(1)
        QTest.qWait(20)
        self.click(window, "skillRow-src_2")
        self.assertEqual(json.loads(content.captureState(""))["selected"], 1)
        for operation in ("recheck", "forget"):
            content.libraryAction(operation, False)
            self.assertEqual(backend.requests[-1], {"action": "preview", "operation": operation, "project": "", "sourceIds": ["src_2"]})
        for operation in ("attach", "detach"):
            content.beginShare(False, operation)
            content.toggleEnvironment("pi-work")
            content.submitShare()
            self.assertEqual(backend.requests[-1], {"action": "preview", "operation": operation, "project": "", "sourceIds": ["src_2"], "environmentIds": ["pi-work"]})
        self.js("workspace.showDetails(workspace.rows[1])")
        self.assertEqual(content.property("dialog"), "details")
        self.assertIn("No recorded", self.js("workspace.bindingText(workspace.detailRow)"))

    def test_pending_null_and_false_still_block_normal_writes(self):
        for pending in (None, False, True):
            with self.subTest(pending=pending):
                inventory = inventory_fixture(self.home)
                inventory["recovery"].update(writes_blocked=True, pending=pending, status="invalid",
                    write_block_reason="Invalid journal; retain /fixture/journal.json",
                    conflicts=[{"path": "/fixture/journal.json", "code": "invalid-json", "message": "Journal cannot be parsed"}])
                window, content, backend = self.window(inventory=inventory)
                self.assertFalse(content.property("canWrite"))
                self.click(window, "inspectRecovery")
                self.assertEqual(content.property("tab"), 4)
                self.assertFalse(window.findChild(QObject, "previewRecovery").property("enabled"))
                self.js("workspace.requestPreview({operation:'forget',sourceIds:['src_1']})")
                self.assertEqual(len(backend.requests), 1)
                self.assertIn("/fixture/journal.json", content.property("message"))

    def test_strict_recovery_only_for_recoverable_pending_journal(self):
        inventory = inventory_fixture(self.home)
        inventory["recovery"].update(writes_blocked=True, pending=True, status="recoverable")
        window, content, backend = self.window(inventory=inventory)
        content.navigate(4)
        self.click(window, "previewRecovery")
        self.assertEqual(backend.requests[-1], {"action": "preview", "operation": "recover", "project": ""})

    def test_same_validated_instances_pass_to_list_and_preview(self):
        _, content, backend = self.window()
        self.js("workspace.instances = [{instance_id:'pi-work',client:'pi',profile:'work'}]")
        content.refresh(False)
        self.wait(lambda: not backend.busy)
        self.js("workspace.pick(workspace.rows[0], true)")
        content.registerSelected()
        self.assertEqual(backend.requests[-1]["instances"], backend.requests[-2]["instances"])
        self.assertEqual(backend.requests[-1]["paths"], [backend.inventory["skills"][0]["path"]])

    def test_v1_and_v2_legacy_cleanup_and_whole_restore_use_dedicated_routes(self):
        for version in (1, 2):
            with self.subTest(version=version):
                inventory = inventory_fixture(self.home, version)
                for row in inventory["library"]:
                    row["mode"] = "copy"
                    row["legacy_copy"] = True
                inventory["policy_operations"] = [{"id": "legacy-op", "tool": "codex", "names": ["same-name"]}]
                window, content, backend = self.window(inventory=inventory)
                content.navigate(1)
                self.js("workspace.pick(workspace.rows[0],true)")
                self.click(window, "cleanupLegacy")
                self.assertEqual(backend.requests[-1]["operation"], "legacy-remove" if version == 1 else "legacy-cleanup")
                self.assertEqual(backend.requests[-1]["names" if version == 1 else "sourceIds"], ["same-name"] if version == 1 else ["src_1"])
                content.navigate(4)
                window.findChild(QObject, "restoreOperation").setProperty("value", "legacy-op")
                self.click(window, "restoreLegacyOperation")
                self.assertEqual(backend.requests[-1]["operationId"], "legacy-op")
                self.assertEqual(backend.requests[-1]["operation"], "legacy-enable" if version == 1 else "legacy-restore")


if __name__ == "__main__":
    unittest.main()
