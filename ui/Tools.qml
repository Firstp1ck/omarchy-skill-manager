import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import qs.Commons
import qs.Ui as NativeUi

Controls.ScrollView {
    id: view
    required property var host
    contentWidth: availableWidth
    clip: true
    onVisibleChanged: if (!visible) { disableTool.close(); restoreOperation.close() }
    ColumnLayout {
        width: parent.width
        spacing: Style.space(18)
        Label { text: "Restrictions & recovery"; color: Color.accent; font.bold: true }
        Label { Layout.fillWidth: true; text: "Change supported coding-tool settings without deleting skills or links. Cursor restriction is not supported. A settings change does not prove that a skill is disabled: start a fresh tool session and check. Overrides and already-loaded instructions can limit its effect."; color: view.host.secondaryText }
        Label { text: "Restrict a skill in one tool"; font.bold: true }
        Label { text: "Exact skill name" }
        Field { id: disableName; Accessible.name: "Exact skill name"; Layout.fillWidth: true; placeholderText: "Skill name"; enabled: !view.host.busy }
        NativeUi.Dropdown {
            id: disableTool
            Layout.fillWidth: true
            label: "Coding tool"
            value: "pi"
            options: [{ value: "pi", label: "Pi" }, { value: "opencode", label: "OpenCode" }, { value: "claude", label: "Claude Code" }, { value: "codex", label: "Codex CLI" }]
            enabled: !view.host.busy
            onChanged: function(value) { disableTool.value = value }
        }
        ActionButton { text: "Preview restriction"; enabled: !view.host.busy && disableName.text.trim() !== ""; onClicked: view.host.requestPreview({ operation: "disable", names: [disableName.text.trim()], tool: disableTool.value }) }
        Label { text: "Undo a recorded restriction"; font.bold: true }
        NativeUi.Dropdown {
            id: restoreOperation
            Layout.fillWidth: true
            label: "Recorded operation"
            value: ""
            options: (view.host.inventoryData.policy_operations || []).map(function(op) { return { value: op.id, label: op.tool + " · " + op.names.join(", ") + " · " + op.id } })
            enabled: !view.host.busy && options.length > 0
            onChanged: function(value) { restoreOperation.value = value }
        }
        Label { Layout.fillWidth: true; visible: (view.host.inventoryData.policy_operations || []).length === 0; text: "No native restriction changes to restore."; color: view.host.secondaryText }
        ActionButton {
            text: "Preview settings restore"
            enabled: !view.host.busy && (view.host.inventoryData.policy_operations || []).some(function(op) { return op.id === restoreOperation.value })
            onClicked: view.host.requestPreview({ operation: "enable", operationId: restoreOperation.value })
        }
        Label { Layout.fillWidth: true; text: "Undo newer restrictions first. Restore returns to the settings recorded before that operation; it does not remove pre-existing restrictions. Intervening user edits are never overwritten."; color: view.host.secondaryText; font.pixelSize: Style.font.bodySmall }
        Label { text: "Interrupted operation"; font.bold: true }
        Label { Layout.fillWidth: true; text: "Use recovery only after an interrupted write. It reviews restoration of the last transaction's recorded paths, not a general undo history. Recovery refuses intervening edits."; color: view.host.secondaryText }
        ActionButton { text: "Preview recovery"; enabled: !view.host.busy; onClicked: view.host.requestPreview({ operation: "recover" }) }
    }
}
