pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import qs.Commons

ColumnLayout {
    id: view
    required property var host
    spacing: Style.space(10)
    function harnessName(tool) {
        return ({ pi: "Pi", opencode: "OpenCode", claude: "Claude Code", cursor: "Cursor", codex: "Codex CLI" })[tool] || tool
    }
    RowLayout {
        Layout.fillWidth: true
        Label {
            Layout.fillWidth: true
            text: (view.host.tab === 1 ? "Library" : "All skills") + "  ·  " + view.host.filtered.length
            color: Color.accent
            font.bold: true
        }
        ActionButton { text: "Select results"; enabled: !view.host.busy && view.host.filtered.some(function(row) { return !row.errors || row.errors.length === 0 }); onClicked: view.host.selectAll() }
        ActionButton { text: "Clear selection"; visible: view.host.selectedRows.length > 0; enabled: !view.host.busy; onClicked: view.host.selected = ({}) }
    }
    Label {
        Layout.fillWidth: true
        text: view.host.tab === 1
            ? "Library tracks source paths and managed links in this scope, plus any legacy copies. It is not a list of enabled skills."
            : "Highlighted badges show managed links in this scope. Found for shows discovery, not verified loading or compatibility."
        color: view.host.secondaryText
        font.pixelSize: Style.font.bodySmall
    }
    Label {
        Layout.fillWidth: true
        text: "Select results selects valid search results only. Searching clears selection. Click an invalid row for details; Enter opens details on a focused row."
        color: view.host.secondaryText
        font.pixelSize: Style.font.caption
    }
    ListView {
        id: skillList
        objectName: "skillList"
        Layout.fillWidth: true
        Layout.fillHeight: true
        clip: true
        spacing: Style.space(6)
        model: view.host.filtered
        Controls.ScrollBar.vertical: Controls.ScrollBar {}
        delegate: Rectangle {
            id: row
            required property var modelData
            readonly property bool chosen: view.host.selected[view.host.key(modelData)] === true
            readonly property bool invalid: !!modelData.errors && modelData.errors.length > 0
            readonly property var linkedTools: modelData.linked_targets || []
            readonly property var problemTools: Object.keys(modelData.link_issues || {})
            readonly property bool linked: linkedTools.length > 0
            readonly property bool linkWarning: problemTools.length > 0 || ["source changed", "source renamed", "needs attention"].indexOf(modelData.link_integrity || "") >= 0
            readonly property var discoveredTools: (modelData.tools || []).filter(function(tool) { return row.linkedTools.indexOf(tool) < 0 && row.problemTools.indexOf(tool) < 0 })
            width: skillList.width - Style.space(12)
            height: rowContent.implicitHeight + Style.space(22)
            color: chosen ? Style.selectedFillFor(Color.foreground, Color.accent)
                : rowMouse.containsMouse || activeFocus ? Style.hoverFillFor(Color.foreground, Color.accent)
                : Style.normalFillFor(Color.foreground, Color.accent)
            border.color: invalid || linkWarning ? Color.urgent : activeFocus || linked ? Color.accent : "transparent"
            border.width: activeFocus ? 2 : 1
            radius: Style.cornerRadius
            activeFocusOnTab: !view.host.busy
            Accessible.role: invalid ? Accessible.Button : Accessible.CheckBox
            Accessible.name: modelData.name
            Accessible.description: (invalid ? "Cannot select. Open details to review: " + modelData.errors.join("; ") : "Space selects this skill. Enter opens details.")
                + (linked ? " Managed links to " + linkedTools.map(view.harnessName).join(", ") + "." : "")
                + (linkWarning ? " Link or source needs attention. Open details for warnings." : "")
            Accessible.checkable: !invalid
            Accessible.checked: chosen
            Accessible.onPressAction: view.host.pick(modelData, !chosen)
            Accessible.onToggleAction: if (!invalid) view.host.pick(modelData, !chosen)
            Keys.onSpacePressed: view.host.pick(modelData, !chosen)
            Keys.onReturnPressed: view.host.showDetails(modelData)
            ColumnLayout {
                id: rowContent
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.margins: Style.space(11)
                spacing: Style.space(4)
                RowLayout {
                    Layout.fillWidth: true
                    Label { text: row.chosen ? "☑" : "☐"; color: Color.accent }
                    Label { Layout.fillWidth: true; text: row.modelData.name; font.bold: true; elide: Text.ElideRight; wrapMode: Text.NoWrap }
                    StatusBadge { text: "LINKED"; visible: row.linked }
                    Label {
                        text: row.invalid ? "CHECK FAILED"
                            : row.linkWarning ? String(row.modelData.link_integrity || "needs attention").toUpperCase()
                            : view.host.tab === 1 && !row.linked ? (row.modelData.mode === "copy" ? "LEGACY COPY" : "NO MANAGED LINKS") : ""
                        visible: text !== ""
                        color: row.invalid || row.linkWarning ? Color.urgent : view.host.secondaryText
                        font.pixelSize: Style.font.caption
                    }
                }
                Flow {
                    Layout.fillWidth: true
                    visible: row.linked
                    spacing: Style.space(6)
                    Label { text: "Linked to:"; color: Color.accent; font.bold: true; height: implicitHeight + Style.space(8); verticalAlignment: Text.AlignVCenter }
                    Repeater {
                        model: row.linkedTools
                        delegate: StatusBadge {
                            required property string modelData
                            text: view.harnessName(modelData)
                            Accessible.name: "Managed link to " + text
                        }
                    }
                }
                Flow {
                    Layout.fillWidth: true
                    visible: row.problemTools.length > 0
                    spacing: Style.space(6)
                    Repeater {
                        model: row.problemTools
                        delegate: StatusBadge {
                            required property string modelData
                            text: view.harnessName(modelData) + " · link needs attention"
                            warning: true
                        }
                    }
                }
                Label {
                    Layout.fillWidth: true
                    visible: view.host.tab === 0 && row.discoveredTools.length > 0
                    text: "Found for: " + row.discoveredTools.map(view.harnessName).join(", ") + " · discovered, not managed links"
                    color: view.host.secondaryText
                    font.pixelSize: Style.font.caption
                }
                Label {
                    Layout.fillWidth: true
                    text: row.invalid ? row.modelData.errors.join("; ") : row.modelData.mode === "copy" ? "Legacy copies: " + ((row.modelData.owned_targets || []).map(view.harnessName).join(", ") || "none") : (row.modelData.description || "Recorded original source")
                    color: row.invalid ? Color.urgent : view.host.secondaryText
                    font.pixelSize: Style.font.bodySmall
                    maximumLineCount: 2
                    elide: Text.ElideRight
                }
                Label {
                    Layout.fillWidth: true
                    text: view.host.displayPath(row.modelData.path || row.modelData.source)
                    color: row.linked ? Color.accent : view.host.secondaryText
                    font.bold: row.linked
                    font.pixelSize: Style.font.caption
                    elide: Text.ElideMiddle
                    wrapMode: Text.NoWrap
                }
            }
            MouseArea {
                id: rowMouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                enabled: !view.host.busy
                onClicked: { row.forceActiveFocus(); view.host.pick(row.modelData, !row.chosen) }
                onDoubleClicked: view.host.showDetails(row.modelData)
            }
        }
        Label {
            anchors.centerIn: parent
            width: parent.width - Style.space(40)
            horizontalAlignment: Text.AlignHCenter
            visible: skillList.count === 0
            color: view.host.secondaryText
            text: view.host.busy ? "Loading skills…"
                : view.host.rows.length > 0 ? "No search results. Clear or change the search to see your skills."
                : view.host.tab === 1 ? "No catalog entries in this scope. Select a skill in All skills, then link it."
                : "No skills found in the scanned locations. Scan a collection in Scope & sources, or use Link from path… for one skill."
        }
    }
}
