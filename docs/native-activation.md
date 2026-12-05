# Native activation backend

The private Bridge can configure native exclusions for explicit schema-v2 source/environment cells. It keeps saved intent, native configuration, link exposure and runtime verification separate. A successful transaction reports configured settings and `refresh-pending`. It never reports verified runtime activation.

Sources retain their original names, definitions, resources and permissions. Native activation writes only settings, owned links and the catalog, through one storage Plan. It does not run source skills, edit frontmatter, add permission allows or invoke an external runtime-profile writer. Arbitrary file access and instructions already loaded in a conversation remain outside the native exclusion guarantee.

## Request and approval

Initialize or migrate the catalog explicitly first. The new operation uses the existing expiring, one-use server-held plan token:

```json
{
  "action": "preview",
  "operation": "native-activation",
  "sourceIds": ["src_00000000000000000000000000000001"],
  "environmentIds": ["gemini"],
  "intent": "off",
  "selection": "subset"
}
```

The response has `preview`, `token`, `expiresIn: 300` and `demo`. Confirm with `{"action":"apply","token":"..."}`. Apply executes the retained Plan. Replacement operation, source, environment, intent, version or configuration fields cannot change it. Listing, cancellation, another preview, changed context and expiry invalidate approval. Old name-based enable/disable operations remain refused.

`intent` is `on`, `off` or `inherit`. `selection` defaults to `subset`:

| Selection | Meaning |
| --- | --- |
| `subset` | Apply the intent to the selected sources and environment IDs. Unselected intent remains unchanged. Incidental candidate exposure is disclosed. |
| `all-configured` | Snapshot the exact configured-local membership for every selected source. Omit `environmentIds`, or supply exactly that membership. A different explicit set refuses instead of dropping members. Unavailable and manual configured entries participate and may block the whole batch. Cloud/remote/unconfigured entries retain separate explanations. |
| `only` | Enable the selected sources in the explicit environment subset and configure every other current configured-local cell for those sources off. Requires `intent: on`. Unsupported or coupled cells refuse the whole batch. |

An irregular subset may replace the environment array with exact cells:

```json
{
  "action": "preview",
  "operation": "native-activation",
  "sourceIds": ["src_00000000000000000000000000000001"],
  "intent": "on",
  "cells": [
    {"sourceId":"src_00000000000000000000000000000001","environmentId":"gemini","intent":"on"},
    {"sourceId":"src_00000000000000000000000000000001","environmentId":"claude","intent":"off"}
  ]
}
```

Each cell's explicit intent takes precedence over the envelope intent. Cells require `subset`; combining them with `environmentIds`, `all-configured` or `only` refuses. Every cell source must appear in `sourceIds`. Duplicate cells refuse.

Requests allow at most 1,000 source IDs, 128 environment IDs/retained instances and 4,096 total cells. The native editors retain their 128-selector call and 4,096-entry bounds. Text is limited to 1 MiB per settings/metadata file. A scan covers at most 4,096 visited entries per environment, depth 16, 8,192 captured resources and 32 MiB of serialized resource observations. Limits refuse before any write. The 40-skill acceptance collection fits a multi-environment batch.

## Results and refusals

`preview.activation` contains:

```json
{
  "selection": "subset",
  "configuredLocalSnapshot": ["gemini"],
  "environmentFingerprint": "captured registry fingerprint",
  "runtimeVerification": "not verified",
  "freshness": "fresh session or documented native reload required",
  "otherEnvironments": [],
  "cells": [{
    "sourceId": "src_00000000000000000000000000000001",
    "environmentId": "gemini",
    "savedIntent": "off",
    "configured": true,
    "configuredState": "off",
    "freshness": "refresh-pending",
    "runtimeVerification": "not verified",
    "reasons": [],
    "exposure": "detached",
    "observedExposure": [],
    "nativeSelectors": [{"kind":"name","value":"review"}],
    "configPath": "/example/.gemini/settings.json",
    "logicalConfig": "/example/.gemini/settings.json",
    "affectedReaders": ["gemini"],
    "affectedScope": "user",
    "version": "0.71.1"
  }]
}
```

`exposure` describes the managed binding, while `observedExposure` lists inspected loading routes. A detached binding can still have an original or borrowed discovery route. `configuredState: off` means the native exclusions were configured for the qualified default profile. It does not establish runtime adoption, advertisement or invocation in a running session.

Unsupported policy/qualification/collision batches return no token and make no changes. Stdio error responses retain the normal `error` string and add `nativeActivation` with `ready: false`, selection, configured membership and every requested cell. Each cell has `configured: false`, `configuredState: blocked`, `freshness: not-applied` and reasons. A supported member reports that another selected cell blocked the atomic batch. Malformed request envelopes retain ordinary protocol errors.

For a valid `only` request, a refusal retains every explicit environment as an on cell and every other captured configured-local environment as an off cell. An unsupported, cloud or unavailable explicit ID cannot disappear from that refusal. A wrong intent or malformed selection remains an ordinary validation error.

Read-only `list` adds `nativeActivation` with `operation`, `inspectionAction`, `maxCells`, `cells` and per-environment qualification explanations. Existing link-only `on` intent is `unqualified`, never configured on. A saved native enable is `saved-enable`, with `configured: false`, because current external policy needs another qualified preview. Off records are checked against their actual settings entries; drift is visible without discarding ownership. All runtime states remain `not verified`.

## Qualification and explicit inspection

Inventory and activation previews never execute a client. The backend independently reads a bounded installed `package.json`, matches its package name and `bin` resource to the resolved executable, and guards metadata, executable identity and executable content. For Codex npm, qualification also resolves the inspected Linux x64/arm64 platform dependency, validates its release/platform and `codex-package.json` layout, and guards the actual delegated native executable independently of the JavaScript launcher. Caller `InstanceSpec.version`, runtime reports and arbitrary `VersionContract` objects are not authorization. The Bridge refuses request-supplied qualification fields.

The installed release must correspond to the inspected native format:

| Client | Qualified release envelope |
| --- | --- |
| Codex | `@openai/codex` exactly `0.174.0` |
| Pi | `@earendil-works/pi-coding-agent` exactly `1.8.0` |
| Gemini CLI | `@google/gemini-cli` exactly `0.71.1` |
| OMP | `@oh-my-pi/pi-coding-agent` exactly `19.2.1` |
| Claude Code | `@anthropic-ai/claude-code`, exact three-component major-2 release at or above `2.1.260` |
| OpenCode | `opencode-ai` exactly `1.19.6`, v1 permission format |

Package `bin` values are resolved resources; an `.exe` suffix does not establish the operating system. OpenCode v2 remains visible but blocked because an installed-release/format correspondence has not been established. The pure v2 editor does not authorize a v2 release by itself.

For a standalone native binary without matching package metadata, explicitly request:

```json
{"action":"inspect-native","environmentIds":["claude"]}
```

This action accepts at most 16 explicit environment IDs and runs exactly each registry-resolved absolute executable with `--version`. It uses a disposable working directory, HOME, XDG config/data/cache and TMPDIR; inherits no credentials or client overrides; accepts no command, executable, argument, output or version attestation from the request. Native executable identity/content is checked before and after. The binary size bound is 512 MiB; execution is limited to five seconds and 4,096 output bytes. The process group is stopped on failure/exit, and the temporary directory is removed. A script/custom launcher without matching package evidence refuses inspection.

The response's `nativeInspection` lists exact observed version, executable, `expiresIn: 300`, `settingsChanged: false` and `runtimeVerification: not verified`. Readback remains private to that Bridge process/context and expires after 300 seconds. The Bridge retains at most 128 inspection entries and evicts the oldest when needed. It cannot be replayed through request fields or persisted catalog evidence. A failed new inspection invalidates the previous evidence for that cell. Preview and apply still recheck executable/configuration/registry observations. Inspection is unavailable in demo mode.

Tests run through `t3-build`, which places these disposable inspection boundaries beneath `Development/Build/tmp` on the development host. Version-inspection checks invoke compiled fixture clients only. The Pi regression suite also imports the explicitly trusted installed 1.8.0 package manager and calls `DefaultPackageManager.resolve()` against disposable homes and projects. It executes no client entrypoint, source skill, extension or network operation. This establishes resource-filter behavior; session adoption and invocation still require the final isolated Arch/KDE acceptance run.

## Supported policy boundary

Native configuration supports default local user/project profiles in a fresh default native session. It does not qualify custom roots, launcher executable overrides, config overlays, named profiles, private T3 launchers, RPC/ACP/print/JSON modes or caller runtime assertions. Unknown releases and alternate precedence cases return a specific reason. Explicit client execution is never an automatic fallback.

Preflight reads the selected configuration, inherited/default/alternate settings, supported system settings and known discovery roots. Project writes must remain inside the project after resolving aliases. Existing `.jsonc` OpenCode and `.yaml` OMP variants are used when they are the sole present native variant; ambiguous concurrent variants refuse. Final-file and directory aliases are guarded and preserved. Hard-linked settings require explicit independent provisioning.

Source IDs are mapped to physical originals and every inspected loading route. Name-wide exclusions require the complete affected source selection; enabling a subset cannot release an entry still owned by an unselected off cell. Path exclusions include inspected logical and physical routes. Unresolved same-name path precedence refuses. A plugin-origin source requires its plugin lifecycle. Enable preserves restrictive source frontmatter and refuses a configured-on claim when that frontmatter prevents normal advertisement/invocation.

Pi 1.8.0 applies project resource filters only to project resources. Project off refuses a selected source discovered through either user root, `~/.pi/agent/skills` or `~/.agents/skills`, because a project exclusion cannot govern that inherited route. It never changes user settings from project scope. Project-only resources remain supported.

Pi 1.8.0 admits standalone Markdown directly under native Pi roots; shared `.agents/skills` roots admit it below the root. Both find nested directories containing `SKILL.md`. It stops at each declared skill directory. Group documentation such as native Pi `skills/engineering/README.md` is not admitted and cannot block native activation. Shared-root Markdown retains its logical and physical exclusion routes; project controls refuse inherited user resources. Malformed declared `SKILL.md` files still refuse activation. Discovery snapshots retain group documentation, so changes after preview still invalidate apply. OMP admission is unchanged.

External denies remain external. Enable clears only unchanged owned exclusions and refuses while an applicable external exclusion remains. Pattern-order cases, agent overrides, package/include filters, provider changes, alternate inherited policy and unknown source catalogs refuse conservatively. Native edits never add broad allows. Active legacy whole-file restrictions must be restored before native ownership can be added to the same configuration.

Pi/OMP preflight inspects extension, hook, package and runtime-store locations instead of trusting reported extension absence. Unresolved rediscovery/whitelist combinations refuse and require supported combined runtime readback. No runtime writer is called. OMP additionally observes managed skills and ancestor native roots and refuses unresolved plugin registries, Skillshare locks, source/provider filters and legacy settings/DB migration. Its known host-admitted policy is not inferred from an installed extension folder.

A shared physical root does not imply a shared native config. Known consumers of the same native config must be explicitly selected together; contrary selector requests refuse. Snapshot membership/configuration/executable drift rejects apply, including an otherwise unchanged Plan. Environments detected later receive no saved intent automatically.

## Entry ownership, cleanup and recovery

Schema-v2 `restrictions` contains one wrapper per native selector:

```json
{
  "revision": 1,
  "scope": "user",
  "config": "/example/.gemini/settings.json",
  "profile": "native:<hash of scope, physical config, editor client/format, default profile>",
  "cells": [{
    "source_id": "src_00000000000000000000000000000001",
    "environment_id": "gemini",
    "logical_config": "/example/.gemini/settings.json",
    "source_identity": "<hash of source ID, kind, original path and canonical source>"
  }],
  "entry": {
    "revision": 1,
    "profile": "native:<same configuration identity>",
    "client": "gemini",
    "version": "0.71.1",
    "format_id": "gemini-disabled-skills",
    "selector": {"kind":"name","value":"review"},
    "prior_present": false,
    "prior": null,
    "expected": "review",
    "owned": true
  }
}
```

The `entry` uses the validated revision-1 object documented in `native-settings.md`, including exact client/version/format/profile/selector, prior value, expected exclusion and ownership flag. Replace both illustrative profile placeholders with the same computed configuration identity. Catalog validation rejects orphan sources/environments, cross-profile/config replay, wrong source selectors, a source-owner identity changed independently of its original, duplicate ownership, incompatible versions and malformed prior/expected/owned values. Off bindings must have matching native records; deployments may remain while off. A binding gains `activation: native` only after native planning, independently of its link intent.

Enable composes attachment and release of selected owned exclusions in one Plan. Disable retains existing deployments. Inherit releases this scope's unchanged owned entries and selected managed bindings, preserves borrowed/external entries, and makes no on/off claim. Detach retains off while an owned exclusion remains; otherwise it changes to inherit. Recheck preserves retained off and never recreates a deliberately detached binding. Forget requires no owned deployments or native exclusions; borrowed restriction metadata may retire without changing settings.

Ordinary attach and recheck refuse a native-off path-selector cell unless unchanged recorded exclusions already cover its resulting loading path. Pi matches the logical resource filename without resolving it to the original, so an exclusion for the original alone cannot authorize a new link. Already covered repairs remain supported, with the settings entries and configuration routes guarded through apply. Use qualified native on to attach and release selected owned exclusions atomically; ordinary sharing cannot bypass this check.

Stored ownership allows inherit after the original is missing/renamed or the executable is unavailable. It still verifies configuration routes and exact owned entry state. Drift refuses instead of overwriting the client edit or dropping ownership. Empty containers and necessary formatting additions left by the pure editors remain; no whole-document restoration is used.

All config edits, link changes and the resulting catalog share one guarded storage Plan. Each physical config appears once, even for many selected cells. Permissions, comments and unrelated settings survive. Apply checks state/config/source/root/registry/executable identity and content under the scope lock, including no-op requests. There is no direct native filesystem writer.

Maintenance validates native records against the resulting planned configuration. Reconciliation releases only records for explicitly preserved conflicting configs, retains unrelated ownership, and refuses inconsistent retained entries. If an unchanged owned deployment remains after native ownership is released, its binding returns to link-maintenance `on` with no activation flag. Inventory reports it as unqualified and not verified; it never claims configured-on. A binding without a retained deployment returns to inherit. A failed/interrupted native transaction uses the existing rollback/recovery coordinator. Exact-v1 downgrade first reverses unchanged native entries individually, then restores the saved v1 metadata. External entries and unrelated settings remain. Drift or nonrepresentable ownership blocks downgrade with repair guidance.

## Source evidence and remaining acceptance

The format contracts and primary references remain in `native-settings.md` and `environment-contracts.md`. Read-only installed metadata observed during implementation matches Codex `0.174.0`, Pi `1.8.0` and Gemini `0.71.1`; it is evidence for package layout, not enforcement.

OMP qualification uses the pinned [19.2.1 package/bin metadata](https://github.com/can1357/oh-my-pi/blob/b55cd1bb664d8ab46ddc77f2a34eb47555dbf1ac/packages/coding-agent/package.json), [configuration discovery/layers](https://github.com/can1357/oh-my-pi/blob/b55cd1bb664d8ab46ddc77f2a34eb47555dbf1ac/docs/config-usage.md) and [skill providers/filters/collisions](https://github.com/can1357/oh-my-pi/blob/b55cd1bb664d8ab46ddc77f2a34eb47555dbf1ac/docs/skills.md). Those sources establish the format and observations; they do not prove a running session adopted settings.

The fixture suite covers transactions, ownership, real filesystem aliases, stale evidence, explicit isolated version execution, bulk operations and recovery. Live advertisement, selected source loading, explicit invocation, authentication, fresh-session adoption and the final Arch/KDE matrix remain separate acceptance gates. No host client configuration was changed to implement or verify this backend.

The installed-resolver tests require explicit trusted input, `SKILL_MANAGER_TEST_PI_PACKAGE`, pointing to the package root containing `package.json` and `dist/core/package-manager.js`. They verify the actual package name and exact 1.8.0 version before import. An absent input reports an explicit optional-test skip; a supplied but invalid or unavailable package fails. The full integration run must supply both installed backends:

```bash
t3-build env SKILL_MANAGER_TEST_PI_UTILS=/home/firstpick/npm-packages/pi-utils \
  SKILL_MANAGER_TEST_PI_PACKAGE=/home/firstpick/.npm-global/lib/node_modules/@earendil-works/pi-coding-agent \
  python3 -m unittest discover -s tests -q
```
