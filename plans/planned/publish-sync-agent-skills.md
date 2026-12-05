# Verify and publish SyncAgentSkills

## Authorized outcome

The owner requested a real Omarchy runtime smoke test, fresh Astra and Neon
reviews with at most two rounds per seat, accepted fixes, merge to main, AUR
publication, and an issue requesting the existing Omarchy marketplace update.
Write the issue in the owner's voice without assistant attribution. No new
release tag, hosted workflow dispatch, unrelated client-parity expansion or
host installation is requested.

## Scope and ownership

Parent owns all changes on `feat/arch-multi-environment-skills` (base `df5d93b`),
Omarchy smoke evidence, reviewer dispositions, main integration and publication.
The separate AUR checkout is `/home/firstpick/aur-packages/sync-agent-skills`.
Astra 6 checks architecture/transactions/readiness. Neon checks concrete upgrade,
state/path, helper-interruption and packaging/publication edge cases. Both seats
are read-only and start with fresh context. Round two is limited to accepted
round-one findings and fix regressions. No nested delegation.

## Gates and sequence

1. Run the actual Omarchy wrapper and Quickshell process in an isolated headless
   guest environment; verify panel load, scan, preview/cancel, close/reopen,
   helper EOF/exit and restart behavior. Use actual upstream imports and native
   plugin validation. Preserve the existing KDE acceptance home and originals.
2. Fix confirmed runtime/lint defects, document evidence and run focused checks.
3. Start the two requested fresh reviews. Independently reproduce findings and
   explicitly accept/reject/defer each. Fix blockers and request only one bounded
   second review per seat if needed. Unresolved blockers prevent publication.
4. Run final required local checks, build and inspect the package, merge/push the
   reviewed branch to main with `git merge --ff-only`, never squash. Preserve the
   permanent plugin ID, data paths, original skills and recovery records.
5. Derive the AUR commit pin, revision count, checksum and README from the final
   pushed main HEAD, regenerate `.SRCINFO`, validate a clean public-source build,
   then push the AUR Git repository's `master` branch. Check that package versions
   increase relative to the earlier local candidates.
6. File a plain maintainer issue requesting guarded repository migration, with
   the final public main SHA ready for subsequent verification. Its title must
   not start with `[Verify]:` or `[Plugin]:`. Preserve ID/history; never claim
   older marketplace approval covers new code. Verify the returned issue URL.
   Only after the marketplace registry records the migrated repository may the
   separate `[Verify]: SyncAgentSkills update` form be filed. That maintainer
   migration is an external prerequisite, not an automation gate to bypass.

## Status

The actual Omarchy shell/native panel and real Quickshell EOF/exit/restart checks
pass on isolated labwc headless. Full Hyprland-session acceptance remains a
separate unsupported-environment gap, not a passing claim. The native run found
and corrected an unqualified Color collision; actual runtime readback verifies
the narrow screen-name metadata warning. See `docs/omarchy-runtime-smoke.md`.

The current candidate passed 653 host checks in 159.288s with zero skips. The
Python 3.11 core CI profile also passed in 40.822s; 186 GUI/trusted-package checks
were skipped in that minimal profile and are covered by the full host run.
Native lint, plugin validation, compilation and source assembly pass.

Astra R1: accepted, 9/10, no findings; 62 focused checks plus an independent
original-v1-writer migration/shared-binding/process-death/recovery/downgrade
probe passed. No Astra second round is needed.

Neon R1: 8.5/10. Parent dispositions after inspecting the live routing/identity
code and package merge/version behavior:

- F1 accepted: the planned combined verification/migration issue would hit the
  identity mismatch gate. File a plain migration issue first; leave exact-commit
  verification pending the maintainer's registry migration.
- F2 accepted as an operational publication gate: preserve history through a
  fast-forward, derive all AUR metadata from final main HEAD and publish `master`.
  A pending source pin is not proof of public retrieval or package build success.
- F3 deferred: empty/relative XDG environment values resolve incorrectly in the
  original public writer too. Changing state-path resolution during this rename
  needs its own compatibility/retained-data decision; no new regression was
  demonstrated. Existing absolute XDG/project paths pass the review probes.

The source corrections for F1/F2 are documentation/sequence only. Neon R2 is
limited to those fixes and regressions. AUR SSH authentication works; public main
is still the old snapshot. No merge, publication or issue filing has occurred.
