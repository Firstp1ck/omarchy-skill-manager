# Update the existing SyncAgentSkills listing

SyncAgentSkills was previously named Skill Manager. This is the same plugin and
GitHub repository, renamed in place. Keep the existing listing and permanent
manifest ID `firstpick.skill-manager`.

## Observed listing and repository

Read-only checks on 2026-12-06 found:

| Field | Value |
| --- | --- |
| Old repository | `Firstp1ck/omarchy-skill-manager` |
| New repository | `Firstp1ck/sync-agent-skills` |
| Immutable GitHub database ID | `1359402277` |
| Immutable GitHub node ID | `R_kgDOUQbVJQ` |
| Existing plugin ID | `firstpick.skill-manager` |
| Listed branch | `main` |
| Listed snapshot | `5eb8a66094b27dab9dd754294423462906f0fc81` |
| Category | `Developer Tools` |
| Tags | `ai`, `quickshell`, `system` |

The old GitHub API URL redirects to the same database ID. The new public
repository resolves directly with that ID. The current marketplace registry
still uses the old repository URL. Its prior approval applies only to the listed
snapshot, not this renamed candidate.

## Marketplace maintainer handoff

Ask a marketplace maintainer to reconcile the old URL with the new canonical
repository using the marketplace's guarded repository migration process. Preserve
`firstpick.skill-manager`, the old listed commit and its historical review
records. GitHub redirects alone do not prove that the catalog has been migrated.

The marketplace owns `scripts/migrate-repositories.mjs` and
`scripts/repository-identity.mjs`. Its migration tool verifies immutable GitHub
IDs, the configured plugin set and the prior listing, and guards the registry,
catalog, Explorer and preview tree. A fresh plan must be produced against the
maintainer's current checkout and observations. Do not hand-edit a repository URL
or invent a migration record that bypasses those checks.

Use a plain maintainer issue, such as **Migrate the existing SyncAgentSkills
repository listing**. Do not prefix its title with `[Verify]:` or `[Plugin]:`:
those prefixes trigger snapshot automation that rejects the new URL until the
registry's repository identity has been migrated. Include the intended new
public commit as context; this issue does not itself request automated promotion.

Suggested maintainer request text, for review before posting:

> Please migrate the existing `firstpick.skill-manager` listing from
> `Firstp1ck/omarchy-skill-manager` to `Firstp1ck/sync-agent-skills`. The repository
> was renamed in place; GitHub database ID `1359402277` and node ID
> `R_kgDOUQbVJQ` are unchanged. The display name is now SyncAgentSkills. Keep the
> existing plugin ID and historical snapshot/review evidence. After repository
> reconciliation, I will request promotion of the intended newer public commit
> through the plugin verification form.

## Promote the renamed application

After the repository migration and publication of the intended default-branch
source, use the [existing-listing update draft](submission.md). Its intended issue
title is `[Verify]: SyncAgentSkills update`.

1. Read the marketplace's current verification form again. Its fields and policy
   may have changed since this preparation.
2. Resolve the full 40-character SHA of the public default-branch HEAD after the
   intended rename changes are merged. Replace the draft's target placeholder.
   Do not use the old listed snapshot or an unpublished local branch SHA.
3. Review the acknowledgment and check it only after the owner agrees. The draft
   deliberately has an unchecked box and an invalid target placeholder, so it
   cannot accidentally represent a ready or approved request.
4. Show the completed title/body and obtain explicit approval before posting.
5. Select **Verify and publish a newer upstream commit**, preserving the exact
   existing plugin ID. Do not use the new-plugin submission form.
6. A marketplace maintainer must review the exact-commit compatibility/baseline
   reports and apply `approved-and-verified`. Repository migration alone cannot
   verify new code or transfer the previous snapshot's approval.
7. Check the deployed page for SyncAgentSkills, the new repository URL, unchanged
   ID, new reviewed commit and correct installation instructions.

The installed plugin still uses:

```bash
omarchy plugin update firstpick.skill-manager
omarchy-shell shell summon firstpick.skill-manager '{}'
```

Existing user/project state, sources, managed links and recovery records remain
in their original locations. The desktop package/command is `sync-agent-skills`.
Omarchy's plugin ID is intentionally independent of that command.

## Sources

- [Live registry](https://github.com/omacom/omarchy-plugin-marketplace/blob/main/registry.json)
- [Marketplace submission and update rules](https://github.com/omacom/omarchy-plugin-marketplace/blob/main/SUBMISSION.md)
- [Current verification form](https://github.com/omacom/omarchy-plugin-marketplace/blob/main/.github/ISSUE_TEMPLATE/verify-plugin.yml)
- [Verification process](https://github.com/omacom/omarchy-plugin-marketplace/blob/main/VERIFICATION.md)
- [Guarded migration tool](https://github.com/omacom/omarchy-plugin-marketplace/blob/main/scripts/migrate-repositories.mjs)
- [Repository identity checks](https://github.com/omacom/omarchy-plugin-marketplace/blob/main/scripts/repository-identity.mjs)
