pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts

ColumnLayout {
    id: view
    required property var host
    required property var metadata
    readonly property var theme: host.theme
    spacing: theme.space(8)
    Label { theme: view.theme; Layout.fillWidth: true; text: view.host.runtimeProfileLabel(view.metadata.profile); color: view.theme.accent; wrapMode: Text.WrapAnywhere; font.bold: true }
    Label { theme: view.theme; objectName: "runtimeCurrentValue"; Layout.fillWidth: true; text: "Current saved selection\n" + view.host.runtimeFieldText(view.metadata.before); color: view.host.secondaryText; wrapMode: Text.WrapAnywhere }
    Label { theme: view.theme; objectName: "runtimeProposedValue"; Layout.fillWidth: true; visible: !!view.metadata.after; text: "Proposed whole selection\n" + view.host.runtimeFieldText(view.metadata.after); color: view.theme.accent; wrapMode: Text.WrapAnywhere }
    Label { theme: view.theme; Layout.fillWidth: true; visible: !!view.metadata.profile && view.metadata.profile.scope === "model"; text: "Global fallback\n" + view.host.runtimeFieldText(view.metadata.global); color: view.host.secondaryText; wrapMode: Text.WrapAnywhere }
    Label { theme: view.theme; Layout.fillWidth: true; text: "Model profiles override the global default. A null model selection inherits global; a model name list, including [], takes precedence. Session pins and current session loading remain unknown."; color: view.host.secondaryText }
    Label { theme: view.theme; Layout.fillWidth: true; text: "Saved model overrides:\n" + ((view.metadata.modelOverrides || []).map(function(item) { return item.provider + " / " + item.modelId + " · " + view.host.runtimeValueText(item.value) }).join("\n\n") || "None observed"); color: view.host.secondaryText; wrapMode: Text.WrapAnywhere }
    Label { theme: view.theme; Layout.fillWidth: true; font.bold: true; text: "All known consumers of this shared store · cross-project impact" }
    Repeater {
        model: view.metadata.consumers || []
        delegate: Label {
            required property var modelData
            theme: view.theme; Layout.fillWidth: true
            text: modelData.label + " · " + modelData.client + " · " + modelData.environmentId + (modelData.selected ? " · selected context" : " · shared consumer")
            color: view.host.secondaryText; wrapMode: Text.WrapAnywhere
        }
    }
    Label { theme: view.theme; Layout.fillWidth: true; visible: (view.metadata.consumers || []).length === 0; text: "No consumer readback available. Inventory candidates are descriptive and never authorize a save."; color: view.theme.urgent }
    Label { theme: view.theme; Layout.fillWidth: true; visible: (view.metadata.prerequisites || []).length > 0; text: "Prerequisites:\n" + (view.metadata.prerequisites || []).map(function(item) { return typeof item === "string" ? item : item.message || item.reason || item.code || "Complete setup-skills setup" }).join("\n") + "\nUse the existing setup-skills selector to provision a missing store or canonical field, then inspect again. SyncAgentSkills does not provision it."; color: view.theme.urgent }
    Label { theme: view.theme; Layout.fillWidth: true; visible: (view.metadata.preservedNames || []).length > 0; text: "Unavailable saved names preserved:\n" + (view.metadata.preservedNames || []).join("\n"); color: view.host.secondaryText }
    Label { theme: view.theme; Layout.fillWidth: true; visible: (view.metadata.removedNames || []).length > 0; text: "Explicit unavailable-name removals:\n" + (view.metadata.removedNames || []).join("\n"); color: view.theme.urgent }
    Label { theme: view.theme; Layout.fillWidth: true; visible: (view.metadata.structuralEffects || []).length > 0; text: "Settings structure changes\n" + view.host.runtimeStructuralText(view.metadata.structuralEffects) + "\nThese structural changes may remain after field compensation."; color: view.host.secondaryText; wrapMode: Text.WrapAnywhere }
    Label { theme: view.theme; Layout.fillWidth: true; text: "Saved default only · effective: unknown · active session: unknown · session pins: unknown · adoption: unknown · refresh pending. Start a fresh supported session or use its documented refresh; this save does not verify adoption."; color: view.host.secondaryText; font.pixelSize: view.theme.font.bodySmall }
}
