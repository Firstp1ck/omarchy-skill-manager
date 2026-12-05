import QtQuick

Text {
    id: root
    required property var theme
    color: root.theme.foreground
    font.family: root.theme.font.family
    font.pixelSize: root.theme.font.body
    textFormat: Text.PlainText
    wrapMode: Text.WordWrap
}
