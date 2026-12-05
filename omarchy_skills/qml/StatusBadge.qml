import QtQuick

Rectangle {
    required property var theme
    id: badge
    required property string text
    property bool warning: false
    readonly property color tone: warning ? badge.theme.urgent : badge.theme.accent
    implicitWidth: caption.implicitWidth + badge.theme.space(16)
    implicitHeight: caption.implicitHeight + badge.theme.space(8)
    color: Qt.rgba(tone.r, tone.g, tone.b, 0.14)
    border.color: tone
    border.width: 1
    radius: badge.theme.cornerRadius
    Accessible.role: Accessible.StaticText
    Accessible.name: text
    Label { theme: badge.theme;
        id: caption
        anchors.centerIn: parent
        text: badge.text
        color: badge.tone
        font.bold: true
        font.pixelSize: badge.theme.font.bodySmall
    }
}
