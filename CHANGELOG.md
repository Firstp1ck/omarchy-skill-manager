# Changelog

## Unreleased

- Rename the app to SyncAgentSkills and the desktop command, Python distribution
  and Arch package to `sync-agent-skills`.
- Update repository links to `Firstp1ck/sync-agent-skills`.
- Preserve the permanent Omarchy ID `firstpick.skill-manager`, existing state
  paths and internal Python imports so the rename does not move user data.
- Prepare the existing marketplace listing's repository migration and a newer
  exact-commit update request. Earlier verification does not cover this candidate.

## 0.5.3

- Highlight linked skills with a persistent LINKED marker, accent outline and bold source path in All skills and Library.
- Show highlighted badges for each verified linked harness, separate from selection and neutral discovery labels.
- Show failed targets as warning badges while retaining other healthy links.
- Verify targets independently and associate status by canonical source path rather than skill name.

## 0.5.2

- Distinguish linking one skill from scanning a collection with Link from path and Scope & sources.
- Clarify discovery, validation, live-source behavior, native restrictions and legacy-copy removal.
- Fix empty-search messages and disable bulk selection when every result fails checks.
- Show project paths and explicit link targets in previews; disable Apply when nothing would change.
- Give fields stable accessible names and expose selection states and accessible actions.
- Refresh native sample-data screenshots for the current interface.

## 0.5.1

- Discover skills declared by explicitly enabled local Codex plugins and configured marketplaces.
- Preserve safe non-standard imported names, including Spreadsheets and Presentations, with compatibility warnings.
- Keep strict safe-path checks and the portable naming convention for newly authored skills.
- Search tool labels, source provenance and paths as well as names/descriptions.
- Warn that linking plugin skill files does not install their apps, MCP tools, runtimes or authentication.

## 0.5.0

- Link standard skill folders directly to their original sources instead of copying them.
- Keep a metadata-only catalog; standalone Markdown uses symlink-only adapters without rewriting content.
- Preserve original skill names and remove alias rewriting and its GUI field.
- Warn about potential harness-specific integrations, metadata, resource links, and live source updates before confirmation.
- Recheck and repair links, and unlink managed entries without deleting their sources, even when sources disappear.
- Keep existing copies as explicit legacy entries; never migrate or overwrite them automatically.
- Retain root-link, ownership, collision, preview-token, rollback and recovery safeguards.

## 0.4.1

- Support user-owned dotfile-managed native skill directories without replacing their symlinks.
- Show canonical destinations in previews and recheck directory-link identities before and during apply.
- Pin owned copies to physical locations and refuse silent adoption after a root moves.
- Preserve existing overwrite, scope, rollback, and unrelated configuration-file protections.

## 0.4.0

- Match Omarchy Keybindings with native Omarchy buttons, inputs, dropdowns, typography, spacing, and border styling.
- Replace stacked toolbars and the permanent right column with sidebar navigation and a wider skill list.
- Move scope/source settings to Workspace, targets/aliases to a focused sharing view, and details to an on-demand view.
- Give change review the full window content area while retaining separate preview and apply steps.
- Preserve all GUI operations and exact-plan approval safeguards; remain GUI-only.

## 0.3.0

- Make Skill Manager GUI-only.
- Remove the public CLI, terminal menu, module launcher, console entrypoint, and legacy launcher installer.
- Keep the native Quickshell panel and its private stdio helper.
- Replace CLI usage and recovery documentation with GUI workflows.
- Reject CLI files and console entrypoints in release checks.

## 0.2.0

- Add a native Quickshell panel for discovery, selection, sharing, library maintenance, creation, validation, and native controls.
- Add a private stdio backend with one-use, expiring preview tokens and existing source/destination drift checks.
- Add an Omarchy marketplace manifest, MIT license, screenshots, release checks, and submission preparation.
- Retain the CLI and terminal interface for existing users.
- Keep Cursor disabling excluded and document native compatibility limits.

## 0.1.0

- Initial local CLI and terminal menu for sharing complete skill folders across five coding tools.
- User/project libraries, explicit aliases, updates, ownership-aware removal, previews, and recoverable transactions.
