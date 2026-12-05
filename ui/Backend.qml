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
    property bool protocolBroken: false
    property var _failureDetails: ({})
    readonly property var failureDetails: _failureDetails
    signal completed(var result)
    signal failed(string message)

    function send(request) {
        if (busy || protocolBroken) return false
        _failureDetails = ({})
        busy = true
        serial += 1
        request.id = serial
        lastAction = request.action
        queued = JSON.stringify(request) + "\n"
        deadline.restart()
        if (!worker.running) {
            worker.stdinEnabled = true
            worker.running = true
        }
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
        if (busy || protocolBroken) return false
        _failureDetails = ({})
        worker.running = false
        return true
    }
    function runtimeFailureDetails(value) {
        if (!value || typeof value !== "object" || Array.isArray(value) || value.ready !== false) return null
        if (!Array.isArray(value.reasons) || value.reasons.length === 0 || value.reasons.length > 128 || !value.reasons.every(function(reason) { return typeof reason === "string" && reason.length > 0 && reason.length <= 4096 })) return null
        return {ready: false, reasons: value.reasons.slice()}
    }
    function nativeFailureDetails(value) {
        function environmentId(item) { return typeof item === "string" && /^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}$/.test(item) }
        if (!value || typeof value !== "object" || value.ready !== false || ["subset", "all-configured", "only"].indexOf(value.selection) < 0) return null
        let membership = value.configuredLocalSnapshot
        let cells = value.cells
        if (!Array.isArray(membership) || membership.length > 128 || !membership.every(environmentId) || membership.some(function(item, index) { return membership.indexOf(item) !== index })) return null
        if (!Array.isArray(cells) || cells.length === 0 || cells.length > 4096) return null
        let result = []
        let seen = ({})
        for (let cell of cells) {
            if (!cell || typeof cell !== "object" || typeof cell.sourceId !== "string" || !/^src_[0-9a-f]{32}$/.test(cell.sourceId) || !environmentId(cell.environmentId)) return null
            let key = cell.sourceId + "/" + cell.environmentId
            if (seen[key] || ["on", "off", "inherit"].indexOf(cell.savedIntent) < 0 || cell.configured !== false || cell.configuredState !== "blocked" || cell.runtimeVerification !== "not verified" || cell.freshness !== "not-applied") return null
            if (!Array.isArray(cell.reasons) || cell.reasons.length === 0 || cell.reasons.length > 128 || !cell.reasons.every(function(reason) { return typeof reason === "string" && reason.length > 0 && reason.length <= 4096 })) return null
            seen[key] = true
            result.push({sourceId: cell.sourceId, environmentId: cell.environmentId, savedIntent: cell.savedIntent, configured: false, configuredState: "blocked", runtimeVerification: "not verified", freshness: "not-applied", reasons: cell.reasons.slice()})
        }
        return {ready: false, selection: value.selection, configuredLocalSnapshot: membership.slice(), cells: result}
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
                if (root.protocolBroken) return
                try {
                    const reply = JSON.parse(line)
                    if (!reply || typeof reply !== "object" || Array.isArray(reply) || !Number.isInteger(reply.id)) throw new Error("Invalid reply")
                    if (reply.id !== root.serial || !root.busy) return
                    if (typeof reply.error !== "string" && (reply.result === null || typeof reply.result !== "object" || Array.isArray(reply.result))) throw new Error("Invalid reply")
                    if ((reply.error !== undefined) === (reply.result !== undefined)) throw new Error("Invalid reply")
                    if (reply.error !== undefined && typeof reply.error !== "string") throw new Error("Invalid error")
                    root._failureDetails = ({})
                    if (reply.error !== undefined) {
                        let details = root.nativeFailureDetails(reply.nativeActivation)
                        if (details) root._failureDetails = {nativeActivation: details}
                        let runtimeDetails = root.runtimeFailureDetails(reply.runtimeProfile)
                        if (runtimeDetails) root._failureDetails = Object.assign({}, root._failureDetails, {runtimeProfile: runtimeDetails})
                    }
                    deadline.stop()
                    root.busy = false
                    if (reply.error !== undefined) root.failed(reply.error.slice(0, 4096))
                    else root.completed(reply.result)
                } catch (error) {
                    deadline.stop()
                    root.protocolBroken = true
                    root._failureDetails = ({})
                    root.queued = ""
                    // EOF drains the helper without interrupting an active apply.
                    worker.stdinEnabled = false
                    root.failed("Invalid response from the local backend. Waiting for it to stop; review recovery before making changes.")
                }
            }
        }
        stderr: SplitParser {
            onRead: function(line) { root.failed(String(line).slice(0, 600)) }
        }
        onExited: function(code) {
            let interrupted = root.busy
            deadline.stop()
            root.queued = ""
            root.busy = false
            root.protocolBroken = false
            if (interrupted || code !== 0) root.failed("Backend stopped before a confirmed response. Check Python 3.11+ and python-yaml. If an apply was interrupted, review recovery before making changes.")
        }
    }
}
