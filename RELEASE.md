# SyncAgentSkills release preparation

[README](README.md) · [Development](DEVELOPMENT.md)

## Identity and compatibility

- Product: `SyncAgentSkills`
- Repository: `https://github.com/Firstp1ck/sync-agent-skills`
- Desktop command, Python distribution and Arch package: `sync-agent-skills`
- Permanent Omarchy plugin ID: `firstpick.skill-manager`
- Author: Firstpick. License: MIT.
- Marketplace category: `Developer Tools`. Tags: `ai`, `quickshell`, `system`.

The repository was renamed in place. Existing plugin installations must keep
`firstpick.skill-manager`; a new manifest ID would create a different plugin.
User state stays at `$XDG_DATA_HOME/omarchy-skill-manager`, project state stays
at `.omarchy-skills`, and internal Python imports remain `omarchy_skills`.
The rename changes no catalog schema, source paths, native policies or journals.
The application version remains 0.5.3; no new tag or release is implied.

## Existing marketplace listing

The live registry checked on 2026-12-06 contains this plugin under its old
repository URL. Its listed snapshot is
`5eb8a66094b27dab9dd754294423462906f0fc81`, with maintainer-reviewed evidence for
that exact snapshot. This candidate does not inherit that verification.

Use the [repository rename instructions](marketplace/rename.md) and the
[existing-listing update draft](marketplace/submission.md). The marketplace must
first reconcile the repository identity, then validate and promote the intended
new public commit. Do not create a duplicate initial plugin submission or edit
historical verification records to claim that they cover this update.

## Local checks

Run from the source directory with the required dependencies available:

```bash
python3 -m unittest discover -s tests -v
python3 -m compileall -q omarchy_skills tests
python3 scripts/release.py
python3 scripts/lint_qml.py --require-omarchy
python3 scripts/release.py --build
python3 -m build --wheel --no-isolation
desktop-file-validate packaging/sync-agent-skills.desktop
```

On a host providing `t3-build`, run these commands through that launcher. Native
Omarchy validation additionally uses `omarchy plugin validate .` on an Omarchy
installation. Missing Omarchy imports or unexecuted native checks must remain
explicit gaps. Real Pi/OMP integration checks require the trusted package inputs
documented in the development guide; upstream reports skips when they are absent.

The source builder writes a clean `dist/sync-agent-skills-0.5.3/`, deterministic
archive, SHA-256 and file hashes. Use a fresh output directory for each build.
It excludes private state, plans, handoffs, caches and Git metadata. The single
public GUI entrypoint is `sync-agent-skills`; the private backend is not a CLI.
Build the [Arch package](packaging/arch/README.md) without installing it globally.

The wheel must include the QML resources, matching desktop/icon assets and the
new GUI entrypoint. Verify it from outside the checkout in an isolated home.
Confirm that the same legacy state paths and permanent plugin ID remain intact.
Capture the renamed title and controls without opening a host foreground window.

## Evidence and remaining gates

The staged portable candidate passed 648 host and Arch/KDE guest checks before
this rename. Its 14 GUI journeys and final council corrections are recorded in
`docs/arch-kde-acceptance.md`. Those results establish only their recorded source
commits. The renamed candidate needs its own build, layout and compatibility
checks; earlier screenshots retain their recorded provenance.

Ordinary Arch/KDE Plasma Wayland was exercised. The actual Omarchy shell's panel
and helper lifecycle also passed on an isolated headless wlroots compositor;
see `docs/omarchy-runtime-smoke.md` for the environment, theme correction and
fault/retry evidence. Full Hyprland-session integration, GNOME, native Xorg and
several client/account integrations remain incomplete. See the README for
supported controls and explicit capability refusals.

## Publish after local preparation

1. Commit and review the complete intended source; merge or publish it only under
   the owner's release workflow. This preparation does not push or merge it.
2. Confirm the renamed public repository still has the original GitHub identity,
   license, private reporting and installation/removal instructions.
3. Have a marketplace maintainer reconcile the existing repository listing.
4. Copy the full public default-branch HEAD SHA into the existing-listing update
   draft, review its acknowledgment and obtain explicit submission approval.
5. Submit through the current verification form and select **Verify and publish
   a newer upstream commit**. A write-authorized maintainer reviews the reports
   and applies `approved-and-verified` for the exact commit.
6. Verify the deployed listing shows SyncAgentSkills, the new repository URL,
   the unchanged plugin ID and the intended reviewed snapshot.

No marketplace issue, registry change, GitHub release or AUR upload is performed
by the local release builder. Marketplace install/update commands still follow
mutable upstream HEAD; a verified snapshot does not cover later commits.
