pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts

Rectangle {
    id: banner
    required property var host
    readonly property var theme: host.theme
    visible: !host.canWrite
    implicitHeight: content.implicitHeight + theme.space(20)
    color: theme.selectedFillFor(theme.foreground, theme.accent)
    border.color: host.recovery.writes_blocked ? theme.urgent : theme.accent
    radius: theme.cornerRadius
    ColumnLayout {
        id: content
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: banner.theme.space(10)
        spacing: banner.theme.space(6)
        Label { theme: banner.theme; Layout.fillWidth: true; font.bold: true; text: banner.host.recovery.writes_blocked ? "Read-only · recovery needs attention" : banner.host.inventoryData.initializationRequired ? "Set up your skill catalog" : banner.host.inventoryData.migrationRequired ? "Review catalog migration" : "Read-only inventory" }
        Label { theme: banner.theme; Layout.fillWidth: true; text: banner.host.writeBlockReason; font.pixelSize: banner.theme.font.bodySmall }
        RowLayout {
            Layout.fillWidth: true
            ActionButton { theme: banner.theme; objectName: "setupCatalog"; text: banner.host.inventoryData.initializationRequired ? "Preview initialization…" : "Preview migration…"; primary: true; visible: !banner.host.recovery.writes_blocked && (banner.host.inventoryData.initializationRequired || banner.host.inventoryData.migrationRequired) === true; enabled: !banner.host.busy; onClicked: banner.host.setupCatalog() }
            ActionButton { theme: banner.theme; objectName: "inspectRecovery"; text: "Inspect recovery"; visible: banner.host.recovery.writes_blocked === true; enabled: !banner.host.busy; onClicked: banner.host.navigate(4) }
            Item { Layout.fillWidth: true }
        }
    }
}
