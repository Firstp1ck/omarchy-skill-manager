# Security boundaries

This is an unsandboxed Omarchy plugin with your user permissions. Marketplace validation is not a security audit, certification, or guarantee.

## Unchanged, live source links

New sharing links to original sources; it does not copy skill contents, rewrite frontmatter, change names, alter source permissions, or execute skill code. Source content can change later and becomes visible through links without another approval. Editing through a link changes the original as well; a symlink does not make a writable source read-only. Review updates where the originals live, especially for package-managed sources.

The catalog is metadata-only for normal skill folders. Standalone Markdown uses manager-owned adapters containing symlinks only. Resource links in original skills are retained opaquely, not traversed or certified by validation. Their targets can be external, missing or cyclic. Receiving clients may follow them or execute referenced code later.

Codex discovery reads configured local marketplace/plugin manifests without executing plugin code or fetching remote content. Declared paths cannot escape their local roots, and metadata/entry counts are bounded. Imported names must be safe literal filename components; capitalization or other naming-convention differences produce warnings, not silent normalization. Authoring and native restriction operations can retain stricter naming rules.

Compatibility warnings are heuristic. The app does not provide missing tools, services, runtimes, credentials, permission semantics, or harness-specific syntax. A discoverable link is not proof of safe or equivalent execution.

## Local process and confirmation

The panel runs inside the existing Omarchy shell. Its private Python child receives bounded newline-delimited JSON over inherited pipes. It opens no socket, uses no network API, and does not interpolate input into shell commands. No packages, credentials, trust roots, or privileges are modified automatically.

The child retains each exact guarded Plan in memory and returns only a readable preview and random token. Applying requires a separate user action. Tokens expire after five minutes, are single-use, and are invalidated by cancellation, a new preview/context request, or helper exit.

This local pipe/token is not an authentication boundary against other code running as the same user. The app is not a filesystem sandbox.

## Filesystem protections

Native skill-root directory aliases retain scope, ownership and permission checks. The app never assumes a .dotfiles directory exists. Logical roots and link identities are pinned and rechecked, while writes use captured physical paths rather than following a newly retargeted directory alias.

Symlink-aware operations are explicit. Their snapshots record link text without traversing targets. Unlinking, staging cleanup and rollback check links before directory handling, so removing a directory symlink does not recursively delete its target. Entry identities and before/after fingerprints detect changes during preview/apply. General configuration-file writes retain the stricter no-symlink policy.

Managed links must match recorded locations and targets. Unowned equivalent entries are borrowed, never adopted silently. Conflicts and modified links/adapters are refused. Original source content may change independently; this does not authorize deleting it during unlink.

Legacy copied entries are not migrated automatically. Their explicit removal retains prior copy hashes and location checks. Modified copies stay protected, and any legacy content captured for recovery stays in private state.

## Recovery and limits

Keep state owner-only. It contains private source paths, link metadata, standalone adapters, and possibly old client settings or legacy copied data. Never include it in public bug reports or releases.

The latest journal is recovery data, not permanent history. An external shell unload or process kill during apply can require **Controls > Preview recovery**. The panel's own close action waits for a busy request, but cannot prevent external termination. Recovery uses recorded physical paths and refuses intervening changes.

Directory adapter replacement is recoverable, not globally atomic. The advisory lock coordinates this app, not malicious same-user races. Per-tree size/depth limits do not bound an arbitrarily large batch's total resource cost.

## Updates and reports

Omarchy currently follows mutable upstream HEAD for plugin installs/updates. A reviewed marketplace commit does not automatically cover future changes. Review updates and dependencies yourself.

Report vulnerabilities through [GitHub's private vulnerability reporting form](https://github.com/Firstp1ck/omarchy-skill-manager/security/advisories/new). Private reporting is enabled for this repository. Include the affected version or commit and a minimal reproduction without private skill contents or credentials.

Do not post credentials, private skill contents, recovery journals, or exploit details in public issues. Coordinate disclosure with the maintainer through the private report.
