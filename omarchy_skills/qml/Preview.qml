pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts

ColumnLayout {
    id: view
    required property var host
    readonly property var theme: host.theme
    readonly property var compatibilityNotes: host.preview ? (host.preview.compatibilityWarnings || []) : []
    readonly property int changeCount: host.preview ? (host.preview.changes || []).length : 0
    spacing: view.theme.space(14)
    onVisibleChanged: if (visible) Qt.callLater(function() { if (view.visible) cancelButton.forceActiveFocus() })
    RowLayout {
        Layout.fillWidth: true
        Label { theme: view.theme; Layout.fillWidth: true; text: view.host.previewOperation === "recover" ? "Review strict recovery" : view.host.previewOperation === "reconcile" && view.host.preview && view.host.preview.resuming ? "Resume reconciliation" : view.host.preview ? view.host.preview.title : "Review changes"; font.pixelSize: view.theme.space(24); font.bold: true }
        ActionButton { id: cancelButton; theme: view.theme; text: "Cancel"; enabled: !view.host.busy; onClicked: view.host.cancelDialog() }
    }
    Label { theme: view.theme;
        Layout.fillWidth: true
        text: view.host.preview ? view.changeCount + " planned path changes · " + (view.host.preview.project ? "Project: " + view.host.displayPath(view.host.preview.project) : "User-wide") + " · Not applied" : ""
        color: view.theme.accent
    }
    Controls.ScrollView {
        id: previewScroll
        Layout.fillWidth: true
        Layout.fillHeight: true
        contentWidth: availableWidth
        clip: true
        Column {
            width: parent.width
            spacing: view.theme.space(7)
            Label { theme: view.theme; width: parent.width; text: view.changeCount === 0 && view.host.maintenancePreview && view.host.preview && view.host.preview.evidencePath ? "No restoration path changes remain. Applying still finalizes recovery and retains its evidence." : view.changeCount === 0 ? "No changes are needed. Cancel to return without writing anything." : "Each entry below is a path change, not a skill count. It can create or remove a link, update catalog/settings data, or change a managed folder. Read its reason before applying."; color: view.host.secondaryText }
            MaintenanceReview { width: parent.width; host: view.host; scrollView: previewScroll; visible: view.host.maintenancePreview }
            Label { theme: view.theme; width: parent.width; visible: view.compatibilityNotes.length > 0; text: "Potential compatibility issues"; color: view.theme.urgent; font.bold: true }
            Label { theme: view.theme; width: parent.width; visible: view.compatibilityNotes.length > 0; text: view.compatibilityNotes.join("\n\n"); color: view.host.secondaryText }
            Repeater {
                model: view.host.preview ? view.host.preview.changes : []
                delegate: Rectangle {
                    id: changeRow
                    required property var modelData
                    width: parent.width
                    height: changeContent.implicitHeight + view.theme.space(22)
                    color: view.theme.normalFillFor(view.theme.foreground, view.theme.accent)
                    radius: view.theme.cornerRadius
                    ColumnLayout {
                        id: changeContent
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: view.theme.space(11)
                        spacing: view.theme.space(4)
                        Label { theme: view.theme; Layout.fillWidth: true; text: changeRow.modelData.action.toUpperCase() + "  " + changeRow.modelData.path; color: view.theme.accent }
                        Label { theme: view.theme; Layout.fillWidth: true; visible: !!changeRow.modelData.target; text: changeRow.modelData.target ? "Links to: " + changeRow.modelData.target : ""; color: view.host.secondaryText }
                        Label { theme: view.theme; Layout.fillWidth: true; text: changeRow.modelData.reason; color: view.host.secondaryText; font.pixelSize: view.theme.font.bodySmall }
                    }
                }
            }
            Label { theme: view.theme; width: parent.width; text: view.host.preview ? (view.host.preview.warnings || []).filter(function(note) { return view.compatibilityNotes.indexOf(note) < 0 }).join("\n\n") : ""; color: view.host.secondaryText; font.pixelSize: view.theme.font.bodySmall }
        }
    }
    ColumnLayout {
        Layout.fillWidth: true
        Label { theme: view.theme; Layout.fillWidth: true; text: "Only this exact preview will be applied. Approval expires in five minutes."; color: view.host.secondaryText; font.pixelSize: view.theme.font.bodySmall }
        Flow {
            Layout.fillWidth: true
            spacing: view.theme.space(7)
            ActionButton { theme: view.theme; text: "Cancel"; enabled: !view.host.busy; onClicked: view.host.cancelDialog() }
            ActionButton {
                theme: view.theme
                objectName: "updateRecoveryPreview"
                text: "Request updated preview"
                visible: view.host.previewOperation === "reconcile" && view.host.preview && !view.host.preview.resuming && (view.host.preview.conflicts || []).length > 0
                enabled: !view.host.busy && view.host.conflictChoicesComplete && (view.host.maintenanceChoicesChanged || view.host.preview.ready !== true)
                onClicked: view.host.reviewRecoveryChoices()
            }
            ActionButton {
                theme: view.theme
                objectName: "applyChanges"
                text: view.host.previewOperation === "prepare-downgrade" ? "Prepare downgrade to 0.5.3"
                    : view.host.previewOperation === "reconcile" ? "Apply reconciliation"
                    : view.host.previewOperation === "recover" ? "Apply strict recovery"
                    : view.changeCount > 0 ? "Apply changes" : "Nothing to apply"
                primary: true
                enabled: view.host.canApprovePreview
                onClicked: view.host.approve()
            }
        }
    }
}
