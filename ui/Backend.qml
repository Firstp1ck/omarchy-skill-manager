import QtQuick
import Quickshell.Io

Item {
    id: root
    visible: false
    property string executable: ""
    property bool demo: false
    property bool busy: false
    property int serial: 0
    property string queued: ""
    property string lastAction: ""
    signal completed(var result)
    signal failed(string message)

    function send(request) {
        if (busy) return false
        busy = true
        serial += 1
        request.id = serial
        lastAction = request.action
        queued = JSON.stringify(request) + "\n"
        deadline.restart()
        if (!worker.running) worker.running = true
        else flush()
        return true
    }
    function flush() {
        if (queued !== "") {
            worker.write(queued)
            queued = ""
        }
    }
    function reset() {
        if (busy) return false
        worker.running = false
        return true
    }
    Timer {
        id: deadline
        interval: 60000
        onTriggered: root.failed("The operation is still running. No second operation will start; do not close the shell during an apply.")
    }
    Process {
        id: worker
        command: root.demo ? ["/usr/bin/python3", root.executable, "--demo"] : ["/usr/bin/python3", root.executable]
        stdinEnabled: true
        onStarted: root.flush()
        stdout: SplitParser {
            onRead: function(line) {
                try {
                    var reply = JSON.parse(line)
                    if (reply.id !== root.serial) return
                    deadline.stop()
                    root.busy = false
                    if (reply.error) root.failed(String(reply.error))
                    else root.completed(reply.result)
                } catch (error) {
                    deadline.stop()
                    root.busy = false
                    root.failed("Invalid response from the local backend.")
                }
            }
        }
        stderr: SplitParser {
            onRead: function(line) { root.failed(String(line).slice(0, 600)) }
        }
        onExited: function(code) {
            deadline.stop()
            root.queued = ""
            root.busy = false
            if (code !== 0) root.failed("Backend stopped. Check Python 3.11+ and python-yaml. If an apply was interrupted, use Recover before making more changes.")
        }
    }
}
