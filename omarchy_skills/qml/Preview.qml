pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts

ColumnLayout {
    id: view
    required property var host
    readonly property var theme: host.theme
    readonly property var compatibilityNotes: host.preview ? (host.preview.compatibilityWarnings || []) : []
    readonly property var activation: host.previewOperation === "native-activation" && host.preview && typeof host.preview.activation === "object" ? host.preview.activation : null
    readonly property var nativeCells: activation ? (activation.cells || []) : []
    readonly property int nativePageSize: 25
    readonly property var nativePage: nativeCells.slice(host.nativeReviewPage * nativePageSize, (host.nativeReviewPage + 1) * nativePageSize)
    readonly property int changeCount: host.preview ? (host.preview.changes || []).length : 0
    spacing: view.theme.space(14)
    onVisibleChanged: if (visible) Qt.callLater(function() { if (view.visible) cancelButton.forceActiveFocus() })
    RowLayout {
        Layout.fillWidth: true
        Label { theme: view.theme; Layout.fillWidth: true; text: view.host.previewOperation === "recover" ? "Review strict recovery" : view.host.previewOperation === "reconcile" && view.host.preview && view.host.preview.resuming ? "Resume reconciliation" : view.host.preview ? view.host.preview.title : "Review changes"; font.pixelSize: view.theme.space(24); font.bold: true }
        ActionButton { id: cancelButton; theme: view.theme; text: view.activation || view.host.runtimePreview ? "Back to choices" : "Cancel"; enabled: !view.host.busy; onClicked: view.host.returnFromPreview() }
    }
    Label { theme: view.theme;
        Layout.fillWidth: true
        text: view.host.preview ? (view.host.previewOperation === "runtime-profile" ? "Whole saved profile update · shared across projects · awaiting approval"
            : view.host.previewOperation === "runtime-recovery" ? "Runtime field and filesystem recovery · awaiting approval"
            : view.changeCount + " planned path changes · " + (view.host.preview.project ? "Project: " + view.host.displayPath(view.host.preview.project) : "User-wide") + " · Not applied") : ""
        color: view.theme.accent
    }
    Controls.ScrollView {
        id: previewScroll
        objectName: "previewScroll"
        Layout.fillWidth: true
        Layout.fillHeight: true
        contentWidth: availableWidth
        clip: true
        Column {
            width: parent.width
            spacing: view.theme.space(7)
            Label { theme: view.theme; width: parent.width; text: view.activation && view.activation.ready === false ? "This batch is blocked. No approval token was issued. Review each cell’s reason before changing the selection." : view.host.runtimePreview ? "This preview includes an external runtime writer. Zero filesystem changes can still save a whole profile or finalize recovery. Approval applies only to this exact retained preview; no implicit replanning occurs." : view.changeCount === 0 && view.host.maintenancePreview && view.host.preview && view.host.preview.evidencePath ? "No restoration path changes remain. Applying still finalizes recovery and retains its evidence." : view.changeCount === 0 ? "No changes are needed. Cancel to return without writing anything." : "Each entry below is a path change, not a skill count. It can create or remove a link, update catalog/settings data, or change a managed folder. Read its reason before applying."; color: view.host.secondaryText }
            RuntimeProfileSummary { width: parent.width; host: view.host; metadata: view.host.preview ? (view.host.preview.runtimeProfile || ({})) : ({}); visible: view.host.previewOperation === "runtime-profile" }
            Column {
                width: parent.width
                spacing: view.theme.space(7)
                visible: view.host.previewOperation === "runtime-profile"
                Repeater {
                    model: view.host.preview && view.host.preview.runtimeProfile ? (view.host.preview.runtimeProfile.visible || []) : []
                    delegate: Label {
                        required property var modelData
                        theme: view.theme; width: parent.width
                        text: modelData.name + " · " + (modelData.selectable ? "selectable" : "blocked for new selection") + "\nSource IDs: " + (modelData.sourceIds || []).join(", ") + "\n" + (modelData.paths || []).join("\n") + "\n" + (modelData.reasons || []).join("\n")
                        color: view.host.secondaryText; wrapMode: Text.WrapAnywhere
                    }
                }
            }
            RuntimeRecoveryReview { width: parent.width; host: view.host; scrollView: previewScroll; visible: view.host.previewOperation === "runtime-recovery" }
            Column {
                objectName: "nativePreviewReview"
                width: parent.width
                spacing: view.theme.space(8)
                visible: !!view.activation
                Label { theme: view.theme; width: parent.width; text: view.activation ? "Native intent · " + view.activation.selection + " · " + view.nativeCells.length + " exact cells · " + (view.activation.ready === false ? "Blocked · no changes applied" : "Not applied") : ""; color: view.activation && view.activation.ready === false ? view.theme.urgent : view.theme.accent; font.bold: true }
                Label { theme: view.theme; width: parent.width; text: view.activation ? "Configured local snapshot: " + (view.activation.configuredLocalSnapshot || []).join(", ") + "\nRuntime: not verified · " + (view.activation.freshness || "not-applied") : ""; color: view.host.secondaryText }
                Label { theme: view.theme; width: parent.width; visible: !!view.activation && !!view.activation.environmentFingerprint; text: view.activation ? "Environment fingerprint: " + (view.activation.environmentFingerprint || "") : ""; color: view.host.secondaryText; font.pixelSize: view.theme.font.caption; wrapMode: Text.WrapAnywhere }
                Label { theme: view.theme; width: parent.width; text: "Configured On or Off describes saved native settings. Running sessions may still use previously loaded instructions. Inspection versions do not verify runtime adoption."; color: view.host.secondaryText; font.pixelSize: view.theme.font.bodySmall }
                Row {
                    spacing: view.theme.space(7)
                    visible: view.nativeCells.length > view.nativePageSize
                    ActionButton { theme: view.theme; objectName: "nativePreviousPage"; text: "Previous cells"; enabled: view.host.nativeReviewPage > 0; onClicked: view.host.nativeReviewPage-- }
                    ActionButton { theme: view.theme; objectName: "nativeNextPage"; text: "Next cells"; enabled: (view.host.nativeReviewPage + 1) * view.nativePageSize < view.nativeCells.length; onClicked: view.host.nativeReviewPage++ }
                }
                Label { theme: view.theme; width: parent.width; text: "Cells " + (view.nativeCells.length ? view.host.nativeReviewPage * view.nativePageSize + 1 : 0) + "–" + Math.min((view.host.nativeReviewPage + 1) * view.nativePageSize, view.nativeCells.length) + " of " + view.nativeCells.length; color: view.host.secondaryText; font.pixelSize: view.theme.font.caption }
                Repeater {
                    model: view.nativePage
                    delegate: Rectangle {
                        id: nativeCell
                        required property var modelData
                        width: parent.width
                        height: nativeDetails.implicitHeight + view.theme.space(20)
                        color: view.theme.normalFillFor(view.theme.foreground, view.theme.accent)
                        radius: view.theme.cornerRadius
                        border.color: modelData.configuredState === "blocked" ? view.theme.urgent : view.theme.border
                        Column {
                            id: nativeDetails
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.margins: view.theme.space(10)
                            spacing: view.theme.space(5)
                            Label { theme: view.theme; width: parent.width; text: view.host.sourceName(nativeCell.modelData.sourceId) + " · " + nativeCell.modelData.environmentId; font.bold: true; color: view.theme.accent }
                            Label { theme: view.theme; width: parent.width; text: nativeCell.modelData.sourceId; color: view.host.secondaryText; font.pixelSize: view.theme.font.caption }
                            Label { theme: view.theme; width: parent.width; text: "Proposed saved intent: " + nativeCell.modelData.savedIntent + " · Native configuration: " + nativeCell.modelData.configuredState + "\n" + nativeCell.modelData.freshness + " · Runtime: not verified"; color: nativeCell.modelData.configuredState === "blocked" ? view.theme.urgent : view.host.secondaryText }
                            Label { theme: view.theme; width: parent.width; visible: text !== ""; text: (nativeCell.modelData.reasons || []).join("\n"); color: view.theme.urgent }
                            Label { theme: view.theme; width: parent.width; visible: !!nativeCell.modelData.affectedScope; text: "Scope: " + (nativeCell.modelData.affectedScope || "") + " · Native version: " + (nativeCell.modelData.version || "not observed") + "\nSettings: " + (nativeCell.modelData.configPath || "none") + (nativeCell.modelData.logicalConfig ? "\nLogical settings: " + nativeCell.modelData.logicalConfig : ""); color: view.host.secondaryText; font.pixelSize: view.theme.font.bodySmall }
                            Label { theme: view.theme; width: parent.width; visible: (nativeCell.modelData.nativeSelectors || []).length > 0; text: "Native selectors: " + (nativeCell.modelData.nativeSelectors || []).map(function(selector) { return selector.kind + ": " + selector.value }).join("; "); color: view.host.secondaryText }
                            Label { theme: view.theme; width: parent.width; visible: !!nativeCell.modelData.exposure; text: "Managed exposure: " + (nativeCell.modelData.exposure || "unknown") + "\nAffected readers: " + (nativeCell.modelData.affectedReaders || []).join(", "); color: view.host.secondaryText }
                            Label { theme: view.theme; width: parent.width; visible: (nativeCell.modelData.observedExposure || []).length > 0; text: "Observed loading routes:\n" + (nativeCell.modelData.observedExposure || []).map(function(route) { return route.name + " · " + route.kind + "\n" + route.path + "\nPhysical: " + route.physical + "\nCanonical: " + route.canonical }).join("\n\n"); color: view.host.secondaryText; font.pixelSize: view.theme.font.bodySmall }
                        }
                    }
                }
                Label { theme: view.theme; width: parent.width; visible: !!view.activation && (view.activation.otherEnvironments || []).length > 0; text: view.activation ? "Other environments:\n" + (view.activation.otherEnvironments || []).map(function(entry) { return entry.environmentId + " · " + entry.availability + " · " + (entry.reasons || []).join("; ") }).join("\n") : ""; color: view.host.secondaryText }
            }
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
        Label { theme: view.theme; Layout.fillWidth: true; text: view.activation && view.activation.ready === false ? "No apply token was issued. Return to the choices to request a new preview." : "Only this exact preview will be applied. Approval expires in five minutes."; color: view.host.secondaryText; font.pixelSize: view.theme.font.bodySmall }
        Flow {
            Layout.fillWidth: true
            spacing: view.theme.space(7)
            ActionButton { theme: view.theme; text: view.activation || view.host.runtimePreview ? "Back to choices" : "Cancel"; enabled: !view.host.busy; onClicked: view.host.returnFromPreview() }
            ActionButton {
                theme: view.theme; objectName: "updateRuntimeRecoveryPreview"; text: "Request updated recovery preview"
                visible: view.host.previewOperation === "runtime-recovery"
                enabled: !view.host.busy && view.host.runtimeConflictsComplete && (view.host.runtimeChoicesChanged || view.host.runtimeRecovery.ready !== true)
                onClicked: view.host.submitRuntimeRecovery()
            }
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
                text: view.activation && view.activation.ready === false ? "Blocked" : view.host.previewOperation === "prepare-downgrade" ? "Prepare downgrade to 0.5.3"
                    : view.host.previewOperation === "reconcile" ? "Apply reconciliation"
                    : view.host.previewOperation === "recover" ? "Apply strict recovery"
                    : view.host.previewOperation === "runtime-profile" ? "Save whole profile"
                    : view.host.previewOperation === "runtime-recovery" ? "Apply runtime recovery"
                    : view.changeCount > 0 ? "Apply changes" : "Nothing to apply"
                primary: true
                enabled: view.host.canApprovePreview
                onClicked: view.host.approve()
            }
        }
    }
}
