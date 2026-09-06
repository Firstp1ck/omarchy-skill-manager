import QtQuick
import qs.Commons

Rectangle {
    id: badge
    required property string text
    property bool warning: false
    readonly property color tone: warning ? Color.urgent : Color.accent
    implicitWidth: caption.implicitWidth + Style.space(16)
    implicitHeight: caption.implicitHeight + Style.space(8)
    color: Qt.rgba(tone.r, tone.g, tone.b, 0.14)
    border.color: tone
    border.width: 1
    radius: Style.cornerRadius
    Accessible.role: Accessible.StaticText
    Accessible.name: text
    Label {
        id: caption
        anchors.centerIn: parent
        text: badge.text
        color: badge.tone
        font.bold: true
        font.pixelSize: Style.font.bodySmall
    }
}
