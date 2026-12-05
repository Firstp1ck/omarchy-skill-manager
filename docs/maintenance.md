# Recovery reconciliation and downgrade

Maintenance previews preserve intervening edits and verify catalog ownership before normal writes can resume. The private Bridge provides `recover`, `reconcile` and `prepare-downgrade`. There is no public maintenance CLI.

## Preview and approval

Use the existing `action: preview` protocol. Responses contain `preview`, a server-held one-use `token`, `expiresIn: 300` and `demo`. Apply with `action: apply` and that token. Apply uses the retained plan and executor; replacement operation, path, node or disposition fields cannot alter it. Cancellation, listing, another preview or expiry invalidates the token.

All maintenance filesystem writes pass through storage under the existing scope lock. Apply rechecks the journal, snapshots, entry identities, ancestor identities, retained directory routes and dependency observations. Replacing an entry with identical bytes still invalidates approval. Project maintenance cannot write user paths. Normal writes, including no-change requests, remain blocked by pending or invalid recovery evidence. New transaction records are validated before persistence; an out-of-scope write refuses before creating a journal or changing its destination. Completed records are validated without reading their destinations, so a later independent edit does not block unrelated transactions.

Inventory remains read-only during recovery. `maintenance` now contains:

```json
{
  "reconciliation": {
    "operation": "reconcile",
    "available": true,
    "reason": "An interrupted transaction must be resolved before normal writes",
    "requiresPreview": true
  },
  "downgrade": {
    "operation": "prepare-downgrade",
    "available": false,
    "reason": "Resolve pending recovery first",
    "requiresPreview": true
  }
}
```

Availability means a preview can be requested. It does not guarantee that the requested maintenance is safe. A pending malformed catalog returns an inspection-only inventory with empty skill/catalog rows and repair warnings. Saved bytes are never returned in previews.

## Strict recovery

`operation: recover` restores unchanged recorded entries and validates the resulting catalog. It refuses conflicts with the exact paths and guidance to use Review recovery conflicts. It never selects preservation dispositions or releases conflicted ownership implicitly. A successful strict recovery retains `status: rolled-back`; a completed or absent transaction returns `unchanged` after locked evidence checks.

Legacy v1 journals may omit `scope` and `links`. Their paths, node trees, scope and ownership must still pass bounded validation. Unknown versions, future transaction kinds, external-step fields and unsupported restriction records refuse. Malformed evidence must be repaired with a compatible version; deleting the journal is not a recovery action.

## Review recovery conflicts

First request:

```json
{"action":"preview","operation":"reconcile"}
```

The preview adds `conflicts`, `preservedPaths`, `ownershipCorrections`, `requiredDispositions`, `ready`, `evidencePath` and `evidenceAction`. Each conflict lists its exact path and supported `choices`. The only current choice is `preserve-external`. A preview with missing choices has `ready: false`; its token cannot apply.

After reviewing every conflict, request a new preview with the exact choices:

```json
{
  "action": "preview",
  "operation": "reconcile",
  "dispositions": {
    "/home/example/.cursor/skills/review": "preserve-external"
  }
}
```

Apply that new token. Unchanged journal entries restore their recorded pre-transaction nodes, including partially missing entries. Conflicted entries remain untouched. The resulting catalog releases conflicted deployment ownership, changes corresponding v2 bindings to `inherit`/`detached`, and releases whole-file restriction records for preserved settings. Preserved drift is never adopted as manager ownership. Unchanged owned deployments, adapters, legacy copies and restriction chains must agree with the resulting catalog.

Before changing or removing an adapter, initial and resumed previews scan known configured readers, including links through adapter children. Only exact unchanged owned deployment links scheduled for removal are excluded. Borrowed readers must be removed by their owner; reconciliation never adopts or deletes them. Reader inventory, registry and source-route guards remain active before destructive writes and finalization. Only verified mutations by this transaction update those observations.

Reconciliation refuses a conflicting catalog, an unreadable path, retained unrelated ownership drift or a conflicted adapter with retained deployments. The error identifies the resource requiring repair. Restore a recorded compatible node or use an explicit supported retirement flow before requesting another preview. A conflicted legacy adapter/library requires manual repair. Reconciliation cannot safely invent a replacement catalog or change an original source to fit corrupted metadata.

Successful reconciliation returns `status: reconciled`. It preserves the original journal file bytes and mode inside the completed evidence. No force-clear operation exists.

## Interrupted reconciliation

Before restorative writes, storage persists the version-2 approval envelope in a private append-only evidence file, then replaces the active transaction journal with that envelope:

```text
version: 2
kind: reconciliation
status: applying
state, scope
original: exact original v1 journal file node
changes: bounded filesystem before/after records
dispositions: exact approved preserved paths
```

`evidencePath` is `<selected state>/recovery-evidence/<sha256>.json`. The hash covers the exact serialized approval envelope bytes, including the full original journal node and approved dispositions. Mutable `directory_moves` progress is excluded from this artifact and its hash. The payload does not contain its own evidence path. The parent directory must be owned by the current user with mode 0700, and the file has mode 0600. An existing hash path must have the exact expected bytes, mode and owner. A different file, symlink, special entry or changed identity refuses; storage never overwrites it. A resumed preview captures the retained artifact identity again.

The evidence file survives later ordinary transactions that replace `transaction.json`. Interruption before or during evidence persistence leaves the original pending journal recoverable; retry reuses the exact retained record. This unit does not delete retained evidence automatically.

This envelope is specific to filesystem reconciliation. It accepts no external writer steps or arbitrary paths. It keeps normal writes blocked. The v1 recovery inspector reports the unsupported version conservatively, while maintenance availability recognizes a valid resumable reconciliation.

Request `reconcile` again to preview resumption. Each pending write must still equal its recorded before or after node, except for a missing destination proven by the directory-move protocol below. Apply rechecks identities under lock and finishes the same approved target state. New edits to a pending write path refuse with manual repair guidance. Recorded preservation choices remain unchanged; the resumed preview reports `resuming: true` and `preservedPaths`.

Directory replacement uses a journaled sibling backup instead of recursively removing the live directory. Preview reserves an absent `.omarchy-skills-recovery-<32 hex digits>` path beside each affected entry and validates its scope, nonoverlap and aggregate bounds before evidence persistence. Before moving the existing entry, the active journal adds a bounded `directory_moves` list. Each item contains exactly `path`, `backup` and `identity`, where identity is the existing entry's device and inode. Storage then renames that entry to its backup, syncs the parent, and installs the recorded target.

On resume, a missing destination is accepted only when the recorded backup has the exact approved before node and original inode. Before the first rename, the unchanged original destination and absent backup are also resumable. After installation, the exact after node and intact backup are resumable. Edited, partial, replaced or missing backups and unrelated destination nodes refuse. File or symlink entries being replaced by a directory use the same protocol. Backups remain guarded through finalization, including known readers that point directly through an adapter backup.

After durable completion, storage removes only unchanged recorded backups. A process interruption after completion may leave redundant sibling backups listed in the completed wrapper. They do not block ordinary writes or authorize later automatic cleanup. Preserve them when their ownership or contents are uncertain. The immutable original journal and approval artifact remain available separately.

Existing v2 envelopes without `directory_moves` remain supported with their original exact before/after checks. An older interrupted directory replacement that already lost its destination has no move proof; it still requires manual restoration of one recorded state. New progress is never invented for an already missing destination. Earlier maintenance implementations may refuse the extended envelope and completed wrapper; use this coordinator to finish it. Both forms remain blocked by the actual v0.5.3 writer while pending.

Every change in an active envelope or completed wrapper accepts only `path`, `before`, `after`, `reason` and optional boolean `links`. Unknown per-change fields, including external writer steps, refuse before destination inspection or evidence persistence. Backup progress has its own exact allowlist and can only refer to an approved filesystem change.

Only after written and retained resources agree does storage replace the active envelope with a completed v1 `rolled-back` wrapper. That wrapper retains the original fields and the full envelope under `maintenance`, including the exact original file node and any directory-move progress. Another interrupted write cannot erase the original evidence.

Compatibility is tested against the exact v0.5.3 storage source retained in `tests/fixtures/storage_v053.py`. Its pending check blocks actual writes with an active v2 envelope, and its recovery builder refuses version 2. Its pre-existing empty-plan path returns unchanged before checking pending state, but writes nothing and cannot clear the journal. Completed wrappers remain readable by v1 recovery inspection. A schema-v2 catalog continues to be rejected by the older catalog loader.

## Prepare downgrade to 0.5.3

Request `operation: prepare-downgrade`, review its exact removals and metadata restoration, then apply its token. The catalog must retain a validated `legacy_v1` node, hash and decoded data from explicit migration. A newly initialized v2 catalog has no such snapshot and refuses downgrade with retirement guidance.

Downgrade verifies every retained v1 deployment, adapter, library copy and restriction against its saved compatible state and current manager ownership. An equivalent borrowed replacement is never adopted. Linked original definitions and resources must still match their saved fingerprint. Saved policy records must be unchanged, their whole-file backup chains valid, and current settings must match the final recorded hash. Unsupported restrictions, intervening changes, missing saved resources and nonrepresentable state refuse. Detached v1 deployments must be restored explicitly before downgrade; restoring metadata alone is insufficient.

The preview removes unchanged v2-only owned links and eligible adapters, retires v2-only registration metadata, and restores the exact saved v1 catalog bytes and mode. Original sources, borrowed entries and legacy copies are not deleted or converted. Adapter retirement captures configured-reader evidence and rejects changes before writes, including a newly detected client that can borrow the adapter. Retained resources, reader inventories, registry evidence and captured source routes are checked again before destructive writes and final commit. Only exact verified writes by this transaction update the relevant observations. Failure uses the existing guarded rollback and pending recovery journal.

A v2-only adapter with active links currently requires explicit cleanup first:

1. Detach every managed binding using that adapter.
2. Have the owner remove any borrowed dependency. Links through adapter children also count.
3. Preview downgrade again. An unchanged adapter without known dependencies can then be removed.

This conservative refusal is intentional for this maintenance unit. Native per-entry records are validated against the resulting planned settings. Exact-v1 downgrade reverses unchanged owned native entries before restoring metadata. Entry drift refuses; explicit preserve-external reconciliation can release only the affected config records. External runtime writers remain unsupported here. Future writer transactions require their own reviewed recovery coordinator; unknown journal kinds remain blocked.
