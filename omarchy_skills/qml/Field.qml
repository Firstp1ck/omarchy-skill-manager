import QtQuick
import QtQuick.Controls.Basic as Controls

Controls.TextField {
    id: root
    required property var theme
    selectByMouse: true
    activeFocusOnTab: true
    opacity: enabled ? 1 : 0.45
    color: root.theme.foreground
    placeholderTextColor: Qt.rgba(root.theme.foreground.r, root.theme.foreground.g, root.theme.foreground.b, 0.65)
    selectionColor: root.theme.accent
    selectedTextColor: root.theme.background
    font.family: root.theme.font.family
    font.pixelSize: root.theme.font.body
    padding: root.theme.space(10)
    background: Rectangle {
        color: root.theme.surface
        border.color: root.activeFocus ? root.theme.accent : root.theme.border
        border.width: root.activeFocus ? 2 : 1
        radius: root.theme.cornerRadius
    }
    Accessible.name: placeholderText
}
