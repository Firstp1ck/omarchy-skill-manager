"""Native activation through shared QML and the real stdio/QProcess boundary.

Fixtures are disposable source/configuration homes and inert installed-package
metadata. Inspection uses a compiled --version-only fixture, never host clients.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

import test_maintenance_ui as ui
from omarchy_skills import catalog
from omarchy_skills.common import snapshot

if ui.HAS_QT:
    from PySide6.QtCore import QObject, QPointF, QUrl, Qt
    from PySide6.QtQml import QQmlApplicationEngine, QJSEngine
    from PySide6.QtTest import QTest
    from omarchy_skills.desktop import qml_directory
    from omarchy_skills.desktop_transport import DesktopBackend, QProcess


def blocked_details():
    return {"ready": False, "selection": "subset", "configuredLocalSnapshot": ["gemini", "cursor"],
        "cells": [{"sourceId": "src_" + "a" * 32, "environmentId": "gemini", "savedIntent": "off",
            "configured": False, "configuredState": "blocked", "runtimeVerification": "not verified",
            "freshness": "not-applied", "reasons": ["Another selected cell blocks this atomic batch."]}]}


@unittest.skipUnless(ui.HAS_QT, "Install optional GUI dependencies for native UI checks")
class NativeTransportTests(unittest.TestCase):
    setUpClass = classmethod(ui.MaintenanceUITests.setUpClass.__func__)
    wait = ui.MaintenanceUITests.wait
    request = ui.MaintenanceUITests.request

    def setUp(self):
        self.backends = []

    def tearDown(self):
        for backend in self.backends:
            self.wait(lambda: not backend.busy)
            backend.shutdown()
            self.wait(lambda: backend._process.state() == QProcess.ProcessState.NotRunning)

    def worker(self, code):
        backend = DesktopBackend(command=[sys.executable, "-u", "-c", code])
        self.backends.append(backend)
        return backend

    def test_matching_structured_failure_is_visible_before_signal_and_cleared_per_request(self):
        details = blocked_details()
        code = "import json,sys\nfor line in sys.stdin:\n r=json.loads(line)\n print(json.dumps({'id':r['id'],'error':'blocked','nativeActivation':" + repr(details) + "} if r['action']=='preview' else {'id':r['id'],'result':{'cancelled':True}}),flush=True)"
        backend = self.worker(code)
        observed = []
        backend.failed.connect(lambda _error: observed.append(backend.failureDetails))
        results, errors = self.request(backend, {"action": "preview"})
        self.assertEqual(results, [])
        self.assertEqual(errors, ["blocked"])
        self.assertEqual(observed, [{"nativeActivation": details}])
        self.assertTrue(backend.send({"action": "cancel"}))
        self.assertEqual(backend.failureDetails, {})
        self.wait(lambda: not backend.busy)
        self.assertEqual(backend.failureDetails, {})
        self.request(backend, {"action": "preview"})
        self.assertTrue(backend.reset())
        self.assertEqual(backend.failureDetails, {})

    def test_stale_reply_never_supplies_failure_evidence(self):
        code = "import json,sys\nfor line in sys.stdin:\n r=json.loads(line)\n print(json.dumps({'id':r['id']+1,'error':'stale','nativeActivation':" + repr(blocked_details()) + "}),flush=True)\n print(json.dumps({'id':r['id'],'error':'plain'}),flush=True)"
        backend = self.worker(code)
        _, errors = self.request(backend, {"action": "preview"})
        self.assertEqual(errors, ["plain"])
        self.assertEqual(backend.failureDetails, {})

    def test_malformed_native_fields_are_conservative_in_both_transports(self):
        variants = []
        for field, value in (("ready", True), ("selection", "all"), ("configuredLocalSnapshot", ["bad/id"]),
                             ("configuredLocalSnapshot", ["gemini", "gemini"]), ("cells", [])):
            detail = blocked_details(); detail[field] = value; variants.append(detail)
        for field, value in (("sourceId", "review"), ("environmentId", "../gemini"), ("savedIntent", "enabled"),
                             ("configured", True), ("configured", 0), ("configuredState", "on"),
                             ("runtimeVerification", "verified"), ("freshness", "fresh"),
                             ("reasons", "blocked"), ("reasons", []), ("reasons", [1])):
            detail = blocked_details(); detail["cells"][0][field] = value; variants.append(detail)
        detail = blocked_details(); detail["cells"] *= 2; variants.append(detail)
        wrapper = (Path(__file__).resolve().parents[1] / "ui/Backend.qml").read_text()
        body = wrapper.split("    function nativeFailureDetails(value) {", 1)[1].split("    Timer {", 1)[0]
        engine = QJSEngine()
        validator = engine.evaluate("(function(value) {" + body.strip()[:-1] + "})")
        self.assertTrue(validator.isCallable())
        backend = self.worker("import json,sys\nfor line in sys.stdin:\n r=json.loads(line)\n print(json.dumps({'id':r['id'],'error':'blocked','nativeActivation':r['details']}),flush=True)")
        for index, detail in enumerate([blocked_details(), *variants]):
            with self.subTest(detail=detail):
                _, errors = self.request(backend, {"details": detail})
                self.assertEqual(errors, ["blocked"])
                expected = {"nativeActivation": blocked_details()} if index == 0 else {}
                self.assertEqual(backend.failureDetails, expected)
                js_result = validator.call([engine.evaluate("(" + json.dumps(detail) + ")")])
                self.assertFalse(js_result.isError(), js_result.toString())
                self.assertEqual(js_result.toVariant(), expected.get("nativeActivation"))


@unittest.skipUnless(ui.HAS_QT, "Install optional GUI dependencies for native UI checks")
class NativeActivationUITests(unittest.TestCase):
    setUpClass = classmethod(ui.MaintenanceUITests.setUpClass.__func__)
    setUp = ui.MaintenanceUITests.setUp
    tearDown = ui.MaintenanceUITests.tearDown
    wait = ui.MaintenanceUITests.wait
    js = ui.MaintenanceUITests.js
    item = ui.MaintenanceUITests.item
    click = ui.MaintenanceUITests.click
    apply = ui.MaintenanceUITests.apply
    request = ui.MaintenanceUITests.request

    def install(self, client="gemini"):
        package = self.ctx.home / "installed" / client
        (package / "bin").mkdir(parents=True)
        entry = package / "bin/cli.js"
        entry.write_text("#!/bin/sh\nexit 97\n")
        entry.chmod(0o755)
        (package / "package.json").write_text(json.dumps({"name": "@google/gemini-cli", "version": "0.71.1", "bin": {client: "bin/cli.js"}}))
        binaries = self.ctx.home / "bin"
        binaries.mkdir(exist_ok=True)
        (binaries / client).symlink_to(entry)

    def seed(self, count=1, links=False, same_name=False):
        self.fixture.apply("initialize")
        paths = [self.fixture.source]
        for index in range(1, count):
            source = self.ctx.home / ("original-" + str(index))
            source.mkdir()
            (source / "SKILL.md").write_text("---\nname: " + ("review" if same_name else "review-" + str(index)) + "\ndescription: Review.\n---\nOriginal.\n")
            paths.append(source)
        fields = {"paths": [str(path) for path in paths]}
        if links:
            fields.update(environmentIds=["gemini"], instances=[{"instance_id": "gemini", "client": "gemini"}])
        self.fixture.apply("register", **fields)
        return paths

    def window(self):
        code = ("import sys; from pathlib import Path; from omarchy_skills.common import Context; "
                "from omarchy_skills.gui import Bridge, serve; h=Path(sys.argv[1]); "
                "b=Bridge(Context(h,h/'.config',h/'.local/share')); serve(b); b.close()")
        backend = DesktopBackend(command=[sys.executable, "-u", "-c", code, str(self.ctx.home)])
        environment = backend._process.processEnvironment()
        environment.insert("PATH", str(self.ctx.home / "bin"))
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
        content.navigate(1)
        QTest.qWait(20)
        self.assertTrue(content.property("nativeReady"), "Integrated native-activation backend list contract is required")
        return window, content, backend

    def begin(self, window, content):
        content.selectAll()
        self.click(window, "nativeActivation")
        self.assertEqual(content.property("dialog"), "native")

    def preview_native(self, window, content, backend, ready=True):
        self.click(window, "previewNative")
        self.wait(lambda: not backend.busy)
        QTest.qWait(20)
        self.assertTrue(self.js("!!workspace.preview"), content.property("message"))
        self.assertEqual(bool(content.property("token")), ready)
        self.assertEqual(self.item(window, "applyChanges").property("enabled"), ready)

    def screenshots(self, window, content, state, scroll_to=None):
        destination = os.environ.get("SKILL_MANAGER_NATIVE_EVIDENCE")
        if not destination:
            return
        folder = Path(destination)
        folder.mkdir(parents=True, exist_ok=True)
        theme = content.property("theme")
        for light in (False, True):
            theme.setProperty("light", light)
            for width, height in ((1120, 760), (760, 640)):
                window.setWidth(width); window.setHeight(height)
                QTest.qWait(60)
                if scroll_to:
                    target = self.item(window, scroll_to)
                    flick = self.item(window, "nativeScroll").property("contentItem")
                    y = target.mapToItem(flick.property("contentItem"), QPointF(0, 0)).y()
                    flick.setProperty("contentY", max(0, min(y - 150, flick.property("contentHeight") - flick.height())))
                    QTest.qWait(20)
                image = window.grabWindow()
                self.assertFalse(image.isNull())
                self.assertTrue(image.save(str(folder / f"{state}-{'light' if light else 'dark'}-{width}x{height}.png")))
        window.setWidth(1120); window.setHeight(760); theme.setProperty("light", False)
        QTest.qWait(20)

    def test_keyboard_controls_preserve_distinct_same_name_source_ids_and_scroll_focus(self):
        self.install(); self.seed(2, same_name=True)
        window, content, backend = self.window()
        window.setWidth(760); window.setHeight(640)
        self.begin(window, content)
        sources = self.js("workspace.nativeSources")
        self.assertEqual(len(set(sources)), 2)
        self.assertEqual(self.js("workspace.nativeSources.map(workspace.sourceName)"), ["review", "review"])
        source = self.item(window, "nativeSource")
        source.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_Down)
        self.assertEqual(content.property("nativeSourceId"), sources[1])
        intent = self.item(window, "nativeIntent")
        intent.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_Up)
        self.assertEqual(content.property("nativeIntent"), "on")
        selection = self.item(window, "nativeSelection")
        selection.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_Down)
        self.assertEqual(content.property("nativeSelection"), "all-configured")
        self.assertEqual(self.js("workspace.targetEnvironments"), self.js("workspace.configuredLocal"))
        QTest.keyClick(window, Qt.Key.Key_Up)
        self.assertEqual(content.property("nativeSelection"), "subset")
        first = self.item(window, "environment-gemini")
        first.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_Tab)
        target = window.activeFocusItem()
        self.assertTrue(target.objectName().startswith("environment-"), target.objectName())
        QTest.qWait(20)
        y = target.mapToScene(QPointF(0, 0)).y()
        self.assertGreaterEqual(y, 65)
        self.assertLessEqual(y + target.height(), window.height() - 65)
        # Toggle the focused unsupported environment, then confirm both sources
        # remain in the whole-batch refusal rather than filtering that member.
        QTest.keyClick(window, Qt.Key.Key_Space)
        self.preview_native(window, content, backend, ready=False)
        self.assertEqual(set(self.js("workspace.preview.activation.cells.map(c => c.sourceId)")), set(sources))

    def test_real_native_off_on_inherit_preserves_source_and_requires_fresh_session(self):
        self.install()
        self.seed(links=True)
        original = snapshot(self.fixture.source)
        window, content, backend = self.window()
        content.selectAll()
        content.showDetails(self.js("workspace.selectedRows[0]"))
        self.click(window, "detailNativeActivation")
        self.assertEqual(self.js("workspace.nativeSources"), list(catalog.load(self.ctx)["sources"]))
        self.click(window, "environment-gemini")
        self.assertIn("unqualified", self.js("workspace.nativeStatus(workspace.nativeSourceId,'gemini')"))
        self.screenshots(window, content, "selected-unqualified")
        before = snapshot(self.ctx.home, links=True)
        self.preview_native(window, content, backend)
        self.assertEqual(snapshot(self.ctx.home, links=True), before)
        self.assertEqual(self.js("workspace.preview.activation.cells[0].nativeSelectors[0].value"), "review")
        self.screenshots(window, content, "native-off-preview")
        token = content.property("token")
        self.apply(window, content, backend)
        self.assertIn("refresh-pending", content.property("message"))
        self.assertIn("not verified", content.property("message"))
        self.assertEqual(snapshot(self.fixture.source), original)
        self.assertTrue((self.ctx.home / ".gemini/skills/review").is_symlink())
        self.assertIn('"review"', (self.ctx.home / ".gemini/settings.json").read_text())
        self.screenshots(window, content, "refresh-pending")
        _, errors = self.request(backend, {"action": "apply", "token": token})
        self.assertTrue(errors)
        self.begin(window, content)
        self.click(window, "environment-gemini")
        self.assertIn("off", self.js("workspace.nativeStatus(workspace.nativeSourceId,'gemini')"))
        content.setProperty("nativeIntent", "on")
        self.preview_native(window, content, backend)
        self.apply(window, content, backend)
        self.assertNotIn('"review"', (self.ctx.home / ".gemini/settings.json").read_text())
        self.assertEqual(self.js("workspace.inventoryData.nativeActivation.cells[0].configuredState"), "saved-enable")
        self.assertFalse(self.js("workspace.inventoryData.nativeActivation.cells[0].configured"))
        self.begin(window, content)
        self.click(window, "environment-gemini")
        content.setProperty("nativeIntent", "inherit")
        self.preview_native(window, content, backend)
        self.apply(window, content, backend)
        self.assertFalse((self.ctx.home / ".gemini/skills/review").exists())
        self.assertEqual(snapshot(self.fixture.source), original)

    def test_mixed_unsupported_selection_is_retained_blocked_and_never_authorizes(self):
        self.install(); self.seed(2)
        window, content, backend = self.window()
        self.begin(window, content)
        self.click(window, "environment-gemini")
        self.click(window, "environment-chatgpt-account")
        self.screenshots(window, content, "mixed-account-selection", "environment-chatgpt-account")
        before = snapshot(self.ctx.home, links=True)
        self.preview_native(window, content, backend, ready=False)
        self.assertEqual(self.js("workspace.preview.activation.cells.length"), 4)
        self.assertTrue(self.js("workspace.preview.activation.cells.every(c => c.configuredState === 'blocked' && c.reasons.length > 0)"))
        self.assertEqual(snapshot(self.ctx.home, links=True), before)
        content.approve()
        self.assertEqual(snapshot(self.ctx.home, links=True), before)
        self.screenshots(window, content, "blocked-mixed-batch")
        self.js("workspace.returnFromPreview()")
        self.wait(lambda: not backend.busy)
        self.assertEqual(self.js("workspace.targetEnvironments"), ["gemini", "chatgpt-account"])
        self.assertEqual(backend.failureDetails, {})
        self.wait(lambda: self.item(window, "previewNative").hasActiveFocus())
        dropdown = self.item(window, "nativeSelection")
        dropdown.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_Down)
        self.assertEqual(content.property("nativeSelection"), "all-configured")
        self.assertIn("chatgpt-account", self.js("workspace.targetEnvironments"))
        self.preview_native(window, content, backend, ready=False)
        self.assertTrue(self.js("workspace.preview.activation.cells.some(c => c.environmentId === 'chatgpt-account')"))
        self.js("workspace.returnFromPreview()")
        self.wait(lambda: not backend.busy)
        dropdown.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_Up)
        self.assertEqual(content.property("nativeSelection"), "subset")
        self.click(window, "environment-chatgpt-account")
        self.preview_native(window, content, backend)
        self.assertEqual(self.js("workspace.preview.activation.cells.length"), 2)
        self.js("workspace.returnFromPreview()")
        self.wait(lambda: not backend.busy)
        self.assertEqual(snapshot(self.ctx.home, links=True), before)

    def test_only_requires_on_and_all_configured_snapshot_includes_unavailable_entries(self):
        self.install(); self.seed()
        (self.ctx.home / ".cursor").mkdir()
        window, content, backend = self.window()
        self.begin(window, content)
        self.click(window, "environment-gemini")
        content.setProperty("nativeSelection", "only")
        self.assertFalse(self.item(window, "previewNative").property("enabled"))
        content.setProperty("nativeIntent", "on")
        self.assertTrue(self.item(window, "previewNative").property("enabled"))
        self.preview_native(window, content, backend, ready=False)
        self.assertEqual(self.js("workspace.preview.activation.selection"), "only")
        self.assertIn("cursor", self.js("workspace.preview.activation.configuredLocalSnapshot"))
        self.js("workspace.returnFromPreview()")
        self.wait(lambda: not backend.busy)
        self.js("workspace.nativeSelection='all-configured'; workspace.selectConfiguredLocal()")
        configured = self.js("workspace.configuredLocal")
        self.assertEqual(self.js("workspace.targetEnvironments"), configured)
        self.assertFalse(self.item(window, "environment-cursor").property("enabled"))
        before = snapshot(self.ctx.home, links=True)
        self.preview_native(window, content, backend, ready=False)
        self.assertEqual(self.js("workspace.preview.activation.configuredLocalSnapshot"), configured)
        self.assertEqual(snapshot(self.ctx.home, links=True), before)

    def test_40_source_preview_is_paged_and_cancellation_has_no_writes(self):
        self.install(); self.seed(40)
        window, content, backend = self.window()
        self.begin(window, content)
        self.click(window, "environment-gemini")
        before = snapshot(self.ctx.home, links=True)
        self.preview_native(window, content, backend)
        expected = set(catalog.load(self.ctx)["sources"])
        self.assertEqual(set(self.js("workspace.preview.activation.cells.map(c => c.sourceId)")), expected)
        self.click(window, "nativeNextPage")
        self.assertEqual(content.property("nativeReviewPage"), 1)
        self.assertFalse(self.item(window, "nativeNextPage").property("enabled"))
        self.click(window, "nativePreviousPage")
        self.assertEqual(content.property("nativeReviewPage"), 0)
        self.screenshots(window, content, "bulk-40-preview")
        self.js("workspace.returnFromPreview()")
        self.wait(lambda: not backend.busy)
        self.assertEqual(snapshot(self.ctx.home, links=True), before)

    def test_inspection_is_explicit_qprocess_version_only_and_never_echoed_as_evidence(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "A C compiler is required for the isolated inspection fixture")
        self.seed()
        code = self.ctx.home / "version.c"
        code.write_text('#include <stdio.h>\n#include <string.h>\nint main(int n,char**v){if(n!=2||strcmp(v[1],"--version"))return 91;puts("2.1.337 (Claude Code)");return 0;}\n')
        binaries = self.ctx.home / "bin"
        binaries.mkdir()
        executable = binaries / "claude"
        subprocess.run([compiler, str(code), "-o", str(executable)], check=True, capture_output=True, timeout=30)
        window, content, backend = self.window()
        self.begin(window, content)
        self.click(window, "environment-claude")
        self.assertEqual(self.js("workspace.nativeInspection"), [])
        before = snapshot(self.ctx.home, links=True)
        self.preview_native(window, content, backend, ready=False)
        self.assertIn("inspect-native", content.property("message"))
        self.assertEqual(snapshot(self.ctx.home, links=True), before)
        self.js("workspace.returnFromPreview()")
        self.wait(lambda: not backend.busy)
        self.click(window, "inspectNative")
        self.wait(lambda: not backend.busy)
        self.assertFalse(content.property("messageError"), content.property("message"))
        self.assertEqual(self.js("workspace.nativeInspection[0].version"), "2.1.337")
        self.assertFalse(content.property("token"))
        self.assertEqual(snapshot(self.ctx.home, links=True), before)
        self.screenshots(window, content, "explicit-version-inspection", "nativeInspection-claude")
        self.preview_native(window, content, backend)
        self.assertEqual(self.js("workspace.preview.activation.cells[0].version"), "2.1.337")
        self.apply(window, content, backend)
        self.assertEqual(catalog.load(self.ctx)["restrictions"][0]["entry"]["version"], "2.1.337")
        self.assertIn("not verified", content.property("message"))
