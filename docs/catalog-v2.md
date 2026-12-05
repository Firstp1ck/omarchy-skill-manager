# Catalog v2 and selective link maintenance

Schema v2 separates an original source, an owned physical deployment, and an environment binding. Linking preserves source names, bytes, resources and executable permissions. Link health does not establish native precedence, loaded source identity or runtime enablement.

## Initialization and migration

An absent store requires an explicit `initialize` preview and confirmation. An existing v1 store requires `migrate`. Listing, discovery and previews never initialize or migrate state. Pending, conflicted, invalid or unreadable recovery evidence blocks normal mutation.

Migration changes only `state.json` under the existing transaction lock and journal. It preserves original paths, link/copy hashes, existing adapter paths and whole-file policy backups. `legacy_v1` retains the exact original file node, its hash and parsed data. Missing or ambiguous owned entries, root retargeting and modified legacy copies refuse migration. Equivalent unowned entries do not establish ownership.

V1 inventory remains readable. Dedicated `legacy-remove` and `legacy-enable` operations retain guarded cleanup and exact whole-file restoration before migration. After migration, use source-ID `legacy-cleanup` and `legacy-restore`. Legacy copies are never converted automatically. Direct v1 manager helpers remain for legacy maintenance and regression compatibility; they reject v2 state and are not the new UI's mutation API.

Older binaries reject v2. Downgrade preparation and recovery conflict reconciliation remain pending wave2c. Restoring `legacy_v1` alone after later activity is unsafe and is not exposed as an operation.

## Stored records

`state.json` has `version: 2`, `scope`, `state_path`, and these collections:

| Field | Contract |
| --- | --- |
| `sources` | Keys `src_<32 lowercase hex>`. Records contain `name`, original main-file `path`, physical source `canonical`, `kind`, last validated `hash`, every selected alias in `provenance`, and optional `adapter: {path, hash}`. Migrated records also retain `legacy_record`. |
| `deployments` | Keys `dep_<hash-of-physical-path prefix>`. Each record has one `source_id`, unique physical `path`, `kind: link|legacy-copy`, ownership `hash` and, for links, absolute `target`. |
| `bindings` | Keys `bnd_<hash-of-source/environment prefix>`. Records have `source_id`, `environment_id`, `scope`, `intent`, nullable `deployment_id`, `exposure` and captured `root`. Several bindings can depend on one deployment. |
| `instances` | Retained registry `InstanceSpec` JSON keyed by `instance_id`. Enum values and absolute paths are validated when loaded. A changed retained identity requires explicit migration. |
| `legacy_policies` | Existing v1 whole-file restriction operations, retaining exact prior file nodes. These are restored only through dedicated maintenance. |
| `restrictions` | Validated native per-entry ownership wrappers binding source/environment cells, selected scope, exact logical/physical configuration and editor profile/version/format/selector. See `native-activation.md`. Runtime-profile writes remain separate. |
| `legacy_v1` | `null` for a newly initialized store, otherwise `{node, hash, data}` for the exact v1 snapshot. |

Different physical originals retain separate IDs even with equal bytes and declared names. Aliases of the same physical source retain provenance in one record. A directory source's identity includes its directory, so sharing one `SKILL.md` file does not merge independent resource directories. A source ID is never a runtime selection name.

New standalone adapters live at `state/adapters/<source_id>`. Migration keeps existing name-based paths. Adapters contain symlinks only. Forgetting a standalone source checks its adapter hash and scans configured local roots for known borrowed dependencies, refusing incomplete scans or dependencies. Source disappearance does not prevent opaque owned-link removal or retirement. Unknown readers outside the inspected registry remain outside that inventory guarantee.

## Private Bridge protocol

The transport remains JSON-line stdio with bounded requests. All operations use `action: preview`; the response contains `preview`, an expiring server-held `token`, `expiresIn` and `demo`. Confirm with `action: apply, token: ...`. A token is one-use. Changed context, listing, cancellation or another preview invalidates it. Apply uses the retained Plan and ignores replacement operation/path payloads.

| Operation | Request fields |
| --- | --- |
| `initialize` | Selected context only. |
| `migrate` | Selected v1 context only. |
| `register` | `paths: [absolute original paths]`, optional `environmentIds`, optional `instances`. Omit destinations for catalog-only registration. Supplying destinations registers and attaches in one preview and transaction. |
| `attach` | Explicit `sourceIds`, `environmentIds`, optional `instances`. |
| `detach` | Explicit `sourceIds`, `environmentIds`. |
| `recheck` | Explicit `sourceIds`. Revalidates sources and repairs retained attached bindings only. |
| `forget` | Explicit `sourceIds`. Requires no owned deployment or recorded restriction and no protected adapter dependency. |
| `legacy-cleanup` | Explicit migrated copied-entry `sourceIds`. |
| `legacy-restore` | Existing v2 legacy `operationId`. |
| `legacy-remove` | V1 `names`, dedicated legacy cleanup. |
| `legacy-enable` | V1 restriction `operationId`, exact legacy restoration. |
| `recover` | Existing journal recovery. |
| `create` | Existing original authoring operation. |

`instances` is an array of registry `InstanceSpec` JSON, including `instance_id`, canonical `client`, optional `host`, `scope`, `mode`, profile/configuration paths and attributed version/runtime observations. The same array may be supplied to `list` without persisting it. Registration/attachment persists selected instance specifications. No request executes a client or accepts an arbitrary destination root as write authorization.

Old name-based `share/sync/update/remove/enable/disable` requests refuse with migration/source-ID guidance. Link-management requests reject `all`, `only`, `bulk`, `intent`, `names`, `tools` and `alias`. The separate `native-activation` operation supports explicit intent and bounded snapshot bulk selection, documented in `native-activation.md`. New environment-ID arrays allow up to 128 entries. V1 maintenance still validates the original five tools.

## Inventory response

`list` preserves `skills`, `library`, `warnings`, `policy_operations` and existing context/target fields. It adds `schemaVersion: null|1|2`, `initializationRequired`, `migrationRequired`, `readOnly`, `recovery`, `environments`, `configuredLocal`, `environmentFingerprint`, `bindings`, `deployments` and `maintenance`.

`environments` is the registry's `as_dict()` observation. `recovery` uses `storage.recovery_status(ctx)` when integrated. Its `writes_blocked` controls normal mutation, independently of `pending`. The pre-integration compatibility fallback reports only pending/clear or unreadable status. It does not duplicate the recovery parser.

V2 library rows retain the existing presentation fields and add stable source identity:

```json
{
  "id": "src_00000000000000000000000000000001",
  "source_id": "src_00000000000000000000000000000001",
  "name": "review",
  "source": "/home/example/original/review/SKILL.md",
  "description": "Review changes",
  "mode": "link",
  "source_kind": "directory",
  "legacy_copy": false,
  "integrity": "linked",
  "link_integrity": "linked",
  "warnings": [],
  "provenance": ["/home/example/original/review"],
  "owned_targets": ["cursor"],
  "linked_targets": ["cursor"],
  "link_issues": {},
  "bindings": [],
  "runtime_status": "not verified",
  "exposure": "unverified"
}
```

The row's `bindings` contains the matching top-level bindings, for example:

```json
{
  "id": "bnd_00000000000000000000000000000001",
  "source_id": "src_00000000000000000000000000000001",
  "environment_id": "cursor",
  "scope": "user",
  "intent": "on",
  "deployment_id": "dep_00000000000000000000000000000001",
  "exposure": "managed",
  "root": {
    "logical": "/home/example/.cursor/skills",
    "physical": "/home/example/.cursor/skills",
    "boundary": "/home/example",
    "links": []
  }
}
```

A deployment has `{id, source_id, path, hash, kind, target}`. `target` exists only for links. IDs in these examples are illustrative; production binding/deployment IDs are derived from their identity inputs. Legacy rows after migration use `mode: copy`, `source_kind: legacy-copy` and `legacy_copy: true`. V1 rows retain the old shape without invented source IDs.

`intent: on` records the selected link-maintenance request, not effective activation. `detach` transitions selected bindings to `inherit`, or retains `off` when an owned native restriction remains, preserving every unselected binding. The physical link remains until its last managed dependent detaches. Detached bindings are not repaired by `recheck`. Native activation can retain `off` with a validated native restriction, independently of physical deployment ownership. Link-only operations never establish runtime activation. Origins and equivalent borrowed links/directories stay unowned and are never deleted.

Attach and recheck preserve native off only when the unchanged recorded path exclusions cover the resulting loading route. Pi uses the logical filename, so excluding an original does not cover a new symlink to it. An uncovered route refuses without writes and directs the caller through qualified native activation. Already covered repairs remain supported and guard settings against drift. Native on composes attachment and release of the selected owned exclusions in one Plan.

## Guards and remaining integration

Registry destination candidates are inputs to this link planner, not registry write permission. It accepts configured local Pi, OMP, Codex, Claude Code, Cursor, OpenCode, Gemini and Antigravity roots only after the root resolver and scope checks pass. T3 private profiles, remote instances, account/manual clients and unknown roots refuse. Explicitly retained unavailable local clients can receive links without claiming runtime availability.

Every Plan captures source/state/entry evidence and exact directory routes. `CatalogPlan.verify_roots()` calls the existing root verification and rechecks registry/entry evidence before apply and under the lock. Later root checks retain captured routes after the Plan's own writes change directory evidence. This uses the current storage call contract: pre-lock and locked preflight occur before any changes. Storage's per-change identity checks, journal and rollback remain authoritative. The parent storage prerequisite also validates pending state and guards for unchanged Plans under the lock.

Discovery maps configured local registry roots to the existing bounded scanner. Aggregate visited entries and metadata bytes have scan-wide limits; incomplete/broken roots produce warnings. Native activation independently qualifies supported default release/configuration/policy envelopes. Unsupported precedence cases and runtime adoption remain explicit gates.

The shared migration/selective-link UI must be integrated with this protocol before the feature is usable. Existing QML and desktop flows using old operations deliberately fail until that integration. The private native activation backend now composes entry edits with the catalog transaction. Runtime-profile writes and native matrix UI integration remain separate units.

Demo mode supplies an empty launcher environment to registry discovery/planning, rejects external instance paths and checks every planned write remains inside its temporary home. Host launcher overrides cannot redirect demo links into live client roots.
