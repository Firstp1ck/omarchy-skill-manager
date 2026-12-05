# Skill manager reference

[README](README.md) · [Development](DEVELOPMENT.md)

Skill Manager is GUI-only. The panel uses a private Python stdio helper; there is no terminal menu, management CLI, or public console entrypoint. `skill-manager` opens the ordinary desktop GUI.

## Requirements and opening

The ordinary desktop app requires Python 3.11+, PyYAML 6 and optional PySide6 6.8+. On Arch, use the [desktop package recipe](packaging/arch/README.md). It opens a normal Qt window without Omarchy or layer-shell. Real Arch X11 and Wayland acceptance remains pending.

The Omarchy panel uses Omarchy Quattro, system Python 3.11+, and PyYAML 6 from Arch's `python-yaml` package. Missing dependencies require a separate user-approved package installation. The plugin does not install them or make network requests.

Open the desktop window with `skill-manager`, or use `skill-manager --demo` for isolated temporary sample skills. The installed wheel includes its QML resources; it does not depend on the checkout directory.

Open the enabled Omarchy panel through its host command:

```bash
omarchy-shell shell summon firstpick.skill-manager '{}'
```

No Setup menu entry is needed. A desktop entry can use the same host action with `Terminal=false`.

## Linking workflow

1. In **All skills**, select one or more original skills. Use **Scope & sources** for additional collection folders or project scope.
2. Choose **Link selected…**, or **Link from path…** for one original skill folder or Markdown file.
3. Select the destination tools and choose **Review changes**.
4. Read the original source targets, native destination paths, and compatibility warnings.
5. Choose **Apply changes** or **Cancel**. Start fresh coding-tool sessions and verify their skill lists.

Original names are preserved. Aliases that would change a declared name are rejected rather than rewritten. Different original sources with the same name cannot occupy one destination simultaneously; choose one, use separate project scopes, or explicitly author a distinct skill yourself.

The sidebar keeps browsing separate from Scope & sources, Validate, and Restrictions. **Select results** selects valid search results, and editing the search clears selection. A zero-result search is distinct from an empty catalog. **+ New skill** creates a new editable original template; this authoring action is distinct from linking existing content. Enter on a focused row opens Details; Space selects it. Escape cancels an idle preview/form or closes the main view. A close requested while work is busy waits for its response.

Preview shows the selected project and planned path changes, not a skill count. **Links to** identifies a symlink target; standalone entries can target a manager-owned adapter rather than the original directory. A preview with no changes disables Apply; use Cancel to return. Validation success means local checks passed, not tested runtime compatibility.

## What is linked

For a standard skill folder, each new native entry is a directory symlink directly to the original folder. Scripts, references, resources, executable bits and SKILL.md bytes remain at the source and are not copied or altered.

The source catalog stores paths, validation fingerprints, and link ownership metadata. It does not create a duplicate library tree for new folder skills.

For a standalone Markdown skill, a private adapter directory contains symlinks only: `SKILL.md` points to the original Markdown file, and resource entries point to its non-skill siblings. Other sibling skills are excluded. Native entries link to that adapter. No wrapper instructions or renamed frontmatter are generated. Pi's original root Markdown file is not duplicated when it is already in the selected Pi root.

Recheck a standalone entry after adding or removing top-level sibling resources. Edits within already-linked files or directories are visible immediately. Use a dedicated skill folder when a standalone file shares a broad or unsuitable parent directory.

## Live sources and compatibility

**Later source edits propagate through existing links without another approval.** A link is not an immutable snapshot or a read-only copy: editing through it edits the original too. Keep original paths available and review changes at the source. Moving, deleting, or replacing a package/source path can leave broken or outdated links; the app will not silently rebind to a different original.

The application preserves content; it does not translate Pi tools, Claude substitutions, Codex tools, permission semantics, or other harness-specific instructions. Warnings flag potential requirements and metadata differences, not certified compatibility. Required programs, services, credentials, extensions, and permissions remain your responsibility.

Validation checks metadata and a bounded source tree without executing skill code. Resource symlinks are recorded opaquely and retained unchanged; their external, missing or cyclic targets are not traversed or certified. A readable, valid main skill definition is still required. Special files and excessive size/depth are refused.

Limits per inspected tree: 32 MiB of regular-file data, 10,000 entries, and 32 levels. Frontmatter is limited to 64 KiB and the main Markdown file to 1 MiB. Aggregate batches can still consume substantial memory and I/O.

## Codex plugin discovery

The app reads `config.toml` under the effective CODEX_HOME and `.codex/config.toml` in the selected project's ancestor scope. It resolves explicitly enabled plugins from configured local marketplaces using `.agents/plugins/marketplace.json`, with `.claude-plugin/marketplace.json` as a legacy fallback, then reads each plugin's `.codex-plugin/plugin.json` or compatible legacy manifest and declared skill paths.

No plugin code, app integration, install hook, authentication flow or network fetch is run. Paths must stay within their declared marketplace/plugin roots. Unsupported, missing, malformed or out-of-root sources produce discovery warnings. Disabled and unconfigured plugins are not automatically included, but their local skill folders can be scanned explicitly through Scope & sources. Remote marketplace caches, CLI profiles and command-line overrides are not resolved automatically.

Search includes tool labels and source provenance, so searching `codex` can find Codex-provided entries even when the description does not mention Codex. These remain discovery candidates, not proof of runtime enablement.

Safe imported names with capitals, spaces, underscores or other supported filename differences are preserved and warned about rather than rewritten. New-skill authoring still requires the portable lowercase naming convention. Path separators, control characters and unsafe names remain rejected. Some native restriction helpers retain stricter naming rules.

## Native locations

User-wide scope is the default. In **Scope & sources**, choose a project directory and **Use scope and scan** for project scope. It commits only after a successful inventory response. Project trust is never changed.

| Tool | User-wide native root | Project native root |
| --- | --- | --- |
| Pi | `~/.pi/agent/skills/` | `.pi/skills/` |
| OpenCode | `~/.config/opencode/skills/` | `.opencode/skills/` |
| Claude Code | `~/.claude/skills/` | `.claude/skills/` |
| Cursor | `~/.cursor/skills/` | `.cursor/skills/` |
| Codex CLI | `~/.agents/skills/` | `.agents/skills/` |

The app uses these standard locations, not a hardcoded `.dotfiles` directory. It respects `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `PI_CODING_AGENT_DIR`, and `CODEX_HOME` where applicable. Codex's current user skill root remains `~/.agents/skills`; CODEX_HOME affects its configuration and legacy/system source locations.

Existing configuration-directory links are preserved. Their routes must remain inside your home for user scope, or inside the selected project for project scope, and use user-owned directories without group/other write access. Broken, unowned, cyclic or out-of-scope root routes are refused. The preview displays the captured physical destination as well as the link's source target. Root identities are rechecked before and during apply; a retargeted root cannot redirect the planned write.

`.agents/skills` is also discovered by Pi, OpenCode and Cursor; Claude's roots are also discovered by OpenCode and Cursor. Selecting a destination is not a guarantee of isolation from other readers.

## Ownership and conflicts

A new link is managed only when the app creates and records it. Existing equivalent links are borrowed read-only, not adopted. An existing independent folder with matching content may be left unowned with a warning; it is not a live managed link and will not receive edits from the selected source.

Conflicting files, directories or links are never silently replaced. An owned link with a different target is treated as an external edit and blocks replacement/removal. Missing managed links can be recreated through a preview. Owned physical destination paths stay pinned across operations; moving a root requires explicit migration rather than adopting a new equal-content entry.

Unlinking inspects link text and metadata without following the source. It can remove broken managed links even when the source is gone. It never deletes the original source folder. Standalone adapters are removed only when their tracked symlink structure is unchanged; added or changed user files block cleanup.

## Library actions

The **Library** is a source catalog, not a collection of content copies.

In both **All skills** and **Library**, a persistent accent outline and **LINKED** marker identify skills with intact manager-owned links. The **Linked to** badges highlight each verified harness. These markers remain visible without selecting the row; the selection checkbox and fill are separate.

Warning badges identify targets that need attention. A failed target does not hide other healthy links. Source edits can show **SOURCE CHANGED** alongside intact link badges because linked content is live. Invalid or missing sources and damaged standalone adapters do not receive healthy-link badges.

**Found for** stays neutral and lists discovery locations that are not verified managed links. Original native locations, borrowed links, unowned copies and legacy copies are not claimed as manager-owned links. Status reflects the current scope and last scan, not tested loading or execution in a coding client.

| Action | Meaning |
| --- | --- |
| Link to tools… | Add links to more selected tools, or repair missing managed links |
| Recheck links… | Revalidate current source content, refresh status, and review repairs or standalone adapter changes |
| Unlink… | Remove matching managed links and their catalog entry, preserving source and unowned entries |
| Details… | Read source path, status and compatibility warnings |

`Linked` means tracked links are intact at the last check, not that execution in every client was verified. An otherwise intact catalog entry with no tracked targets shows `No managed links`; existing equivalent links may have been borrowed read-only. Source changes and attention states still take priority. `Found for` on discovery rows identifies tool locations, not enablement. **Rescan** refreshes inventory without applying repairs. `Source changed` means the live source differs from its last validation fingerprint. `Needs attention` can indicate a missing/invalid source or modified/missing link.

## Legacy copies

Old copied records are labeled **legacy copies**. They are not converted automatically. Link and recheck actions are unavailable for such selections; **Review removal…** previews deletion with the older content-hash and physical-location safeguards. A mixed selection can remove both managed links and unchanged legacy copies; originals remain untouched. Modified copied data is not deleted.

To migrate, review and remove unchanged managed copies explicitly, then select their original source and link it. Restore associated native restrictions first. Never delete the old state directory to bypass ownership checks. Older app versions cannot manage new link records correctly; retain a matching backup when downgrading.

## Native restrictions

**Restrictions** retains conservative native restriction and restore operations. **Preview restriction** reviews a settings change. **Preview settings restore** undoes a recorded restriction without erasing restrictions that existed before it. Cursor disabling is excluded. Pi package-filter cases, OpenCode agent overrides and certain pre-existing Codex entries are refused rather than guessed. Claude visibility controls require a supporting client version.

A configuration change is not proof of runtime disable. Unknown launch overrides, plugin/enterprise settings, future projects and already-loaded instructions remain outside the guarantee. Restore recorded operations newest-first; intervening manual changes are never overwritten.

## Recovery and retained data

Private state lives at `$XDG_DATA_HOME/omarchy-skill-manager`, normally `~/.local/share/omarchy-skill-manager`, or `<project>/.omarchy-skills`. It includes catalog metadata, standalone adapters, policy backups and the latest transaction journal. Keep it owner-only and exclude project state from version control.

After an interruption, use **Restrictions > Preview recovery** and review the restoration before applying it. Link snapshots record link text, not the source's contents. Recovery uses recorded physical paths and refuses intervening changes. Legacy copy cleanup can retain old copied content in its recovery journal.

Do not restart, disable or remove the plugin during apply. Its own close button waits, but an external process kill or host unload can interrupt work. File/link replacement is guarded; directory-adapter replacement remains recoverable rather than globally atomic. Advisory locking does not defeat every malicious same-user filesystem race.

## Removal and retained data

Omarchy's plugin removal removes code and enablement, not original skills, native links, state or separately added menu entries. Use **Library > Unlink…** before removing the app if you want its managed links gone. Removing links is not guaranteed to hide an inherited skill from every client.

Do not remove catalog storage while native links depend on standalone adapters. Restore native restriction changes before deleting their records. Review retained data before any manual deletion. If you added a menu shortcut yourself, remove it separately, preserving other entries and symlinks.

Some Quickshell versions retain old component metadata after updates. A versioned runtime directory avoids that issue for manual local installs; otherwise save work and restart the shell/session if the old UI persists.
