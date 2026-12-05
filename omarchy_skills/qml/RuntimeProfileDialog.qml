pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts

ColumnLayout {
    id: view
    required property var host
    readonly property var theme: host.theme
    readonly property bool recovering: host.dialog === "runtime-recovery"
    property string environmentId: ""
    property var selectedEnvironmentIds: []
    property string scope: "global"
    property string provider: ""
    property string modelId: ""
    property string selection: "names"
    property var names: []
    property var inspection: null
    property string inspectedContext: ""
    property string pendingContext: ""
    property var refusalReasons: []
    property bool wholeConfirmed: false
    property bool impactConfirmed: false
    property bool removeUnavailable: false
    readonly property var profile: scope === "global" ? ({scope: "global"}) : ({scope: "model", provider: provider, modelId: modelId})
    readonly property string contextKey: JSON.stringify({environmentIds: selectedEnvironmentIds, profile: profile, project: host.project})
    readonly property bool inspected: !!inspection && inspectedContext === contextKey
    readonly property var unavailable: inspected ? (inspection.unavailableSavedNames || []) : []
    readonly property var removedNames: removeUnavailable ? unavailable.slice() : []
    readonly property var desired: selection === "inherit" ? null : selection === "none" ? [] : names.filter(function(name) { return !view.removeUnavailable || view.unavailable.indexOf(name) < 0 })
    readonly property bool unavailableChoiceComplete: !unavailable.length || selection === "names" || removeUnavailable
    readonly property bool canInspect: !host.busy && !host.demo && environmentId !== "" && (scope === "global" || (provider !== "" && modelId !== ""))
    readonly property bool canPreview: canInspect && host.canWrite && inspected && inspection.ready === true && unavailableChoiceComplete && wholeConfirmed && impactConfirmed
    onContextKeyChanged: invalidate()
    onEnvironmentIdChanged: selectedEnvironmentIds = environmentId ? [environmentId] : []
    onDesiredChanged: clearConfirmations()
    onRemoveUnavailableChanged: clearConfirmations()
    spacing: theme.space(12)

    function clearConfirmations() {
        wholeConfirmed = false
        impactConfirmed = false
        if (host.dialog === "runtime-profile") host.token = ""
    }
    function invalidate() {
        inspection = null
        inspectedContext = ""
        pendingContext = ""
        refusalReasons = []
        names = []
        removeUnavailable = false
        clearConfirmations()
        host.token = ""
    }
    function resetDraft() {
        environmentId = ""
        scope = "global"
        provider = ""
        modelId = ""
        selection = "names"
        invalidate()
    }
    function inspect() {
        if (!canInspect) return
        invalidate()
        pendingContext = contextKey
        host.request({action: "inspect-runtime-profile", environmentIds: selectedEnvironmentIds.slice(), profile: profile})
    }
    function receiveInspection(value) {
        if (recovering || host.dialog !== "runtime-profile" || pendingContext === "" || pendingContext !== contextKey) return
        pendingContext = ""
        inspection = value
        inspectedContext = contextKey
        names = value.before && value.before.value != null ? value.before.value.slice() : []
        selection = value.before && value.before.value == null ? "inherit" : names.length ? "names" : "none"
        refusalReasons = value.reasons || []
        clearConfirmations()
        host.message = "Saved profile inspected. No settings or links changed. Effective state and adoption: unknown."
    }
    function refused(details, error) {
        pendingContext = ""
        refusalReasons = details ? details.reasons.slice() : [error]
    }
    function toggleName(name) {
        if (host.busy || !inspected || selection !== "names") return
        let row = (inspection.visible || []).find(function(item) { return item.name === name })
        if (!row || row.selectable !== true || unavailable.indexOf(name) >= 0) return
        let next = names.slice()
        let index = next.indexOf(name)
        if (index < 0) next.push(name)
        else next.splice(index, 1)
        names = next
    }
    function toggleConsumer(id) {
        if (host.busy || recovering || id === environmentId) return
        let next = selectedEnvironmentIds.slice()
        let index = next.indexOf(id)
        if (index < 0) next.push(id)
        else next.splice(index, 1)
        selectedEnvironmentIds = next
    }
    function submit() {
        if (!canPreview) return
        host.requestPreview({operation: "runtime-profile", environmentIds: selectedEnvironmentIds.slice(), profile: profile,
            desired: desired, wholeProfileConfirmed: true, sharedImpactConfirmed: true,
            removeUnavailable: removeUnavailable, removedNamesConfirmed: removedNames.slice()}, previewButton)
    }
    function focusPreview() { previewButton.forceActiveFocus() }
    function reveal(item) {
        if (!visible || !item.activeFocus) return
        let flick = editorScroll.contentItem as Flickable
        if (!flick) return
        let y = item.mapToItem(flick.contentItem, 0, 0).y
        if (y < flick.contentY) flick.contentY = y
        else if (y + item.height > flick.contentY + flick.height) flick.contentY = Math.min(flick.contentHeight - flick.height, y + item.height - flick.height)
    }
    onVisibleChanged: if (visible) Qt.callLater(function() { if (view.visible) backButton.forceActiveFocus() })
    RowLayout {
        Layout.fillWidth: true
        Label { theme: view.theme; Layout.fillWidth: true; text: view.recovering ? "Recover runtime profile" : "Saved runtime profile"; font.pixelSize: view.theme.space(24); font.bold: true }
        ActionButton { id: backButton; theme: view.theme; objectName: "backRuntimeProfile"; text: "Back"; enabled: !view.host.busy; onClicked: view.host.cancelDialog() }
    }
    Controls.ScrollView {
        id: editorScroll
        objectName: "runtimeProfileScroll"
        Layout.fillWidth: true
        Layout.fillHeight: true
        contentWidth: availableWidth
        clip: true
        ColumnLayout {
            width: parent.width
            spacing: view.theme.space(12)
            Label { theme: view.theme; Layout.fillWidth: true; text: view.recovering ? "Review the external writer and filesystem together. Select an independently qualified installed context and an explicit whole-field disposition. No helper is selected from the journal, and there is no force-clear action." : "Edit one whole saved default shared across projects. Null inherits the whole profile; [] selects none; an explicit list replaces the whole selection. This does not change links or the catalog. Link sources separately when needed."; color: view.host.secondaryText }
            Label { theme: view.theme; Layout.fillWidth: true; text: "Effective: unknown · active session: unknown · session pins: unknown · adoption: unknown · refresh pending"; color: view.theme.accent }
            Label { theme: view.theme; Layout.fillWidth: true; visible: view.host.demo; text: "Runtime profile inspection, saves and recovery are unsupported in sample mode. No host helper fallback is used."; color: view.theme.urgent }
            Label { theme: view.theme; Layout.fillWidth: true; visible: !!view.host.project; text: "Project scope is unsupported. Switch to the user-wide workspace; this editor cannot change project, session or T3 private state."; color: view.theme.urgent }
            Dropdown {
                theme: view.theme; objectName: "runtimeEnvironment"; Layout.fillWidth: true; label: view.recovering ? "Recovery helper context" : "Installed context"; value: view.environmentId
                options: view.recovering ? [{value: "pi", label: "Pi configured utility context"}, {value: "omp", label: "OMP configured utility context"}]
                    : (view.host.runtimeProfiles.candidates || []).map(function(item) { return {value: item.environmentId, label: item.label + " · " + item.environmentId + (item.candidate ? "" : " · blocked")} })
                enabled: !view.host.busy
                onActiveFocusChanged: view.reveal(this)
                onChanged: function(value) { view.environmentId = value; view.host.runtimeEnvironmentIds = [value]; view.host.runtimeDispositions = view.recovering ? Object.assign({}, view.host.runtimeRetainedDispositions) : ({}); view.host.invalidateRuntimeRecovery() }
            }
            Repeater {
                model: view.recovering ? [] : (view.host.runtimeProfiles.candidates || [])
                delegate: ColumnLayout {
                    id: consumer
                    required property var modelData
                    Layout.fillWidth: true
                    visible: view.environmentId !== ""
                    spacing: view.theme.space(4)
                    ActionButton {
                        theme: view.theme; objectName: "runtimeConsumer-" + consumer.modelData.environmentId; Layout.fillWidth: true; leftAlign: true
                        visible: consumer.modelData.environmentId !== view.environmentId
                        text: (primary ? "☑  " : "☐  ") + "Also select " + consumer.modelData.label + " · " + consumer.modelData.environmentId
                        primary: view.selectedEnvironmentIds.indexOf(consumer.modelData.environmentId) >= 0; enabled: !view.host.busy
                        Accessible.role: Accessible.CheckBox; Accessible.checkable: true; Accessible.checked: primary; Accessible.onToggleAction: if (enabled) clicked()
                        onActiveFocusChanged: view.reveal(this); onClicked: view.toggleConsumer(consumer.modelData.environmentId)
                    }
                    Label { theme: view.theme; Layout.fillWidth: true; text: consumer.modelData.label + " · " + consumer.modelData.environmentId + "\n" + (consumer.modelData.reasons || []).join("\n"); color: consumer.modelData.candidate ? view.host.secondaryText : view.theme.urgent }
                }
            }
            Label { theme: view.theme; Layout.fillWidth: true; visible: !view.recovering && view.environmentId !== ""; text: "Select every known consumer of the shared store explicitly. An unsupported or missing consumer blocks the whole profile; selections are never silently filtered."; color: view.host.secondaryText }
            Label { theme: view.theme; Layout.fillWidth: true; visible: !view.recovering && (view.host.runtimeProfiles.candidates || []).length === 0; text: "No runtime profile context is available. Install and configure a supported client and setup-skills through their existing setup flow, then rescan."; color: view.host.secondaryText }
            Label { theme: view.theme; Layout.fillWidth: true; visible: view.recovering; text: "Choose the configured Pi or OMP utility context explicitly, even if the original client or skills are unavailable. The backend independently qualifies this helper; this choice and normal inventory candidates do not authorize it. No helper is inferred from the journal."; color: view.host.secondaryText }
            Label { theme: view.theme; objectName: "runtimeRetainedPaths"; Layout.fillWidth: true; visible: view.recovering && Object.keys(view.host.runtimeRetainedDispositions).length > 0; text: "Previously approved preservation choices remain in this recovery:\n" + Object.keys(view.host.runtimeRetainedDispositions).join("\n") + "\nThese paths will still be preserved. Review a fresh preview before approving recovery again."; color: view.theme.accent; wrapMode: Text.WrapAnywhere }
            Dropdown {
                theme: view.theme; objectName: "runtimeScope"; Layout.fillWidth: true; label: "Whole profile"; value: view.scope; visible: !view.recovering
                options: [{value: "global", label: "Global default"}, {value: "model", label: "Exact provider / model"}]
                enabled: !view.host.busy; onActiveFocusChanged: view.reveal(this); onChanged: function(value) { view.scope = value }
            }
            Label { theme: view.theme; visible: !view.recovering && view.scope === "model"; text: "Exact provider" }
            Field { theme: view.theme; objectName: "runtimeProvider"; Layout.fillWidth: true; visible: !view.recovering && view.scope === "model"; text: view.provider; Accessible.name: "Exact provider"; enabled: !view.host.busy; onTextChanged: view.provider = text; onActiveFocusChanged: view.reveal(this) }
            Label { theme: view.theme; visible: !view.recovering && view.scope === "model"; text: "Exact model ID" }
            Field { theme: view.theme; objectName: "runtimeModelId"; Layout.fillWidth: true; visible: !view.recovering && view.scope === "model"; text: view.modelId; Accessible.name: "Exact model ID"; enabled: !view.host.busy; onTextChanged: view.modelId = text; onActiveFocusChanged: view.reveal(this) }
            ActionButton { theme: view.theme; objectName: "inspectRuntimeProfile"; visible: !view.recovering; text: "Inspect saved profile"; enabled: view.canInspect; onActiveFocusChanged: view.reveal(this); onClicked: view.inspect() }
            Label { theme: view.theme; Layout.fillWidth: true; visible: !view.recovering; text: "Only Inspect runs the qualified utility read. Opening this editor or changing context runs no client or helper. Changing environment, profile or model discards inspection; press Inspect again."; color: view.host.secondaryText; font.pixelSize: view.theme.font.bodySmall }
            Label { theme: view.theme; objectName: "runtimeRefusal"; Layout.fillWidth: true; visible: view.refusalReasons.length > 0; text: view.refusalReasons.join("\n"); color: view.theme.urgent }
            ColumnLayout {
                Layout.fillWidth: true
                visible: !view.recovering && view.inspected
                spacing: view.theme.space(10)
                RuntimeProfileSummary { Layout.fillWidth: true; host: view.host; metadata: view.inspection || ({}) }
                Dropdown {
                    theme: view.theme; objectName: "runtimeSelection"; Layout.fillWidth: true; label: "Whole selection"; value: view.selection
                    options: [{value: "inherit", label: "null · inherit whole profile"}, {value: "none", label: "[] · select none"}, {value: "names", label: "Explicit whole name list"}]
                    enabled: !view.host.busy; onActiveFocusChanged: view.reveal(this); onChanged: function(value) { view.selection = value }
                }
                Label { theme: view.theme; Layout.fillWidth: true; text: "Runtime names and guarded source / path mappings"; font.bold: true }
                Repeater {
                    model: view.inspected ? (view.inspection.visible || []) : []
                    delegate: ColumnLayout {
                        id: mapping
                        required property var modelData
                        Layout.fillWidth: true
                        spacing: view.theme.space(4)
                        ActionButton {
                            theme: view.theme; objectName: "runtimeName-" + mapping.modelData.name; Layout.fillWidth: true; leftAlign: true
                            text: (primary ? "☑  " : "☐  ") + mapping.modelData.name
                            primary: view.selection === "names" && view.names.indexOf(mapping.modelData.name) >= 0
                            enabled: !view.host.busy && view.selection === "names" && mapping.modelData.selectable === true && view.unavailable.indexOf(mapping.modelData.name) < 0
                            Accessible.role: Accessible.CheckBox; Accessible.name: "Include runtime name " + mapping.modelData.name; Accessible.checkable: true; Accessible.checked: primary
                            Accessible.onToggleAction: if (enabled) clicked()
                            onActiveFocusChanged: view.reveal(this); onClicked: view.toggleName(mapping.modelData.name)
                        }
                        Label { theme: view.theme; Layout.fillWidth: true; text: "Source IDs: " + (mapping.modelData.sourceIds || []).join(", ") + "\nPaths:\n" + (mapping.modelData.paths || []).join("\n") + (mapping.modelData.selectable ? "" : "\nUnavailable for new selection") + ((mapping.modelData.reasons || []).length ? "\n" + mapping.modelData.reasons.join("\n") : ""); color: mapping.modelData.selectable ? view.host.secondaryText : view.theme.urgent; wrapMode: Text.WrapAnywhere; font.pixelSize: view.theme.font.bodySmall }
                    }
                }
                Label { theme: view.theme; Layout.fillWidth: true; visible: view.unavailable.length > 0; text: "Unavailable saved names are retained unless explicitly removed:\n" + view.unavailable.join("\n"); color: view.theme.urgent }
                ActionButton {
                    theme: view.theme; objectName: "removeUnavailableRuntimeNames"; Layout.fillWidth: true; leftAlign: true; visible: view.unavailable.length > 0
                    text: (primary ? "☑  " : "☐  ") + "Remove exactly the unavailable names listed above"
                    primary: view.removeUnavailable; enabled: !view.host.busy
                    Accessible.role: Accessible.CheckBox; Accessible.checkable: true; Accessible.checked: primary; Accessible.onToggleAction: if (enabled) clicked()
                    onActiveFocusChanged: view.reveal(this); onClicked: view.removeUnavailable = !view.removeUnavailable
                }
                Label { theme: view.theme; Layout.fillWidth: true; visible: !view.unavailableChoiceComplete; text: "Inheritance or selecting none removes unavailable saved names. Confirm their exact removal above, or retain an explicit list."; color: view.theme.urgent }
                Label { theme: view.theme; Layout.fillWidth: true; text: "Proposed whole selection\n" + view.host.runtimeValueText(view.desired); wrapMode: Text.WrapAnywhere; color: view.theme.accent }
                ActionButton {
                    theme: view.theme; objectName: "confirmWholeRuntimeProfile"; Layout.fillWidth: true; leftAlign: true
                    text: (primary ? "☑  " : "☐  ") + "Replace this whole saved profile with the proposed value"
                    primary: view.wholeConfirmed; enabled: !view.host.busy
                    Accessible.role: Accessible.CheckBox; Accessible.checkable: true; Accessible.checked: primary; Accessible.onToggleAction: if (enabled) clicked()
                    onActiveFocusChanged: view.reveal(this); onClicked: view.wholeConfirmed = !view.wholeConfirmed
                }
                ActionButton {
                    theme: view.theme; objectName: "confirmRuntimeSharedImpact"; Layout.fillWidth: true; leftAlign: true
                    text: (primary ? "☑  " : "☐  ") + "Confirm all listed store consumers and cross-project impact"
                    primary: view.impactConfirmed; enabled: !view.host.busy
                    Accessible.role: Accessible.CheckBox; Accessible.checkable: true; Accessible.checked: primary; Accessible.onToggleAction: if (enabled) clicked()
                    onActiveFocusChanged: view.reveal(this); onClicked: view.impactConfirmed = !view.impactConfirmed
                }
            }
            Dropdown {
                theme: view.theme; objectName: "initialRuntimeFieldDisposition"; Layout.fillWidth: true; visible: view.recovering; label: "Whole-field recovery"; value: view.host.runtimeFieldDisposition
                options: [{value: "restore-before", label: "Restore recorded before field"}, {value: "preserve-external", label: "Preserve observed external field"}]
                enabled: !view.host.busy; onActiveFocusChanged: view.reveal(this); onChanged: function(value) { view.host.changeRuntimeField(value) }
            }
            Label { theme: view.theme; Layout.fillWidth: true; visible: view.recovering; text: "A new preview reads the current field, identities and filesystem. Restoration uses only the utility writer and may leave structural additions. Every filesystem conflict needs a separate explicit preservation choice. A zero-file recovery can still require approval to retain evidence and finalize the field."; color: view.host.secondaryText }
        }
    }
    ActionButton {
        id: previewButton
        theme: view.theme; objectName: "previewRuntimeProfile"
        text: view.recovering ? "Preview runtime recovery" : "Preview whole profile"
        primary: true
        enabled: view.recovering ? !view.host.busy && !view.host.demo && view.environmentId !== "" && view.host.runtimeFieldDisposition !== "" : view.canPreview
        onClicked: view.recovering ? view.host.submitRuntimeRecovery(previewButton) : view.submit()
    }
}
