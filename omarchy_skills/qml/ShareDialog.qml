pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts

ColumnLayout {
    id: view
    required property var host
    readonly property var theme: host.theme
    readonly property bool importing: host.dialog === "import"
    spacing: view.theme.space(14)
    onVisibleChanged: if (visible) Qt.callLater(function() { if (view.visible) cancelButton.forceActiveFocus() })
    RowLayout {
        Layout.fillWidth: true
        Label { theme: view.theme; Layout.fillWidth: true; text: view.host.linkOperation === "detach" ? "Unlink selected environments" : view.importing ? "Link a local skill" : "Link selected skills"; font.pixelSize: view.theme.space(24); font.bold: true }
        ActionButton { id: cancelButton; theme: view.theme; text: "Cancel"; enabled: !view.host.busy; onClicked: view.host.cancelDialog() }
    }
    Controls.ScrollView {
        objectName: "environmentScroll"
        Layout.fillWidth: true
        Layout.fillHeight: true
        contentWidth: availableWidth
        clip: true
        ColumnLayout {
            width: parent.width
            spacing: view.theme.space(16)
            Label { theme: view.theme; Layout.fillWidth: true; text: view.host.scopeLabel; color: view.theme.accent }
            Label { theme: view.theme;
                Layout.fillWidth: true
                text: view.importing ? "Choose one original skill folder or Markdown file, not a collection. To scan a collection, cancel and open Scope & sources. Files and names stay unchanged." : view.host.selectedRows.map(function(row) { return row.name }).join(", ")
                color: view.host.secondaryText
            }
            ColumnLayout {
                Layout.fillWidth: true
                visible: view.importing
                Label { theme: view.theme; text: "Original skill path" }
                Field { theme: view.theme; objectName: "importPath"; Accessible.name: "Original skill path"; Layout.fillWidth: true; text: view.host.importPath; placeholderText: "~/skills/my-skill or an absolute SKILL.md path"; enabled: !view.host.busy; onTextEdited: view.host.importPath = text }
            }
            ActionButton {
                theme: view.theme
                objectName: "catalogOnly"
                visible: view.importing || view.host.tab === 0
                text: view.host.catalogOnly ? "☑  Catalog only · no links" : "☐  Catalog only · no links"
                primary: view.host.catalogOnly
                Accessible.role: Accessible.CheckBox
                Accessible.name: "Add to catalog without links"
                Accessible.checkable: true
                Accessible.checked: primary
                Accessible.onToggleAction: if (enabled) clicked()
                enabled: !view.host.busy
                onClicked: view.host.catalogOnly = !view.host.catalogOnly
            }
            EnvironmentSelector { Layout.fillWidth: true; host: view.host; visible: !view.host.catalogOnly }
            Label { theme: view.theme; Layout.fillWidth: true; visible: view.host.linkOperation === "detach"; text: "Unlink removes only the selected environment bindings. The source stays in the catalog. A shared physical link stays until its final binding is removed. This does not disable native discovery or restore unrelated settings."; color: view.host.secondaryText }
            Label { theme: view.theme; Layout.fillWidth: true; text: "Links point to the original skill. Source edits become visible through every link automatically. Editing through a link edits the original too. Keep the original files available. No skill content is copied or rewritten."; color: view.host.secondaryText }
            Label { theme: view.theme; Layout.fillWidth: true; text: "Original names are preserved. Symlinks do not translate tool APIs or supply missing runtimes. Review the compatibility warnings in the next step."; color: view.host.secondaryText; font.pixelSize: view.theme.font.bodySmall }
            Label { theme: view.theme; Layout.fillWidth: true; text: "Some tools read shared locations. Other tools may discover these skills even if you do not select them here."; color: view.host.secondaryText; font.pixelSize: view.theme.font.bodySmall }
            Label { theme: view.theme; Layout.fillWidth: true; text: "The next step is a preview. Review the exact paths and warnings before approving any write."; color: view.host.secondaryText }
        }
    }
    RowLayout {
        Layout.fillWidth: true
        Label { theme: view.theme; Layout.fillWidth: true; text: view.host.catalogOnly ? "Catalog only · no destinations" : view.host.targetEnvironments.length + " environments selected"; color: view.host.secondaryText }
        ActionButton { theme: view.theme;
            objectName: "previewSharing"
            text: "Review changes"
            primary: true
            enabled: !view.host.busy && (view.host.catalogOnly || view.host.targetEnvironments.length > 0) && (view.importing ? view.host.importPath.trim() !== "" : view.host.selectedRows.length > 0)
            onClicked: view.host.submitShare()
        }
    }
}
