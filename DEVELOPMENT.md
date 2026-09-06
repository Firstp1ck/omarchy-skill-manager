# Development guide

Contributor-only architecture, protocol, testing, and release information.

[README](README.md) · [Advanced reference](TECHNICAL.md) · [Release checklist](RELEASE.md)

## Contract

Skill Manager is GUI-only. New sharing creates links to unchanged original skills and preserves declared names. It neither converts harness-specific instructions nor certifies runtime compatibility. Existing directory-root links are respected without any .dotfiles assumption.

The user explicitly waived delegated implementation workers and independent reviewer runs for this project. Tests and self-review are not independent review evidence.

## Components

| Module | Responsibility |
| --- | --- |
| common.py | Paths, regular-file reads, raw snapshots, explicit opaque symlink nodes and fingerprints |
| paths.py | Native directory-root resolution, scope/owner checks and retarget guards |
| skills.py | Separate safe imported-name validation from portable authoring conventions; source inspection, compatibility warnings and local discovery |
| codex_plugins.py | Bounded, read-only resolution of enabled local Codex plugin manifests and declared skill roots |
| storage.py | Explicit link-aware changes, entry identity checks, locks, journaling, rollback and recovery |
| manager.py | Metadata catalog, original-source linking, standalone adapters, recheck/unlink and legacy cleanup |
| policy.py / jsonc.py | Conservative native restriction settings and exact restoration |
| gui.py | Bounded private stdio protocol and exact-plan approval tokens |
| SkillManager.qml / ui/ | Native navigation, selection, linking, warning and confirmation views |
| scripts/ | Contributor-only validation and reproducible source packaging |

`bin/skill-manager-backend` is private to the QML panel. There is no public console command or module launcher.

## Catalog and source identity

State remains schema version 1 with additive per-entry mode fields. Missing mode means a legacy copy. New records use `mode: link`, `source_kind`, the original source file path, its last validation hash, per-tool link hashes, and canonical destination paths. Standalone records also track an adapter hash.

New normal-folder records create no content library. Native link targets are original directories. Different source paths sharing a name are rejected even when their current bytes match, because they can diverge later. Existing same-source links are reused read-only. Matching independent directories can be borrowed with an explicit warning that they are not live managed links.

Standalone Markdown is supported through `adapters/<name>/`: a directory containing only symlinks. SKILL.md targets the original file; non-skill sibling resources are linked without copying. Existing sibling skills are excluded. Linking a known managed adapter again resolves back to its recorded original after checking adapter ownership. Source paths inside unrelated manager storage are refused.

Source edits propagate immediately through existing links. Recheck refreshes validation metadata, repairs missing managed links and updates standalone resource links. It never copies updated content. Removed/moved/renamed sources produce attention states or refusals; unlink can still remove matching dangling links.

Legacy entries remain visible but cannot be automatically converted by share/sync/recheck. Explicit legacy removal checks old copy hashes and paths before deletion. A later explicit link operation can register the original source.

## Snapshot and transaction safety

Default snapshots and config writes still reject symlinks. `snapshot(..., links=True)` records symlinks opaquely, including dangling links, without traversing targets. Explicit link changes set `Change.links`; the journal records this flag. Old journals default to strict non-link handling.

Changes capture before snapshots and entry identities. Apply checks sources, state, directory routes and destinations before writing, checks each entry again before replacement, and rechecks directory routes before commit. Symlink-to-symlink replacement uses `os.replace`; removals unlink the leaf. Cleanup checks `is_symlink()` before directory handling and never walks a link's target.

Rollback checks the recorded after state and written entry identity. Recovery plans use physical paths plus opaque link snapshots and reject intervening edits. Directory-adapter replacement remains non-atomic but journaled. The advisory lock is not a defense against every malicious same-user race.

New sharing journals contain link/catalog metadata, not source content copies. Explicit cleanup of legacy copied trees can journal their old copied contents for recovery. Source trees may be read into bounded memory to compute validation fingerprints; those snapshots are not persisted as new skill copies.

## Compatibility warnings

Warnings preserve the original metadata and instructions. They flag extra frontmatter, declared compatibility, named Pi integrations for other targets, Claude-specific context/substitution syntax, Codex-specific tools/paths, and opaque resource links. Every preview also states that compatibility is unverified and future source changes are live.

Codex plugin discovery reads only bounded configuration/manifest data, never hooks, app integrations or remote sources. Effective global/project enablement is resolved conservatively; explicit false or invalid enablement overrides must not inherit global true. Imported-name filesystem safety is separate from the stricter authoring convention, so safe original casing survives linking, state loading, rechecking and unlinking.

Do not turn heuristics into a compatible/incompatible certification. Do not supply an alias wrapper or rewrite source text as a fallback. Alias requests that change a declared name must fail explicitly.

## Checks

```bash
python3 -m unittest discover -s tests -v
python3 -m compileall -q omarchy_skills tests
python3 scripts/release.py
omarchy plugin validate .
python3 scripts/lint_qml.py
python3 scripts/release.py --build
```

Tests use temporary homes/projects and sample skills. Coverage includes all five destinations, no-copy content invariants, live edits, source disappearance, link repair, replaced links, staging cleanup, standalone adapters, legacy data, compatibility warnings, root retargets, rollback/recovery, exact GUI tokens, GUI-only packaging and archive reproducibility.

The QML linter reports known engine metadata gaps separately. Color/Style exceptions must match exact verified expressions, not arbitrary similarly named properties. Live UI checks remain separate from static lint. Never launch a second Quickshell instance to test this plugin.

The 0.5.2 native smoke test exercised keyboard search, selection, details, cancellation, explicit sample apply/unlink, project previews, invalid and mixed legacy states, and zero-change approval. Normal 1120 × 760 and narrow 760 × 640 logical panels were checked. Accessible field names, checkbox state and action handlers were inspected at runtime; full screen-reader interaction remains untested.

The native UI follows the read-only omarchy-keybindings reference through shared Omarchy controls. A host component-cache issue may require a fresh versioned runtime path during local updates. Do not change packaged host code or restart the desktop without approval merely to work around a cache.

## Release and state boundaries

The Omarchy release is a Git source bundle and needs no Python wheel build. PyYAML is an external system dependency. Build/validation scripts remain contributor tools, not an application CLI.

The release allowlist excludes state, adapters, caches, virtual environments and machine-local plans/reports/artifacts. Root README and other public docs must not link to excluded local evidence. The builder refuses to overwrite prior release artifacts.

No public repository or marketplace submission is created by local validation. Native skill execution across every client remains unverified, and the user-authorized review waiver is not a marketplace approval.
