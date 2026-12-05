import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts

Controls.ScrollView {
    id: view
    required property var host
    readonly property var theme: host.theme
    contentWidth: availableWidth
    clip: true
    onVisibleChanged: {
        if (visible) {
            projectField.text = host.project
            sourceField.text = host.sourceRoot
            scopeMode.value = host.project ? "project" : "user"
        } else scopeMode.close()
    }
    ColumnLayout {
        width: parent.width
        spacing: view.theme.space(16)
        Label { theme: view.theme; text: "Scope & sources"; color: view.theme.accent; font.bold: true }
        Label { theme: view.theme; Layout.fillWidth: true; text: "Choose the scope for the catalog, links and restrictions, and an optional collection to scan. A successful scan uses these choices in the app but does not create links or change files."; color: view.host.secondaryText }
        Dropdown { theme: view.theme;
            id: scopeMode
            objectName: "scopeMode"
            Layout.fillWidth: true
            label: "Scope for links and settings"
            value: "user"
            options: [{ value: "user", label: "User-wide · all projects" }, { value: "project", label: "Project · one existing directory" }]
            enabled: !view.host.busy
            onChanged: function(value) { scopeMode.value = value }
        }
        ColumnLayout {
            Layout.fillWidth: true
            visible: scopeMode.value === "project"
            Label { theme: view.theme; text: "Project directory" }
            Field { theme: view.theme; id: projectField; Accessible.name: "Project directory"; Layout.fillWidth: true; placeholderText: "~/projects/my-app"; enabled: !view.host.busy }
            Label { theme: view.theme; Layout.fillWidth: true; text: "The directory must already exist. Project trust is never changed."; color: view.host.secondaryText; font.pixelSize: view.theme.font.bodySmall }
        }
        Label { theme: view.theme; text: "Collection folder to scan · optional"; font.bold: true }
        Field { theme: view.theme; id: sourceField; Accessible.name: "Collection folder to scan"; Layout.fillWidth: true; placeholderText: "~/skills or another local collection"; enabled: !view.host.busy }
        Label { theme: view.theme; Layout.fillWidth: true; text: "Standard skill locations are always scanned. This folder only adds discovery results; it is not a link destination. Leave blank to scan standard locations only. Use an absolute path or ~/path."; color: view.host.secondaryText; font.pixelSize: view.theme.font.bodySmall }
        RowLayout {
            ActionButton { theme: view.theme;
                text: "Use scope and scan"
                primary: true
                enabled: !view.host.busy && (scopeMode.value === "user" || projectField.text.trim() !== "")
                onClicked: view.host.loadWorkspace(scopeMode.value === "project" ? projectField.text.trim() : "", sourceField.text.trim())
            }
            Item { Layout.fillWidth: true }
        }
        Label { theme: view.theme; text: "Active scope and sources"; font.bold: true }
        Label { theme: view.theme; Layout.fillWidth: true; text: view.host.scopeLabel + (view.host.sourceRoot ? "\nCollection: " + view.host.displayPath(view.host.sourceRoot) : "\nStandard source locations"); color: view.host.secondaryText }
        Label { theme: view.theme; text: "Discovery notes"; font.bold: true; visible: (view.host.inventoryData.warnings || []).length > 0 }
        Label { theme: view.theme; Layout.fillWidth: true; text: (view.host.inventoryData.warnings || []).join("\n\n"); color: view.host.secondaryText; font.pixelSize: view.theme.font.bodySmall }
    }
}
