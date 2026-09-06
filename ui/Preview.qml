pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import qs.Commons

ColumnLayout {
    id: view
    required property var host
    readonly property var compatibilityNotes: host.preview ? (host.preview.compatibilityWarnings || []) : []
    readonly property int changeCount: host.preview ? host.preview.changes.length : 0
    spacing: Style.space(14)
    RowLayout {
        Layout.fillWidth: true
        Label { Layout.fillWidth: true; text: view.host.preview ? view.host.preview.title : "Review changes"; font.pixelSize: Style.space(24); font.bold: true }
        ActionButton { text: "Cancel"; enabled: !view.host.busy; onClicked: view.host.cancelDialog() }
    }
    Label {
        Layout.fillWidth: true
        text: view.host.preview ? view.changeCount + " planned path changes · " + (view.host.preview.project ? "Project: " + view.host.displayPath(view.host.preview.project) : "User-wide") + " · Not applied" : ""
        color: Color.accent
    }
    Controls.ScrollView {
        Layout.fillWidth: true
        Layout.fillHeight: true
        contentWidth: availableWidth
        clip: true
        Column {
            width: parent.width
            spacing: Style.space(7)
            Label { width: parent.width; text: view.changeCount === 0 ? "No changes are needed. Cancel to return without writing anything." : "Each entry below is a path change, not a skill count. It can create or remove a link, update catalog/settings data, or change a managed folder. Read its reason before applying."; color: view.host.secondaryText }
            Label { width: parent.width; visible: view.compatibilityNotes.length > 0; text: "Potential compatibility issues"; color: Color.urgent; font.bold: true }
            Label { width: parent.width; visible: view.compatibilityNotes.length > 0; text: view.compatibilityNotes.join("\n\n"); color: view.host.secondaryText }
            Repeater {
                model: view.host.preview ? view.host.preview.changes : []
                delegate: Rectangle {
                    id: changeRow
                    required property var modelData
                    width: parent.width
                    height: changeContent.implicitHeight + Style.space(22)
                    color: Style.normalFillFor(Color.foreground, Color.accent)
                    radius: Style.cornerRadius
                    ColumnLayout {
                        id: changeContent
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: Style.space(11)
                        spacing: Style.space(4)
                        Label { Layout.fillWidth: true; text: changeRow.modelData.action.toUpperCase() + "  " + view.host.displayPath(changeRow.modelData.path); color: Color.accent }
                        Label { Layout.fillWidth: true; visible: !!changeRow.modelData.target; text: changeRow.modelData.target ? "Links to: " + view.host.displayPath(changeRow.modelData.target) : ""; color: view.host.secondaryText }
                        Label { Layout.fillWidth: true; text: changeRow.modelData.reason; color: view.host.secondaryText; font.pixelSize: Style.font.bodySmall }
                    }
                }
            }
            Label { width: parent.width; text: view.host.preview ? view.host.preview.warnings.filter(function(note) { return view.compatibilityNotes.indexOf(note) < 0 }).join("\n\n") : ""; color: view.host.secondaryText; font.pixelSize: Style.font.bodySmall }
        }
    }
    RowLayout {
        Layout.fillWidth: true
        Label { Layout.fillWidth: true; text: "Only this exact preview will be applied. Approval expires in five minutes."; color: view.host.secondaryText; font.pixelSize: Style.font.bodySmall }
        ActionButton { text: "Cancel"; enabled: !view.host.busy; onClicked: view.host.cancelDialog() }
        ActionButton { objectName: "applyChanges"; text: view.changeCount > 0 ? "Apply changes" : "Nothing to apply"; primary: true; enabled: !view.host.busy && view.host.token !== "" && view.changeCount > 0; onClicked: view.host.approve() }
    }
}
