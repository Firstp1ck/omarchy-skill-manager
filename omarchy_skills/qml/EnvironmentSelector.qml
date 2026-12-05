pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts

ColumnLayout {
    id: view
    required property var host
    readonly property var theme: host.theme
    spacing: theme.space(8)
    RowLayout {
        Layout.fillWidth: true
        Label { theme: view.theme; Layout.fillWidth: true; text: "Destinations"; font.bold: true }
        ActionButton { theme: view.theme; objectName: "allConfiguredLocal"; text: "All configured local (" + view.host.configuredLocal.length + ")"; enabled: !view.host.busy && view.host.configuredLocal.length > 0; onClicked: view.host.selectConfiguredLocal() }
        ActionButton { theme: view.theme; text: "Clear"; enabled: !view.host.busy && view.host.targetEnvironments.length > 0; onClicked: view.host.targetEnvironments = [] }
    }
    Label { theme: view.theme; Layout.fillWidth: true; text: "Choose one or several environments. All configured local captures exactly the named set below, including unavailable retained profiles. Unsupported selections are reviewed by preflight and are never silently excluded."; color: view.host.secondaryText; font.pixelSize: view.theme.font.bodySmall }
    Label { theme: view.theme; Layout.fillWidth: true; visible: view.host.environments.length === 0; text: "No environment registry is available. Rescan with a compatible backend."; color: view.theme.urgent }
    Repeater {
        model: view.host.environments
        delegate: Rectangle {
            id: environment
            required property var modelData
            readonly property var spec: modelData.spec
            readonly property bool chosen: view.host.targetEnvironments.indexOf(spec.instance_id) >= 0
            width: view.width
            implicitHeight: entry.implicitHeight + view.theme.space(18)
            Layout.fillWidth: true
            color: chosen ? view.theme.selectedFillFor(view.theme.foreground, view.theme.accent) : view.theme.normalFillFor(view.theme.foreground, view.theme.accent)
            radius: view.theme.cornerRadius
            border.color: chosen ? view.theme.accent : view.theme.border
            ColumnLayout {
                id: entry
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.margins: view.theme.space(9)
                spacing: view.theme.space(4)
                ActionButton {
                    theme: view.theme
                    objectName: "environment-" + environment.spec.instance_id
                    Layout.fillWidth: true
                    leftAlign: true
                    text: (environment.chosen ? "☑  " : "☐  ") + environment.spec.client + " · " + environment.spec.instance_id
                    primary: environment.chosen
                    Accessible.role: Accessible.CheckBox
                    Accessible.name: environment.spec.client + " · " + environment.spec.instance_id
                    Accessible.checkable: true
                    Accessible.checked: primary
                    Accessible.onToggleAction: if (enabled) clicked()
                    enabled: !view.host.busy
                    onClicked: view.host.toggleEnvironment(environment.spec.instance_id)
                }
                Label { theme: view.theme; Layout.fillWidth: true; text: "Host: " + environment.spec.host + " · Profile: " + environment.modelData.profile + " · " + environment.spec.scope + " scope · " + environment.spec.mode; color: view.host.secondaryText; font.pixelSize: view.theme.font.bodySmall }
                Label { theme: view.theme; Layout.fillWidth: true; text: "Availability: " + environment.modelData.availability + " · " + (environment.modelData.configured ? "configured" : "candidate") + "\n" + (environment.modelData.membership_reasons || []).join("; "); color: view.host.secondaryText; font.pixelSize: view.theme.font.caption }
                Label { theme: view.theme; Layout.fillWidth: true; visible: environment.modelData.availability !== "local"; text: environment.modelData.availability === "cloud" ? "Account integration needs a supported product interface. Local links do not synchronize this account." : environment.modelData.availability === "manual" ? "Manual integration: client roots and controls require a supported interface." : "Runtime unavailable. Retained configuration is not proof of an installed, working client."; color: view.host.secondaryText; font.pixelSize: view.theme.font.caption }
                Label { theme: view.theme; Layout.fillWidth: true; text: "Link capability: " + view.host.capability(environment.modelData, "link").status + " · " + view.host.capability(environment.modelData, "link").reason; color: view.host.secondaryText; font.pixelSize: view.theme.font.caption }
                Label { theme: view.theme; Layout.fillWidth: true; visible: view.host.tab === 1; text: view.host.attachmentText(environment.spec.instance_id); color: view.theme.accent; font.pixelSize: view.theme.font.caption }
                Label { theme: view.theme; Layout.fillWidth: true; text: "Native activation unavailable here · " + view.host.capability(environment.modelData, "native-disable").reason + "\nRuntime profile unavailable here · " + view.host.capability(environment.modelData, "runtime-profile").reason; color: view.host.secondaryText; font.pixelSize: view.theme.font.caption }
            }
        }
    }
    Label { theme: view.theme; Layout.fillWidth: true; visible: view.host.targetEnvironments.length > 0; text: "Selected snapshot: " + view.host.targetEnvironments.map(view.host.environmentName).join(", "); color: view.theme.accent; font.pixelSize: view.theme.font.bodySmall }
}
