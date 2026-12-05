pragma ComponentBehavior: Bound
import QtQuick

Column {
    id: view
    required property var host
    required property var scrollView
    readonly property var theme: host.theme
    readonly property var preview: host.preview || ({})
    spacing: theme.space(7)
    function reveal(item) {
        if (!visible || !item.activeFocus) return
        let flick = scrollView.contentItem as Flickable
        if (!flick) return
        let y = item.mapToItem(flick.contentItem, 0, 0).y
        if (y < flick.contentY) flick.contentY = y
        else if (y + item.height > flick.contentY + flick.height) flick.contentY = Math.min(flick.contentHeight - flick.height, y + item.height - flick.height)
    }

    Label {
        theme: view.theme
        width: parent.width
        visible: view.host.previewOperation === "reconcile"
        text: view.preview.resuming ? "Resume the previously approved reconciliation. Recorded preservation choices stay unchanged. Review the remaining paths and retained evidence before applying."
            : view.preview.ready === false || view.host.maintenanceChoicesChanged ? "Choose preservation for every changed path, then request an updated preview. Review that new preview before applying. Choosing alone writes nothing."
            : "Ready for approval: unchanged entries will be restored and the selected external paths preserved. Released ownership will not be adopted again by recovery."
        color: view.host.secondaryText
    }
    Repeater {
        model: view.preview.conflicts || []
        delegate: Column {
            id: conflictRow
            required property var modelData
            width: view.width
            spacing: view.theme.space(5)
            Label { theme: view.theme; width: parent.width; text: conflictRow.modelData.path; color: view.theme.accent; wrapMode: Text.WrapAnywhere }
            ActionButton {
                theme: view.theme
                objectName: "preserveRecovery-" + conflictRow.modelData.path
                width: parent.width
                leftAlign: true
                text: (primary ? "☑  " : "☐  ") + "Preserve external changes at this path"
                primary: view.host.recoveryDispositions[conflictRow.modelData.path] === "preserve-external"
                enabled: !view.host.busy && !view.preview.resuming && (conflictRow.modelData.choices || []).indexOf("preserve-external") >= 0
                Accessible.role: Accessible.CheckBox
                Accessible.name: "Preserve external changes at " + conflictRow.modelData.path
                Accessible.checkable: true
                Accessible.checked: primary
                Accessible.onToggleAction: if (enabled) clicked()
                onActiveFocusChanged: view.reveal(this)
                onClicked: view.host.toggleRecoveryChoice(conflictRow.modelData.path)
            }
        }
    }
    Label { theme: view.theme; width: parent.width; visible: (view.preview.preservedPaths || []).length > 0; font.bold: true; text: view.preview.ready === false ? "Paths to preserve if explicitly approved" : "Preserved paths" }
    Label { theme: view.theme; width: parent.width; visible: (view.preview.preservedPaths || []).length > 0; text: (view.preview.preservedPaths || []).join("\n"); color: view.host.secondaryText; wrapMode: Text.WrapAnywhere }
    Label { theme: view.theme; width: parent.width; visible: (view.preview.ownershipCorrections || []).length > 0; font.bold: true; text: "Manager ownership to release" }
    Repeater {
        model: view.preview.ownershipCorrections || []
        delegate: Label {
            theme: view.theme
            required property var modelData
            width: view.width
            text: (modelData.action === "release-deployment-ownership" ? "Release managed deployment"
                : modelData.action === "release-adapter-ownership" ? "Release managed adapter"
                : modelData.action === "release-restriction-ownership" ? "Release whole-file restriction ownership" : modelData.action)
                + "\n" + modelData.path + (modelData.operationId ? "\nRecorded operation: " + modelData.operationId : "")
            color: view.host.secondaryText
            wrapMode: Text.WrapAnywhere
        }
    }
    Label {
        theme: view.theme
        width: parent.width
        visible: !!view.preview.evidencePath
        text: (view.preview.evidenceAction === "reuse" ? "Retain existing recovery evidence" : "Save recovery evidence on apply") + "\n" + (view.preview.evidencePath || "") + "\nThe original interrupted-operation record and approved preservation choices remain in this artifact."
        color: view.host.secondaryText
        font.pixelSize: view.theme.font.bodySmall
        wrapMode: Text.WrapAnywhere
    }
    Label {
        theme: view.theme
        width: parent.width
        visible: view.host.previewOperation === "prepare-downgrade"
        text: "Prepare for version " + (view.preview.targetVersion || "0.5.3") + ": the exact saved v1 catalog bytes and permissions will be restored. The removals below affect owned v2-only links or adapters. Original skills and protected legacy copies remain. V2-only registrations will be retired. This prepares state; it does not install an older application."
        color: view.host.secondaryText
    }
    ActionButton {
        theme: view.theme
        objectName: "confirmDowngrade"
        width: parent.width
        visible: view.host.previewOperation === "prepare-downgrade"
        text: (primary ? "☑  " : "☐  ") + "I reviewed the removals and exact v1 catalog restoration"
        primary: view.host.downgradeConfirmed
        enabled: !view.host.busy
        Accessible.role: Accessible.CheckBox
        Accessible.name: "Confirm reviewed removals and exact saved v1 catalog restoration for 0.5.3"
        Accessible.checkable: true
        Accessible.checked: primary
        Accessible.onToggleAction: if (enabled) clicked()
        onActiveFocusChanged: view.reveal(this)
        onClicked: view.host.downgradeConfirmed = !view.host.downgradeConfirmed
    }
}
