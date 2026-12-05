# Development guide

Contributor-only architecture, protocol, testing, and release information.

[README](README.md) · [Advanced reference](TECHNICAL.md) · [Release checklist](RELEASE.md)

## Contract

SyncAgentSkills is GUI-only. New sharing creates links to unchanged original skills and preserves declared names. It neither converts harness-specific instructions nor certifies runtime compatibility. Existing directory-root links are respected without any .dotfiles assumption.

The current staged Arch implementation uses Sol workers and Sol reviews. Tests and self-review are not independent review evidence.

## Components

| Module | Responsibility |
| --- | --- |
| common.py | Paths, regular-file reads, raw snapshots, explicit opaque symlink nodes and fingerprints |
| paths.py | Native directory-root resolution, scope/owner checks and retarget guards |
| skills.py | Separate safe imported-name validation from portable authoring conventions; source inspection, compatibility warnings and local discovery |
| codex_plugins.py | Bounded, read-only resolution of enabled local Codex plugin manifests and declared skill roots |
| storage.py / maintenance.py | Link-aware transactions, locks, bounded journal validation, explicit conflict reconciliation, retained evidence and constrained downgrade |
| catalog.py / manager.py | Schema-v2 source IDs, physical deployments and bindings; retained v1 maintenance and inventory |
| activation.py / native_qualification.py / native_settings.py | Guarded native activation, independent installed-release qualification and reversible entry edits |
| policy.py / jsonc.py | Retained legacy whole-file restrictions and byte-preserving JSONC edits |
| gui.py | Bounded private stdio protocol and exact-plan approval tokens |
| SkillManager.qml / ui/Backend.qml | Omarchy layer-shell wrapper and Quickshell transport |
| omarchy_skills/qml/ | Shared presentation, injected theme, portable Qt Quick controls and desktop window |
| desktop.py / desktop_transport.py | Optional PySide6 window host and bounded QProcess transport |
| scripts/ | Contributor-only validation and reproducible source packaging |

`bin/sync-agent-skills-backend` is private to the GUI. `sync-agent-skills` is a GUI launcher, with a matching checkout script in `bin/`. There is no public management CLI or module launcher. Core and private-backend imports do not require Qt.

## Catalog and source identity

The GUI uses schema v2, documented in the contributor checkout at `docs/catalog-v2.md`. Listing and previews leave an absent or v1 store unchanged. Users approve initialization or metadata-only migration before source-ID operations. Migration retains exact v1 metadata, links, protected legacy copies, adapter paths and whole-file policy records.

A source ID identifies an original independently of its declared name. Distinct same-name originals remain separate catalog records. A physical deployment has one owner and can serve several environment bindings. Selective detach removes a managed link only after its last binding detaches. Equivalent existing entries stay borrowed and unowned. Catalog retirement never deletes an original.

New standalone Markdown adapters use `adapters/<source_id>/` and contain symlinks only. Migrated name-based adapters keep their paths. `SKILL.md` targets the original file, and non-skill sibling resources are linked without copying. Adapter cleanup checks ownership, drift and known borrowed dependencies.

Source edits propagate through existing links. Recheck validates sources and repairs attached bindings, leaving deliberately detached bindings alone. Missing or renamed sources remain visible, and unchanged owned links can still be detached. Link health does not prove that a client loads the selected source or that a native restriction is effective.

Legacy copies remain protected. Dedicated cleanup and policy restoration retain their old guards. The maintenance backend and shared UI support explicit conflict reconciliation and constrained downgrade to retained v1 state, documented at `docs/maintenance.md`. The private `native-activation` Bridge operation composes entry-owned native exclusions, links and catalog state in one transaction. Its subset/all-configured/only protocol, explicit isolated `inspect-native` action, ownership schema and conservative qualification envelope are documented in the contributor checkout at `docs/native-activation.md`. The shared GUI exposes these operations with paginated exact-cell previews and non-authorizing refusal details. It supports up to 4,096 explicit cells and keeps configured settings separate from refresh-pending and unverified runtime results. The private Pi utility bridge is implemented; its transaction coordinator and whole-profile app flow remain separate work.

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
python3 scripts/lint_qml.py --require-omarchy
python3 scripts/release.py --build
```

Tests use temporary homes/projects and sample skills. Coverage includes legacy destinations and registry-backed local link destinations, no-copy content invariants, live edits, source disappearance, link repair, replaced links, staging cleanup, standalone adapters, legacy data, compatibility warnings, root retargets, rollback/recovery, exact GUI tokens, GUI-only packaging and archive reproducibility.

External integration checks require explicit trusted local inputs: `SKILL_MANAGER_TEST_PI_UTILS` points to the supported `@firstpick/pi-utils` package root, and `SKILL_MANAGER_TEST_PI_PACKAGE` points to the installed `@earendil-works/pi-coding-agent` 1.8.0 package root. The latter imports its actual resource resolver in disposable homes; it does not run skill code. Set both for the complete acceptance suite. Missing inputs produce explicitly reported skips, which cannot substitute for integrated release evidence. Qt tests likewise require the optional desktop dependencies. On hosts with a shared resource launcher, run these contributor commands through that launcher without making it a project dependency.

`python3 scripts/lint_qml.py` always checks the shared QML and checks the wrapper when Omarchy imports are available. `--require-omarchy` makes missing wrapper imports a failing gate. The linter chooses Qt 6 rather than a Qt 5 `qmllint` found earlier on PATH; `QMLLINT` can select another Qt 6 executable. The QML linter reports known engine metadata gaps separately. Color/Style exceptions must match exact verified expressions, not arbitrary similarly named properties. Live UI checks remain separate from static lint. Never launch a second Quickshell instance to test this plugin.

The 0.5.2 native smoke test exercised keyboard search, selection, details, cancellation, explicit sample apply/unlink, project previews, invalid and mixed legacy states, and zero-change approval. Normal 1120 × 760 and narrow 760 × 640 logical panels were checked. Accessible field names, checkbox state and action handlers were inspected at runtime; full screen-reader interaction remains untested.

The shared UI uses portable Qt Quick Controls with an injected theme. The Omarchy wrapper maps the shell palette, fonts, spacing and fills into that theme. A host component-cache issue may require a fresh versioned runtime path during local updates. Do not change packaged host code or restart the desktop without approval merely to work around a cache.

## Release and state boundaries

The Omarchy release remains a Git source bundle. The ordinary desktop app also ships as a Python wheel with QML inside `omarchy_skills/qml`, a GUI entrypoint, a desktop entry and an icon. The [Arch recipe](packaging/arch/README.md) builds that wheel from the same source bundle. PyYAML is an external system dependency. Build/validation scripts remain contributor tools, not an application CLI.

The release allowlist excludes state, adapters, caches, virtual environments and machine-local plans/reports/artifacts. Root README and other public docs must not link to excluded local evidence. The builder refuses to overwrite prior release artifacts.

No public repository or marketplace submission is created by local validation. Native skill execution across every client remains unverified, and independent implementation review is not a marketplace approval.

## Desktop transport and verification

The standalone host starts the existing `gui.main` bridge through `QProcess`, with an argument list and the current interpreter. No shell or public management CLI is involved. It uses the same result shape, exact preview and one-use token rules as the panel. PySide6 is imported only by the optional desktop path.

Only one request is active. Request IDs are strictly correlated, requests are capped at 1 MiB, and response lines at 32 MiB. Reads use 64 KiB chunks. Stderr never releases the request lock. A 60-second warning leaves the operation busy; the app waits for a response or process exit and refuses another operation or shutdown. A malformed stream closes stdin and drains the child without killing a potentially active apply. Idle reset also discards pending previews through EOF before starting a fresh bridge. On idle window close, EOF lets the bridge discard pending previews and clean up; bounded terminate/kill escalation applies only to idle shutdown. An interrupted response directs the user to recovery.

Run the desktop checks with `QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -p 'test_desktop*.py' -v`. They use the bridge's temporary sample home, never real skills. Qt-dependent checks report a skip in core-only installations. Wheel checks require `python-build` and setuptools, and verify the actual archive's QML, desktop assets and GUI entrypoint. `python3 -m build --wheel --no-isolation` builds the standalone artifact. Use an isolated environment to install and launch it from outside the checkout.

Offscreen checks cover keyboard search, row Space/Enter actions, dropdown selection, cancellation, sample apply/unlink, project previews, narrow rendering and busy-close behavior. They do not establish real Arch X11/Wayland integration, an Omarchy shell session, IME behavior or screen-reader operation. Keep those release gates explicit.

The desktop package was built locally on EndeavourOS with Python 3.14 and Qt/PySide6 6.12.1. Its installed wheel was loaded from outside the checkout in isolated temporary homes and private D-Bus sessions. KWin's virtual backend exercised native Wayland `xdg_toplevel` and Qt's X11 backend over Xwayland at both required sizes, including sample preview/cancel/apply and busy close. The virtual Xwayland check needs `XWAYLAND_NO_GLAMOR=1` with KWin's software compositor; the initial GPU-buffer import failed before that adjustment. This is partial desktop evidence, not a clean Arch-system, GNOME, native Xorg or Omarchy-host acceptance result.
