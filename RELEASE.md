# Release preparation: 0.5.3

[README](README.md) · [Development](DEVELOPMENT.md)

## Identity

- Plugin: `firstpick.skill-manager`
- Author: Firstpick
- License: MIT
- Public repository: `https://github.com/Firstp1ck/omarchy-skill-manager`
- Category: `Developer Tools`
- Tags: `ai`, `quickshell`, `system`

The owner selected this identity and license, authorized public source publication, and confirmed permission to submit the code and preview assets. On 2026-09-06, the public GitHub repository was created and private vulnerability reporting was enabled and verified through the GitHub API. The initial source publication uses an allowlisted clean source folder. No marketplace approval is claimed.

Record the full commit SHA from the published source and check hosted CI before submitting. Do not confuse source publication with a GitHub release or marketplace listing.

The marketplace's current `registry.json` contains neither `firstpick.skill-manager` nor the intended repository, including its retired-ID and repository-migration records. This is an availability check, not a reservation. Recheck before submission.

## Local checks

Run from the source directory:

```bash
python3 -m unittest discover -s tests -v
python3 -m compileall -q omarchy_skills tests
python3 scripts/release.py
omarchy plugin validate .
python3 scripts/lint_qml.py --require-omarchy
python3 scripts/release.py --build
```

The source builder writes a clean `dist/firstpick.skill-manager-0.5.3/` folder, a deterministic `.tar.gz`, a SHA-256 file, and per-file hashes. It excludes machine-local reports/plans, state, caches, Git metadata, and virtual environments. Use a fresh `--output` directory for a second build; it will not overwrite an existing release.

The GUI-only distribution supports an Omarchy source bundle and an optional standalone Python wheel. The `skill-manager` GUI entrypoint is explicitly allowed; release checks still reject public management commands and other entrypoints. The panel resolves its helper relative to the installed plugin directory. The desktop host loads packaged QML and starts the same private bridge with its own Python interpreter. See the [Arch recipe](packaging/arch/README.md) for package dependencies and local build instructions.

The GitHub workflow runs the Python suite and release-layout checks on Python 3.11 and 3.14. Omarchy-specific validation and GUI behavior must be checked on Omarchy rather than claimed from Ubuntu CI.

## Preparation check: 2026-09-06

Fresh local checks for 0.5.3 passed:

- All 171 automated tests.
- Python source and test compilation.
- Public release-layout, version, documentation-link and image-size checks.
- `omarchy plugin validate .`.
- QML lint with 32 documented host-metadata warnings and no unexpected diagnostics.

These checks do not establish native skill execution in all five coding tools. No live desktop installation or new interactive GUI test was performed during this preparation. GitHub CI must pass on the published source commit. The marketplace exact-commit scan runs after submission.

The submission draft matches the current marketplace headings, category, tags and exact checklist wording. The repository template keeps owner attestations unchecked; confirm them in the final issue body before submission. A clean source bundle can be produced with the builder above; use its output folder as the publication source rather than copying this entire working directory.

## Native verification and screenshots

Version 0.5.3 adds persistent linked-skill indicators and per-harness badges in both browsing views. Healthy managed targets are verified independently; failed targets retain warning badges, while discovery-only locations remain neutral. Source identity, not name alone, associates the indicators. No persisted state or mutation contract changed.

Version 0.5.2 clarifies linking versus scanning, local validation limits, managed-link states, legacy removal and restriction/recovery controls. Project previews identify the project path, empty plans disable Apply, and invalid-only results disable bulk selection. Fields use accessible names; tool toggles expose checked states and accessible actions. The backend protocol and filesystem transaction behavior are unchanged. All 155 automated tests pass. Native keyboard and accessible-action checks passed with sample data at normal and narrow panel sizes, including cancelled/empty previews, project scope, mixed legacy selections and unlinking while retaining originals. Full screen-reader interaction and skill execution in coding clients remain untested.

The 0.5.1 discovery fix adds enabled local Codex plugin sources and safe non-standard name handling. The verified local inventory rises from 56 to 66 entries and from 9 to 19 Codex-labeled entries, including all ten previously missing plugin definitions. No skill content or Codex configuration is rewritten. Profiles and remote plugin caches remain explicit discovery limitations.

Version 0.5.0 replaces copied deployments with original-source symlinks and a metadata catalog. Names and contents stay unchanged; compatibility warnings precede confirmation. Regression coverage adds live edits, source disappearance, no-copy invariants, opaque link cleanup, standalone symlink-only adapters, and explicit legacy-copy handling while retaining root/ownership/transaction safeguards.

Native validation used the existing Omarchy shell and isolated sample sources. Five sample skills produced twenty native links plus one catalog update because Pi already discovered the originals. Preview/cancel and explicit apply passed. The GUI then showed five catalog entries and five deduplicated original sources, not 25 copied variants. Potential Pi-integration warnings appeared above the exact link paths. No real skills were changed.

Root `preview.png` and the workflow images are actual captures of the Keybindings-aligned layout with sample data. Main browsing uses sidebar navigation; workspace and sharing forms are shown only when needed. See [screenshot provenance](images/README.md). They meet the marketplace image-size limits and were inspected for private content.

QML lint reports known engine metadata gaps for PanelWindow, QProcess exit status, and verified nested Omarchy Color/Style tokens. Missing-property exceptions are checked against the exact source expression, not accepted for arbitrary objects. These are disclosed, not silently suppressed. Native runtime checks are separate. A host component-cache problem required a fresh temporary plugin identity for final UI checks; users may need to restart their shell after updates if old components persist.

## Before publication

- Confirm the permanent ID is not already allocated, including retired marketplace listings.
- Review the source, license, screenshots, dependencies, and retained-data removal behavior.
- Create or make the intended GitHub repository public only after explicit owner authorization.
- Establish a private security-reporting channel and update SECURITY.md before submission.
- Publish the clean source files, not private state or ignored implementation evidence.
- Run CI and local Omarchy checks against the exact intended commit.
- Record its immutable full commit SHA and review the repository from a fresh clone.
- Ask the owner to affirm every statement in [the submission draft](marketplace/submission.md).
- Show the completed title and body before asking for explicit issue-submission approval.
- Submit only after approval. A marketplace maintainer must review the exact-commit automated reports and apply the required approval label.

The submission draft deliberately leaves attestations unchecked. Do not turn them into checked statements just to satisfy a validator.

## Marketplace process and remaining gates

The marketplace requires a public root manifest, README, license, external-dependency documentation, and safe installation/removal. Initial publication also needs a fresh exact-commit scan and an explicit `approved-and-verified` maintainer decision. Local tests are not that scan and cannot grant that approval.

This plugin's filesystem operations, private Python child, and dependency instructions must be visible to reviewers. Do not hide installer/package-manager capabilities or claim a security-baseline result that has not run.

Independent worker/reviewer runs were waived during the original release development. The current staged Arch work uses Sol workers and Sol reviews. Native client skill execution across all five tools remains unverified. Filesystem distribution tests do not certify proprietary APIs, native policy precedence, or security.

References:

- https://plugins.omarchy.org/publish.html
- https://plugins.omarchy.org/develop.html
- https://github.com/omacom/omarchy-plugin-marketplace/blob/main/SUBMISSION.md
- https://github.com/omacom/omarchy-plugin-marketplace/blob/main/SECURITY.md

## Standalone desktop delivery gates

Build and inspect a wheel with `python3 -m build --wheel --no-isolation`. The wheel must contain `omarchy_skills/qml/*.qml`, the icon, desktop entry and only the approved GUI entrypoint. Install it into an isolated environment and launch from outside the checkout. Validate the desktop entry with `desktop-file-validate packaging/skill-manager.desktop`. Build the Arch package without installing it globally.

The shared presentation has no Quickshell imports. The Omarchy wrapper retains layer-shell and its host APIs. The desktop path uses a normal `ApplicationWindow`, portable controls and the private backend protocol. No source format, catalog schema, activation rule, application version or plugin identity changes in this wave.

Offscreen evidence covers 1120 × 760 and 760 × 640, dark/light themes, keyboard input and selection, details, target selection, preview/cancel/apply/unlink, legacy and validation views, project scope and busy close. It does not replace the required isolated Arch X11 and Wayland checks, including Wayland without layer-shell, or Omarchy-host regression checks. Full screen-reader verification also remains pending. Do not mark the desktop release gate complete until those environments have been exercised.
