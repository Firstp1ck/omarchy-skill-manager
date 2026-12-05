pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Wayland
import qs.Commons
import qs.Commons as Commons
import "ui" as Host
import "omarchy_skills/qml" as UI

Item {
    id: root
    property var shell: null
    property var manifest: null
    property alias opened: content.opened
    property alias demo: content.demo
    readonly property bool busy: content.busy
    function open(payloadJson) { content.open(payloadJson) }
    function close() { content.close() }
    function toggle(payloadJson) { content.toggle(payloadJson) }
    function sampleView(view) { return content.sampleView(view) }
    function captureState(arg) { return content.captureState(arg) }
    function captureGeometry(_arg) {
        return JSON.stringify({ x: card.x, y: card.y, width: card.width, height: card.height,
            screen: panel.screen ? panel.screen.name : "", windowWidth: panel.width, windowHeight: panel.height })
    }
    UI.Theme {
        id: hostTheme
        background: Commons.Color.background
        surface: Style.normalFillFor(Commons.Color.foreground, Commons.Color.accent)
        foreground: Commons.Color.foreground
        accent: Commons.Color.accent
        urgent: Commons.Color.urgent
        border: Commons.Color.popups.border
        cornerRadius: Style.cornerRadius
        font: Style.font
        function space(value) { return Style.space(value) }
        function normalFillFor(foreground, accent) { return Style.normalFillFor(foreground, accent) }
        function hoverFillFor(foreground, accent) { return Style.hoverFillFor(foreground, accent) }
        function selectedFillFor(foreground, accent) { return Style.selectedFillFor(foreground, accent) }
    }
    Host.Backend {
        id: hostBackend
        executable: decodeURIComponent(Qt.resolvedUrl("bin/sync-agent-skills-backend").toString().replace(/^file:\/\//, ""))
        demo: content.demo
    }
    PanelWindow {
        id: panel
        visible: root.opened
        color: "transparent"
        anchors { top: true; bottom: true; left: true; right: true }
        exclusionMode: ExclusionMode.Ignore
        WlrLayershell.namespace: "firstpick-skill-manager"
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.keyboardFocus: root.opened ? WlrKeyboardFocus.Exclusive : WlrKeyboardFocus.None
        Rectangle { anchors.fill: parent; color: Commons.Color.menu.scrim }
        MouseArea { anchors.fill: parent; onClicked: content.dismiss() }
        Rectangle {
            id: card
            anchors.centerIn: parent
            width: Math.min(parent.width - Style.space(32), Style.space(1120))
            height: Math.min(parent.height - Style.space(40), Style.space(760))
            color: Commons.Color.background
            border.color: Commons.Color.popups.border
            border.width: Math.max(1, Style.space(2))
            radius: Style.cornerRadius
            MouseArea { anchors.fill: parent }
            UI.SkillContent {
                id: content
                anchors.fill: parent
                theme: hostTheme
                backend: hostBackend
                hostLabel: "OMARCHY  /  SKILLS"
            }
        }
    }
}
