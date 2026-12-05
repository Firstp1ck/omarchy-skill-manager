# Skill Manager on Arch and across agent environments

Status: council agreed after three rounds; implementation has not started.
Date: 2026-12-05.
Baseline: v0.5.3, commit `5eb8a66`.
Planning branch: `plan/arch-multi-environment-skills`.

## Outcome and scope

Run Skill Manager as an ordinary desktop application on Arch Linux, while retaining the Omarchy plugin. Discover skills already installed in any supported local agent environment, retain one original source, and let the user share each skill with one, several, or all configured environments. Provide individual enable and disable controls wherever the identified client can enforce them.

The full requested outcome also includes ChatGPT, Claude app, Google apps and independent T3 Code controls. These remain explicit requirements. They cannot be declared complete through filesystem linking alone. Cloud/account integrations and independently controlled clients sharing configuration need supported product interfaces. The capability gates below determine which combinations can ship; unsupported combinations remain visible as gaps.

This task produces a plan. Implementation, client configuration changes, package installation, publication and releases are separate work.

## What exists today

The Python backend already handles bounded discovery, unchanged source links, a source catalog, exact previews, approval tokens, guarded writes, locks, rollback and recovery. Preserve these contracts in `paths.py`, `storage.py`, `manager.py` and `gui.py`.

The Omarchy dependency is in presentation and launch: `SkillManager.qml` uses a Quickshell layer-shell window; `ui/` imports `qs.Commons` and `qs.Ui`; `ui/Backend.qml` uses `Quickshell.Io`. A launcher alone will not make these components portable.

The fixed five-tool list is in `common.py`; discovery reader sets are in `skills.py`; the GUI protocol also caps tool selections at five. `manager.remove()` removes every tracked target and its catalog record. `policy.enable()` restores a whole recorded restriction operation in reverse order. Neither operation implements an independent cell in an enable/disable matrix.

Baseline verification: `t3-build python3 -m unittest discover -s tests -q` passed 171 tests in 5.820 seconds. `t3-build python3 scripts/release.py` passed. No real client loading or new GUI behavior was tested during planning.

## Environment support and evidence

An environment means a concrete client, host, profile/configuration, version and scope. The model selected inside it is a separate property. Choosing Gemini inside Pi does not give Pi Antigravity's discovery behavior.

The configured-local set contains detected client installations and their identified profiles, client-specific configuration/skill roots, and instances explicitly added by the user. A missing skills directory does not exclude an installed client. A shared `.agents` directory alone does not instantiate every possible reader. Registry entries without installation, client-specific configuration or explicit selection are unavailable candidates, not active bulk targets. Retained profiles with no executable are shown as configured but unavailable; operations requiring runtime verification block until resolved or explicitly excluded. Show this membership, detection evidence and unavailable/cloud entries before confirming an all/only operation. Capture the set in the preview; reject apply if relevant client/configuration evidence changes. Unknown installations outside the inspected host/profile set remain outside any guarantee.

Paths below are defaults and research inputs, not a tested release support matrix. Implementation must resolve effective configuration and establish a supported version range before enabling mutations. Shared roots are discovery inputs, never an assurance of independent control.

| Environment | Local discovery and sharing direction | Enable/disable boundary |
| --- | --- | --- |
| Codex CLI | User `~/.agents/skills`; project `.agents/skills`; include documented system and plugin sources read-only. | Versioned `skills.config` settings with precedence checks. Shared readers must be evaluated. [Skills](https://learn.chatgpt.com/docs/build-skills), [config](https://learn.chatgpt.com/docs/config-file/config-reference). |
| ChatGPT desktop | Standalone skills are documented; validate its actual local roots and settings independently of Codex CLI. Linux documentation includes Arch. | Local, plugin and workspace/account lifecycles need separate capabilities. Do not infer an independent ChatGPT switch from Codex configuration. [Skills](https://learn.chatgpt.com/docs/build-skills), [Linux](https://learn.chatgpt.com/docs/linux/linux-app). |
| ChatGPT web/mobile | Plugin skills are documented across these clients. | No automatic local-directory or account-management guarantee. Supported connector research is required. [Skills](https://learn.chatgpt.com/docs/build-skills), [workspace controls](https://learn.chatgpt.com/docs/enterprise/skills). |
| Claude Code, terminal and desktop Code | Personal/project `.claude/skills`, configured directories and plugins. Treat downloaded `synced/` skills as externally managed sources. | Supported versions provide `skillOverrides` for non-plugin skills. Test each engine version, qualified names, aliases and settings precedence. [Skills](https://code.claude.com/docs/en/skills). |
| Claude app, chat and Cowork | Account-enabled skills have a different lifecycle from local Code skills. ZIP upload is a documented installation route. | Begin with explicit export/manual setup where necessary. Account sync is a separate adapter, not a local symlink. [Skills](https://code.claude.com/docs/en/skills), [custom skills](https://support.claude.com/en/articles/12512198-how-to-create-custom-skills). |
| Antigravity App, CLI and IDE | Current common global root `~/.gemini/config/skills`; project `.agents/skills`. CLI and legacy IDE locations differ and need product/version-specific read-only discovery. | Individual disable control is not established by this research. Link-only until verified. Remote sessions need separate handling. [Google documentation](https://antigravity.google/docs/skills/). |
| Gemini CLI | User `~/.gemini/skills` and `~/.agents/skills`; project equivalents; built-in and extension sources. | Native per-skill enable/disable exists, including workspace scope; settings use `skills.disabled`. Verify merge precedence and extension behavior. [Skills](https://geminicli.com/docs/cli/skills/), [settings](https://geminicli.com/docs/reference/configuration/). |
| Gemini consumer apps | Google offers web, mobile and desktop apps; desktop documentation lists Windows/macOS. | No local `SKILL.md` loader or independent skill-control interface established here. Keep this requirement blocked pending evidence; do not equate Gems with Agent Skills. [Gemini](https://gemini.google/about/), [desktop](https://gemini.google/desktop/). |
| Pi | Effective agent directory, normally `~/.pi/agent/skills`; project `.pi/skills`; shared `.agents` roots; configured resources and installed packages. | Exact resource exclusions exist; package filters and launch overrides need separate verification. [Skills](https://raw.githubusercontent.com/earendil-works/pi/main/packages/coding-agent/docs/skills.md), [settings](https://raw.githubusercontent.com/earendil-works/pi/main/packages/coding-agent/docs/settings.md). |
| Oh-My-Pi | Separate OMP adapter for active profile, normally `~/.omp/agent/skills`, project `.omp/skills`, configured and package/plugin sources. Do not alias OMP to Pi. | Native filters include ignored skills and disabled extensions; qualify names and respect profile/config precedence. [Skills](https://raw.githubusercontent.com/can1357/oh-my-pi/main/docs/skills.md), [configuration](https://raw.githubusercontent.com/can1357/oh-my-pi/main/docs/config-usage.md). |
| Cursor | Existing `.cursor/skills` and compatibility/shared roots require installed-version verification. Current official skills URL redirects to Grok Build documentation. | No verified independent per-skill deny found. Manual-only frontmatter is insufficient and would change the shared source. Preserve link-only status. [Documentation redirect](https://cursor.com/docs/context/skills). |
| OpenCode | Native `.opencode`, shared `.agents`/`.claude`, configured sources and catalogs. Support v1 and v2 contracts explicitly. | V1 uses name permissions; v2 uses ordered rules and path-derived IDs. Native v2 fields outrank conflicting legacy fields. Agent overrides can change the result. [Skills](https://opencode.ai/docs/skills/), [migration](https://opencode.ai/docs/migrate-v1/). |
| T3 Code | Show the selected execution host and provider instance; derive skill access from that runtime and its effective configuration. No invented `.t3/skills` destination. | Standalone and T3 sessions sharing a provider configuration are coupled. Independent T3-only control requires a supported separate instance/configuration and verification. Remote hosts are not local sync targets. [Composer](https://github.com/pingdotgg/t3code/blob/main/docs/user/composer.md), [Pi provider](https://github.com/pingdotgg/t3code/blob/main/docs/user/providers-pi.md). |

T3-specific conclusions also use the inspected local checkout at `/mnt/SSD_NVME_4TB/GitHub/Testing/t3code-v2`, particularly `docs/user/providers-{claude,codex,antigravity,pi}.md`, `docs/user/composer.md` and `apps/server/src/provider/Drivers/AntigravitySkills.ts`. These are source observations, not proof that every installed T3 version behaves identically. Its Antigravity adapter uses a private profile and exposes selected global paths through that profile. Never edit T3's private state to simulate an integration.

## Agreed design direction

### One catalog, original content, explicit environment adapters

Retain live original sources. Linking preserves names, bytes, resources and executable permissions. Do not introduce automatic copies, instruction translation, renaming, source moves or a second content library. An explicit export for a cloud upload is a separate, user-requested snapshot with its source hash and export time.

Keep discovery read-only. A newly installed skill appears after startup scan or Rescan, with every provenance path. The user selects its source and destinations, reviews one plan, then applies. Do not silently distribute newly discovered executable instructions. Content changes to an already linked original remain live, as today. Source disappearance or package relocation marks affected links for attention; it never selects a replacement by name.

Use explicit Python adapters, not a dynamic plugin framework. Each adapter supplies discovery rules, default destinations, effective settings, precedence, native skill IDs, supported operations and verification requirements. Adapters return planned changes; only the existing transaction layer writes files.

### Sources, physical entries and activation are separate

Introduce schema v2 with validated records for:

- A stable source ID, original source path/kind, declared name, last validated fingerprint and provenance. Different originals remain distinct even if names or bytes match.
- An environment instance ID with client/version, host, effective configuration/profile and user/project scope. Record configuration paths, not credentials.
- A physical deployment entry with its owned path, link fingerprint, captured root route and dependent environment bindings. Borrowed entries have no deletion ownership.
- Per-skill/environment intent `on`, `off` or `inherit`, plus individually owned native-setting edits and their prior values. Unspecified cells remain unchanged during an operation.

Deduplicate aliases of the same resolved source while retaining provenance. Resolve logical destination aliases to one physical entry and one mutation. Two environment bindings must never independently own and delete the same link. Retain catalog sources when they have no deployments.

`inherit` removes this scope's managed bindings and restrictions, restoring the client's unmanaged default in user scope or deferring to effective user settings in project scope. It makes no on/off guarantee. Project actions write only project-owned links, settings and state; user resources remain read-only. Hiding an inherited user skill requires a verified project-native override, otherwise preflight blocks. A project destination alias into user-owned storage cannot bypass this rule.

Standalone adapters have source-ID ownership and stored physical paths. Allocate new adapter paths by source ID, not declared name. Preserve migrated adapter paths to avoid rewriting existing links. Delete an unchanged owned adapter only after its last tracked dependency is removed and no known borrowed dependency remains; unknown or changed contents block deletion.

Prefer explicit links in each selected client's native root when that client has one, while accounting for all compatibility readers. This makes intent durable if another client's shared link is later removed. If two roots are physically identical, store one deployment with multiple bindings.

### Define enable and disable honestly

The matrix displays desired state separately from observed exposure, link health, native settings and runtime verification. Exposure can include an origin, owned link, borrowed link, package/plugin source, shared root or inherited user scope. These are separate facts, not one mutually exclusive status enum.

An enable request makes the selected source discoverable and removes only manager-owned restrictions. A user/admin restriction remains visible and blocks a success claim. Never weaken other permissions to make a cell green.

For a name-wide exclusion, preflight examines all visible same-name sources, including client-qualified variants. Refuse if another affected source has on intent or is an unselected active source. A user can explicitly select the whole affected set for disable. The preview names every affected source and the native selector. Apply the same impact check when removing a manager-owned name-wide restriction, so enabling one source cannot silently enable another source intended off.

A disable request must prevent native skill advertisement and explicit native skill loading under the identified client configuration. Removing an owned link is sufficient only when no remaining discovery path exposes that skill. Otherwise use a verified native exclusion or block the request. This does not prevent an agent reading an arbitrary file and cannot remove instructions already loaded in a conversation. Require a fresh session or documented reload.

Example: a skill installed in Pi is shared into Codex's `~/.agents/skills`. Cursor may now discover it too. If the user requests Codex on and Cursor off, and no verified Cursor deny exists, preflight refuses the combination. It does not change shared frontmatter, delete the Pi original or report Cursor off.

Offer both "Enable in selected environments" and "Enable only in selected environments" with explicit previews. The latter sets every other configured local environment off and can be blocked by coupled readers. A subset action leaves other intent unchanged but reports incidental exposure. "All configured local environments" is an explicit snapshot of the named instances; newly added environments require their own review. Cloud/manual/unknown entries are not silently excluded from a button labeled "All environments".

For a strict multi-skill or multi-environment operation, unsupported cells block the entire preflight. The user can explicitly revise the selection. Runtime failure after writes uses guarded rollback/recovery; the preview does not imply filesystem-wide atomicity.

Provide a separate "Remove managed link" action for maintenance. Detach the selected binding and transition its intent to inherit, or retain off when a scope-owned native restriction remains. Recheck must not recreate a deliberately detached binding. The result may still be exposed through another root and must never be labeled successful disable.

Recorded native restrictions can be removed without rediscovering a missing or renamed original, using their stored ownership and drift guards. "Forget catalog entry" becomes available after owned deployments and native restrictions are cleared; remove only catalog metadata and unused unchanged adapters, never originals or borrowed entries. This allows retirement without introducing rename/rebind automation.

### Independent config edits and safe migration

New settings operations use entry-level ownership and guarded edits, so disabling A, disabling B, then enabling A preserves B and unrelated edits. Preserve comments and native ordering. Use format-aware editing or fail safely on ambiguous input. Do not restore whole files as the new toggle mechanism. Keep whole-file legacy restore available for old restriction records.

Before migration, resolve any pending recovery. Preview a metadata-only v1-to-v2 migration under the existing lock, retain exact v1 metadata for rollback, and preserve existing physical paths, hashes, ownership and restriction records. Existing originals and borrowed entries remain untouched. Resolve ambiguous physical ownership explicitly rather than guessing during migration.

Read-only inventory must work before migration and during pending recovery. Its response reports the state version, migration requirement, pending journal and per-path recovery conflicts. A prominent startup action opens recovery or migration; normal writes remain blocked until resolved. The current whole-file recovery can refuse intervening edits and leave a pending journal blocking writes. This pre-existing limitation matters more once independent settings edits are introduced, so phases 2 and 4 include bounded reconciliation.

"Review recovery conflicts" previews restoration of unchanged journal entries and preservation of intervening edits, with exact paths and corresponding catalog/ownership corrections. Conflicted resources remain externally owned unless unchanged ownership can be proved. A confirmed reconciliation can finalize the pending journal only after the retained resources, settings and catalog agree and every conflict has an explicit disposition. Preserve the original recovery evidence and journal this reconciliation so another interruption remains recoverable. Never offer an unchecked force-clear, delete user edits or claim an unresolved conflict is recovered. If consistent reconciliation cannot be established, keep read-only inspection available with exact manual repair guidance.

Keep `$XDG_DATA_HOME/omarchy-skill-manager` and project `.omarchy-skills` initially. A neutral display name does not require moving state or renaming Python modules. Old binaries reject v2; document this before writing it. Downgrade after v2 activity requires guarded reversal of new deployments/settings before restoring v1 metadata. Never claim that restoring metadata alone undoes external changes.

Provide "Prepare downgrade to 0.5.3" under maintenance. Preview the v2-only owned changes that must be reversed and the saved v1 metadata restoration under the same lock/token guards. Refuse if intervening changes or nonrepresentable retained state prevent a safe v1 result; list required explicit cleanup. Verify that all retained managed resources match the restored v1 metadata before allowing the older app to write. This is a constrained downgrade path, not a promise to undo arbitrary later activity.

Legacy copies keep the existing explicit removal-then-link workflow. Modified copies stay protected. Do not add combined conversion, source relocation or automated rename/rebind workflows to this delivery.

### Standalone Arch application

Use PySide6 to host Qt Quick and standard Qt Quick Controls in a normal top-level window. Arch packages PySide6, and Qt documents Python-hosted QML. This reuses the current Python/QML code without requiring a web stack or a second UI implementation. [Arch package](https://archlinux.org/packages/extra/x86_64/pyside6/), [Qt tutorial](https://doc.qt.io/qtforpython-6/tutorials/basictutorial/qml.html).

Extract common application content from `SkillManager.qml`; inject theme, backend transport and host close behavior. Retain an Omarchy wrapper with existing panel integration. Add a standalone `ApplicationWindow` and Python host with QProcess transport to the private stdio backend. Shared views must import neither Quickshell nor `qs.*`. Keep Qt imports out of core/backend modules.

Ship a desktop entry, icon and Arch package recipe with explicit dependencies and packaged QML resources. A GUI launcher is allowed; the existing GUI-only contract still excludes a public skill-management CLI. Update release checks that currently reject GUI entrypoints. Verify Wayland without layer-shell, including GNOME, and X11. Do not install packages, restart desktops or open foreground windows during automated verification.

## Implementation sequence and ownership

Implementation should start on a dedicated task branch based on this planning commit. Keep this document under `plans/planned/` until implementation and acceptance are complete, then move it to ignored `plans/archive/`.

| Phase | Concrete deliverable and main files | Exit gate |
| --- | --- | --- |
| 0. Establish client contracts | Versioned capability fixtures and `environments.py`; source evidence for roots, precedence, identifiers, profile handling and native controls. | Every requested client is classified local, account/manual, coupled or unsupported. Unknown controls remain disabled. |
| 1. Deliver ordinary Arch launch | Shared QML content/theme/controls, standalone Python/window hosts, retained Omarchy wrapper, package resources and desktop entry; `pyproject.toml`, `scripts/release.py`, UI/release tests. | Install and launch without Omarchy on isolated Arch Wayland and X11; existing Omarchy flows remain usable. |
| 2. Expand discovery and state | Registry-backed `common.py`/`skills.py`, bounded OMP/Gemini/Antigravity source readers, `manager.py` schema v2, physical bindings, source-ID adapters, migration, recovery reconciliation and constrained downgrade planning; preserve `paths.py`/`storage.py` safety. | Discover a sample installed in each verified local environment, retain all provenance, handle aliases, inspect unmigrated v1 and migrate interrupted/legacy states safely. |
| 3. Implement selective control | Selective attach/detach and activation planning in `manager.py`/`policy.py`; format-aware native edits; registry-driven `gui.py` protocol without the five-tool limit. | One/subset/all requests preflight shared-reader effects; independent non-LIFO toggles work for supported client versions; blocked requests write nothing. |
| 4. Deliver matrix and recovery UI | Skill rows with environment controls, bulk selection, exact impact preview, capability explanations, prominent recovery/migration actions, conflict reconciliation, constrained downgrade, catalog retirement and contextual link repair. | Intent, exposure and verified state are distinguishable; keyboard use, busy-close handling and failure recovery work in both hosts. |
| 5. Verify and document | Real-client acceptance evidence, reproducible packages, updated README/TECHNICAL/DEVELOPMENT/SECURITY/release guidance and support matrix. | Every advertised operation has version/platform evidence; remaining app/cloud/coupling gaps are explicitly listed. |
| 6. Close app/account gaps where possible | Supported cloud/desktop connectors or explicit skill exports with validation and documented manual installation. No private database edits or unofficial sync assumptions. | Each added connector proves install/list/enable/disable/update/recovery on its actual account/client boundary. Unsupported APIs remain a blocker to full parity. |

Phases 1 and 2 may be independent workstreams after phase 0 establishes their shared contract. Concurrent implementation needs isolated worktrees. One integration owner owns this plan, schema/protocol contracts and integration. Changes to stored state and activation controls need independent review before release; this task's explicit council request does not revive the older project's general review waiver for future consequential work.

## Acceptance cases

1. Install the ordinary Arch package into an isolated system without Omarchy. Launch a normal window on Wayland without layer-shell and on X11. Inspect captured screenshots at 1120 x 760 and 760 x 640, keyboard selection, accessible labels, previews, cancel and busy-close behavior. Repeat the changed flows in the Omarchy host. GUI tests must be headless/integrated, not foreground desktop automation.
2. Place a directory skill in exactly one verified local environment. Rescan, select it, enable for one destination, several destinations and all configured local destinations. Verify original bytes/resources/permissions are unchanged and source edits are visible through links. In a fresh real client session, verify that the selected source actually loads, including with same-name alternatives and precedence rules. A matching name alone is insufficient. Repeat for supported standalone Markdown adapters and package/plugin sources.
3. Disable the origin environment while retaining another target, using a verified native control. Verify no original moves or deletion. For unsupported source kinds, refuse before mutation. Remove a selected owned deployment while other bindings and the zero-target catalog remain intact.
4. Disable A, disable B, enable A in the same settings file. B, comments, external denies and unrelated edits survive. Exercise imported safe names, path selectors, client IDs and name selectors that affect multiple variants. Verify explicit invocation as well as advertisement in a fresh client session.
5. Exercise `.agents` and `.claude` shared readers, user/project inheritance, nested projects, profiles, aliases to one physical root, settings precedence and agent/plugin overrides. Codex-on/Cursor-off blocks until a verified control exists. T3 and standalone sessions using one provider config show coupling rather than independent switches.
6. Same-name different sources require source selection. Equal-content independent copies remain distinct. Unowned destination collisions, changed native settings and root retargeting refuse safely. Missing or renamed originals remain visible as attention states; dangling owned links can still be removed without traversing the original.
7. Repeat apply and rescan without duplicate entries or writes. Reject expired/reused tokens, stale previews, incomplete scans and invalid configuration. Test aggregate scan limits and concurrent frontends. Record cold and warm inventory timings for 1,000 sample skills; avoid full resource-tree hashing on every cell toggle. Set a release performance threshold from phase-0 measurements.
8. Interrupt migration and link/config batches at write boundaries. Recovery restores recorded state where unchanged and refuses intervening edits. Test source-root aliases, resource cycles, physical-entry bindings and downgrade after v2 activity. Preserve all existing transaction regression tests.
9. Qualify OpenCode v1/v2 mixed settings and ID rules, Claude plugin/nested/synced sources, Codex profiles/system roots, Pi package filters, OMP profiles/collision aliases and Gemini extension/workspace controls against actual supported versions. Fixtures alone cannot prove client enforcement.
10. ChatGPT desktop local support, account/web installations, Gemini consumer apps and unavailable clients report their actual capability and verification state. Exports do not claim live sync. Full all-environment parity remains incomplete while any requested client or independent combination lacks a supported integration.
11. Verify detected membership with installed clients lacking skills directories, absent clients, retained unavailable profiles and user-added instances. All/only operations display and capture that set. Subset enable preserves other intent and discloses incidental exposure. Only-enable turns every other configured local cell off when supported and otherwise refuses with zero writes. Strict bulk disable refuses the whole batch on any unsupported cell. Adding an environment later never silently enables catalog skills there.
12. Verify inherit and selected-link removal do not recreate detached bindings, erase external restrictions or claim disabled while exposure remains. Project operations cannot mutate user links/settings/state; inherited exposure needs a project-native deny or blocks. Name-wide enable/disable with conflicting or unselected same-name sources refuses before writes. Missing/renamed sources still allow guarded restriction cleanup and catalog retirement. Same-name standalone sources use distinct adapters; cleanup protects remaining dependencies.
13. Clean v1 migration preserves links, protected legacy copies and legacy whole-file restore records; pending recovery or ambiguous ownership blocks migration. Startup inventory exposes unmigrated/pending/conflicted states without mutation. Test recovery reconciliation preserving intervening edits, interrupted reconciliation, refusal of inconsistent state and successful finalization when all paths are reconciled. Exercise the maintenance downgrade flow before and after v2 activity, including refusal on drift or nonrepresentable state.

## Council decisions and finding disposition

Round 1 used GPT-6 Astra and GPT-6.1 Sol through Codex, and Gemini 4 Neon through Antigravity, all at high reasoning. Antigravity reported `gemini-4-neon-high`. The user selected this lineup; it has three models and two distinct inference providers. This is a requested two-provider council, not the default three-provider council. No model substitution occurred.

| Recommendation or concern | Disposition and reason |
| --- | --- |
| Astra: preserve transaction core; separate linking and activation; extract portable Qt host. | Accepted. Matches the current backend boundary and actual QML coupling. |
| Astra: explicit v2 migration and physical deployments shared by bindings. | Accepted. V1 validates five target IDs; aliasing needs one physical owner. |
| Sol: client versions, IDs, cloud lifecycle and native precedence need separate contracts. | Accepted. Primary docs confirm OpenCode v2 ID/rule changes and account/local differences. |
| Sol: strict bulk disable blocks unsupported cells and preserves external restrictions. | Accepted. Prevents a successful result that leaves a requested skill available. |
| Neon: separate intent/exposure/verification, non-LIFO edits, source disappearance and alias tests. | Accepted. These expose gaps in current remove/restore operations. |
| Neon: treat ChatGPT consumer app as incapable of local skills. | Rejected as a blanket claim. Current OpenAI docs explicitly support standalone desktop skills. Web/account paths still need separate interfaces. |
| Neon: zero-migration additive state continuity. | Rejected for schema; accepted for physical storage paths. V2 is explicit and journaled. |
| Neon: combined legacy conversion and guided source rename/rebind workflows. | Deferred. Existing protected removal and explicit re-linking suffice; these add risk beyond the requested controls. |
| Universal independent toggles, Cursor strict deny, Gemini consumer integration. | Deferred capability blockers, not removed requirements. No verified mechanism establishes them. Do not mark the full user outcome complete on partial releases. |

Round 2: Astra and Sol agreed. Sol's selected-source loading requirement is explicit in acceptance case 2. Neon requested five contract corrections. The final pass checks only these corrections and their consequences; it must not expand scope. No numerical code-review scores were requested.

| Round-2 finding | Disposition and verification |
| --- | --- |
| Define configured-local membership and all/only snapshots. | Accepted. Detection evidence and membership rules are explicit above; acceptance case 11 covers empty roots, absent clients and later additions. |
| Define inherit, scope isolation, post-disappearance retirement and standalone identity. | Accepted. Source/deployment and maintenance contracts now specify these transitions, source-ID ownership and protected adapter paths; acceptance case 12 covers them. |
| Recovery drift can leave pending work blocking the app; migration/downgrade need visible operations. | Accepted with a bounded design. Current `storage.py` blocks normal writes while pending and rejects drift. Add guarded per-path reconciliation and constrained maintenance downgrade, never a force-clear or an unconditional downgrade promise; acceptance case 13 covers the new behavior. |
| Name-wide restrictions can affect unselected same-name sources. | Accepted. Preflight rejects conflicting collateral activation or disabling in either direction; acceptance case 12 checks it. |
| Bulk, clean migration, recovery and retirement need explicit acceptance checks. | Accepted. Cases 11 to 13 add those checks without reopening deferred conversion/rename features. |

Round 3: Astra, Sol and Neon all agreed. Astra found no regression in source protection, physical ownership, migration or recovery; Sol agreed; Neon confirmed all five prior corrections were resolved. Their agreement is on this implementation plan, subject to the named capability gates. It does not establish implemented behavior, tested client enforcement or universal parity. All three seats returned no numerical score because this was planning.

Planning delivery changes only this document and `.gitignore`, which now tracks planned work while ignoring archived plans and handoffs. The 171-test baseline and source-release validation passed; no application code or live client configuration was changed. No PR was opened or branch pushed.
