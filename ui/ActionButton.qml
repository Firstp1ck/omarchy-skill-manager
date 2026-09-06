import QtQuick
import qs.Commons
import qs.Ui as NativeUi

NativeUi.Button {
    id: root
    property bool primary: false
    property bool danger: false
    focusable: true
    bordered: true
    selected: primary
    foreground: danger ? Color.urgent : Color.foreground
    opacity: enabled ? 1 : 0.45
    Accessible.role: Accessible.Button
    Accessible.name: text
    Accessible.onPressAction: if (root.enabled) root.clicked()
}
