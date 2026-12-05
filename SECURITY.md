# Security boundaries

Skill Manager runs unsandboxed with your user permissions, either as an ordinary desktop app or inside Omarchy. Marketplace validation is not a security audit, certification, or guarantee.

## Unchanged, live source links

New sharing links to original sources; it does not copy skill contents, rewrite frontmatter, change names, alter source permissions, or execute skill code. Source content can change later and becomes visible through links without another approval. Editing through a link changes the original as well; a symlink does not make a writable source read-only. Review updates where the originals live, especially for package-managed sources.

The catalog is metadata-only for normal skill folders. Standalone Markdown uses manager-owned adapters containing symlinks only. Resource links in original skills are retained opaquely, not traversed or certified by validation. Their targets can be external, missing or cyclic. Receiving clients may follow them or execute referenced code later.

Codex discovery reads configured local marketplace/plugin manifests without executing plugin code or fetching remote content. Declared paths cannot escape their local roots, and metadata/entry counts are bounded. Imported names must be safe literal filename components; capitalization or other naming-convention differences produce warnings, not silent normalization. Authoring and native restriction operations can retain stricter naming rules.

Compatibility warnings are heuristic. The app does not provide missing tools, services, runtimes, credentials, permission semantics, or harness-specific syntax. A discoverable link is not proof of safe or equivalent execution.

## Local process and confirmation

Both GUI hosts use a private Python child receiving bounded newline-delimited JSON over inherited pipes. The backend opens no listening socket, uses no network API, and does not interpolate input into shell commands. No packages, credentials, trust roots, or privileges are modified automatically.

Scanning and ordinary previews do not execute clients or skill code. Explicit native version inspection runs an independently identified installed binary with `--version`, an isolated temporary home, sanitized environment, bounded output and a timeout. That reduces configuration side effects but does not sandbox the executable or prevent it from using its user permissions. Only inspect clients you trust. Runtime-profile support also depends on a separately qualified local helper; it cannot fall back to arbitrary journal-provided commands or raw settings writes.

The child retains each exact guarded Plan in memory and returns only a readable preview and random token. Applying requires a separate user action. Tokens expire after five minutes, are single-use, and are invalidated by cancellation, a new preview/context request, or helper exit.

This local pipe/token is not an authentication boundary against other code running as the same user. The app is not a filesystem sandbox.

## Filesystem protections

Native skill-root directory aliases retain scope, ownership and permission checks. The app never assumes a .dotfiles directory exists. Logical roots and link identities are pinned and rechecked, while writes use captured physical paths rather than following a newly retargeted directory alias.

Symlink-aware operations are explicit. Their snapshots record link text without traversing targets. Unlinking, staging cleanup and rollback check links before directory handling, so removing a directory symlink does not recursively delete its target. Entry identities and before/after fingerprints detect changes during preview/apply. Default snapshot operations reject symlinks. Native configuration adapters can support guarded aliases by capturing the complete logical route and writing only to the checked physical file; they refuse route drift rather than following a new target.

Managed links must match recorded locations and targets. Unowned equivalent entries are borrowed, never adopted silently. Conflicts and modified links/adapters are refused. Original source content may change independently; this does not authorize deleting it during unlink.

Shared discovery roots can expose skills to several clients. Native Off is a client-policy operation, not a filesystem security boundary: another program with your permissions can still read the source. Unsupported controls and conflicting readers block strict requests. Project operations cannot mutate user-scope state or settings. Enabling releases only manager-owned restrictions and cannot silently erase an external deny.

Legacy copied entries are not migrated automatically. Their explicit removal retains prior copy hashes and location checks. Modified copies stay protected, and any legacy content captured for recovery stays in private state.

## Recovery and limits

Keep state owner-only. It contains private source paths, link metadata, standalone adapters, and possibly old client settings or legacy copied data. Never include it in public bug reports or releases.

The current transaction journal is replaced by later ordinary operations. Reconciliation also retains immutable evidence privately so later operations do not erase the original journal. An external shell unload or process kill during apply can require **Recovery & legacy**. The app's own close action waits for a busy request, but cannot prevent external termination. Pending or malformed recovery state blocks ordinary writes while read-only inspection remains available.

Strict recovery refuses intervening edits. Conflict reconciliation requires explicit preservation choices and proof of consistent ownership; it does not overwrite those paths or offer a force-clear. Constrained downgrade reverses only unchanged, representable owned changes before restoring retained v1 metadata. Neither recovery nor file rollback can retract instructions a client has already consumed.

Directory adapter replacement is recoverable, not globally atomic. The advisory lock coordinates this app, not malicious same-user races. Per-tree size/depth limits do not bound an arbitrarily large batch's total resource cost.

## Updates and reports

Omarchy currently follows mutable upstream HEAD for plugin installs/updates. A reviewed marketplace commit does not automatically cover future changes. Review updates and dependencies yourself.

Report vulnerabilities through [GitHub's private vulnerability reporting form](https://github.com/Firstp1ck/omarchy-skill-manager/security/advisories/new). Private reporting is enabled for this repository. Include the affected version or commit and a minimal reproduction without private skill contents or credentials.

Do not post credentials, private skill contents, recovery journals, or exploit details in public issues. Coordinate disclosure with the maintainer through the private report.
