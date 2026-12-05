import QtQuick
import QtQuick.Controls.Basic as Controls

Controls.Button {
    id: root
    required property var theme
    property bool primary: false
    property bool danger: false
    property bool leftAlign: false
    readonly property color tone: danger ? root.theme.urgent : primary ? root.theme.accent : root.theme.foreground
    activeFocusOnTab: true
    padding: root.theme.space(10)
    horizontalPadding: root.theme.space(13)
    implicitHeight: Math.max(root.theme.space(38), contentItem.implicitHeight + topPadding + bottomPadding)
    opacity: enabled ? 1 : 0.45
    contentItem: Text {
        text: root.text
        color: root.tone
        font.family: root.theme.font.family
        font.pixelSize: root.theme.font.body
        horizontalAlignment: root.leftAlign ? Text.AlignLeft : Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
    background: Rectangle {
        color: root.down || root.primary ? root.theme.selectedFillFor(root.theme.foreground, root.theme.accent)
            : root.hovered ? root.theme.hoverFillFor(root.theme.foreground, root.theme.accent) : root.theme.surface
        border.color: root.visualFocus || root.primary ? root.theme.accent : root.theme.border
        border.width: root.visualFocus ? 2 : 1
        radius: root.theme.cornerRadius
    }
    Accessible.role: Accessible.Button
    Accessible.name: text
    Accessible.onPressAction: if (root.enabled) root.clicked()
}
