"""Offscreen desktop/transport checks; core-only installs need no Qt dependency."""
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

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("QT_QUICK_BACKEND", "software")
HAS_QT = importlib.util.find_spec("PySide6") is not None
if HAS_QT:
    from PySide6.QtCore import QObject, Qt, QUrl
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuick import QQuickWindow
    from PySide6.QtTest import QTest
    from omarchy_skills import desktop_transport as transport
    from omarchy_skills.desktop import qml_directory


@unittest.skipUnless(HAS_QT, "Install the optional GUI dependencies to run offscreen desktop checks")
class DesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory(prefix="skill-manager-ui-home-")
        home = Path(cls.home.name)
        runtime = home / "run"
        runtime.mkdir(mode=0o700)
        cls.environment = patch.dict(os.environ, {
            "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"),
            "XDG_DATA_HOME": str(home / ".local/share"), "XDG_CACHE_HOME": str(home / ".cache"),
            "XDG_RUNTIME_DIR": str(runtime), "QML_DISABLE_DISK_CACHE": "1",
        })
        cls.environment.start()
        cls.app = QGuiApplication.instance() or QGuiApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    @classmethod
    def tearDownClass(cls):
        cls.app.processEvents()
        cls.environment.stop()
        cls.home.cleanup()

    def setUp(self):
        self.workers = []
        self.engines = []

    def wait(self, predicate, timeout=5000):
        end = time.monotonic() + timeout / 1000
        while not predicate() and time.monotonic() < end:
            QTest.qWait(10)
        self.assertTrue(predicate(), "Timed out waiting for desktop state")

    def visual_item(self, item, name):
        if item.objectName() == name:
            return item
        for child in item.childItems():
            found = self.visual_item(child, name)
            if found is not None:
                return found
        return None

    def worker(self, code=None, **kwargs):
        command = [sys.executable, "-u", "-c", code] if code is not None else None
        backend = transport.DesktopBackend(demo=True, command=command, **kwargs)
        self.workers.append(backend)
        return backend

    def request(self, backend, value):
        results, errors = [], []
        backend.completed.connect(results.append)
        backend.failed.connect(errors.append)
        self.assertTrue(backend.send(value))
        self.wait(lambda: not backend.busy)
        backend.completed.disconnect(results.append)
        backend.failed.disconnect(errors.append)
        return results, errors

    def tearDown(self):
        for backend in self.workers:
            self.wait(lambda: not backend.busy)
            backend.shutdown()
            self.wait(lambda: backend._process.state() == transport.QProcess.ProcessState.NotRunning)
        for engine in self.engines:
            for window in engine.rootObjects():
                window.setProperty("readyToClose", True)
                window.close()
            engine.deleteLater()
        self.app.processEvents()

    def window(self):
        backend = self.worker()
        engine = QQmlApplicationEngine()
        self.engines.append(engine)
        engine.setInitialProperties({"backend": backend, "demo": True})
        engine.load(QUrl.fromLocalFile(str(qml_directory() / "Desktop.qml")))
        self.assertTrue(engine.rootObjects())
        window = engine.rootObjects()[0]
        self.assertEqual(window.title(), "SyncAgentSkills")
        content = window.findChild(QObject, "skillContent")
        self.wait(lambda: not backend.busy and json.loads(content.captureState(""))["skills"] == 5)
        return window, content, backend

    def initialize(self, backend):
        results, errors = self.request(backend, {"action": "preview", "operation": "initialize"})
        self.assertFalse(errors)
        results, errors = self.request(backend, {"action": "apply", "token": results[0]["token"]})
        self.assertFalse(errors)
        self.assertEqual(results[0]["applied"]["status"], "committed")

    def test_real_bridge_preview_cancel_apply_and_one_use_tokens(self):
        backend = self.worker()
        results, errors = self.request(backend, {"action": "list"})
        self.assertFalse(errors)
        source = results[0]["skills"][0]["path"]
        home = Path(results[0]["home"])
        content = Path(source).read_bytes()
        self.assertTrue(results[0]["initializationRequired"])
        self.initialize(backend)
        plan = {"action": "preview", "operation": "register", "paths": [source],
                "environmentIds": ["codex"], "instances": [{"instance_id": "codex", "client": "codex"}]}
        results, errors = self.request(backend, plan)
        self.assertFalse(errors)
        token = results[0]["token"]
        target = home / ".agents/skills" / Path(source).parent.name
        self.assertFalse(target.exists())
        self.request(backend, {"action": "cancel"})
        _, errors = self.request(backend, {"action": "apply", "token": token})
        self.assertTrue(errors)
        self.assertFalse(target.exists())
        results, _ = self.request(backend, plan)
        token = results[0]["token"]
        results, errors = self.request(backend, {"action": "apply", "token": token})
        self.assertFalse(errors)
        self.assertEqual(results[0]["applied"]["status"], "committed")
        self.assertTrue(target.is_symlink())
        self.assertEqual((target / "SKILL.md").read_bytes(), content)
        _, errors = self.request(backend, {"action": "apply", "token": token})
        self.assertTrue(errors)

    def test_idle_reset_discards_preview_and_starts_a_fresh_bridge(self):
        backend = self.worker()
        results, _ = self.request(backend, {"action": "list"})
        old_home = Path(results[0]["home"])
        source = results[0]["skills"][0]["path"]
        self.initialize(backend)
        results, errors = self.request(backend, {"action": "preview", "operation": "register", "paths": [source]})
        self.assertFalse(errors)
        token = results[0]["token"]
        self.assertTrue(backend.reset())
        self.assertFalse(old_home.exists())
        _, errors = self.request(backend, {"action": "apply", "token": token})
        self.assertTrue(errors)
        results, _ = self.request(backend, {"action": "list"})
        self.assertNotEqual(results[0]["home"], str(old_home))

    def test_fragmented_response_stale_id_and_stderr(self):
        backend = self.worker('''import json,sys,time
r=json.loads(sys.stdin.readline())
sys.stderr.write('diagnostic\\n');sys.stderr.flush()
print(json.dumps({'id':r['id']+1,'result':{'wrong':True}}),flush=True)
s=json.dumps({'id':r['id'],'result':{'ok':True}})+'\\n'
for part in (s[:4],s[4:]):
 sys.stdout.write(part);sys.stdout.flush();time.sleep(.03)
sys.stdin.read()
''')
        results, errors = self.request(backend, {"action": "list"})
        self.assertEqual(results, [{"ok": True}])
        self.assertFalse(errors)

    def test_timeout_retains_busy_apply_and_refuses_shutdown_and_reset(self):
        backend = self.worker('''import json,sys,time
r=json.loads(sys.stdin.readline());time.sleep(.15)
print(json.dumps({'id':r['id'],'result':{'applied':{'status':'committed'}}}),flush=True)
sys.stdin.read()
''', timeout_ms=25)
        errors, results = [], []
        backend.failed.connect(errors.append)
        backend.completed.connect(results.append)
        self.assertTrue(backend.send({"action": "apply", "token": "sample"}))
        self.wait(lambda: bool(errors))
        self.assertTrue(backend.busy)
        self.assertFalse(backend.send({"action": "list"}))
        self.assertFalse(backend.shutdown())
        self.assertFalse(backend.reset())
        self.wait(lambda: not backend.busy)
        self.assertEqual(results[0]["applied"]["status"], "committed")

    def test_malformed_apply_response_waits_for_exit(self):
        backend = self.worker('''import sys,time
sys.stdin.readline();print('invalid json',flush=True);time.sleep(.15)
''')
        errors = []
        backend.failed.connect(errors.append)
        backend.send({"action": "apply", "token": "sample"})
        self.wait(lambda: bool(errors))
        self.assertTrue(backend.busy)
        self.assertFalse(backend.shutdown())
        self.wait(lambda: not backend.busy)
        self.assertTrue(any("recovery" in error for error in errors))

    def test_bounded_unterminated_stream(self):
        backend = self.worker('''import sys,time
sys.stdin.readline();sys.stdout.write('x'*8192);sys.stdout.flush();time.sleep(.1)
''')
        errors = []
        backend.failed.connect(errors.append)
        with patch.object(transport, "MAX_RESPONSE", 4096):
            backend.send({"action": "list"})
            self.wait(lambda: not backend.busy)
        self.assertTrue(any("size limit" in error for error in errors))
        self.assertLessEqual(len(backend._buffer), 4096)

    def test_unexpected_exit_releases_lock_with_recovery_message(self):
        backend = self.worker("import sys;sys.stdin.readline();sys.exit(3)")
        results, errors = self.request(backend, {"action": "apply", "token": "sample"})
        self.assertFalse(results)
        self.assertTrue(any("recovery" in error for error in errors))

    def test_start_failure_is_reported_and_request_limit_is_enforced(self):
        backend = self.worker()
        backend._process.setProgram("/does-not-exist/skill-manager-python")
        _, errors = self.request(backend, {"action": "list"})
        self.assertTrue(any("start" in error for error in errors))
        with patch.object(transport, "MAX_REQUEST", 32):
            self.assertFalse(backend.send({"action": "list", "sources": ["x" * 64]}))
        self.assertFalse(backend.busy)

    def test_window_search_keyboard_selection_details_cancel_and_resize(self):
        window, content, backend = self.window()
        search = window.findChild(QObject, "skillSearch")
        search.forceActiveFocus()

        for character in "debugging":
            QTest.keyClick(window, Qt.Key(ord(character.upper())))
        self.assertEqual(content.property("query"), "debugging")
        # Tab traverses to Select results, then the first row after selection.
        self.assertTrue(search.property("activeFocus"))
        content.selectAll()
        self.assertEqual(json.loads(content.captureState(""))["selected"], 1)
        QTest.keyClick(window, Qt.Key.Key_X)
        self.assertEqual(json.loads(content.captureState(""))["selected"], 0)
        self.assertEqual(window.findChild(QObject, "skillList").property("count"), 0)
        QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        QTest.keyClick(window, Qt.Key.Key_Backspace)
        self.assertEqual(window.findChild(QObject, "skillList").property("count"), 5)
        self.wait(lambda: self.visual_item(window.contentItem(), "skillRow-code-review") is not None)
        row = self.visual_item(window.contentItem(), "skillRow-code-review")
        self.assertIsNotNone(row)
        row.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_Space)
        self.assertEqual(json.loads(content.captureState(""))["selected"], 1)
        QTest.keyClick(window, Qt.Key.Key_Return)
        self.assertEqual(content.property("dialog"), "details")
        QTest.keyClick(window, Qt.Key.Key_Escape)
        self.assertEqual(content.property("dialog"), "")
        self.assertFalse(content.property("canWrite"))
        content.setupCatalog()
        self.wait(lambda: not backend.busy)
        self.assertGreater(json.loads(content.captureState(""))["previewChanges"], 0)
        content.approve()
        self.wait(lambda: not backend.busy and content.property("canWrite"))
        content.sampleView("targets")
        content.selectConfiguredLocal()
        content.submitShare()
        self.wait(lambda: not backend.busy)
        self.assertGreater(json.loads(content.captureState(""))["previewChanges"], 0)
        content.cancelDialog()
        self.wait(lambda: not backend.busy)
        self.assertIn("cancelled", content.property("message"))
        window.resize(760, 640)
        QTest.qWait(30)
        self.assertEqual((window.width(), window.height()), (760, 640))
        self.assertFalse(window.grabWindow().isNull())
        window.close()
        self.wait(lambda: not window.isVisible())

    def test_scope_dropdown_keyboard_and_selection(self):
        window, content, backend = self.window()
        content.sampleView("workspace")
        dropdown = window.findChild(QObject, "scopeMode")
        dropdown.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_Space)
        QTest.keyClick(window, Qt.Key.Key_Down)
        QTest.keyClick(window, Qt.Key.Key_Return)
        self.assertEqual(dropdown.property("value"), "project")
        QTest.keyClick(window, Qt.Key.Key_Up)
        self.assertEqual(dropdown.property("value"), "user")

    def test_busy_window_close_waits_for_response(self):
        window, content, backend = self.window()
        self.assertTrue(backend.send({"action": "list"}))
        window.close()
        self.assertTrue(window.isVisible())
        self.assertTrue(content.property("closing"))
        self.wait(lambda: not window.isVisible())
        self.assertFalse(backend.busy)


if __name__ == "__main__":
    unittest.main()
