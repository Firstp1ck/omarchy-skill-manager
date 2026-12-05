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
    RowLayout {
        Layout.fillWidth: true
        Label { theme: view.theme; Layout.fillWidth: true; text: view.importing ? "Link a local skill" : "Link selected skills"; font.pixelSize: view.theme.space(24); font.bold: true }
        ActionButton { theme: view.theme; text: "Cancel"; enabled: !view.host.busy; onClicked: view.host.cancelDialog() }
    }
    Controls.ScrollView {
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
            Label { theme: view.theme; text: "Create links for"; font.bold: true }
            Flow {
                Layout.fillWidth: true
                spacing: view.theme.space(7)
                Repeater {
                    model: [{ id: "pi", name: "Pi" }, { id: "opencode", name: "OpenCode" }, { id: "claude", name: "Claude Code" }, { id: "cursor", name: "Cursor" }, { id: "codex", name: "Codex CLI" }]
                    delegate: ActionButton { theme: view.theme;
                        required property var modelData
                        text: (view.host.targetTools.indexOf(modelData.id) >= 0 ? "✓  " : "") + modelData.name
                        primary: view.host.targetTools.indexOf(modelData.id) >= 0
                        Accessible.role: Accessible.CheckBox
                        Accessible.name: modelData.name
                        Accessible.checkable: true
                        Accessible.checked: primary
                        Accessible.onToggleAction: if (enabled) clicked()
                        enabled: !view.host.busy
                        onClicked: view.host.toggleTool(modelData.id)
                    }
                }
            }
            Label { theme: view.theme; Layout.fillWidth: true; text: "Links point to the original skill. Source edits become visible through every link automatically. Editing through a link edits the original too. Keep the original files available. No skill content is copied or rewritten."; color: view.host.secondaryText }
            Label { theme: view.theme; Layout.fillWidth: true; text: "Original names are preserved. Symlinks do not translate tool APIs or supply missing runtimes. Review the compatibility warnings in the next step."; color: view.host.secondaryText; font.pixelSize: view.theme.font.bodySmall }
            Label { theme: view.theme; Layout.fillWidth: true; text: "Some tools read shared locations. Other tools may discover these skills even if you do not select them here."; color: view.host.secondaryText; font.pixelSize: view.theme.font.bodySmall }
            Label { theme: view.theme; Layout.fillWidth: true; text: "The next step is a preview. Review the exact paths and warnings before approving any write."; color: view.host.secondaryText }
        }
    }
    RowLayout {
        Layout.fillWidth: true
        Label { theme: view.theme; Layout.fillWidth: true; text: view.host.targetTools.length + " of 5 tools selected"; color: view.host.secondaryText }
        ActionButton { theme: view.theme;
            objectName: "previewSharing"
            text: "Review changes"
            primary: true
            enabled: !view.host.busy && view.host.targetTools.length > 0 && (view.importing ? view.host.importPath.trim() !== "" : view.host.selectedRows.length > 0)
            onClicked: view.host.submitShare()
        }
    }
}
