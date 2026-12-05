# Prepare the SyncAgentSkills rename

## Outcome and scope

Prepare this repository and its local AUR recipe for the owner's GitHub rename
from `Firstp1ck/omarchy-skill-manager` to `Firstp1ck/sync-agent-skills`.
The visible product name becomes `SyncAgentSkills`; the desktop launcher, Python
distribution and Arch package become `sync-agent-skills`. Preparation is local:
no push, GitHub rename, release, package installation or marketplace submission.

Parent integration branch: `feat/arch-multi-environment-skills`.
Parent owns integration, documentation, marketplace preparation and AUR metadata.
One isolated Sol worker owns runtime/build branding and its tests; one fresh Sol
review checks the integrated rename. At most two review rounds, with round two
limited to accepted findings and regressions.

## Compatibility decisions

- Preserve the permanent Omarchy ID `firstpick.skill-manager` and the
  `SkillManager.qml` entry point. The live registry lists this source at commit
  `5eb8a66094b27dab9dd754294423462906f0fc81` as of 2026-12-06.
- Preserve user state at `$XDG_DATA_HOME/omarchy-skill-manager` (default
  `~/.local/share/omarchy-skill-manager`) and project state at `.omarchy-skills`.
  No state/schema migration, source relocation or automatic adoption.
- Keep internal Python imports under `omarchy_skills` and existing test/helper
  environment variables. They are compatibility details, not product branding.
- Expose only the new desktop GUI entrypoint. Keep the private stdio helper
  private. Update its callers consistently if its filename changes.
- Change desktop/icon asset identities consistently. Arch packaging conflicts
  with previous local `skill-manager` / `omarchy-skill-manager` packages rather
  than overwriting their files through an installation hook.
- Keep the application version unchanged; publishing a release is separate.
- Keep historical acceptance artifacts and old screenshots attributable to the
  version they tested. Fresh screenshots verify the new visible title.

## Work

1. Inspect current marketplace rules and existing listing. Prepare the rename
   and newer-commit update instructions without inventing migration evidence or
   transferring snapshot verification to new code.
2. Update runtime display names, launchers, Python metadata, desktop/icon files,
   local Arch recipe, source builder and affected tests in one worker commit.
3. Parent updates current documentation and marketplace drafts, and renames the
   standalone AUR draft directory/recipe to `sync-agent-skills`. The final AUR
   source must refer to a reviewed committed revision and disclose that it must
   become publicly reachable before submission.
4. Integrate, inspect, run affected then full checks with trusted local Pi test
   inputs, build source/wheel/package, and inspect isolated GUI screenshots.
5. Fresh Sol review of the integrated public identities, permanent plugin ID,
   state continuity, installed assets, marketplace instructions and test gates.
6. Commit completed preparation; report the owner/maintainer steps that remain
   external. Do not archive the separate multi-environment implementation plan.

## Acceptance

- App/window/menu branding reads SyncAgentSkills; desktop command is
  `sync-agent-skills`; the wheel and Arch package install the matching assets.
- Source checkout, wheel and Omarchy wrapper find the same private backend.
- Existing catalog, links, journals, project/user paths and plugin ID remain
  unchanged and inspectable. No runtime host settings are modified by testing.
- Source release validation, QML lint, desktop entry validation, wheel tests,
  full available suite and Arch package checks pass; gaps are named.
- Marketplace material addresses the existing listing and repository migration,
  preserves its ID, and requests exact-commit review through the current form.
  Existing approval cannot be claimed for the renamed upstream candidate.
- Current docs contain the new repository URL and commands. Historical names
  remain only where they explain compatibility or accurately label old evidence.
- No publication, account/configuration mutation or live-host installation.

## Status

Runtime and packaging rename integrated as `8f6d5cc`; current documentation and
marketplace drafts are prepared. The repository slug `sync-agent-skills` resolves
to the same immutable GitHub repository identity. Existing state paths and plugin
ID are unchanged. The new title was checked offscreen at normal/narrow sizes in
both themes; the root preview now shows the actual renamed desktop app.

Focused desktop packaging and release checks pass. Parent full package build,
final AUR source pin and fresh Sol review remain pending. The marketplace update
draft uses the existing-listing form with an unchecked acknowledgment and target
placeholder. No upstream or marketplace changes have been published.
