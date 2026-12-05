"""Execute the retained shell transport callbacks in Qt's actual JS engine.

The Quickshell process type is unavailable on core/desktop test hosts. These
checks cover callback state transitions, not Quickshell's process lifecycle.
"""
from pathlib import Path
import unittest

try:
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtQml import QJSEngine
except ImportError:
    QJSEngine = None


SOURCE = (Path(__file__).resolve().parents[1] / "ui/Backend.qml").read_text()


def callback(marker):
    tail = SOURCE.split(marker, 1)[1]
    # The handler's closing brace has this exact nesting in the real QML file.
    return tail.split("\n            }\n        }", 1)[0]


@unittest.skipUnless(QJSEngine, "Install optional GUI dependencies for shell transport checks")
class OmarchyTransportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        self.engine = QJSEngine()
        self.js("""
            var events = [], writes = [];
            var root = {busy:true, serial:7, protocolBroken:false, queued:'',
                _failureDetails:{old:true}, lastAction:'apply',
                failed:function(message){events.push(['failed', message]);},
                completed:function(value){events.push(['completed', value]);}};
            var worker = {running:true, stdinEnabled:true,
                write:function(value){writes.push(value);}};
            var deadline = {stops:0, starts:0,
                stop:function(){this.stops++;}, restart:function(){this.starts++;}};
        """)
        for name, next_marker in (("send(request)", "    function flush"),
                                  ("flush()", "    function reset"),
                                  ("reset()", "    function runtimeFailureDetails"),
                                  ("runtimeFailureDetails(value)", "    function nativeFailureDetails"),
                                  ("nativeFailureDetails(value)", "    Timer {")):
            body = SOURCE.split("    function " + name + " {", 1)[1].split(next_marker, 1)[0]
            body = body.rsplit("}", 1)[0]
            method, arguments = name.split("(", 1)
            self.js("with(root) { root." + method + " = function(" + arguments + " {" + body + "}; }")
        self.js("var read = function(line) {" + callback("stdout: SplitParser {\n            onRead: function(line) {") + "};")
        self.js("var exit = function(code) {" + SOURCE.split("onExited: function(code) {", 1)[1].rsplit("\n        }", 1)[0] + "};")

    def js(self, expression):
        result = self.engine.evaluate(expression)
        self.assertFalse(result.isError(), result.toString())
        return result.toVariant()

    def test_malformed_matching_reply_closes_input_and_holds_lock_until_exit(self):
        self.js('read(\'{"id":7,"error":"bad","result":{}}\')')
        self.assertEqual(self.js("[root.busy,root.protocolBroken,worker.stdinEnabled,root._failureDetails]"), [True, True, False, {}])
        self.assertFalse(self.js("root.send({action:'apply'})"))
        self.assertFalse(self.js("root.reset()"))
        self.assertEqual(self.js("writes.length"), 0)
        # Even a plausible later completion cannot authorize reuse of this stream.
        self.js('read(\'{"id":7,"result":{"applied":true}}\')')
        self.assertTrue(self.js("root.busy"))
        self.assertEqual(self.js("events.filter(function(x){return x[0]==='completed';}).length"), 0)
        self.js("worker.running=false; exit(0)")
        self.assertEqual(self.js("[root.busy,root.protocolBroken]"), [False, False])
        self.assertIn("before a confirmed response", self.js("events[events.length-1][1]"))
        self.assertTrue(self.js("root.send({action:'list'})"))
        self.assertEqual(self.js("[root.busy,worker.running,worker.stdinEnabled,root.serial]"), [True, True, True, 8])

    def test_stale_reply_is_ignored_without_unlocking_or_breaking_stream(self):
        self.js('read(\'{"id":6,"error":"stale","result":{}}\')')
        self.assertEqual(self.js("[root.busy,root.protocolBroken,worker.stdinEnabled,events.length]"), [True, False, True, 0])
        self.js('read(\'{"id":7,"result":{"ok":true}}\')')
        self.assertFalse(self.js("root.busy"))
        self.assertEqual(self.js("events"), [["completed", {"ok": True}]])

    def test_invalid_json_or_envelope_never_releases_active_request(self):
        for value in ("{", "null", "[]", '{"id":"7","result":{}}', '{"id":7,"result":[]}', '{"id":7,"error":4}'):
            with self.subTest(value=value):
                self.js("root.busy=true; root.protocolBroken=false; worker.stdinEnabled=true")
                self.engine.globalObject().setProperty("line", value)
                self.js("read(line)")
                self.assertEqual(self.js("[root.busy,root.protocolBroken,worker.stdinEnabled]"), [True, True, False])

    def test_stderr_and_deadline_do_not_unlock_and_clean_idle_exit_is_silent(self):
        stderr = SOURCE.split("stderr: SplitParser {", 1)[1].split("onRead: function(line) {", 1)[1].split(" }", 1)[0]
        timer = SOURCE.split("onTriggered: ", 1)[1].split("\n", 1)[0]
        self.js("(function(line){" + stderr + "})('diagnostic')")
        self.js(timer)
        self.assertEqual(self.js("[root.busy,worker.stdinEnabled,root.protocolBroken]"), [True, True, False])
        self.js("root.busy=false; events=[]; exit(0)")
        self.assertEqual(self.js("events"), [])

    def test_valid_error_completes_request_without_protocol_fault(self):
        self.js('read(\'{"id":7,"error":"Preview refused"}\')')
        self.assertEqual(self.js("[root.busy,root.protocolBroken,worker.stdinEnabled]"), [False, False, True])
        self.assertEqual(self.js("events"), [["failed", "Preview refused"]])
