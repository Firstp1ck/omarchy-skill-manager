import QtQuick
import QtQuick.Controls.Basic as Controls

Controls.ApplicationWindow {
    id: window
    objectName: "skillManagerWindow"
    width: 1120
    height: 760
    minimumWidth: 760
    minimumHeight: 640
    title: "SyncAgentSkills"
    visible: true
    color: hostTheme.background
    property bool readyToClose: false
    required property var backend
    property bool demo: false
    property alias workspace: content
    SystemPalette { id: systemPalette }
    Theme { id: hostTheme; light: systemPalette.window.hslLightness > 0.5 }
    onClosing: function(event) {
        if (!readyToClose) {
            event.accepted = false
            content.close()
        }
    }
    SkillContent {
        id: content
        objectName: "skillContent"
        anchors.fill: parent
        theme: hostTheme
        backend: window.backend
        demo: window.demo
        onCloseRequested: {
            if (window.backend.busy) return
            if (window.backend.shutdown()) { window.readyToClose = true; window.close() }
        }
        Component.onCompleted: open(JSON.stringify({ demo: window.demo }))
    }
    Connections {
        target: window.backend
        function onBusyChanged() {
            if (!content.opened && !window.backend.busy && window.backend.shutdown()) {
                window.readyToClose = true; window.close()
            }
        }
        function onStopped() { if (!content.opened) { window.readyToClose = true; window.close() } }
    }
}
