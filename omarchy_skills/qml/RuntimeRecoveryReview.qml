pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts

ColumnLayout {
    id: view
    required property var host
    required property var scrollView
    readonly property var theme: host.theme
    readonly property var recovery: host.runtimeRecovery
    readonly property var conflictPaths: (recovery.requiredDispositions || []).concat(Object.keys(host.runtimeDispositions)).filter(function(path, index, paths) { return paths.indexOf(path) === index })
    spacing: theme.space(8)
    function reveal(item) {
        if (!visible || !item.activeFocus) return
        let flick = scrollView.contentItem as Flickable
        if (!flick) return
        let y = item.mapToItem(flick.contentItem, 0, 0).y
        if (y < flick.contentY) flick.contentY = y
        else if (y + item.height > flick.contentY + flick.height) flick.contentY = Math.min(flick.contentHeight - flick.height, y + item.height - flick.height)
    }
    Label { theme: view.theme; Layout.fillWidth: true; font.bold: true; text: "Runtime field and filesystem recovery"; color: view.theme.accent }
    Label { theme: view.theme; Layout.fillWidth: true; text: "Store: " + (view.recovery.store || "unavailable") + "\n" + view.host.runtimeProfileLabel(view.recovery.profile) + "\nExternal progress: " + (view.recovery.externalProgress || "unknown") + " · Field state: " + (view.recovery.fieldState || "unknown"); wrapMode: Text.WrapAnywhere; color: view.host.secondaryText }
    Label { theme: view.theme; Layout.fillWidth: true; text: "Observed whole selection\n" + view.host.runtimeFieldText(view.recovery.observed); color: view.host.secondaryText; wrapMode: Text.WrapAnywhere }
    Dropdown {
        theme: view.theme; objectName: "runtimeFieldDisposition"; Layout.fillWidth: true; label: "Whole-field recovery"; value: view.host.runtimeFieldDisposition
        options: [{value: "restore-before", label: "Restore recorded before field"}, {value: "preserve-external", label: "Preserve observed external field"}]
        enabled: !view.host.busy; onActiveFocusChanged: view.reveal(this); onChanged: function(value) { view.host.changeRuntimeField(value) }
    }
    Label { theme: view.theme; Layout.fillWidth: true; text: "Previewed whole-field choice: " + (view.recovery.disposition === "restore-before" ? "Restore recorded before field" : view.recovery.disposition === "preserve-external" ? "Preserve observed external field" : "none") + "\n" + (view.recovery.compensationRequired ? "Field compensation is required" : "No field compensation is needed") + ". " + (view.recovery.structuralEffectsMayRemain ? "Settings structure additions may remain." : "No remaining structure additions disclosed.") + "\nEffective state and adoption: unknown"; color: view.host.secondaryText }
    Label { theme: view.theme; Layout.fillWidth: true; text: view.host.runtimeChoicesChanged || view.recovery.ready !== true ? "Choices are not approved. Choose every conflict and request an updated preview, then review it before applying." : "This fresh preview is ready for explicit approval. Evidence retention and field finalization can require approval with zero path changes."; color: view.host.secondaryText }
    Repeater {
        model: view.conflictPaths
        delegate: ColumnLayout {
            id: conflict
            required property string modelData
            Layout.fillWidth: true
            Label { theme: view.theme; Layout.fillWidth: true; text: conflict.modelData; color: view.theme.urgent; wrapMode: Text.WrapAnywhere }
            ActionButton {
                theme: view.theme; objectName: "preserveRuntime-" + conflict.modelData; Layout.fillWidth: true; leftAlign: true
                text: (primary ? "☑  " : "☐  ") + (view.host.runtimeRetainedDispositions[conflict.modelData] === "preserve-external" ? "Retain previously approved preservation" : "Preserve external changes at this exact path")
                primary: view.host.runtimeDispositions[conflict.modelData] === "preserve-external"; enabled: !view.host.busy && view.host.runtimeRetainedDispositions[conflict.modelData] !== "preserve-external"
                Accessible.role: Accessible.CheckBox; Accessible.name: "Preserve external changes at " + conflict.modelData; Accessible.checkable: true; Accessible.checked: primary; Accessible.onToggleAction: if (enabled) clicked()
                onActiveFocusChanged: view.reveal(this); onClicked: view.host.toggleRuntimeConflict(conflict.modelData)
            }
        }
    }
    Label { theme: view.theme; Layout.fillWidth: true; visible: (view.recovery.preservedPaths || []).length > 0; text: "Disclosed preservation paths (only explicit choices are submitted):\n" + (view.recovery.preservedPaths || []).join("\n"); color: view.host.secondaryText; wrapMode: Text.WrapAnywhere }
    Label { theme: view.theme; Layout.fillWidth: true; visible: (view.recovery.ownershipCorrections || []).length > 0; text: "Ownership corrections:\n" + JSON.stringify(view.recovery.ownershipCorrections || [], null, 2); color: view.host.secondaryText; wrapMode: Text.WrapAnywhere }
    Repeater {
        model: view.recovery.filesystemReadback || []
        delegate: Label {
            required property var modelData
            theme: view.theme; Layout.fillWidth: true
            text: modelData.path + "\nState: " + modelData.state + " · identity drift: " + JSON.stringify(modelData.identityDrift) + "\nObserved hash: " + modelData.observedHash + "\nObserved identity: " + JSON.stringify(modelData.observedIdentity)
            color: view.host.secondaryText; wrapMode: Text.WrapAnywhere; font.pixelSize: view.theme.font.bodySmall
        }
    }
    Label { theme: view.theme; Layout.fillWidth: true; text: "Retain recovery approval evidence:\n" + (view.recovery.evidencePath || "unavailable") + "\nThe external writer is reconciled together with filesystem ownership. Filesystem-only recovery cannot finalize this transaction. No journal helper paths are executed."; color: view.host.secondaryText; wrapMode: Text.WrapAnywhere }
}
