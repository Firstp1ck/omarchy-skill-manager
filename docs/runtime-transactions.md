# Private runtime-profile transactions

`omarchy_skills.runtime_transactions` coordinates one prepared `RuntimeBridge` mutation with the original filesystem `Plan`. It has no application entry point and grants no runtime capability. Application qualification, consumer discovery, whole-profile approval and effective-state evidence remain required before a GUI or backend may call it. See [runtime-profiles.md](runtime-profiles.md) for the utility contract.

## Integration API

Prepare the filesystem operation through its normal planner, retaining its `CatalogPlan` or `ActivationPlan` subclass. Prepare exactly one utility `Mutation` through an explicitly trusted `RuntimeBridge`, then compose them:

```python
operation = runtime_transactions.prepare(filesystem_plan, mutation)
preview = operation.preview()
# Retain operation with the application's one-use approval token.
result = runtime_transactions.apply(operation, trusted_bridge)
```

`prepare` copies and validates the mutation. `apply` uses the retained Plan without replanning, validates its changes and guards, and calls its `begin_writes`, `record_written`, `verify_roots` and `verify_written` hooks. Changed operation records invalidate the retained operation. The application must continue owning approval tokens, expiry, cancellation and all policy gates. It must not reconstruct an approved operation from a submitted request.

Only existing user-scoped settings stores with representable canonical fields are supported. Missing stores, missing global fields and existing model profiles missing their selection field remain prerequisites. Resolve them through a separate supported, previewed operation. The engine never provisions settings or writes their JSON directly.

The first version supports regular files, opaque symlinks and a final catalog file. It refuses any change with a directory before or after node before creating a journal. This excludes standalone adapter creation/removal and directory/copy replacements until their external-transaction recovery protocol is qualified. Existing filesystem reconciliation's version-2 directory-move protocol is unchanged. Project runtime operations refuse because the utility has no project policy layer.

A filesystem change cannot replace the settings store, an ancestor of it, or transaction evidence. Changes are bounded to 128 disjoint scoped paths and two MiB of serialized filesystem evidence. The complete version-3 journal is capped at four MiB. Prepare and apply additionally reserve the complete nested recovery representation, including maximal progress, restoration nodes, preservation choices and bounded helper readback. Filesystem work also reserves a possible ownership-corrected catalog replacement against the recovery path, filesystem-evidence and journal limits. The catalog used for that estimate is guarded through writes. That recovery budget can refuse filesystem evidence below the nominal two MiB ceiling; a forward record fitting the cap alone is insufficient. Profile-only saves do not need a catalog-rewrite reserve. The utility mutation and settings remain subject to the bridge's 256 KiB limit. Unsupported operations refuse instead of weakening recovery.

## Write ordering and failures

The application operation lock covers the whole transaction. The utility owns its separate lock and atomic field writer. The engine writes noncatalog filesystem entries first, then calls the utility, then writes the catalog last. Every filesystem step calls the retained Plan's `verify_roots` and rechecks its explicit content guards, entry guards, dependency inventories, native observations, executable stamps and current written entries. It calls the original write hooks so subclasses can update their live observations. `CatalogPlan` itself exhausts its registry snapshot checks after its first two preflight calls. This engine does not extend that shared behavior, so changes visible only through that registry after writes begin remain a qualification gap. It does not claim continuous registry validation. Expected selected fields are checked again inside the utility callback, so concurrent changes to other settings or model profiles can survive.

Before each filesystem step, the journal records its in-flight index. After verified readback it records the written inode. Before the utility call, the durable external state becomes `in-flight`. A successful response becomes `saved`; the engine reads the field back before catalog completion and finalization. Results describe saved defaults, with effective state and adoption unknown.

Failure keeps the transaction pending. There is no automatic compensation, retry or field-equality shortcut. A refusal may leave earlier filesystem changes pending. A timeout, invalid response, process failure or lost response may follow an actual utility save. Such outcomes remain unknown until an explicit recovery preview and apply reconcile them.

## Version-3 evidence

There are two strict kinds. Unsupported fields, kinds, versions, progress records, identities and out-of-scope paths block writes before destination inspection or execution.

`runtime-profile` contains exactly:

```text
version: 3
kind: runtime-profile
status: applying | needs-recovery | committed
scope, state
mutation: exact validated RuntimeBridge Mutation
changes: original ordered filesystem before/after records
before_identities: original device/inode pairs, or null for absence
progress:
  external: not-started | in-flight | saved | refused | unknown
  written: ordered {index, identity} records
  in_flight: next filesystem index, or null
```

Each change has exactly `path`, `before`, `after`, `reason` and boolean `links`. The original change nodes, utility installation, executable identity, store route and field values remain in the journal. Full settings bytes are never included. Full store hashes are evidence rather than forward apply guards.

`runtime-reconciliation` contains `version`, `kind`, `status`, `scope`, `state`, `changes`, `progress`, `original`, `dispositions`, `field_disposition` and `field_observation`. `original` is the exact original pending version-3 runtime-profile journal file node, including its mode. The reconciliation adds no recursive journal wrapper. `changes` describes approved restoration and catalog ownership corrections. External progress also permits `compensating`, `compensated`, `preserved` and `observed-before`. Completion uses `rolled-back`; the API returns `reconciled` and discloses preserved fields and paths.

`storage.recovery_status` validates active and completed version-3 evidence without importing the utility or starting Node. Pending records return `external-recovery`; completed records return `completed`. Completed records are validated without inspecting destinations, so later independent edits do not block ordinary writes. Filesystem-only recovery refuses pending external journals. Older v0.5.3 ordinary writers block on pending version-3 records and its recovery builder refuses the unsupported version.

## Explicit recovery

Recovery requires a caller-created trusted bridge. Never create a bridge from executable or package paths found in a journal.

```python
recovery = runtime_transactions.recovery_preview(
    ctx, trusted_bridge,
    field_disposition="restore-before",
    dispositions={exact_conflict_path: "preserve-external"},
)
preview = recovery.preview()
# Apply only after approval of this exact retained recovery object.
result = runtime_transactions.recovery_apply(recovery, trusted_bridge)
```

The trusted executable and installed package must match the recorded identities. A missing, changed or unavailable installation blocks recovery. Inspection never automatically runs a journal-provided executable. Store routes must remain unchanged. Apply checks the exact journal and filesystem observations, including inode identities, under the operation lock. It also checks the complete field/store observation from the recovery preview; a save after preview requires another preview.

The selected field has three readback outcomes:

- `before`: explicit `restore-before` can reconcile filesystem state without a field write.
- `after`: explicit `restore-before` calls utility compensation, expecting the recorded after field inside its lock. Unrelated settings, tools and other model edits survive.
- `neither`: restoration refuses. Explicit `preserve-external` retains the observed field and reconciles filesystem ownership separately.

`preserve-external` is also available when the field equals before or after. It is an explicit decision, never proof that this transaction produced the value. A same-field edit after preview or while queued for compensation blocks. Compensation can refuse if removing a newly created model profile would discard intervening tools or metadata; preserve the field or repair it explicitly. Structural additions and version changes disclosed by the bridge may remain after compensation.

Each filesystem path reports `before`, `after`, `recovery-after` or `neither`, plus its observed hash. Noncatalog conflict inspection reads a leaf symlink opaquely even when the original write required a regular file, allowing explicit preservation without following its target. Symlink ancestors and catalog aliases still refuse, and actual restoration retains the original write mode. Recorded resource inode replacements count as conflicts even when bytes match. Each readback also discloses the observed identity and identity drift. Exact recorded catalog bytes can be restored manually at a new inode because the catalog does not own its own metadata inode. Recovery still validates every referenced resource and binds apply to that freshly previewed catalog identity. Every conflict needs its exact path mapped to `preserve-external`. Missing choices make `ready` false and apply refuses. A conflicted catalog requires manual restoration of a recorded state. The existing maintenance consistency and ownership-release helpers validate retained deployments, native entries, legacy restrictions, adapter readers and resulting catalog ownership. Preserved entries are never adopted as manager ownership.

Before recovery changes either field or filesystem state, it creates a private, append-only content-hashed approval file under `<state>/recovery-evidence/`. That file retains the exact original journal and approved reconciliation. A collision, changed identity or partial artifact refuses instead of overwriting evidence. Artifacts survive later ordinary transactions. The active reconciliation retains separate mutable progress.

After an interrupted reconciliation, request a fresh preview with explicit field disposition and all previously approved preservation choices. It reads current fields and filesystem state again and retains another immutable approval when needed. Recognized approved restoration targets can resume. New drift requires explicit preservation where ownership reconciliation permits it; unsafe catalog or retained-resource drift blocks. An unknown compensation result also requires a fresh preview, even if the field now matches before. No force-clear operation exists.

## Verification and remaining gates

Run the focused suite against the actual installed utility:

```sh
SKILL_MANAGER_TEST_PI_UTILS=/trusted/pi-utils python3 -m unittest discover -s tests -p test_runtime_transactions.py -q
```

Use the host build launcher where required. Tests use disposable homes and explicit Node/package inputs. They exercise real utility locks and saves, queued same-field conflicts, independent model saves, lock timeout, lost responses after atomic rename, journal/link/profile/catalog/finalization boundaries, compensation, recovery interruption, inode drift, immutable evidence, unavailable installations, malformed journals and older filesystem writers. They never launch a skill client or execute skill instructions.

This verifies coordination of saved defaults. It does not satisfy AC14-17 runtime enforcement by itself. A downstream application adapter still has to qualify installed extension versions and modes, actual launcher/store consumers, source IDs and runtime names, native policy, higher overrides, whole-profile scope and consumer impact. Refresh, acknowledgement, catalog adoption and T3 Pi Context readback remain separate acceptance work.
