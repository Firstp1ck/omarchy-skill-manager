import QtQuick

QtObject {
    property bool light: false
    property color background: light ? "#f2f4f7" : "#1d232d"
    property color surface: light ? "#ffffff" : "#293240"
    property color foreground: light ? "#182333" : "#e4eaf2"
    property color accent: light ? "#2859a8" : "#99bfff"
    property color urgent: light ? "#a52a37" : "#ffabb6"
    property color border: light ? "#a9b4c3" : "#5a6b82"
    property int cornerRadius: 6
    property QtObject font: QtObject {
        property string family: "sans-serif"
        property int body: 14
        property int bodySmall: 12
        property int caption: 11
    }
    function space(value) { return value }
    function normalFillFor(foreground, accent) { return surface }
    function hoverFillFor(foreground, accent) { return Qt.rgba(accent.r, accent.g, accent.b, 0.15) }
    function selectedFillFor(foreground, accent) { return Qt.rgba(accent.r, accent.g, accent.b, 0.23) }
}
