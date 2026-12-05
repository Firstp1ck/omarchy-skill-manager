pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic as Controls

Controls.ComboBox {
    id: root
    required property var theme
    property string label: ""
    property string value: ""
    property var options: []
    signal changed(string value)
    function close() { popup.close() }
    model: options
    textRole: "label"
    valueRole: "value"
    currentIndex: options.findIndex(function(option) { return option.value === root.value })
    displayText: label + ": " + (currentIndex >= 0 ? options[currentIndex].label : "Choose…")
    onActivated: function(index) { changed(options[index].value) }
    activeFocusOnTab: true
    opacity: enabled ? 1 : 0.45
    font.family: root.theme.font.family
    font.pixelSize: root.theme.font.body
    padding: root.theme.space(10)
    rightPadding: root.theme.space(32)
    Accessible.name: label
    contentItem: Text {
        text: root.displayText
        color: root.theme.foreground
        font: root.font
        elide: Text.ElideRight
        verticalAlignment: Text.AlignVCenter
    }
    indicator: Text {
        x: root.width - width - root.theme.space(12)
        y: (root.height - height) / 2
        text: "▾"
        color: root.theme.foreground
    }
    background: Rectangle {
        color: root.theme.surface
        border.color: root.visualFocus ? root.theme.accent : root.theme.border
        border.width: root.visualFocus ? 2 : 1
        radius: root.theme.cornerRadius
    }
    delegate: Controls.ItemDelegate {
        id: optionDelegate
        required property int index
        required property var modelData
        width: root.width
        text: modelData.label
        highlighted: root.highlightedIndex === index
        contentItem: Text { text: optionDelegate.text; font: root.font; color: root.theme.foreground; elide: Text.ElideRight }
        background: Rectangle { color: optionDelegate.highlighted ? root.theme.selectedFillFor(root.theme.foreground, root.theme.accent) : root.theme.surface }
    }
    popup: Controls.Popup {
        y: root.height
        width: root.width
        padding: 1
        implicitHeight: Math.min(contentItem.implicitHeight + 2, 300)
        contentItem: ListView {
            clip: true
            implicitHeight: contentHeight
            model: root.popup.visible ? root.delegateModel : null
            currentIndex: root.highlightedIndex
            Controls.ScrollIndicator.vertical: Controls.ScrollIndicator {}
        }
        background: Rectangle { color: root.theme.surface; border.color: root.theme.border; radius: root.theme.cornerRadius }
    }
}
