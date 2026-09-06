pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Wayland
import qs.Commons
import "ui" as UI

Item {
    id: root
    property var shell: null
    property var manifest: null
    property bool opened: false
    property bool demo: false
    property bool closing: false
    property int tab: 0
    property string dialog: ""
    property string project: ""
    property string sourceRoot: ""
    property string requestedSource: ""
    property bool preserveNotice: false
    property string query: ""
    property string importPath: ""
    property var inventoryData: ({ skills: [], library: [], policy_operations: [], warnings: [] })
    property var selected: ({})
    property var targetTools: ["pi", "opencode", "claude", "cursor", "codex"]
    property var preview: null
    property var detailRow: null
    property var validationResult: null
    property string token: ""
    property string message: "Scans do not write files. Review and approve changes before applying them."
    property bool messageError: false
    readonly property bool busy: backend.busy
    readonly property color secondaryText: Qt.rgba(Color.foreground.r, Color.foreground.g, Color.foreground.b, 0.75)
    readonly property var rows: tab === 1 ? (inventoryData.library || []) : (inventoryData.skills || [])
    readonly property var filtered: rows.filter(function(row) {
        var labels = (row.tools || row.owned_targets || []).join(" ")
        var origins = (row.locations || []).map(function(location) { return location.source }).join(" ")
        return [row.name, row.description || "", labels, origins, row.path || row.source || ""].join(" ").toLowerCase().indexOf(query.toLowerCase()) >= 0
    })
    readonly property var selectedRows: rows.filter(function(row) { return root.selected[root.key(row)] === true })
    readonly property bool hasLegacySelection: selectedRows.some(function(row) { return row.mode === "copy" })
    readonly property string scopeLabel: project ? "Project: " + displayPath(project) : "User-wide · all projects"
    readonly property string backendPath: decodeURIComponent(Qt.resolvedUrl("bin/skill-manager-backend").toString().replace(/^file:\/\//, ""))

    function key(row) { return row.id || row.name }
    function displayPath(value) {
        var path = String(value || "")
        var home = String(inventoryData.home || "")
        return home && (path === home || path.indexOf(home + "/") === 0) ? "~" + path.slice(home.length) : path
    }
    function open(payloadJson) {
        var payload = ({})
        try { payload = JSON.parse(payloadJson || "{}") } catch (error) { payload = ({}) }
        var nextDemo = payload.demo === true
        if (nextDemo !== demo) {
            if (!backend.reset()) return
            demo = nextDemo
            project = ""
            sourceRoot = ""
            inventoryData = ({ skills: [], library: [], policy_operations: [], warnings: [] })
        }
        opened = true
        closing = false
        refresh()
        Qt.callLater(function() { searchField.forceActiveFocus() })
    }
    function close() {
        preview = null
        token = ""
        dialog = ""
        if (busy) {
            closing = true
            message = "Finishing the current operation before closing."
            return
        }
        backend.send({ action: "cancel" })
        opened = false
    }
    function dismiss() {
        if (busy) { close(); return }
        if (preview || dialog) cancelDialog()
        else close()
    }
    function toggle(payloadJson) { opened ? close() : open(payloadJson) }
    function captureGeometry(_arg) {
        return JSON.stringify({ x: card.x, y: card.y, width: card.width, height: card.height,
            screen: panel.screen ? panel.screen.name : "", windowWidth: panel.width, windowHeight: panel.height })
    }
    function captureState(_arg) {
        return JSON.stringify({ opened: opened, busy: busy, demo: demo, tab: tab, dialog: dialog,
            skills: (inventoryData.skills || []).length, library: (inventoryData.library || []).length,
            selected: selectedRows.length, previewChanges: preview ? preview.changes.length : 0,
            error: messageError, message: message, browserWidth: browser.width, browserHeight: browser.height })
    }
    function request(value) {
        if (busy) return
        messageError = false
        if (value.project === undefined) value.project = project
        backend.send(value)
    }
    function requestPreview(value) {
        preview = null
        token = ""
        value.action = "preview"
        request(value)
    }
    function loadWorkspace(nextProject, nextSource, keepMessage) {
        if (busy) return
        preview = null
        token = ""
        dialog = ""
        selected = ({})
        requestedSource = nextSource
        preserveNotice = keepMessage === true
        request({ action: "list", project: nextProject, sources: nextSource ? [nextSource] : [] })
    }
    function refresh(keepMessage) { loadWorkspace(project, sourceRoot, keepMessage) }
    function navigate(index) {
        if (busy || preview) return
        tab = index
        query = ""
        searchField.text = ""
        selected = ({})
        dialog = ""
        if (token) backend.send({ action: "cancel" })
        token = ""
    }
    function pick(row, checked) {
        if (busy) return
        if (row.errors && row.errors.length) { showDetails(row); return }
        var next = Object.assign({}, selected)
        if (checked) next[key(row)] = true
        else delete next[key(row)]
        selected = next
    }
    function selectAll() {
        var next = ({})
        for (var i = 0; i < filtered.length; i++) {
            var row = filtered[i]
            if (!row.errors || row.errors.length === 0) next[key(row)] = true
        }
        selected = next
    }
    function showDetails(row) {
        if (busy || preview) return
        detailRow = row
        dialog = "details"
    }
    function beginShare(importing) {
        if (busy || (!importing && selectedRows.length === 0)) return
        dialog = importing ? "import" : "share"
    }
    function toggleTool(tool) {
        var next = targetTools.slice()
        var index = next.indexOf(tool)
        if (index >= 0) next.splice(index, 1)
        else next.push(tool)
        targetTools = next
    }
    function submitShare() {
        if (dialog === "import") {
            requestPreview({ operation: "share", paths: [importPath.trim()], tools: targetTools })
        } else if (tab === 1) {
            libraryAction("sync")
        } else {
            requestPreview({ operation: "share", paths: selectedRows.map(function(row) { return row.path }), tools: targetTools })
        }
    }
    function libraryAction(operation) {
        requestPreview({ operation: operation, names: selectedRows.map(function(row) { return row.name }), tools: targetTools })
    }
    function approve() {
        if (busy || token === "") return
        var approval = token
        token = ""
        request({ action: "apply", token: approval })
    }
    function cancelDialog() {
        if (busy) return
        var hadPreview = !!preview || token !== ""
        preview = null
        token = ""
        dialog = ""
        if (hadPreview) {
            backend.send({ action: "cancel" })
            messageError = false
            message = "Preview cancelled. No changes from this preview were applied."
        }
        Qt.callLater(function() { if (root.tab < 2) searchField.forceActiveFocus() })
    }
    function sampleView(view) {
        if (!demo || busy) return "refused"
        if (view === "apply") {
            if (!preview || !token) return "refused"
            approve()
        } else if (view === "preview" || view === "targets") {
            cancelDialog()
            tab = 0
            selectAll()
            beginShare(false)
            if (view === "preview") submitShare()
        } else if (view === "cancel") cancelDialog()
        else if (view === "library") navigate(1)
        else if (view === "create") navigate(2)
        else if (view === "validate") navigate(3)
        else if (view === "controls") navigate(4)
        else if (view === "workspace") navigate(5)
        else if (view === "import") beginShare(true)
        else if (view === "details" && rows.length) showDetails(rows[0])
        else navigate(0)
        return "ok"
    }

    UI.Backend {
        id: backend
        executable: root.backendPath
        demo: root.demo
        onCompleted: function(result) {
            if (root.closing) {
                root.closing = false
                root.preview = null
                root.token = ""
                root.dialog = ""
                root.opened = false
                if (!result.cancelled) backend.send({ action: "cancel" })
                return
            }
            if (result.skills) {
                root.inventoryData = result
                root.project = result.project || ""
                root.sourceRoot = root.requestedSource
                if (!root.preserveNotice) root.message = "Scan complete. This scan did not change any files."
                root.preserveNotice = false
            } else if (result.preview) {
                root.preview = result.preview
                root.token = result.token
                root.message = "Review the exact paths and warnings before applying."
            } else if (result.applied) {
                root.preview = null
                root.token = ""
                root.dialog = ""
                root.message = result.applied.status === "committed" ? "Changes applied. Start fresh client sessions to verify discovery." : "No changes were needed."
                root.refresh(true)
            } else if (result.validation) {
                root.validationResult = result.validation
                root.messageError = result.validation.errors.length > 0
                root.message = root.messageError ? "Local checks found problems; see the details above." : "Local checks passed. Runtime compatibility has not been tested."
            }
        }
        onFailed: function(error) {
            root.messageError = true
            root.message = error
            root.preview = null
            root.token = ""
        }
    }

    PanelWindow {
        id: panel
        visible: root.opened
        color: "transparent"
        anchors { top: true; bottom: true; left: true; right: true }
        exclusionMode: ExclusionMode.Ignore
        WlrLayershell.namespace: "firstpick-skill-manager"
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.keyboardFocus: root.opened ? WlrKeyboardFocus.Exclusive : WlrKeyboardFocus.None
        Rectangle { anchors.fill: parent; color: Color.menu.scrim }
        MouseArea { anchors.fill: parent; onClicked: root.dismiss() }
        Rectangle {
            id: card
            anchors.centerIn: parent
            width: Math.min(parent.width - Style.space(32), Style.space(1120))
            height: Math.min(parent.height - Style.space(40), Style.space(760))
            color: Color.background
            border.color: Color.popups.border
            border.width: Math.max(1, Style.space(2))
            radius: Style.cornerRadius
            MouseArea { anchors.fill: parent }
            Keys.onEscapePressed: root.dismiss()

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: Style.space(22)
                spacing: Style.space(14)
                visible: root.dialog === "" && !root.preview
                RowLayout {
                    Layout.fillWidth: true
                    ColumnLayout {
                        UI.Label { text: "Skill Manager"; font.pixelSize: Style.space(25); font.bold: true }
                        UI.Label { text: root.demo ? "OMARCHY  /  SKILLS  /  SAMPLE DATA" : "OMARCHY  /  SKILLS"; color: Color.accent; font.pixelSize: Style.font.caption }
                    }
                    Item { Layout.fillWidth: true }
                    UI.ActionButton { text: "Link from path…"; enabled: !root.busy; onClicked: root.beginShare(true) }
                    UI.ActionButton { text: "+ New skill"; enabled: !root.busy; primary: root.tab === 2; onClicked: root.navigate(2) }
                    UI.ActionButton { text: "Close"; onClicked: root.close() }
                }
                UI.Field {
                    id: searchField
                    objectName: "skillSearch"
                    Accessible.name: "Search skills"
                    Layout.fillWidth: true
                    visible: root.tab < 2
                    enabled: !root.busy
                    placeholderText: "Search by name, description, tool or path…"
                    onTextEdited: { root.query = text; root.selected = ({}) }
                }
                RowLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    spacing: Style.space(16)
                    ColumnLayout {
                        Layout.preferredWidth: Math.min(Style.space(205), card.width * 0.26)
                        Layout.maximumWidth: Math.min(Style.space(205), card.width * 0.26)
                        Layout.fillHeight: true
                        spacing: Style.space(6)
                        UI.ActionButton { Layout.fillWidth: true; text: "All skills  ·  " + (root.inventoryData.skills || []).length; primary: root.tab === 0; leftAlign: true; enabled: !root.busy; onClicked: root.navigate(0) }
                        UI.ActionButton { Layout.fillWidth: true; text: "Library  ·  " + (root.inventoryData.library || []).length; primary: root.tab === 1; leftAlign: true; enabled: !root.busy; onClicked: root.navigate(1) }
                        Item { Layout.preferredHeight: Style.space(14) }
                        UI.ActionButton { Layout.fillWidth: true; text: "Scope & sources"; primary: root.tab === 5; leftAlign: true; enabled: !root.busy; onClicked: root.navigate(5) }
                        UI.ActionButton { Layout.fillWidth: true; text: "Validate"; primary: root.tab === 3; leftAlign: true; enabled: !root.busy; onClicked: root.navigate(3) }
                        UI.ActionButton { Layout.fillWidth: true; text: "Restrictions"; primary: root.tab === 4; leftAlign: true; enabled: !root.busy; onClicked: root.navigate(4) }
                        Item { Layout.fillHeight: true }
                        UI.Label { Layout.fillWidth: true; text: root.project ? "PROJECT SCOPE" : "USER-WIDE"; color: Color.accent; font.pixelSize: Style.font.caption; font.bold: true }
                        UI.Label { Layout.fillWidth: true; text: root.project ? root.displayPath(root.project) : "Applies across projects"; color: root.secondaryText; font.pixelSize: Style.font.bodySmall; maximumLineCount: 3; elide: Text.ElideMiddle }
                    }
                    Item {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        UI.Browser { id: browser; anchors.fill: parent; host: root; visible: root.tab < 2 }
                        UI.Workspace { anchors.fill: parent; host: root; visible: root.tab === 5 }
                        UI.Tools { anchors.fill: parent; host: root; visible: root.tab === 4 }
                        Controls.ScrollView {
                            anchors.fill: parent
                            visible: root.tab === 2
                            contentWidth: availableWidth
                            clip: true
                            ColumnLayout {
                                width: parent.width
                                spacing: Style.space(14)
                                UI.Label { text: "New skill"; color: Color.accent; font.bold: true }
                                UI.Label { Layout.fillWidth: true; text: "Create a new original template at the path below. This does not link it to any tools. Edit its instructions before linking."; color: root.secondaryText }
                                UI.Label { text: "Skill name" }
                                UI.Field { id: createName; Accessible.name: "Skill name"; Layout.fillWidth: true; placeholderText: "release-review"; enabled: !root.busy }
                                UI.Label { Layout.fillWidth: true; text: "Use lowercase letters, numbers and single hyphens, up to 64 characters. Start and end with a letter or number."; color: root.secondaryText; font.pixelSize: Style.font.bodySmall }
                                UI.Label { text: "New directory path" }
                                UI.Field { id: createPath; Accessible.name: "New directory path"; Layout.fillWidth: true; placeholderText: "~/skills/release-review"; enabled: !root.busy }
                                UI.Label { Layout.fillWidth: true; text: "Use an absolute path or ~/path. The final folder name must match the skill name, and the folder must not already exist."; color: root.secondaryText; font.pixelSize: Style.font.bodySmall }
                                UI.Label { text: "Description" }
                                UI.Field { id: createDescription; Accessible.name: "Description"; Layout.fillWidth: true; placeholderText: "What does it do, and when should it be used?"; maximumLength: 1024; enabled: !root.busy }
                                UI.ActionButton {
                                    text: "Preview creation"
                                    primary: true
                                    enabled: !root.busy && createName.text.trim() !== "" && createPath.text.trim() !== "" && createDescription.text.trim() !== ""
                                    onClicked: root.requestPreview({ operation: "create", name: createName.text.trim(), path: createPath.text.trim(), description: createDescription.text })
                                }
                            }
                        }
                        Controls.ScrollView {
                            anchors.fill: parent
                            visible: root.tab === 3
                            contentWidth: availableWidth
                            clip: true
                            ColumnLayout {
                                width: parent.width
                                spacing: Style.space(14)
                                UI.Label { text: "Validate a skill"; color: Color.accent; font.bold: true }
                                UI.Label { Layout.fillWidth: true; text: "Check local metadata and source files without executing the skill. Passing these checks does not prove that it works in a coding tool."; color: root.secondaryText }
                                UI.Label { text: "Skill folder or Markdown file path" }
                                UI.Field { id: validatePath; Accessible.name: "Skill folder or Markdown file path"; Layout.fillWidth: true; placeholderText: "Local skill folder or SKILL.md path"; enabled: !root.busy; onTextEdited: root.validationResult = null }
                                UI.ActionButton { text: "Validate"; primary: true; enabled: !root.busy && validatePath.text.trim() !== ""; onClicked: root.request({ action: "validate", path: validatePath.text.trim() }) }
                                UI.Label { Layout.fillWidth: true; visible: !!root.validationResult; text: root.validationResult ? root.validationResult.name : ""; font.bold: true }
                                UI.Label { Layout.fillWidth: true; visible: !!root.validationResult; text: root.validationResult ? (root.validationResult.errors.length ? root.validationResult.errors.join("\n\n") : "Local checks passed. Runtime compatibility has not been tested.") : ""; color: root.validationResult && root.validationResult.errors.length ? Color.urgent : Color.accent }
                                UI.Label { Layout.fillWidth: true; visible: !!root.validationResult; text: root.validationResult ? root.validationResult.warnings.join("\n\n") : ""; color: root.secondaryText }
                            }
                        }
                    }
                }
                UI.Label {
                    Layout.fillWidth: true
                    visible: root.tab === 1 && root.selectedRows.length > 0
                    text: root.hasLegacySelection
                        ? "Selection includes legacy copies. Recheck and linking are unavailable. Review removal deletes unchanged managed copies and any selected managed links, not originals."
                        : "Recheck links reviews source checks and repairs before writing. Source edits are already live. Unlink removes all managed links for these entries in this scope and their catalog records, not originals."
                    color: root.hasLegacySelection ? Color.urgent : root.secondaryText
                    font.pixelSize: Style.font.bodySmall
                }
                UI.Label { Layout.fillWidth: true; visible: root.messageError; text: root.message; color: Color.urgent; font.pixelSize: Style.font.bodySmall; maximumLineCount: 4; elide: Text.ElideRight }
                RowLayout {
                    Layout.fillWidth: true
                    UI.Label {
                        Layout.fillWidth: true
                        text: root.busy ? "Working…" : root.selectedRows.length && root.tab < 2 ? root.selectedRows.length + " selected · selection alone changes nothing" : root.messageError ? "Resolve the error before continuing." : root.message
                        color: root.selectedRows.length && root.tab < 2 ? Color.accent : root.secondaryText
                        font.pixelSize: Style.font.bodySmall
                        maximumLineCount: 2
                        elide: Text.ElideRight
                    }
                    UI.ActionButton { text: "Details…"; visible: root.tab < 2 && root.selectedRows.length === 1; enabled: !root.busy; onClicked: root.showDetails(root.selectedRows[0]) }
                    UI.ActionButton { text: "Recheck links…"; visible: root.tab === 1 && root.selectedRows.length > 0; enabled: !root.busy && !root.hasLegacySelection; onClicked: root.libraryAction("update") }
                    UI.ActionButton { text: root.hasLegacySelection ? "Review removal…" : "Unlink…"; danger: true; visible: root.tab === 1 && root.selectedRows.length > 0; enabled: !root.busy; onClicked: root.libraryAction("remove") }
                    UI.ActionButton { text: "Rescan"; enabled: !root.busy; onClicked: root.refresh() }
                    UI.ActionButton { text: root.tab === 1 ? "Link to tools…" : "Link selected…"; visible: root.tab < 2; primary: true; enabled: !root.busy && root.selectedRows.length > 0 && !root.hasLegacySelection; onClicked: root.beginShare(false) }
                }
            }

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: Style.space(24)
                spacing: Style.space(12)
                visible: !!root.preview || root.dialog !== ""
                UI.Preview { Layout.fillWidth: true; Layout.fillHeight: true; host: root; visible: !!root.preview }
                UI.ShareDialog { Layout.fillWidth: true; Layout.fillHeight: true; host: root; visible: !root.preview && (root.dialog === "share" || root.dialog === "import") }
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    visible: !root.preview && root.dialog === "details"
                    spacing: Style.space(14)
                    RowLayout {
                        UI.Label { Layout.fillWidth: true; text: root.detailRow ? root.detailRow.name : "Skill details"; font.pixelSize: Style.space(24); font.bold: true }
                        UI.ActionButton { text: "Back"; onClicked: root.cancelDialog() }
                    }
                    Controls.ScrollView {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        contentWidth: availableWidth
                        clip: true
                        ColumnLayout {
                            width: parent.width
                            spacing: Style.space(14)
                            UI.Label { Layout.fillWidth: true; text: root.detailRow ? (root.detailRow.description || root.detailRow.integrity || "") : "" }
                            UI.Label { text: "Source"; font.bold: true }
                            UI.Label { Layout.fillWidth: true; text: root.detailRow ? root.displayPath(root.detailRow.path || root.detailRow.source) : ""; color: Color.accent }
                            UI.Label { Layout.fillWidth: true; text: root.detailRow ? (root.detailRow.tools ? "Found for: " + (root.detailRow.tools.join(", ") || "no tool locations") : (root.detailRow.mode === "copy" ? "Legacy copies for: " : "Managed links for: ") + ((root.detailRow.owned_targets || []).join(", ") || "none")) : ""; color: root.secondaryText }
                            UI.Label { Layout.fillWidth: true; text: root.detailRow && root.detailRow.errors ? root.detailRow.errors.join("\n\n") : ""; color: Color.urgent }
                            UI.Label { Layout.fillWidth: true; text: root.detailRow && root.detailRow.warnings ? root.detailRow.warnings.join("\n\n") : ""; color: root.secondaryText }
                            UI.Label { Layout.fillWidth: true; text: "Discovery is not proof of runtime enablement. Review tool-specific instructions before reuse."; color: root.secondaryText; font.pixelSize: Style.font.bodySmall }
                        }
                    }
                }
                UI.Label { Layout.fillWidth: true; visible: root.messageError; text: root.message; color: Color.urgent; font.pixelSize: Style.font.bodySmall; maximumLineCount: 5; elide: Text.ElideRight }
            }
        }
    }
}
