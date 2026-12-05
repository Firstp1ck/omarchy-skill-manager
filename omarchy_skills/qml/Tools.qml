pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts

Controls.ScrollView {
    id: view
    objectName: "recoveryScroll"
    required property var host
    readonly property var theme: host.theme
    readonly property var recovery: host.recovery
    contentWidth: availableWidth
    clip: true
    onVisibleChanged: if (!visible) restoreOperation.close()
    function reveal(item) {
        if (!visible || !item.activeFocus) return
        let flick = view.contentItem as Flickable
        if (!flick) return
        let y = item.mapToItem(flick.contentItem, 0, 0).y
        if (y < flick.contentY) flick.contentY = y
        else if (y + item.height > flick.contentY + flick.height) flick.contentY = Math.min(flick.contentHeight - flick.height, y + item.height - flick.height)
    }
    ColumnLayout {
        width: parent.width
        spacing: view.theme.space(14)
        Label { theme: view.theme; text: "Recovery & maintenance"; color: view.theme.accent; font.bold: true }
        Label { theme: view.theme; text: "Whole saved runtime profiles"; font.bold: true }
        Label { theme: view.theme; Layout.fillWidth: true; text: "Edit a global or exact provider/model default through the qualified utility. Profiles affect all consumers of the shared store across projects. Effective state, current sessions and adoption remain unknown. Native cell intent and source links have separate controls."; color: view.host.secondaryText }
        ActionButton { id: runtimeProfile; theme: view.theme; objectName: "editRuntimeProfile"; text: "Edit saved runtime profile…"; enabled: !view.host.busy; onActiveFocusChanged: view.reveal(this); onClicked: view.host.beginRuntime(false, runtimeProfile) }
        Label { theme: view.theme; text: "Interrupted operation"; font.bold: true }
        Label { theme: view.theme; Layout.fillWidth: true; text: "Status: " + view.recovery.status + " · " + (view.recovery.writes_blocked ? "writes blocked" : "no recovery write block") + (view.recovery.write_block_reason ? "\n" + view.recovery.write_block_reason : ""); color: view.recovery.writes_blocked ? view.theme.urgent : view.host.secondaryText }
        Label { theme: view.theme; Layout.fillWidth: true; text: "Use recovery only after an interrupted write. It reviews restoration of the last transaction's recorded paths, not a general undo history. Strict recovery refuses intervening edits. Review conflicts to explicitly preserve changed paths and release their manager ownership. There is no force-clear action."; color: view.host.secondaryText }
        ActionButton { id: runtimeRecovery; theme: view.theme; objectName: "reviewRuntimeRecovery"; text: "Review runtime recovery…"; visible: view.recovery.version === 3 || view.host.runtimeProfiles.recovery.available === true; enabled: !view.host.busy && !view.host.demo && view.host.runtimeProfiles.recovery.available === true; onActiveFocusChanged: view.reveal(this); onClicked: view.host.beginRuntime(true, runtimeRecovery) }
        Label { theme: view.theme; Layout.fillWidth: true; visible: view.recovery.version === 3 || view.host.runtimeProfiles.recovery.available === true; text: "This transaction includes an external runtime writer. Filesystem-only recovery cannot finalize it.\n" + (view.host.runtimeProfiles.recovery.reasons || []).join("\n"); color: view.theme.urgent }
        ActionButton { id: strictRecovery; theme: view.theme; objectName: "previewRecovery"; text: "Preview recovery"; enabled: !view.host.busy && view.recovery.version !== 3 && view.recovery.pending === true && view.recovery.status === "recoverable"; onActiveFocusChanged: view.reveal(strictRecovery); onClicked: view.host.requestPreview({ operation: "recover" }, strictRecovery) }
        ActionButton {
            id: reconcileRecovery
            theme: view.theme
            objectName: "reviewRecoveryConflicts"
            text: view.recovery.version === 2 ? "Resume reconciliation…" : "Review recovery conflicts…"
            enabled: !view.host.busy && view.recovery.version !== 3 && view.host.reconciliation.available === true
            onActiveFocusChanged: view.reveal(reconcileRecovery)
            onClicked: view.host.requestPreview({ operation: "reconcile" }, reconcileRecovery)
        }
        Label { theme: view.theme; Layout.fillWidth: true; text: view.host.reconciliation.reason || "No interrupted transaction needs reconciliation."; color: view.host.secondaryText }
        Repeater {
            model: view.recovery.conflicts || []
            delegate: Label { theme: view.theme; required property var modelData; Layout.fillWidth: true; text: (modelData.path || "Journal") + " · " + modelData.code + "\n" + modelData.message; color: view.theme.urgent }
        }
        Repeater {
            model: view.recovery.paths || []
            delegate: Label {
                theme: view.theme
                required property var modelData
                Layout.fillWidth: true
                text: modelData.path + "\nObserved: " + modelData.observed_state + " · " + (view.recovery.status === "completed" ? "completed evidence; no restore pending" : modelData.restore_eligible ? "eligible for strict restore review" : "restore blocked")
                    + "\nBefore: " + (modelData.before_hash || "absent") + "\nAfter: " + (modelData.after_hash || "absent") + "\nObserved hash: " + (modelData.observed_hash || "unavailable")
                color: view.host.secondaryText
                font.pixelSize: view.theme.font.bodySmall
            }
        }
        Label { theme: view.theme; Layout.fillWidth: true; visible: (view.host.inventoryData.warnings || []).length > 0; text: (view.host.inventoryData.warnings || []).join("\n\n"); color: view.host.inventoryData.readOnly ? view.theme.urgent : view.host.secondaryText; font.pixelSize: view.theme.font.bodySmall }
        Label { theme: view.theme; text: "Prepare downgrade"; font.bold: true }
        Label { theme: view.theme; Layout.fillWidth: true; text: "Review changes needed for version 0.5.3: remove eligible owned v2-only links and adapters, retire v2-only registrations, and restore the exact saved v1 catalog. Original skills stay in place. A preview may require cleanup first."; color: view.host.secondaryText }
        ActionButton {
            id: prepareDowngrade
            theme: view.theme
            objectName: "prepareDowngrade"
            text: "Prepare downgrade to 0.5.3…"
            enabled: !view.host.busy && view.host.downgrade.available === true
            onActiveFocusChanged: view.reveal(prepareDowngrade)
            onClicked: view.host.requestPreview({ operation: "prepare-downgrade" }, prepareDowngrade)
        }
        Label { theme: view.theme; Layout.fillWidth: true; text: view.host.downgrade.reason; color: view.host.secondaryText }
        Label { theme: view.theme; Layout.fillWidth: true; text: "Native activation and runtime profiles require their own qualified previews. Linking does not prove that a skill is enabled; removing a link does not prove that a skill is disabled. Existing restrictions are retained during migration."; color: view.host.secondaryText }
        Label { theme: view.theme; text: "Restore a recorded legacy operation"; font.bold: true }
        Dropdown {
            theme: view.theme
            id: restoreOperation
            objectName: "restoreOperation"
            Layout.fillWidth: true
            label: "Recorded operation"
            value: ""
            options: (view.host.inventoryData.policy_operations || []).map(function(op) { return { value: op.id, label: op.tool + " · " + op.names.join(", ") + " · " + op.id } })
            enabled: !view.host.busy && options.length > 0
            onChanged: function(value) { restoreOperation.value = value }
        }
        Label { theme: view.theme; Layout.fillWidth: true; visible: (view.host.inventoryData.policy_operations || []).length === 0; text: "No legacy restriction operations recorded in this scope."; color: view.host.secondaryText }
        ActionButton {
            theme: view.theme
            objectName: "restoreLegacyOperation"
            text: "Preview whole operation restore"
            enabled: !view.host.busy && (view.host.canWrite || view.host.canLegacyWrite) && (view.host.inventoryData.policy_operations || []).some(function(op) { return op.id === restoreOperation.value })
            onClicked: view.host.requestPreview({ operation: view.host.canLegacyWrite ? "legacy-enable" : "legacy-restore", operationId: restoreOperation.value })
        }
        Label { theme: view.theme; Layout.fillWidth: true; text: "Restore applies to the entire recorded operation, not one environment cell. Undo newer overlapping operations first. It does not remove pre-existing restrictions. Intervening user edits are never overwritten."; color: view.host.secondaryText; font.pixelSize: view.theme.font.bodySmall }
    }
}
