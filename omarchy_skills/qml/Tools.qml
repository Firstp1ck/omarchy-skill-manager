import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts

Controls.ScrollView {
    id: view
    required property var host
    readonly property var theme: host.theme
    contentWidth: availableWidth
    clip: true
    onVisibleChanged: if (!visible) { disableTool.close(); restoreOperation.close() }
    ColumnLayout {
        width: parent.width
        spacing: view.theme.space(18)
        Label { theme: view.theme; text: "Restrictions & recovery"; color: view.theme.accent; font.bold: true }
        Label { theme: view.theme; Layout.fillWidth: true; text: "Change supported coding-tool settings without deleting skills or links. Cursor restriction is not supported. A settings change does not prove that a skill is disabled: start a fresh tool session and check. Overrides and already-loaded instructions can limit its effect."; color: view.host.secondaryText }
        Label { theme: view.theme; text: "Restrict a skill in one tool"; font.bold: true }
        Label { theme: view.theme; text: "Exact skill name" }
        Field { theme: view.theme; id: disableName; Accessible.name: "Exact skill name"; Layout.fillWidth: true; placeholderText: "Skill name"; enabled: !view.host.busy }
        Dropdown { theme: view.theme;
            id: disableTool
            objectName: "disableTool"
            Layout.fillWidth: true
            label: "Coding tool"
            value: "pi"
            options: [{ value: "pi", label: "Pi" }, { value: "opencode", label: "OpenCode" }, { value: "claude", label: "Claude Code" }, { value: "codex", label: "Codex CLI" }]
            enabled: !view.host.busy
            onChanged: function(value) { disableTool.value = value }
        }
        ActionButton { theme: view.theme; text: "Preview restriction"; enabled: !view.host.busy && disableName.text.trim() !== ""; onClicked: view.host.requestPreview({ operation: "disable", names: [disableName.text.trim()], tool: disableTool.value }) }
        Label { theme: view.theme; text: "Undo a recorded restriction"; font.bold: true }
        Dropdown { theme: view.theme;
            id: restoreOperation
            objectName: "restoreOperation"
            Layout.fillWidth: true
            label: "Recorded operation"
            value: ""
            options: (view.host.inventoryData.policy_operations || []).map(function(op) { return { value: op.id, label: op.tool + " · " + op.names.join(", ") + " · " + op.id } })
            enabled: !view.host.busy && options.length > 0
            onChanged: function(value) { restoreOperation.value = value }
        }
        Label { theme: view.theme; Layout.fillWidth: true; visible: (view.host.inventoryData.policy_operations || []).length === 0; text: "No native restriction changes to restore."; color: view.host.secondaryText }
        ActionButton { theme: view.theme;
            text: "Preview settings restore"
            enabled: !view.host.busy && (view.host.inventoryData.policy_operations || []).some(function(op) { return op.id === restoreOperation.value })
            onClicked: view.host.requestPreview({ operation: "enable", operationId: restoreOperation.value })
        }
        Label { theme: view.theme; Layout.fillWidth: true; text: "Undo newer restrictions first. Restore returns to the settings recorded before that operation; it does not remove pre-existing restrictions. Intervening user edits are never overwritten."; color: view.host.secondaryText; font.pixelSize: view.theme.font.bodySmall }
        Label { theme: view.theme; text: "Interrupted operation"; font.bold: true }
        Label { theme: view.theme; Layout.fillWidth: true; text: "Use recovery only after an interrupted write. It reviews restoration of the last transaction's recorded paths, not a general undo history. Recovery refuses intervening edits."; color: view.host.secondaryText }
        ActionButton { theme: view.theme; text: "Preview recovery"; enabled: !view.host.busy; onClicked: view.host.requestPreview({ operation: "recover" }) }
    }
}
