from __future__ import annotations

import importlib.util
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
QML = ROOT / "omarchy_skills/qml"
SPEC = importlib.util.spec_from_file_location("qml_linter", ROOT / "scripts/lint_qml.py")
linter = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(linter)


class LayoutContractTests(unittest.TestCase):
    def test_shared_controls_use_portable_qt_with_injected_theme(self):
        button = (QML / "ActionButton.qml").read_text()
        field = (QML / "Field.qml").read_text()
        self.assertIn("Controls.Button", button)
        self.assertIn("required property var theme", button)
        self.assertIn("Controls.TextField", field)
        self.assertIn("required property var theme", field)
        self.assertNotIn("radius: 7", button + field)
        main = (ROOT / "SkillManager.qml").read_text()
        self.assertIn("border.color: Commons.Color.popups.border", main)
        self.assertIn("radius: Style.cornerRadius", main)
        self.assertIn("Style.space(1120)", main)

    def test_browser_has_no_permanent_source_or_target_form(self):
        browser = (QML / "Browser.qml").read_text()
        self.assertNotIn("Field {", browser)
        self.assertNotIn("targetTools", browser)
        self.assertNotIn("importPath", browser)
        self.assertIn("showDetails", browser)
        self.assertIn("!!modelData.errors", browser)
        main = (QML / "SkillContent.qml").read_text()
        self.assertIn("Workspace", main)
        self.assertIn("ShareDialog", main)
        self.assertIn('visible: root.dialog === "" && !root.preview', main)

    def test_sharing_and_apply_are_separate_views(self):
        share = (QML / "ShareDialog.qml").read_text()
        preview = (QML / "Preview.qml").read_text()
        self.assertIn("host.submitShare()", share)
        self.assertNotIn("host.approve()", share)
        self.assertIn("host.approve()", preview)
        self.assertIn("enabled: view.host.canApprovePreview", preview)
        main = (QML / "SkillContent.qml").read_text()
        self.assertIn('!!preview && !busy && token !== "" && preview.ready !== false', main)
        self.assertIn("if (!canApprovePreview) return", main)
        self.assertIn("host.returnFromPreview()", preview)
        self.assertIn('if (dialog !== "native" && dialog !== "runtime-profile" && dialog !== "runtime-recovery") { cancelDialog(); return }', main)

    def test_original_name_linking_has_no_alias_form(self):
        main = (QML / "SkillContent.qml").read_text()
        sharing = (QML / "ShareDialog.qml").read_text()
        self.assertNotIn("aliasName", main + sharing)
        self.assertIn("Original names are preserved", sharing)
        self.assertIn("No skill content is copied or rewritten", sharing)
        self.assertIn("changeRow.modelData.target", (QML / "Preview.qml").read_text())

    def test_source_actions_distinguish_linking_from_scanning(self):
        main = (QML / "SkillContent.qml").read_text()
        workspace = (QML / "Workspace.qml").read_text()
        share = (QML / "ShareDialog.qml").read_text()
        self.assertIn('text: "Link from path…"; enabled: !root.busy && root.canWrite; onClicked: root.beginShare(true)', main)
        self.assertIn('text: "Scope & sources"; primary: root.tab === 5', main)
        self.assertIn('text: "Use scope and scan"', workspace)
        self.assertIn("view.host.loadWorkspace(", workspace)
        self.assertNotIn("requestPreview", workspace)
        self.assertIn("it is not a link destination", workspace)
        self.assertIn("not a collection", share)

    def test_empty_search_does_not_claim_an_empty_catalog(self):
        browser = (QML / "Browser.qml").read_text()
        empty = browser.split('text: view.host.busy ? "Loading skills…"', 1)[1]
        self.assertIn('view.host.rows.length > 0 ? "No search results.', empty)
        self.assertIn('view.host.tab === 1 ? "No catalog entries in this scope.', empty)
        self.assertLess(empty.index("view.host.rows.length"), empty.index("view.host.tab === 1"))
        self.assertNotIn("Your catalog is empty", browser)

    def test_selection_labels_match_filtered_valid_selection(self):
        main = (QML / "SkillContent.qml").read_text()
        browser = (QML / "Browser.qml").read_text()
        self.assertIn('text: "Select results"', browser)
        self.assertIn('text: "Clear selection"', browser)
        self.assertIn("view.host.filtered.some(function(row) { return !row.errors || row.errors.length === 0 })", browser)
        self.assertIn("Searching clears selection", browser)
        select = main.split("function selectAll()", 1)[1].split("function showDetails", 1)[0]
        self.assertIn("filtered.length", select)
        self.assertIn("!row.errors || row.errors.length === 0", select)
        self.assertIn("onTextEdited: { root.query = text; root.selected = ({}) }", main)
        self.assertNotIn("selected · no changes applied", main)

    def test_discovery_and_local_checks_do_not_claim_runtime_enablement(self):
        main = (QML / "SkillContent.qml").read_text()
        browser = (QML / "Browser.qml").read_text()
        self.assertIn("Found for: ", browser)
        self.assertIn("not verified loading or compatibility", browser)
        self.assertIn("Runtime compatibility has not been tested", main)
        self.assertNotIn("Valid local skill.", main)
        self.assertIn("not a list of enabled skills", browser)

    def test_empty_ownership_label_does_not_hide_attention_states(self):
        browser = (QML / "Browser.qml").read_text()
        self.assertIn('row.linkWarning ? String(row.modelData.link_integrity || "needs attention").toUpperCase()', browser)
        self.assertIn('view.host.tab === 1 && !row.linked', browser)
        self.assertIn('"NO MANAGED LINKS"', browser)
        self.assertLess(browser.index('row.linkWarning ?'), browser.index('"NO MANAGED LINKS"'))

    def test_link_markers_use_verified_targets_not_selection_or_discovery(self):
        browser = (QML / "Browser.qml").read_text()
        self.assertIn('readonly property var linkedTools: modelData.linked_targets || []', browser)
        self.assertIn('readonly property bool linked: linkedTools.length > 0', browser)
        self.assertIn('StatusBadge { theme: view.theme; text: "LINKED"; visible: row.linked }', browser)
        self.assertIn('activeFocus || linked ? view.theme.accent', browser)
        self.assertIn('model: row.linkedTools', browser)
        self.assertIn('model: row.problemTools', browser)
        self.assertIn('Managed link to ', browser)
        self.assertIn('· link needs attention', browser)
        self.assertIn('row.linkedTools.indexOf(tool) < 0 && row.problemTools.indexOf(tool) < 0', browser)
        self.assertIn('font.bold: row.linked', browser)

    def test_link_badges_are_wrapping_noninteractive_status_labels(self):
        badge = (QML / "StatusBadge.qml").read_text()
        browser = (QML / "Browser.qml").read_text()
        self.assertIn('Accessible.role: Accessible.StaticText', badge)
        self.assertIn('border.color: tone', badge)
        self.assertNotIn('MouseArea', badge)
        self.assertNotIn('onClicked', badge)
        self.assertIn('Flow {', browser)
        self.assertIn('claude: "Claude Code"', browser)
        self.assertIn('codex: "Codex CLI"', browser)

    def test_library_explains_repairs_and_legacy_removal(self):
        main = (QML / "SkillContent.qml").read_text()
        self.assertIn('text: "Recheck links…"', main)
        self.assertIn('text: "Legacy cleanup…"', main)
        self.assertIn("Cleanup reviews unchanged managed copies", main)
        self.assertIn("Unlink targets selected environments and retains", main)
        self.assertIn('root.beginShare(false, "detach")', main)
        self.assertIn('root.libraryAction("forget")', main)
        self.assertIn("Source edits are already live", main)
        self.assertIn('root.detailRow.mode === "copy" ? "Legacy copies for: "', main)

    def test_preview_names_project_and_gates_empty_apply_or_evidence_finalization(self):
        preview = (QML / "Preview.qml").read_text()
        self.assertIn("view.host.displayPath(view.host.preview.project)", preview)
        self.assertIn("planned path changes", preview)
        self.assertIn('"Links to: "', preview)
        self.assertIn("No changes are needed", preview)
        self.assertIn("enabled: view.host.canApprovePreview", preview)
        main = (QML / "SkillContent.qml").read_text()
        self.assertIn('!!preview && !busy && token !== "" && preview.ready !== false', main)
        self.assertIn('(!maintenancePreview || preview.ready === true)', main)
        self.assertIn('((preview.changes || []).length > 0 || (maintenancePreview && preview.ready === true && !!preview.evidencePath)', main)
        self.assertIn('|| (runtimePreview && preview.ready === true && preview.externalChange === true && preview.requiresApproval === true))', main)
        self.assertIn('&& !maintenanceChoicesChanged', main)
        self.assertIn('readonly property int changeCount: host.preview ? (host.preview.changes || []).length : 0', preview)
        self.assertIn("view.host.approve()", preview)

    def test_restriction_and_recovery_text_preserves_limits(self):
        tools = (QML / "Tools.qml").read_text()
        self.assertIn("does not prove that a skill is disabled", tools)
        self.assertIn("does not remove pre-existing restrictions", tools)
        self.assertIn("not a general undo history", tools)
        self.assertNotIn('operation: "disable"', tools)
        self.assertNotIn('operation: "enable"', tools)
        self.assertIn('operation: "recover"', tools)
        self.assertIn('"legacy-enable" : "legacy-restore"', tools)
        self.assertIn('view.recovery.status === "recoverable"', tools)

    def test_live_link_risks_are_visible_before_preview(self):
        share = (QML / "ShareDialog.qml").read_text()
        self.assertIn("Editing through a link edits the original too", share)
        self.assertIn("even if you do not select them here", share)
        self.assertIn("Original names are preserved", share)

    def test_authoring_fields_explain_backend_constraints(self):
        main = (QML / "SkillContent.qml").read_text()
        self.assertIn("up to 64 characters", main)
        self.assertIn("final folder name must match the skill name", main)
        self.assertIn("folder must not already exist", main)
        self.assertIn("This does not link it to any tools", main)
        self.assertIn('text: "Skill folder or Markdown file path"', main)

    def test_field_accessibility_uses_names_not_path_examples(self):
        files = {
            "omarchy_skills/qml/SkillContent.qml": ["Search skills", "Skill name", "New directory path", "Description", "Skill folder or Markdown file path"],
            "omarchy_skills/qml/Workspace.qml": ["Project directory", "Collection folder to scan"],
            "omarchy_skills/qml/ShareDialog.qml": ["Original skill path"],
        }
        for name, labels in files.items():
            text = (ROOT / name).read_text()
            for label in labels:
                with self.subTest(file=name, label=label):
                    self.assertIn(f'Accessible.name: "{label}"', text)

    def test_accessible_actions_and_selection_states(self):
        button = (QML / "ActionButton.qml").read_text()
        browser = (QML / "Browser.qml").read_text()
        self.assertIn("Accessible.onPressAction: if (root.enabled) root.clicked()", button)
        selector = (QML / "EnvironmentSelector.qml").read_text()
        self.assertIn("Accessible.role: Accessible.CheckBox", selector)
        self.assertIn("Accessible.checked: primary", selector)
        self.assertIn('Accessible.name: environment.spec.client + " · " + environment.spec.instance_id', selector)
        self.assertIn("Accessible.onToggleAction: if (enabled) clicked()", selector)
        self.assertIn("Accessible.role: invalid ? Accessible.Button : Accessible.CheckBox", browser)
        self.assertIn("Accessible.checkable: !invalid", browser)
        self.assertIn("Accessible.onPressAction: view.host.pick(modelData, !chosen)", browser)

    def test_cancelled_preview_does_not_leave_an_apply_prompt(self):
        main = (QML / "SkillContent.qml").read_text()
        cancel = main.split("function cancelDialog()", 1)[1].split("function sampleView", 1)[0]
        self.assertIn("if (hadPreview)", cancel)
        self.assertIn("Preview cancelled. No changes from this preview were applied.", cancel)
        self.assertIn('backend.send({ action: "cancel" })', cancel)

    def test_metadata_exception_requires_the_exact_verified_token(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "View.qml"
            path.write_text("font.pixelSize: Style.font.body\n")
            warning = 'Warning: View.qml:1:27: Member "body" not found on type "QObject" [missing-property]'
            self.assertTrue(linter.known_metadata_warning(root, warning))
            path.write_text("font.pixelSize: unrelated.body\n")
            self.assertFalse(linter.known_metadata_warning(root, warning))
            path.write_text("font.pixelSize: Style.font.nonexistent\n")
            self.assertFalse(linter.known_metadata_warning(root, warning.replace('"body"', '"nonexistent"')))

    def test_screen_metadata_exception_requires_the_verified_property_and_wrapper(self):
        warning = 'Warning: SkillManager.qml:1:49: Member "name" not found on type "QuickshellScreenInfo" [missing-property]'
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "SkillManager.qml"
            path.write_text('screen: panel.screen ? panel.screen.name : ""\n')
            self.assertTrue(linter.known_metadata_warning(root, warning))
            self.assertFalse(linter.known_metadata_warning(root, warning.replace('"name"', '"missing"')))
            self.assertFalse(linter.known_metadata_warning(root, warning.replace('SkillManager.qml', 'Other.qml')))
            path.write_text('screen: unrelated.name\n')
            self.assertFalse(linter.known_metadata_warning(root, warning))

    def test_workspace_commits_only_after_successful_inventory(self):
        main = (QML / "SkillContent.qml").read_text()
        load = main.split("function loadWorkspace(", 1)[1].split("function refresh(", 1)[0]
        self.assertNotIn("project = nextProject", load)
        self.assertIn('root.project = result.project || ""', main)
        self.assertIn("root.sourceRoot = root.requestedSource", main)


if __name__ == "__main__":
    unittest.main()
