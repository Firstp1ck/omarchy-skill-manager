"""Deterministic Qt interaction and bounded refusal tests, not writer enforcement.

Real utility/Bridge integration lives in test_runtime_profile_ui_integration.py.
The fixture below only records UI requests and returns the frozen public schema.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import unittest

import test_maintenance_ui as ui

if ui.HAS_QT:
    from PySide6.QtCore import QObject, QPointF, QUrl, Qt
    from PySide6.QtQml import QQmlApplicationEngine, QJSEngine
    from PySide6.QtTest import QTest
    from omarchy_skills.desktop import qml_directory
    from omarchy_skills.desktop_transport import DesktopBackend, QProcess


def field(value):
    return {"profile_present": True, "present": True, "value": value, "fingerprint": "fixture-field-fingerprint"}


def metadata(profile=None):
    return {"ready": True, "reasons": [], "profile": profile or {"scope": "global"}, "environmentIds": ["pi"],
        "consumers": [{"environmentId": "pi", "label": "Pi terminal", "client": "pi", "selected": True},
            {"environmentId": "omp", "label": "OMP terminal", "client": "omp", "selected": False}],
        "crossProject": True, "before": field(["review", "missing"]), "global": field(["review", "missing"]),
        "modelOverrides": [{"provider": "openai", "modelId": "gpt-fixture", "value": []}],
        "visible": [{"name": "review", "sourceIds": ["src_" + "a" * 32, "src_" + "b" * 32],
            "paths": ["/fixture/original-a", "/fixture/original-b"], "selectable": False, "reasons": ["Same-name source ambiguity"]},
            {"name": "deploy", "sourceIds": ["src_" + "c" * 32], "paths": ["/fixture/deploy"], "selectable": True, "reasons": []}],
        "unavailableSavedNames": ["missing"], "prerequisites": [], "effective": "unknown", "activeSession": "unknown",
        "sessionPins": "unknown", "adoption": "unknown", "refreshPending": True, "savedDefaultOnly": True}


def serve_fixture(log_path):
    """Protocol fixture; never imports/calls the runtime writer."""
    for line in sys.stdin:
        request = json.loads(line)
        with open(log_path, "a") as stream:
            stream.write(json.dumps(request) + "\n")
        action = request["action"]
        if action == "list":
            result = {"skills": [], "library": [], "schemaVersion": 2, "readOnly": False,
                "initializationRequired": False, "migrationRequired": False, "project": "", "warnings": [],
                "recovery": {"status": "external-recovery", "pending": True, "version": 3, "writes_blocked": False},
                "runtimeProfiles": {"candidates": [
                    {"environmentId": "pi", "client": "pi", "label": "Pi terminal", "candidate": True, "reasons": [], "savedDefaultOnly": True},
                    {"environmentId": "omp", "client": "omp", "label": "OMP terminal", "candidate": True, "reasons": [], "savedDefaultOnly": True},
                    {"environmentId": "t3-pi", "client": "pi", "label": "T3 Pi", "candidate": False, "reasons": ["RPC mode unsupported"], "savedDefaultOnly": True}],
                    "savedDefaultOnly": True, "effective": "unknown", "adoption": "unknown", "refreshPending": True,
                    "recovery": {"available": True, "ready": False, "reasons": []}}}
        elif action == "cancel":
            result = {"cancelled": True}
        elif action == "inspect-runtime-profile":
            if request["environmentIds"] == ["t3-pi"]:
                print(json.dumps({"id": request["id"], "error": "Unsupported runtime context", "runtimeProfile": {"ready": False, "reasons": ["RPC mode unsupported"]}}), flush=True)
                continue
            result = {"runtimeProfile": metadata(request["profile"])}
        elif action == "preview":
            preview = {"title": "Fixture runtime preview", "changes": [], "warnings": [], "ready": True,
                "externalChange": True, "requiresApproval": True}
            if request["operation"] == "runtime-recovery":
                choices = request.get("dispositions", {})
                missing = [] if choices.get("/fixture/conflict") == "preserve-external" else ["/fixture/conflict"]
                preview["runtimeRecovery"] = {"ready": not missing, "requiredDispositions": missing,
                    "preservedPaths": ["/fixture/conflict"], "ownershipCorrections": [],
                    "filesystemReadback": [{"path": "/fixture/conflict", "state": "neither", "observedHash": "fixture-hash",
                        "observedIdentity": [1, 2], "identityDrift": True}], "externalProgress": "unknown", "fieldState": "after",
                    "evidencePath": "/fixture/evidence.json", "store": "/fixture/settings.json", "profile": {"scope": "global"},
                    "observed": field([]), "disposition": request["fieldDisposition"], "compensationRequired": True,
                    "structuralEffectsMayRemain": True, "effective": "unknown", "adoption": "unknown"}
                preview["ready"] = not missing
            else:
                preview["runtimeProfile"] = {**metadata(request["profile"]), "after": field(request["desired"]),
                    "preservedNames": [] if request["removeUnavailable"] else ["missing"],
                    "removedNames": request["removedNamesConfirmed"], "structuralEffects": [{"path": ["version"], "after": 8}]}
            result = {"preview": preview, "token": "fixture-token"}
        else:
            raise ValueError("Fixture action not supported")
        print(json.dumps({"id": request["id"], "result": result}), flush=True)


@unittest.skipUnless(ui.HAS_QT, "Install optional GUI dependencies for runtime UI checks")
class RuntimeProfileUITests(unittest.TestCase):
    setUpClass = classmethod(ui.MaintenanceUITests.setUpClass.__func__)
    setUp = ui.MaintenanceUITests.setUp
    tearDown = ui.MaintenanceUITests.tearDown
    wait = ui.MaintenanceUITests.wait
    js = ui.MaintenanceUITests.js
    item = ui.MaintenanceUITests.item
    click = ui.MaintenanceUITests.click
    request = ui.MaintenanceUITests.request

    def window(self):
        self.log = Path(self.temp.name) / "requests.jsonl"
        code = "import sys; sys.path.insert(0,sys.argv[1]); from test_runtime_profile_ui import serve_fixture; serve_fixture(sys.argv[2])"
        backend = DesktopBackend(command=[sys.executable, "-u", "-c", code, str(Path(__file__).parent), str(self.log)])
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

    def requests(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def choose_context(self, window, value="pi"):
        self.js(f"editor.environmentId={json.dumps(value)}; workspace.runtimeEnvironmentIds=[{json.dumps(value)}]")

    def begin(self, window, content, recovering=False):
        self.click(window, "reviewRuntimeRecovery" if recovering else "editRuntimeProfile")
        self.assertEqual(content.property("dialog"), "runtime-recovery" if recovering else "runtime-profile")
        self.choose_context(window)

    def inspect(self, window, backend):
        self.click(window, "inspectRuntimeProfile")
        self.wait(lambda: not backend.busy)
        self.assertTrue(self.js("editor.inspected"))

    def confirm(self, window):
        self.click(window, "confirmWholeRuntimeProfile")
        self.click(window, "confirmRuntimeSharedImpact")

    def screenshots(self, window, content, state, target=None, scroll="runtimeProfileScroll"):
        destination = os.environ.get("SKILL_MANAGER_RUNTIME_EVIDENCE")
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
                flick = self.item(window, scroll).property("contentItem")
                if target:
                    item = self.item(window, target)
                    y = item.mapToItem(flick.property("contentItem"), QPointF(0, 0)).y()
                    flick.setProperty("contentY", max(0, min(y - 100, flick.property("contentHeight") - flick.height())))
                else:
                    flick.setProperty("contentY", 0)
                QTest.qWait(20)
                image = window.grabWindow()
                self.assertFalse(image.isNull())
                self.assertTrue(image.save(str(folder / f"{state}-{'light' if light else 'dark'}-{width}x{height}.png")))
        window.setWidth(1120); window.setHeight(760); theme.setProperty("light", False)
        QTest.qWait(20)

    def test_explicit_inspection_scope_model_invalidation_and_stale_response(self):
        window, content, backend = self.window()
        self.begin(window, content)
        self.assertEqual([r["action"] for r in self.requests()], ["list"])
        self.inspect(window, backend)
        self.assertFalse(self.item(window, "runtimeName-review").property("enabled"))
        self.assertEqual(len(self.js("editor.inspection.visible[0].sourceIds")), 2)
        self.screenshots(window, content, "fixture-inspection")
        self.screenshots(window, content, "fixture-name-mapping", "runtimeName-review")
        self.assertEqual(self.js("editor.inspection.modelOverrides[0].value"), [])
        self.js("editor.scope='model'; editor.provider='openai'; editor.modelId='gpt-fixture'")
        self.assertFalse(self.js("editor.inspected"))
        self.assertFalse(self.item(window, "previewRuntimeProfile").property("enabled"))
        self.assertEqual(len(self.requests()), 2)
        self.inspect(window, backend)
        self.assertEqual(self.requests()[-1]["profile"], {"scope": "model", "provider": "openai", "modelId": "gpt-fixture"})
        self.js("editor.modelId='other'; editor.receiveInspection(" + json.dumps(metadata()) + ")")
        self.assertFalse(self.js("editor.inspected"))
        self.assertEqual(len(self.requests()), 3)
        self.choose_context(window, "omp")
        self.assertFalse(self.js("editor.inspected"))

    def test_keyboard_profile_menu_and_text_edits_never_implicitly_inspect(self):
        def type_ascii(text):
            for character in text:
                QTest.keyClick(window, Qt.Key(ord(character.upper())))

        window, content, backend = self.window()
        self.begin(window, content)
        scope = self.item(window, "runtimeScope")
        scope.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_Space)
        self.screenshots(window, content, "fixture-profile-menu")
        QTest.keyClick(window, Qt.Key.Key_Escape)
        self.assertEqual(content.property("dialog"), "runtime-profile")
        scope.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_Down)
        self.assertEqual(self.js("editor.scope"), "model")
        provider = self.item(window, "runtimeProvider")
        provider.forceActiveFocus(); type_ascii("openai")
        model = self.item(window, "runtimeModelId")
        model.forceActiveFocus(); type_ascii("gpt-fixture")
        self.assertEqual([r["action"] for r in self.requests()], ["list"])
        self.inspect(window, backend)
        self.assertEqual(self.requests()[-1]["profile"], {"scope": "model", "provider": "openai", "modelId": "gpt-fixture"})
        model.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        type_ascii("other-model")
        self.assertFalse(self.js("editor.inspected"))
        self.assertEqual(len(self.requests()), 2)

    def test_whole_value_preservation_confirmations_zero_file_approval_and_back(self):
        window, content, backend = self.window()
        self.begin(window, content); self.inspect(window, backend)
        self.assertEqual(self.js("editor.desired"), ["review", "missing"])
        self.assertFalse(self.item(window, "previewRuntimeProfile").property("enabled"))
        self.confirm(window)
        self.click(window, "runtimeName-deploy")
        self.assertFalse(self.js("editor.wholeConfirmed || editor.impactConfirmed"))
        self.confirm(window)
        self.click(window, "previewRuntimeProfile")
        self.wait(lambda: not backend.busy)
        value = self.requests()[-1]
        self.assertEqual(value["desired"], ["review", "missing", "deploy"])
        self.assertEqual(value["removedNamesConfirmed"], [])
        self.assertFalse(value["removeUnavailable"])
        self.assertTrue(value["wholeProfileConfirmed"] and value["sharedImpactConfirmed"])
        self.assertTrue(content.property("canApprovePreview"))
        self.assertEqual(self.js("workspace.preview.changes"), [])
        self.screenshots(window, content, "fixture-zero-file-preview", scroll="previewScroll")
        self.js("workspace.returnFromPreview()")
        self.wait(lambda: not backend.busy)
        self.assertEqual(self.requests()[-1]["action"], "cancel")
        self.assertEqual(self.js("editor.desired"), ["review", "missing", "deploy"])
        self.wait(lambda: self.item(window, "previewRuntimeProfile").hasActiveFocus())
        QTest.keyClick(window, Qt.Key.Key_Escape)
        self.assertEqual(content.property("dialog"), "")
        self.wait(lambda: self.item(window, "editRuntimeProfile").hasActiveFocus())

    def test_null_empty_and_explicit_unavailable_removal_are_distinct_requests(self):
        window, content, backend = self.window()
        self.begin(window, content); self.inspect(window, backend)
        for selection, desired in (("none", []), ("inherit", None)):
            self.js("editor.selection=" + json.dumps(selection))
            self.confirm(window)
            self.assertFalse(self.item(window, "previewRuntimeProfile").property("enabled"))
            if not self.js("editor.removeUnavailable"):
                self.click(window, "removeUnavailableRuntimeNames")
            self.confirm(window)
            self.click(window, "previewRuntimeProfile")
            self.wait(lambda: not backend.busy)
            self.assertEqual(self.requests()[-1]["desired"], desired)
            self.assertEqual(self.requests()[-1]["removedNamesConfirmed"], ["missing"])
            self.js("workspace.returnFromPreview()")
            self.wait(lambda: not backend.busy)
            self.js("editor.removeUnavailable=false")

    def test_structured_refusal_and_demo_never_authorize_or_invoke_fallback(self):
        window, content, backend = self.window()
        self.begin(window, content)
        self.choose_context(window, "t3-pi")
        self.click(window, "inspectRuntimeProfile")
        self.wait(lambda: not backend.busy)
        self.assertEqual(self.js("editor.refusalReasons"), ["RPC mode unsupported"])
        self.assertFalse(content.property("token"))
        self.assertFalse(self.js("editor.inspected"))
        content.setProperty("demo", True)
        count = len(self.requests())
        self.js("editor.inspect(); editor.submit()")
        self.assertEqual(len(self.requests()), count)
        self.assertFalse(self.item(window, "inspectRuntimeProfile").property("enabled"))

    def test_recovery_conflicts_and_field_changes_require_a_fresh_ready_preview(self):
        window, content, backend = self.window()
        self.begin(window, content, recovering=True)
        self.assertFalse(self.item(window, "previewRuntimeProfile").property("enabled"))
        self.assertFalse(self.item(window, "previewRecovery").property("enabled"))
        self.js("workspace.changeRuntimeField('restore-before')")
        self.click(window, "previewRuntimeProfile")
        self.wait(lambda: not backend.busy)
        self.assertFalse(content.property("canApprovePreview"))
        self.assertEqual(self.js("workspace.runtimeDispositions"), {})
        self.click(window, "preserveRuntime-/fixture/conflict")
        self.assertFalse(content.property("token"))
        self.assertTrue(self.item(window, "updateRuntimeRecoveryPreview").property("enabled"))
        self.click(window, "updateRuntimeRecoveryPreview")
        self.wait(lambda: not backend.busy)
        self.assertTrue(content.property("canApprovePreview"))
        self.assertEqual(self.requests()[-1]["dispositions"], {"/fixture/conflict": "preserve-external"})
        self.screenshots(window, content, "fixture-recovery-preview", scroll="previewScroll")
        self.js("workspace.changeRuntimeField('preserve-external')")
        self.assertFalse(content.property("token"))
        self.assertFalse(content.property("canApprovePreview"))
        self.click(window, "updateRuntimeRecoveryPreview")
        self.wait(lambda: not backend.busy)
        self.assertTrue(content.property("canApprovePreview"))
        self.assertEqual(self.requests()[-1]["fieldDisposition"], "preserve-external")
        self.assertEqual([r["action"] for r in self.requests()], ["list", "preview", "preview", "preview"])

    def test_recovery_helper_choice_survives_unavailable_normal_inventory(self):
        window, content, backend = self.window()
        self.js("workspace.inventoryData=Object.assign({},workspace.inventoryData,{environments:null,runtimeProfiles:Object.assign({},workspace.runtimeProfiles,{candidates:[]})})")
        self.click(window, "reviewRuntimeRecovery")
        options = self.item(window, "runtimeEnvironment").property("options")
        if hasattr(options, "toVariant"):
            options = options.toVariant()
        self.assertEqual([item["value"] for item in options], ["pi", "omp"])
        self.assertEqual(self.js("editor.environmentId"), "")
        self.assertFalse(self.item(window, "previewRuntimeProfile").property("enabled"))
        self.choose_context(window)
        self.js("workspace.changeRuntimeField('preserve-external')")
        self.click(window, "previewRuntimeProfile")
        self.wait(lambda: not backend.busy)
        self.assertEqual(self.requests()[-1]["environmentIds"], ["pi"])

    def test_prior_recovery_preservations_are_visible_retained_and_require_approval(self):
        window, content, backend = self.window()
        self.js("workspace.inventoryData=Object.assign({},workspace.inventoryData,{runtimeProfiles:Object.assign({},workspace.runtimeProfiles,{recovery:{available:true,ready:false,reasons:[],retainedDispositions:{'/fixture/conflict':'preserve-external'}}})})")
        self.begin(window, content, recovering=True)
        self.assertEqual(self.js("workspace.runtimeDispositions"), {"/fixture/conflict": "preserve-external"})
        self.assertIn("/fixture/conflict", self.item(window, "runtimeRetainedPaths").property("text"))
        self.assertFalse(content.property("token"))
        self.assertFalse(self.item(window, "previewRuntimeProfile").property("enabled"))
        self.js("workspace.changeRuntimeField('restore-before')")
        self.click(window, "previewRuntimeProfile")
        self.wait(lambda: not backend.busy)
        self.assertEqual(self.requests()[-1]["dispositions"], {"/fixture/conflict": "preserve-external"})
        self.assertTrue(content.property("canApprovePreview"))
        self.assertFalse(self.item(window, "preserveRuntime-/fixture/conflict").property("enabled"))

    def test_ordinary_no_change_and_incomplete_external_metadata_never_approve(self):
        window, content, backend = self.window()
        base = {"title": "fixture", "changes": [], "warnings": [], "ready": True, "externalChange": True,
            "requiresApproval": True, "runtimeProfile": metadata()}
        self.js("workspace.previewOperation='runtime-profile'; workspace.token='fixture-token'")
        for missing in ("externalChange", "requiresApproval", "runtimeProfile"):
            value = dict(base); del value[missing]
            self.js("workspace.preview=" + json.dumps(value))
            self.assertFalse(content.property("canApprovePreview"), missing)
        self.js("workspace.previewOperation='attach'; workspace.preview=" + json.dumps(base))
        self.assertFalse(content.property("canApprovePreview"))

    def test_named_selection_statuses_keep_complete_values_without_field_internals(self):
        window, content, backend = self.window()
        self.begin(window, content); self.inspect(window, backend)
        label = next(item for item in window.findChildren(QObject, "runtimeCurrentValue") if item.isVisible()).property("text")
        self.assertIn("review\nmissing", label)
        for internal in ("fingerprint", "profile_present", '"present"'):
            self.assertNotIn(internal, label)
        self.assertEqual(self.js("workspace.runtimeFieldText(" + json.dumps(field(None)) + ")"), "Whole-profile inheritance (null)")
        self.assertEqual(self.js("workspace.runtimeFieldText(" + json.dumps(field([])) + ")"), "Select none (empty list)")
        self.assertIn("No saved profile", self.js("workspace.runtimeFieldText({profile_present:false,present:false,value:null})"))
        self.assertIn("No saved selection field", self.js("workspace.runtimeFieldText({profile_present:true,present:false,value:null})"))


@unittest.skipUnless(ui.HAS_QT, "Install optional GUI dependencies for runtime transport checks")
class RuntimeRefusalTransportTests(unittest.TestCase):
    setUpClass = classmethod(ui.MaintenanceUITests.setUpClass.__func__)
    wait = ui.MaintenanceUITests.wait
    request = ui.MaintenanceUITests.request

    def test_both_validators_bound_refusals_and_drop_unknown_authorizing_fields(self):
        from omarchy_skills.desktop_transport import runtime_failure_details
        wrapper = (Path(__file__).resolve().parents[1] / "ui/Backend.qml").read_text()
        body = wrapper.split("    function runtimeFailureDetails(value) {", 1)[1].split("    function nativeFailureDetails", 1)[0]
        engine = QJSEngine()
        validator = engine.evaluate("(function(value) {" + body.strip()[:-1] + "})")
        self.assertTrue(validator.isCallable())
        valid = {"ready": False, "reasons": ["Exact scope unsupported"], "token": "never-copy", "before": {"secret": "never-copy"}}
        expected = {"ready": False, "reasons": ["Exact scope unsupported"]}
        variants = [valid, None, [], {"ready": 0, "reasons": ["blocked"]}, {"ready": True, "reasons": ["blocked"]},
            {"ready": False, "reasons": []}, {"ready": False, "reasons": [""]}, {"ready": False, "reasons": [1]},
            {"ready": False, "reasons": ["x" * 4097]}, {"ready": False, "reasons": ["x"] * 129}]
        for index, detail in enumerate(variants):
            with self.subTest(index=index):
                wanted = expected if index == 0 else None
                self.assertEqual(runtime_failure_details(detail), wanted)
                result = validator.call([engine.evaluate("(" + json.dumps(detail) + ")")])
                self.assertFalse(result.isError(), result.toString())
                self.assertEqual(result.toVariant(), wanted)

    def test_qprocess_stale_malformed_and_request_clear_cannot_supply_authorization(self):
        code = "import json,sys\nfor line in sys.stdin:\n r=json.loads(line)\n print(json.dumps({'id':r['id']+1,'error':'stale','runtimeProfile':{'ready':False,'reasons':['stale']}}),flush=True)\n print(json.dumps({'id':r['id'],'error':'blocked','runtimeProfile':r['details'],'token':'never-copy'}),flush=True)"
        backend = DesktopBackend(command=[sys.executable, "-u", "-c", code])
        try:
            details = {"ready": False, "reasons": ["Blocked exact profile"]}
            observed = []
            backend.failed.connect(lambda _error: observed.append(backend.failureDetails))
            self.request(backend, {"details": details})
            self.assertEqual(observed, [{"runtimeProfile": details}])
            self.assertTrue(backend.send({"details": {"ready": True, "reasons": ["invalid"]}}))
            self.assertEqual(backend.failureDetails, {})
            self.wait(lambda: not backend.busy)
            self.assertEqual(backend.failureDetails, {})
        finally:
            self.wait(lambda: not backend.busy)
            backend.shutdown()
            self.wait(lambda: backend._process.state() == QProcess.ProcessState.NotRunning)
