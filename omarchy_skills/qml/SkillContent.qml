pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts

Item {
    id: root
    required property var theme
    required property var backend
    signal closeRequested()
    property string hostLabel: "SKILLS"
    property bool opened: false
    property bool demo: false
    property bool closing: false
    property int tab: 0
    property string dialog: ""
    property string project: ""
    property string sourceRoot: ""
    property string requestedSource: ""
    property bool preserveNotice: false
    property string query: ""
    property string importPath: ""
    property var inventoryData: ({ skills: [], library: [], policy_operations: [], warnings: [] })
    property var selected: ({})
    property var targetEnvironments: []
    property var nativeSources: []
    property string nativeSourceId: ""
    property var nativeReturnFocus: null
    property string nativeIntent: "off"
    property string nativeSelection: "subset"
    property var nativeInspection: []
    property int nativeReviewPage: 0
    readonly property var nativeActivation: inventoryData.nativeActivation || ({})
    readonly property bool nativeReady: nativeActivation.operation === "native-activation"
    readonly property bool canPreviewNative: canWrite && nativeReady && !busy && nativeSources.length > 0
        && (nativeSelection === "all-configured" ? configuredLocal.length > 0 : targetEnvironments.length > 0)
        && (nativeSelection !== "only" || nativeIntent === "on")
        && nativeSources.length * (nativeSelection === "subset" ? targetEnvironments.length : configuredLocal.length) <= (nativeActivation.maxCells || 4096)
    property var instances: []
    property bool catalogOnly: false
    property string linkOperation: "attach"
    property var preview: null
    property string previewOperation: ""
    property var previewReturnFocus: null
    property var recoveryDispositions: ({})
    property bool maintenanceChoicesChanged: false
    property bool downgradeConfirmed: false
    readonly property var runtimeProfiles: inventoryData.runtimeProfiles || ({ candidates: [], recovery: {available: false, reasons: ["Runtime profiles require a supported backend."]} })
    readonly property bool runtimePreview: previewOperation === "runtime-profile" || previewOperation === "runtime-recovery"
    property var runtimeEnvironmentIds: []
    property var runtimeReturnFocus: null
    property string runtimeFieldDisposition: ""
    property var runtimeDispositions: ({})
    readonly property var runtimeRetainedDispositions: runtimeProfiles.recovery ? (runtimeProfiles.recovery.retainedDispositions || ({})) : ({})
    property bool runtimeChoicesChanged: false
    readonly property var runtimeRecovery: preview && previewOperation === "runtime-recovery" ? (preview.runtimeRecovery || ({})) : ({})
    readonly property bool runtimeConflictsComplete: (runtimeRecovery.requiredDispositions || []).every(function(path) { return root.runtimeDispositions[path] === "preserve-external" })
    property var detailRow: null
    property var validationResult: null
    property string token: ""
    property string message: "Scans do not write files. Review and approve changes before applying them."
    property bool messageError: false
    readonly property bool busy: backend.busy
    readonly property color secondaryText: Qt.rgba(root.theme.foreground.r, root.theme.foreground.g, root.theme.foreground.b, 0.75)
    readonly property var rows: tab === 1 ? (inventoryData.library || []) : (inventoryData.skills || [])
    readonly property var filtered: rows.filter(function(row) {
        let labels = (row.tools || row.owned_targets || []).join(" ")
        let origins = (row.locations || []).map(function(location) { return location.source }).join(" ")
        return [row.name, row.description || "", labels, origins, row.path || row.source || ""].join(" ").toLowerCase().indexOf(query.toLowerCase()) >= 0
    })
    readonly property var selectedRows: rows.filter(function(row) { return root.selected[root.key(row)] === true })
    readonly property bool hasLegacySelection: selectedRows.some(function(row) { return row.mode === "copy" })
    readonly property var maintenance: inventoryData.maintenance || ({})
    readonly property var reconciliation: maintenance.reconciliation || ({ available: false, reason: "Recovery review is unavailable from this backend." })
    readonly property var downgrade: maintenance.downgrade || ({ available: false, reason: "Downgrade is unavailable from this backend." })
    readonly property bool maintenancePreview: ["recover", "reconcile", "prepare-downgrade"].indexOf(previewOperation) >= 0
    readonly property bool canApprovePreview: !!preview && !busy && token !== "" && preview.ready !== false
        && (!maintenancePreview || preview.ready === true)
        && !maintenanceChoicesChanged && !runtimeChoicesChanged
        && (!runtimePreview || (preview.ready === true && preview.externalChange === true && preview.requiresApproval === true
            && (previewOperation === "runtime-profile" ? !!preview.runtimeProfile && preview.runtimeProfile.ready === true : !!preview.runtimeRecovery && preview.runtimeRecovery.ready === true)))
        && ((preview.changes || []).length > 0 || (maintenancePreview && preview.ready === true && !!preview.evidencePath)
            || (runtimePreview && preview.ready === true && preview.externalChange === true && preview.requiresApproval === true))
        && (previewOperation !== "prepare-downgrade" || downgradeConfirmed)
    readonly property bool conflictChoicesComplete: !!preview && (preview.conflicts || []).length > 0
        && preview.conflicts.every(function(conflict) { return root.recoveryDispositions[conflict.path] === "preserve-external" })
    readonly property var recovery: inventoryData.recovery || ({ writes_blocked: false, status: "absent", pending: false })
    // QVariantMap turns a null schema version into undefined in Qt; the setup flags remain explicit booleans.
    readonly property bool protocolReady: inventoryData.initializationRequired !== undefined && inventoryData.migrationRequired !== undefined
    readonly property bool canWrite: protocolReady && inventoryData.schemaVersion === 2 && !inventoryData.readOnly && !recovery.writes_blocked
    readonly property bool canLegacyWrite: inventoryData.schemaVersion === 1 && !recovery.writes_blocked
    readonly property var environments: inventoryData.environments ? (inventoryData.environments.environments || []).slice().sort(function(a, b) {
        return Number(b.configured) - Number(a.configured) || a.spec.instance_id.localeCompare(b.spec.instance_id)
    }) : []
    readonly property var configuredLocal: inventoryData.configuredLocal || []
    readonly property string writeBlockReason: recovery.writes_blocked
        ? (recovery.write_block_reason || "An interrupted operation needs attention. Open Recovery to inspect its exact paths.")
        : inventoryData.initializationRequired ? "Initialize the catalog before registering or linking skills. Scanning remains read-only."
        : inventoryData.migrationRequired ? "Review migration before changing links. Existing skills remain available for inspection."
        : !protocolReady ? "This backend does not provide the catalog setup protocol. Update the backend before changing links."
        : "This inventory is read-only. Rescan to check its current state."
    readonly property string scopeLabel: project ? "Project: " + displayPath(project) : "User-wide · all projects"

    function key(row) { return tab === 1 ? (row.source_id || row.id || row.source) : (row.id || row.path) }
    function sourceIds() { return selectedRows.map(function(row) { return row.source_id || row.id }) }
    function environmentName(id) {
        let entry = environments.find(function(item) { return item.spec.instance_id === id })
        return entry ? entry.spec.client + " · " + entry.spec.instance_id : id
    }
    function capability(entry, operation) {
        return (entry.capabilities || []).find(function(item) { return item.operation === operation }) || ({ status: "unknown", reason: "No capability observation available" })
    }
    function attachmentText(environmentId) {
        if (tab !== 1) return ""
        return selectedRows.map(function(row) {
            let bindings = (row.bindings || []).filter(function(binding) { return binding.environment_id === environmentId })
            return row.name + " · " + displayPath(row.source) + ": " + (bindings.length ? bindings.map(function(binding) {
                return binding.exposure + (binding.activation === "native" ? " · saved native intent: " + binding.intent : binding.intent === "on" ? " · link requested (unqualified)" : binding.intent === "off" ? " · saved intent: off" : " · inherit")
            }).join(", ") : "no recorded binding")
        }).join("\n")
    }
    function provenanceText(row) {
        return (row.provenance || row.locations || []).map(function(origin) {
            return typeof origin === "string" ? origin : origin.path || origin.source || "Unspecified origin"
        }).join("\n") || "No additional provenance recorded."
    }
    function bindingText(row) {
        return (row.bindings || []).map(function(binding) {
            let label = root.environmentName(binding.environment_id) + " · " + binding.scope + " · " + binding.exposure
            label += binding.activation === "native" ? " · saved native intent: " + binding.intent
                : binding.intent === "on" ? " · link requested (unqualified)" : binding.intent === "off" ? " · saved intent: off" : " · inherit"
            if (binding.root) label += "\nLogical root: " + binding.root.logical + "\nPhysical root: " + binding.root.physical
            return label
        }).join("\n\n") || "No recorded environment bindings."
    }
    function sourceName(id) {
        let row = (inventoryData.library || []).find(function(item) { return (item.source_id || item.id) === id })
        return row ? row.name : id
    }
    function nativeCell(sourceId, environmentId) {
        return (nativeActivation.cells || []).find(function(cell) { return cell.sourceId === sourceId && cell.environmentId === environmentId }) || null
    }
    function nativeStatus(sourceId, environmentId) {
        let cell = nativeCell(sourceId, environmentId)
        if (!cell) return "Saved intent: inherit · no saved binding · runtime: not verified"
        return "Saved intent: " + cell.savedIntent + " · Native configuration: " + cell.configuredState
            + " (" + (cell.configured ? "configured" : "not qualified as configured") + ")"
            + "\nOwnership: " + cell.ownership + " · " + cell.freshness + " · runtime: not verified"
            + (cell.nativeSelectors && cell.nativeSelectors.length ? "\nSelectors: " + cell.nativeSelectors.map(function(item) { return item.kind + ": " + item.value }).join("; ") : "")
            + (cell.configPaths && cell.configPaths.length ? "\nSettings: " + cell.configPaths.join("; ") : "")
            + (cell.reasons && cell.reasons.length ? "\n" + cell.reasons.join("; ") : "")
    }
    function nativeSummary(row) {
        let cells = (nativeActivation.cells || []).filter(function(cell) { return cell.sourceId === (row.source_id || row.id) })
        return cells.length ? "Saved native intent: " + cells.map(function(cell) { return cell.environmentId + " " + cell.savedIntent + " (" + cell.configuredState + ")" }).join("; ") : "Saved native intent: inherit · no saved bindings"
    }
    function nativeQualification(id) {
        let item = (nativeActivation.qualification || []).find(function(entry) { return entry.environmentId === id })
        return item ? item.state + " · " + item.reason : "Native qualification requires a supported backend preview."
    }
    function nativeExposure(sourceId, id) {
        let row = (inventoryData.library || []).find(function(item) { return (item.source_id || item.id) === sourceId })
        let bindings = row ? (row.bindings || []).filter(function(binding) { return binding.environment_id === id }) : []
        return "Link presence: " + (bindings.length ? bindings.map(function(binding) { return binding.exposure }).join(", ") : "no recorded binding") + " · discovery does not establish runtime loading"
    }
    function revealNative(item) {
        if (dialog !== "native" || !item.activeFocus) return
        let flick = nativeScroll.contentItem as Flickable
        if (!flick) return
        let y = item.mapToItem(flick.contentItem, 0, 0).y
        if (y < flick.contentY) flick.contentY = y
        else if (y + item.height > flick.contentY + flick.height) flick.contentY = Math.min(flick.contentHeight - flick.height, y + item.height - flick.height)
    }
    function beginNative(rows, focusItem) {
        if (busy || preview || !canWrite || !nativeReady) return
        let sources = rows || selectedRows
        if (!sources.length || sources.some(function(row) { return row.mode === "copy" || !/^src_[0-9a-f]{32}$/.test(row.source_id || row.id || "") })) return
        nativeSources = sources.map(function(row) { return row.source_id || row.id })
        nativeSourceId = nativeSources[0]
        nativeIntent = "off"
        nativeSelection = "subset"
        targetEnvironments = []
        nativeInspection = []
        nativeReturnFocus = focusItem || null
        if (focusItem) previewReturnFocus = focusItem
        dialog = "native"
        messageError = false
    }
    function submitNative(focusItem) {
        if (!canPreviewNative) return
        let value = {operation: "native-activation", sourceIds: nativeSources.slice(), intent: nativeIntent, selection: nativeSelection}
        value.environmentIds = targetEnvironments.slice()
        nativeReviewPage = 0
        requestPreview(value, focusItem)
    }
    function inspectNative() {
        if (busy || demo || preview || targetEnvironments.length === 0) return
        let value = {action: "inspect-native", environmentIds: targetEnvironments.slice()}
        if (instances.length) value.instances = instances
        nativeInspection = []
        token = ""
        request(value)
    }
    function returnFromPreview() {
        if (busy) return
        if (dialog !== "native" && dialog !== "runtime-profile" && dialog !== "runtime-recovery") { cancelDialog(); return }
        preview = null
        token = ""
        backend.send({action: "cancel"})
        messageError = false
        message = "Preview cancelled. Review the choices before requesting a new preview."
    }
    function beginRuntime(recovering, focusItem) {
        if (busy || preview) return
        previewReturnFocus = focusItem || null
        runtimeReturnFocus = focusItem || null
        runtimeEnvironmentIds = []
        runtimeFieldDisposition = ""
        runtimeDispositions = recovering ? Object.assign({}, runtimeRetainedDispositions) : ({})
        runtimeChoicesChanged = false
        runtimeEditor.resetDraft()
        dialog = recovering ? "runtime-recovery" : "runtime-profile"
        messageError = false
    }
    function runtimeFieldText(field) {
        if (!field) return "Not inspected"
        if (field.profile_present !== true) return "No saved profile · use the global fallback"
        if (field.present !== true) return "No saved selection field · setup-skills setup is required"
        return runtimeValueText(field.value)
    }
    function runtimeValueText(value) {
        if (value == null) return "Whole-profile inheritance (null)"
        if (value.length === 0) return "Select none (empty list)"
        return "Complete name list:\n" + value.join("\n")
    }
    function runtimeProfileLabel(profile) {
        if (!profile) return "Profile not inspected"
        return profile.scope === "global" ? "Global default" : "Exact model default · " + profile.provider + " / " + (profile.modelId || profile.model_id)
    }
    function runtimeStructuralText(effects) {
        return (effects || []).map(function(effect) {
            return effect.path[0] === "version" ? "Settings format version becomes " + effect.after
                : "Settings structure: " + effect.path.join(" / ") + " → " + JSON.stringify(effect.after)
        }).join("\n")
    }
    function changeRuntimeField(value) {
        if (busy || ["restore-before", "preserve-external"].indexOf(value) < 0) return
        runtimeFieldDisposition = value
        invalidateRuntimeRecovery()
    }
    function invalidateRuntimeRecovery() {
        runtimeChoicesChanged = true
        token = ""
    }
    function toggleRuntimeConflict(path) {
        if (busy || runtimeRetainedDispositions[path] === "preserve-external" || ((runtimeRecovery.requiredDispositions || []).indexOf(path) < 0 && runtimeDispositions[path] !== "preserve-external")) return
        let next = Object.assign({}, runtimeDispositions)
        if (next[path]) delete next[path]
        else next[path] = "preserve-external"
        runtimeDispositions = next
        invalidateRuntimeRecovery()
    }
    function submitRuntimeRecovery(focusItem) {
        if (busy || demo || !runtimeEnvironmentIds.length || !runtimeConflictsComplete || ["restore-before", "preserve-external"].indexOf(runtimeFieldDisposition) < 0) return
        requestPreview({operation: "runtime-recovery", environmentIds: runtimeEnvironmentIds.slice(), fieldDisposition: runtimeFieldDisposition,
            dispositions: Object.assign({}, runtimeDispositions)}, focusItem)
    }
    function setupCatalog() {
        requestPreview({ operation: inventoryData.initializationRequired ? "initialize" : "migrate" })
    }
    function displayPath(value) {
        let path = String(value || "")
        let home = String(inventoryData.home || "")
        return home && (path === home || path.indexOf(home + "/") === 0) ? "~" + path.slice(home.length) : path
    }
    function open(payloadJson) {
        let payload = ({})
        try { payload = JSON.parse(payloadJson || "{}") } catch (error) { payload = ({}) }
        let nextDemo = payload.demo === true
        if (nextDemo !== demo) {
            if (!backend.reset()) return
            demo = nextDemo
            project = ""
            sourceRoot = ""
            inventoryData = ({ skills: [], library: [], policy_operations: [], warnings: [] })
        }
        opened = true
        closing = false
        refresh()
        Qt.callLater(function() { searchField.forceActiveFocus() })
    }
    function close() {
        preview = null
        token = ""
        dialog = ""
        if (busy) {
            closing = true
            message = "Finishing the current operation before closing."
            return
        }
        backend.send({ action: "cancel" })
        opened = false
        closeRequested()
    }
    function dismiss() {
        if (busy) { close(); return }
        if (preview || dialog) cancelDialog()
        else close()
    }
    function toggle(payloadJson) { opened ? close() : open(payloadJson) }
    function captureGeometry(_arg) {
        return JSON.stringify({ x: card.x, y: card.y, width: card.width, height: card.height,
            screen: "", windowWidth: root.width, windowHeight: root.height })
    }
    function captureState(_arg) {
        return JSON.stringify({ opened: opened, busy: busy, demo: demo, tab: tab, dialog: dialog,
            skills: (inventoryData.skills || []).length, library: (inventoryData.library || []).length,
            selected: selectedRows.length, previewChanges: preview ? preview.changes.length : 0,
            error: messageError, message: message, browserWidth: browser.width, browserHeight: browser.height })
    }
    function request(value) {
        if (busy) return
        messageError = false
        if (value.project === undefined) value.project = project
        backend.send(value)
    }
    function requestPreview(value, focusItem) {
        if (busy) return
        let setup = value.operation === "initialize" || value.operation === "migrate"
        let legacy = value.operation === "legacy-remove" || value.operation === "legacy-enable"
        let maintenance = value.operation === "recover" || value.operation === "reconcile" || value.operation === "prepare-downgrade" || value.operation === "runtime-recovery"
        if ((value.operation === "reconcile" && reconciliation.available !== true)
                || (value.operation === "prepare-downgrade" && downgrade.available !== true)) {
            messageError = true
            message = value.operation === "reconcile" ? reconciliation.reason : downgrade.reason
            return
        }
        if (!maintenance && !(setup ? !recovery.writes_blocked && protocolReady : legacy ? canLegacyWrite : canWrite)) {
            messageError = true
            message = writeBlockReason
            return
        }
        if (focusItem) previewReturnFocus = focusItem
        else if (previewOperation !== value.operation) previewReturnFocus = null
        previewOperation = value.operation
        preview = null
        token = ""
        downgradeConfirmed = false
        value.action = "preview"
        if (instances.length) value.instances = instances
        request(value)
    }
    function loadWorkspace(nextProject, nextSource, keepMessage) {
        if (busy) return
        preview = null
        token = ""
        dialog = ""
        selected = ({})
        nativeInspection = []
        nativeSources = []
        runtimeEditor.invalidate()
        runtimeDispositions = ({})
        runtimeChoicesChanged = false
        requestedSource = nextSource
        preserveNotice = keepMessage === true
        let scan = { action: "list", project: nextProject, sources: nextSource ? [nextSource] : [] }
        if (instances.length) scan.instances = instances
        request(scan)
    }
    function refresh(keepMessage) { loadWorkspace(project, sourceRoot, keepMessage) }
    function navigate(index) {
        if (busy || preview) return
        tab = index
        query = ""
        searchField.text = ""
        selected = ({})
        dialog = ""
        if (token) backend.send({ action: "cancel" })
        token = ""
    }
    function pick(row, checked) {
        if (busy) return
        if (row.errors && row.errors.length) { showDetails(row); return }
        let next = Object.assign({}, selected)
        if (checked) next[key(row)] = true
        else delete next[key(row)]
        selected = next
    }
    function selectAll() {
        let next = ({})
        for (let i = 0; i < filtered.length; i++) {
            let row = filtered[i]
            if (!row.errors || row.errors.length === 0) next[key(row)] = true
        }
        selected = next
    }
    function showDetails(row) {
        if (busy || preview) return
        detailRow = row
        dialog = "details"
    }
    function beginShare(importing, operation) {
        if (busy || (!importing && selectedRows.length === 0)) return
        if (!canWrite) { messageError = true; message = writeBlockReason; return }
        catalogOnly = false
        linkOperation = operation || "attach"
        targetEnvironments = []
        dialog = importing ? "import" : "share"
    }
    function toggleEnvironment(id) {
        let next = targetEnvironments.slice()
        let index = next.indexOf(id)
        if (index >= 0) next.splice(index, 1)
        else next.push(id)
        targetEnvironments = next
    }
    function selectConfiguredLocal() { targetEnvironments = configuredLocal.slice() }
    function selectNativeConfigured() {
        let next = targetEnvironments.slice()
        for (let id of configuredLocal) if (next.indexOf(id) < 0) next.push(id)
        targetEnvironments = next
    }
    function submitShare() {
        if (busy || !canWrite) return
        if (!catalogOnly && targetEnvironments.length === 0) return
        if (dialog === "import" || tab === 0) {
            let operation = { operation: "register", paths: dialog === "import" ? [importPath.trim()] : selectedRows.map(function(row) { return row.path }) }
            if (!catalogOnly) operation.environmentIds = targetEnvironments.slice()
            requestPreview(operation)
        } else {
            libraryAction(linkOperation, true)
        }
    }
    function registerSelected() {
        requestPreview({ operation: "register", paths: selectedRows.map(function(row) { return row.path }) })
    }
    function libraryAction(operation, targeted) {
        let request = { operation: operation, sourceIds: sourceIds() }
        if (targeted) {
            if (targetEnvironments.length === 0) return
            request.environmentIds = targetEnvironments.slice()
        }
        requestPreview(request)
    }
    function legacyRemove() {
        requestPreview({ operation: "legacy-remove", names: selectedRows.map(function(row) { return row.name }) })
    }
    function toggleRecoveryChoice(path) {
        if (busy || !preview || preview.resuming) return
        let conflict = (preview.conflicts || []).find(function(item) { return item.path === path })
        if (!conflict || (conflict.choices || []).indexOf("preserve-external") < 0) return
        let next = Object.assign({}, recoveryDispositions)
        if (next[path]) delete next[path]
        else next[path] = "preserve-external"
        recoveryDispositions = next
        maintenanceChoicesChanged = true
    }
    function reviewRecoveryChoices() {
        if (busy || !conflictChoicesComplete || !preview || preview.resuming) return
        requestPreview({ operation: "reconcile", dispositions: Object.assign({}, recoveryDispositions) })
    }
    function approve() {
        if (!canApprovePreview) return
        let approval = token
        token = ""
        request({ action: "apply", token: approval })
    }
    function cancelDialog() {
        if (busy) return
        if (dialog === "native") previewReturnFocus = nativeReturnFocus
        if (dialog === "runtime-profile" || dialog === "runtime-recovery") previewReturnFocus = runtimeReturnFocus
        let hadPreview = !!preview || token !== ""
        preview = null
        token = ""
        dialog = ""
        if (hadPreview) {
            backend.send({ action: "cancel" })
            messageError = false
            message = "Preview cancelled. No changes from this preview were applied."
        }
        restoreDialogFocus()
    }
    function restoreDialogFocus() {
        Qt.callLater(function() {
            if (root.busy || root.preview) return
            if (root.dialog === "native") { nativePreviewButton.forceActiveFocus(); return }
            if (root.dialog === "runtime-profile" || root.dialog === "runtime-recovery") { runtimeEditor.focusPreview(); return }
            if (root.dialog) return
            if (root.previewReturnFocus && root.previewReturnFocus.visible && root.previewReturnFocus.enabled) root.previewReturnFocus.forceActiveFocus()
            else if (root.tab < 2) searchField.forceActiveFocus()
        })
    }
    function sampleView(view) {
        if (!demo || busy) return "refused"
        if (view === "apply") {
            if (!preview || !token) return "refused"
            approve()
        } else if (view === "preview" || view === "targets") {
            cancelDialog()
            tab = 0
            selectAll()
            beginShare(false)
            if (view === "preview") submitShare()
        } else if (view === "cancel") cancelDialog()
        else if (view === "library") navigate(1)
        else if (view === "create") navigate(2)
        else if (view === "validate") navigate(3)
        else if (view === "controls") navigate(4)
        else if (view === "workspace") navigate(5)
        else if (view === "import") beginShare(true)
        else if (view === "details" && rows.length) showDetails(rows[0])
        else navigate(0)
        return "ok"
    }


    Connections {
        target: root.backend
        function onCompleted(result) {
            if (root.closing) {
                root.closing = false
                root.preview = null
                root.token = ""
                root.dialog = ""
                root.opened = false
                root.closeRequested()
                if (!result.cancelled) root.backend.send({ action: "cancel" })
                return
            }
            if (result.skills) {
                root.inventoryData = result
                root.project = result.project || ""
                root.sourceRoot = root.requestedSource
                if (!root.preserveNotice) root.message = "Scan complete. This scan did not change any files."
                root.preserveNotice = false
            } else if (result.nativeInspection) {
                root.nativeInspection = result.nativeInspection
                root.message = "Version inspection complete. Settings unchanged; runtime: not verified. Request a new preview to qualify native configuration."
            } else if (result.runtimeProfile) {
                runtimeEditor.receiveInspection(result.runtimeProfile)
            } else if (result.preview) {
                root.preview = result.preview
                root.token = typeof result.token === "string" ? result.token : ""
                let choices = ({})
                for (let conflict of (result.preview.conflicts || [])) {
                    if (conflict.disposition === "preserve-external") choices[conflict.path] = conflict.disposition
                }
                root.recoveryDispositions = choices
                root.maintenanceChoicesChanged = false
                root.downgradeConfirmed = false
                root.runtimeChoicesChanged = false
                root.message = "Review the exact paths and warnings before applying."
            } else if (result.applied) {
                root.preview = null
                root.token = ""
                root.dialog = ""
                root.message = root.previewOperation === "runtime-profile" ? "Runtime profile saved-default · refresh pending · effective, active session, session pins and adoption: unknown. Link sources separately when needed."
                    : root.previewOperation === "runtime-recovery" ? "Runtime recovery reconciled. Evidence retained; effective state and adoption remain unknown. Structural effects may remain."
                    : result.applied.status === "reconciled" ? "Recovery reconciled. Preserved paths remain outside manager ownership."
                    : result.applied.status === "rolled-back" ? "Strict recovery completed. Recorded paths restored."
                    : result.applied.status === "committed" && root.previewOperation === "prepare-downgrade" ? "Downgrade prepared for 0.5.3. The saved v1 catalog has been restored."
                    : root.previewOperation === "native-activation" ? "Native intent saved · refresh-pending · runtime: not verified. Start a fresh session or use the documented native reload."
                    : result.applied.status === "committed" ? "Changes applied. Start fresh client sessions to verify discovery." : "No changes were needed."
                root.refresh(true)
            } else if (result.cancelled) {
                root.restoreDialogFocus()
            } else if (result.validation) {
                root.validationResult = result.validation
                root.messageError = result.validation.errors.length > 0
                root.message = root.messageError ? "Local checks found problems; see the details above." : "Local checks passed. Runtime compatibility has not been tested."
            }
        }
        function onFailed(error) {
            root.messageError = true
            root.message = error
            root.preview = null
            root.token = ""
            let details = root.backend.failureDetails ? root.backend.failureDetails.nativeActivation : null
            if (details && root.previewOperation === "native-activation" && root.dialog === "native" && !root.closing) {
                root.nativeReviewPage = 0
                root.preview = {title: "Native activation blocked", project: root.project, ready: false, changes: [], warnings: [], activation: details}
            }
            let runtimeDetails = root.backend.failureDetails ? root.backend.failureDetails.runtimeProfile : null
            if ((root.dialog === "runtime-profile" || root.dialog === "runtime-recovery") && !root.closing) runtimeEditor.refused(runtimeDetails, error)
            if (root.closing && !root.busy) { root.closing = false; root.opened = false; root.closeRequested() }
        }
        function onBusyChanged() {
            if (root.closing && !root.busy) Qt.callLater(function() { if (root.closing && !root.busy) root.close() })
        }
    }

    Item {
        id: card
        anchors.fill: parent
        Keys.onEscapePressed: root.dismiss()
            ColumnLayout {
                anchors.fill: parent
                anchors.margins: root.theme.space(22)
                spacing: root.theme.space(14)
                visible: root.dialog === "" && !root.preview
                RowLayout {
                    Layout.fillWidth: true
                    ColumnLayout {
                        Label { theme: root.theme; text: "SyncAgentSkills"; font.pixelSize: root.theme.space(25); font.bold: true }
                        Label { theme: root.theme; text: root.hostLabel + (root.demo ? "  /  SAMPLE DATA" : ""); color: root.theme.accent; font.pixelSize: root.theme.font.caption }
                    }
                    Item { Layout.fillWidth: true }
                    ActionButton { theme: root.theme; text: "Link from path…"; enabled: !root.busy && root.canWrite; onClicked: root.beginShare(true) }
                    ActionButton { theme: root.theme; text: "+ New skill"; enabled: !root.busy; primary: root.tab === 2; onClicked: root.navigate(2) }
                    ActionButton { theme: root.theme; text: "Close"; onClicked: root.close() }
                }
                StartupBanner { Layout.fillWidth: true; host: root }
                Field { theme: root.theme;
                    id: searchField
                    objectName: "skillSearch"
                    Accessible.name: "Search skills"
                    Layout.fillWidth: true
                    visible: root.tab < 2
                    enabled: !root.busy
                    placeholderText: "Search by name, description, tool or path…"
                    onTextEdited: { root.query = text; root.selected = ({}) }
                }
                RowLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    spacing: root.theme.space(16)
                    ColumnLayout {
                        Layout.preferredWidth: Math.min(root.theme.space(205), root.width * 0.26)
                        Layout.maximumWidth: Math.min(root.theme.space(205), root.width * 0.26)
                        Layout.fillHeight: true
                        spacing: root.theme.space(6)
                        ActionButton { theme: root.theme; Layout.fillWidth: true; text: "All skills  ·  " + (root.inventoryData.skills || []).length; primary: root.tab === 0; leftAlign: true; enabled: !root.busy; onClicked: root.navigate(0) }
                        ActionButton { theme: root.theme; Layout.fillWidth: true; text: "Library  ·  " + (root.inventoryData.library || []).length; primary: root.tab === 1; leftAlign: true; enabled: !root.busy; onClicked: root.navigate(1) }
                        Item { Layout.preferredHeight: root.theme.space(14) }
                        ActionButton { theme: root.theme; Layout.fillWidth: true; text: "Scope & sources"; primary: root.tab === 5; leftAlign: true; enabled: !root.busy; onClicked: root.navigate(5) }
                        ActionButton { theme: root.theme; Layout.fillWidth: true; text: "Validate"; primary: root.tab === 3; leftAlign: true; enabled: !root.busy; onClicked: root.navigate(3) }
                        ActionButton { theme: root.theme; Layout.fillWidth: true; text: "Recovery & legacy"; primary: root.tab === 4; leftAlign: true; enabled: !root.busy; onClicked: root.navigate(4) }
                        Item { Layout.fillHeight: true }
                        Label { theme: root.theme; Layout.fillWidth: true; text: root.project ? "PROJECT SCOPE" : "USER-WIDE"; color: root.theme.accent; font.pixelSize: root.theme.font.caption; font.bold: true }
                        Label { theme: root.theme; Layout.fillWidth: true; text: root.project ? root.displayPath(root.project) : "Applies across projects"; color: root.secondaryText; font.pixelSize: root.theme.font.bodySmall; maximumLineCount: 3; elide: Text.ElideMiddle }
                    }
                    Item {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        Browser { id: browser; anchors.fill: parent; host: root; visible: root.tab < 2 }
                        Workspace { anchors.fill: parent; host: root; visible: root.tab === 5 }
                        Tools { anchors.fill: parent; host: root; visible: root.tab === 4 }
                        Controls.ScrollView {
                            anchors.fill: parent
                            visible: root.tab === 2
                            contentWidth: availableWidth
                            clip: true
                            ColumnLayout {
                                width: parent.width
                                spacing: root.theme.space(14)
                                Label { theme: root.theme; text: "New skill"; color: root.theme.accent; font.bold: true }
                                Label { theme: root.theme; Layout.fillWidth: true; text: "Create a new original template at the path below. This does not link it to any tools. Edit its instructions before linking."; color: root.secondaryText }
                                Label { theme: root.theme; text: "Skill name" }
                                Field { theme: root.theme; id: createName; Accessible.name: "Skill name"; Layout.fillWidth: true; placeholderText: "release-review"; enabled: !root.busy }
                                Label { theme: root.theme; Layout.fillWidth: true; text: "Use lowercase letters, numbers and single hyphens, up to 64 characters. Start and end with a letter or number."; color: root.secondaryText; font.pixelSize: root.theme.font.bodySmall }
                                Label { theme: root.theme; text: "New directory path" }
                                Field { theme: root.theme; id: createPath; Accessible.name: "New directory path"; Layout.fillWidth: true; placeholderText: "~/skills/release-review"; enabled: !root.busy }
                                Label { theme: root.theme; Layout.fillWidth: true; text: "Use an absolute path or ~/path. The final folder name must match the skill name, and the folder must not already exist."; color: root.secondaryText; font.pixelSize: root.theme.font.bodySmall }
                                Label { theme: root.theme; text: "Description" }
                                Field { theme: root.theme; id: createDescription; Accessible.name: "Description"; Layout.fillWidth: true; placeholderText: "What does it do, and when should it be used?"; maximumLength: 1024; enabled: !root.busy }
                                ActionButton { theme: root.theme;
                                    text: "Preview creation"
                                    primary: true
                                    enabled: !root.busy && root.canWrite && createName.text.trim() !== "" && createPath.text.trim() !== "" && createDescription.text.trim() !== ""
                                    onClicked: root.requestPreview({ operation: "create", name: createName.text.trim(), path: createPath.text.trim(), description: createDescription.text })
                                }
                            }
                        }
                        Controls.ScrollView {
                            anchors.fill: parent
                            visible: root.tab === 3
                            contentWidth: availableWidth
                            clip: true
                            ColumnLayout {
                                width: parent.width
                                spacing: root.theme.space(14)
                                Label { theme: root.theme; text: "Validate a skill"; color: root.theme.accent; font.bold: true }
                                Label { theme: root.theme; Layout.fillWidth: true; text: "Check local metadata and source files without executing the skill. Passing these checks does not prove that it works in a coding tool."; color: root.secondaryText }
                                Label { theme: root.theme; text: "Skill folder or Markdown file path" }
                                Field { theme: root.theme; id: validatePath; Accessible.name: "Skill folder or Markdown file path"; Layout.fillWidth: true; placeholderText: "Local skill folder or SKILL.md path"; enabled: !root.busy; onTextEdited: root.validationResult = null }
                                ActionButton { theme: root.theme; text: "Validate"; primary: true; enabled: !root.busy && validatePath.text.trim() !== ""; onClicked: root.request({ action: "validate", path: validatePath.text.trim() }) }
                                Label { theme: root.theme; Layout.fillWidth: true; visible: !!root.validationResult; text: root.validationResult ? root.validationResult.name : ""; font.bold: true }
                                Label { theme: root.theme; Layout.fillWidth: true; visible: !!root.validationResult; text: root.validationResult ? (root.validationResult.errors.length ? root.validationResult.errors.join("\n\n") : "Local checks passed. Runtime compatibility has not been tested.") : ""; color: root.validationResult && root.validationResult.errors.length ? root.theme.urgent : root.theme.accent }
                                Label { theme: root.theme; Layout.fillWidth: true; visible: !!root.validationResult; text: root.validationResult ? root.validationResult.warnings.join("\n\n") : ""; color: root.secondaryText }
                            }
                        }
                    }
                }
                Label { theme: root.theme;
                    Layout.fillWidth: true
                    visible: root.tab === 1 && root.selectedRows.length > 0
                    text: root.hasLegacySelection
                        ? "Selection includes legacy copies. Cleanup reviews unchanged managed copies; original sources stay in place."
                        : "Source edits are already live. Unlink targets selected environments and retains the source catalog entry. Forget removes an unlinked catalog entry, never its original files."
                    color: root.hasLegacySelection ? root.theme.urgent : root.secondaryText
                    font.pixelSize: root.theme.font.bodySmall
                }
                Label { theme: root.theme; Layout.fillWidth: true; visible: root.tab === 1 && root.selectedRows.length > 0 && !root.nativeReady; text: "Native activation requires a backend with the native activation protocol. Saved links do not establish native intent or runtime loading."; color: root.secondaryText; font.pixelSize: root.theme.font.bodySmall }
                Label { theme: root.theme; Layout.fillWidth: true; visible: root.messageError; text: root.message; color: root.theme.urgent; font.pixelSize: root.theme.font.bodySmall; maximumLineCount: 4; elide: Text.ElideRight }
                ColumnLayout {
                    Layout.fillWidth: true
                    Label { theme: root.theme;
                        Layout.fillWidth: true
                        text: root.busy ? "Working…" : root.selectedRows.length && root.tab < 2 ? root.selectedRows.length + " selected · selection alone changes nothing" : root.messageError ? "Resolve the error before continuing." : root.message
                        color: root.selectedRows.length && root.tab < 2 ? root.theme.accent : root.secondaryText
                        font.pixelSize: root.theme.font.bodySmall
                        maximumLineCount: 2
                        elide: Text.ElideRight
                    }
                    Flow {
                        Layout.fillWidth: true
                        spacing: root.theme.space(6)
                    ActionButton { theme: root.theme; text: "Details…"; visible: root.tab < 2 && root.selectedRows.length === 1; enabled: !root.busy; onClicked: root.showDetails(root.selectedRows[0]) }
                    ActionButton { id: nativeOpener; theme: root.theme; objectName: "nativeActivation"; text: "Native activation…"; visible: root.tab === 1 && root.selectedRows.length > 0; enabled: !root.busy && root.canWrite && root.nativeReady && !root.hasLegacySelection; onClicked: root.beginNative(null, nativeOpener) }
                    ActionButton { theme: root.theme; text: "Recheck links…"; visible: root.tab === 1 && root.selectedRows.length > 0; enabled: !root.busy && root.canWrite && !root.hasLegacySelection; onClicked: root.libraryAction("recheck") }
                    ActionButton { theme: root.theme; text: "Unlink…"; visible: root.tab === 1 && root.selectedRows.length > 0 && !root.hasLegacySelection; enabled: !root.busy && root.canWrite; onClicked: root.beginShare(false, "detach") }
                    ActionButton { theme: root.theme; text: "Forget…"; danger: true; visible: root.tab === 1 && root.selectedRows.length > 0 && !root.hasLegacySelection; enabled: !root.busy && root.canWrite; onClicked: root.libraryAction("forget") }
                    ActionButton { theme: root.theme; objectName: "cleanupLegacy"; text: "Legacy cleanup…"; danger: true; visible: root.tab === 1 && root.selectedRows.length > 0 && (root.hasLegacySelection || root.inventoryData.schemaVersion === 1); enabled: !root.busy && (root.canWrite || root.canLegacyWrite); onClicked: root.canLegacyWrite ? root.legacyRemove() : root.libraryAction("legacy-cleanup") }
                    ActionButton { theme: root.theme; text: "Add to catalog…"; visible: root.tab === 0; enabled: !root.busy && root.canWrite && root.selectedRows.length > 0; onClicked: root.registerSelected() }
                    ActionButton { theme: root.theme; text: "Rescan"; enabled: !root.busy; onClicked: root.refresh() }
                    ActionButton { theme: root.theme; text: root.tab === 1 ? "Link to environments…" : "Link selected…"; visible: root.tab < 2; primary: true; enabled: !root.busy && root.canWrite && root.selectedRows.length > 0 && !root.hasLegacySelection; onClicked: root.beginShare(false) }
                    }
                }
            }

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: root.theme.space(24)
                spacing: root.theme.space(12)
                visible: !!root.preview || root.dialog !== ""
                Preview { Layout.fillWidth: true; Layout.fillHeight: true; host: root; visible: !!root.preview }
                RuntimeProfileDialog { id: runtimeEditor; objectName: "runtimeEditor"; Layout.fillWidth: true; Layout.fillHeight: true; host: root; visible: !root.preview && (root.dialog === "runtime-profile" || root.dialog === "runtime-recovery") }
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    visible: !root.preview && root.dialog === "native"
                    RowLayout {
                        Layout.fillWidth: true
                        Label { theme: root.theme; Layout.fillWidth: true; text: "Native activation · " + root.nativeSources.length + (root.nativeSources.length === 1 ? " source" : " sources"); font.pixelSize: root.theme.space(24); font.bold: true }
                        ActionButton { theme: root.theme; text: "Cancel"; enabled: !root.busy; onClicked: root.cancelDialog() }
                    }
                    Controls.ScrollView {
                        id: nativeScroll
                        objectName: "nativeScroll"
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        contentWidth: availableWidth
                        clip: true
                        ColumnLayout {
                            width: parent.width
                            spacing: root.theme.space(12)
                            Label { theme: root.theme; Layout.fillWidth: true; text: root.scopeLabel + " · Runtime: not verified"; color: root.theme.accent }
                            Label { theme: root.theme; Layout.fillWidth: true; text: "Save native intent for the selected catalog sources. On may add links and release owned exclusions; off configures supported native exclusions and retains links. Inherit releases this scope's owned settings and bindings. External restrictions remain. Fresh sessions or a documented native reload are required."; color: root.secondaryText; font.pixelSize: root.theme.font.bodySmall }
                            Dropdown {
                                theme: root.theme; objectName: "nativeIntent"; Layout.fillWidth: true; label: "Intent"; value: root.nativeIntent
                                options: [{value: "on", label: "On"}, {value: "off", label: "Off"}, {value: "inherit", label: "Inherit"}]
                                enabled: !root.busy; onActiveFocusChanged: root.revealNative(this); onChanged: function(value) { root.nativeIntent = value }
                            }
                            Dropdown {
                                theme: root.theme; objectName: "nativeSelection"; Layout.fillWidth: true; label: "Selection"; value: root.nativeSelection
                                options: [{value: "subset", label: "Selected environments"}, {value: "all-configured", label: "All configured local"}, {value: "only", label: "Only selected · others off"}]
                                enabled: !root.busy
                                onActiveFocusChanged: root.revealNative(this)
                                onChanged: function(value) { root.nativeSelection = value; if (value === "all-configured") root.selectNativeConfigured() }
                            }
                            Label { theme: root.theme; Layout.fillWidth: true; text: root.nativeSelection === "only" ? "Only requires intent On. Every other configured local cell will be off; one unsupported cell blocks the whole batch." : root.nativeSelection === "all-configured" ? "The preview captures every configured local environment, including unavailable and manual entries. Previously selected entries outside that set stay selected and block the batch; return to Selected environments to remove them." : "Unselected saved intent stays unchanged. The preview discloses other readers and incidental exposure."; color: root.nativeSelection === "only" && root.nativeIntent !== "on" ? root.theme.urgent : root.secondaryText }
                            Label { theme: root.theme; Layout.fillWidth: true; text: "Configured local now: " + (root.configuredLocal.join(", ") || "none"); color: root.secondaryText; font.pixelSize: root.theme.font.caption }
                            Dropdown {
                                theme: root.theme; objectName: "nativeSource"; Layout.fillWidth: true; visible: root.nativeSources.length > 1; label: "Show saved state for"; value: root.nativeSourceId
                                options: root.nativeSources.map(function(id) { return {value: id, label: root.sourceName(id) + " · " + id} })
                                enabled: !root.busy; onActiveFocusChanged: root.revealNative(this); onChanged: function(value) { root.nativeSourceId = value }
                            }
                            Label { theme: root.theme; Layout.fillWidth: true; text: root.sourceName(root.nativeSourceId) + " · " + root.nativeSourceId; color: root.secondaryText; font.pixelSize: root.theme.font.caption }
                            EnvironmentSelector { Layout.fillWidth: true; host: root; nativeMode: true; scrollView: nativeScroll }
                            ActionButton { theme: root.theme; objectName: "inspectNative"; text: "Inspect native versions…"; onActiveFocusChanged: root.revealNative(this); enabled: !root.busy && !root.demo && root.targetEnvironments.length > 0; onClicked: root.inspectNative() }
                            Label { theme: root.theme; Layout.fillWidth: true; text: "Inspection runs the registry-resolved clients with --version only when you press Inspect. It changes no settings and does not verify runtime loading. Inspection is unavailable in sample mode."; color: root.secondaryText; font.pixelSize: root.theme.font.caption }
                            Repeater {
                                model: root.nativeInspection
                                delegate: Label {
                                    required property var modelData
                                    theme: root.theme; Layout.fillWidth: true; objectName: "nativeInspection-" + modelData.environmentId
                                    text: modelData.environmentId + " · observed version " + modelData.version + "\n" + modelData.executable + "\nSettings unchanged · evidence expires after " + modelData.expiresIn + " seconds · runtime: not verified"
                                    color: root.theme.accent; font.pixelSize: root.theme.font.bodySmall
                                }
                            }
                        }
                    }
                    ActionButton { id: nativePreviewButton; theme: root.theme; objectName: "previewNative"; text: "Preview native changes"; primary: true; enabled: root.canPreviewNative; onClicked: root.submitNative(nativePreviewButton) }
                }
                ShareDialog { Layout.fillWidth: true; Layout.fillHeight: true; host: root; visible: !root.preview && (root.dialog === "share" || root.dialog === "import") }
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    visible: !root.preview && root.dialog === "details"
                    spacing: root.theme.space(14)
                    RowLayout {
                        Label { theme: root.theme; Layout.fillWidth: true; text: root.detailRow ? root.detailRow.name : "Skill details"; font.pixelSize: root.theme.space(24); font.bold: true }
                        ActionButton { theme: root.theme; text: "Back"; onClicked: root.cancelDialog() }
                    }
                    Controls.ScrollView {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        contentWidth: availableWidth
                        clip: true
                        ColumnLayout {
                            width: parent.width
                            spacing: root.theme.space(14)
                            Label { theme: root.theme; Layout.fillWidth: true; text: root.detailRow ? (root.detailRow.description || root.detailRow.integrity || "") : "" }
                            Label { theme: root.theme; text: "Source"; font.bold: true }
                            Label { theme: root.theme; Layout.fillWidth: true; text: root.detailRow ? root.displayPath(root.detailRow.path || root.detailRow.source) : ""; color: root.theme.accent }
                            Label { theme: root.theme; Layout.fillWidth: true; text: root.detailRow ? (root.detailRow.tools ? "Found for: " + (root.detailRow.tools.join(", ") || "no tool locations") : (root.detailRow.mode === "copy" ? "Legacy copies for: " : "Recorded target bindings for: ") + ((root.detailRow.owned_targets || []).join(", ") || "none")) : ""; color: root.secondaryText }
                            Label { theme: root.theme; Layout.fillWidth: true; visible: text !== ""; text: root.detailRow && root.detailRow.errors ? root.detailRow.errors.join("\n\n") : ""; color: root.theme.urgent }
                            Label { theme: root.theme; Layout.fillWidth: true; visible: text !== ""; text: root.detailRow && root.detailRow.warnings ? root.detailRow.warnings.join("\n\n") : ""; color: root.secondaryText }
                            Label { theme: root.theme; Layout.fillWidth: true; visible: root.tab === 1 && root.inventoryData.schemaVersion === 2; text: root.detailRow ? "Source ID: " + (root.detailRow.source_id || root.detailRow.id || "unknown") : ""; color: root.secondaryText }
                            Label { theme: root.theme; Layout.fillWidth: true; visible: root.tab === 1; text: root.detailRow ? "Environment bindings:\n" + root.bindingText(root.detailRow) : ""; color: root.secondaryText }
                            Label { theme: root.theme; Layout.fillWidth: true; text: root.detailRow ? "Provenance:\n" + root.provenanceText(root.detailRow) : ""; color: root.secondaryText }
                            Label { theme: root.theme; Layout.fillWidth: true; visible: root.tab === 1; text: root.detailRow ? "Observed exposure: " + (root.detailRow.exposure || "not verified") + " · Source kind: " + (root.detailRow.source_kind || root.detailRow.mode || "unknown") : ""; color: root.secondaryText }
                            Label { theme: root.theme; Layout.fillWidth: true; text: "Exposure: environments sharing a physical skill root can discover the same link. Removing one binding retains the link while another binding needs it. Runtime: not verified."; color: root.secondaryText }
                            Label { theme: root.theme; Layout.fillWidth: true; visible: root.tab === 1; text: root.detailRow ? root.nativeSummary(root.detailRow) : ""; color: root.secondaryText }
                            ActionButton { id: detailNative; theme: root.theme; objectName: "detailNativeActivation"; text: "Native activation for this skill…"; visible: root.tab === 1; enabled: !root.busy && root.canWrite && root.nativeReady && !!root.detailRow && root.detailRow.mode !== "copy"; onClicked: root.beginNative([root.detailRow], detailNative) }
                            Label { theme: root.theme; Layout.fillWidth: true; text: "Discovery is not proof of runtime enablement. Review tool-specific instructions before reuse."; color: root.secondaryText; font.pixelSize: root.theme.font.bodySmall }
                        }
                    }
                }
                Label { theme: root.theme; Layout.fillWidth: true; visible: root.messageError; text: root.message; color: root.theme.urgent; font.pixelSize: root.theme.font.bodySmall; maximumLineCount: 5; elide: Text.ElideRight }
            }
    }
}
