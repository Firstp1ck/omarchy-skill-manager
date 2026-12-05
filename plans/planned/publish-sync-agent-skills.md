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
   reviewed branch to main without losing the pinned commit. Preserve the
   permanent plugin ID, data paths, original skills and recovery records.
5. Point AUR metadata to the public reviewed source, regenerate version/hash and
   `.SRCINFO`, validate a public-source build, then publish the AUR Git repository.
6. File the current marketplace existing-listing issue with the final public SHA
   and repository-identity migration request. Preserve ID/history; never claim
   older marketplace approval covers new code. Verify returned issue/public URLs.

## Status

The actual Omarchy shell/native panel and real Quickshell EOF/exit/restart checks
pass on isolated labwc headless. Full Hyprland-session acceptance remains a
separate unsupported-environment gap, not a passing claim. The native run found
and corrected an unqualified Color collision; actual runtime readback verifies
the narrow screen-name metadata warning. See `docs/omarchy-runtime-smoke.md`.

Existing candidate passed 652 tests and Sol rename review. A fresh 653-test host
run is active for the runtime/lint changes. AUR SSH authentication works. Public
main is still the old snapshot. Astra/Neon final reviews and publication remain
pending; no external mutations have occurred.
