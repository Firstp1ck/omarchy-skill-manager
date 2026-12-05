# Private Pi-family saved-default bridge

`omarchy_skills.runtime_profiles` prepares and executes field edits through the installed `@firstpick/pi-utils` 0.3.3 `./resource-management` export. It has no GUI/backend entry point. A transaction coordinator must durably journal the mutation before calling `apply` or `compensate`. The private coordinator in [runtime-transactions.md](runtime-transactions.md) now supplies journaled filesystem/catalog coordination and explicit recovery. Application policy planning remains separate work.

The utility owns the lock, schema normalization and atomic writer. Python never creates utility lock records or writes settings JSON. The bridge imports the installed module; it ships no utility implementation or Node/npm dependency.

## Integration inputs

Construct `RuntimeBridge(node, package_root=None, timeout=5.0)` with an explicitly selected absolute physical Node executable. An optional absolute physical package root selects a trusted installation. Without it, the packaged helper uses ordinary Node package resolution for `@firstpick/pi-utils/resource-management`. It does not search for skill executables or execute an arbitrary discovery command.

Before import, the helper verifies the package name, exact version 0.3.3, exact export mapping `./src/resource-management.mjs`, readable regular manifest/export files, hashes and route identities. Prepare captures those identities; apply/compensation check them before import and again inside the updater. Python fingerprints the explicitly selected executable and checks it before each call. This validates the caller's trusted installation, not package authenticity or a runtime's extension activation. Changed or unsupported installations block; there is no raw-write fallback.

Every call passes an explicit absolute settings path. `PI_WEBUI_SETTINGS_FILE`, `NODE_OPTIONS` and `NODE_PATH` are not inherited. Relative paths, symlinks, special files, hard-linked final files, foreign ownership and group/world-writable routes are refused. The helper checks the selected file, existing parents and existing utility lock directory/records without taking ownership of the utility's locking protocol. Missing-store inspection creates no parent, file or lock. Writes require an existing regular store.

The future coordinator still owns alias/consumer discovery, selected-store ownership, launchers, expected file replacement and final route guards. Supported writers must cooperate through the utility's lock. These checks cannot serialize a program that ignores that lock or guarantee safety against a concurrent hostile process with the same user privileges. Network filesystems are not qualified.

## Field API and journal payload

`Profile("global")` selects the whole global skill whitelist. `Profile("model", provider, model_id)` selects one exact provider/model profile. There is no project/session profile. Names must already match the utility's canonical names; whitespace cleanup, truncation and duplicate removal are refused rather than silently applied.

- `inspect(store, profile)` returns `Observation`: selected field presence/value/fingerprint, relevant global and exact-model skill fields, settings version, selected-store route/hash and installation identities. It returns no tools, unknown metadata or unrelated root settings. Session overrides, effective selection and adoption remain unknown.
- `prepare(store, profile, desired, visible_names=..., observation=...)` returns a serializable `Mutation` without writing. `Mutation.as_dict()` and `Mutation.from_dict()` round-trip the journal payload. The optional observation guards the selected field and utility installation while preparing.
- `apply(mutation)` checks the captured parent route, expected selected field and installation inside `updateResourceDefaults`'s locked callback. A same-field change blocks. Other model profiles and unrelated root/tool/settings edits are preserved through the shared writer.
- `compensate(mutation)` uses the same callback and writer, expecting the owned `after` field before restoring `before`. An intervening edit of that field blocks. Compensation preserves intervening edits elsewhere and refuses if restoring profile absence would discard new tool selections or metadata.

A mutation contains protocol 1, the absolute store, exact profile, package/executable identities, parent route, `store_observation` with file identity/hash/version, `before`/`after` field values and fingerprints, structural effects and prerequisites. A field distinguishes `profile_present`, selection-key `present`, and its `value`. Values are `null` or a complete list of names. The observation hash covers private bytes without returning them. The full file hash is evidence, not the apply guard: unrelated supported saves can proceed concurrently.

`null` resets the whole selection to inheritance. `[]` selects no names. Neither means per-name inheritance. For a visible-catalog selection, `visible_names` invokes `preserveUnavailableResourceNames`, retaining saved names outside that catalog. For an explicitly complete selection, omitted saved names require `allow_name_removal=True`; the coordinator must first obtain confirmation covering those names and consumers. Returning to `null` also requires an explicitly confirmed whole-profile operation upstream. The bridge does not resolve runtime or native precedence.

Model mutations use `setExactModelProfile`, preserving unselected profiles and unknown fields. The helper refuses a requested selection that normalization would discard, including a new profile beyond the utility's 512-profile capacity. Existing profiles remain editable at capacity. It also refuses a reset that would cause that API to remove profile metadata. The utility can remove an otherwise empty exact profile; recreating it during compensation may place it at the end of the array. No ordering or byte-exact restoration is promised.

## Normalization and compensation limits

The helper reads at most 256 KiB per settings/manifest/export file, validates UTF-8 and strict JSON, rejects duplicate keys, excessive nesting and non-finite numbers, and compares raw defaults with utility normalization. Numeric tokens are limited to 128 characters. Unsafe integers and decimal values that change when the supported writer parses and serializes them are refused before their original spelling is lost. Malformed selections, truncated names, invalid/duplicate/empty model profiles or other destructive normalization block even when unrelated to the selected field. Existing unknown metadata must survive.

Prepare checks both the forward document and its restoration using the pinned writer's pretty-print formatting against the same 256 KiB read limit. Apply repeats both checks inside the utility lock, and compensation checks its output against the fresh settings. A shrinking selection also refuses if its formatted restoration would exceed the limit. Store existence is checked again inside the lock; a deleted store is never provisioned by a field edit.

Utility 0.3.3 can add canonical `tools`, `skills`, `enabledTools`, `enabledSkills` and `modelProfiles` fields and raise settings version to at least 8. Prepare discloses the additions and version effect. Compensation restores owned selection fields, leaving canonical additions/version bumps in place. It never restores the original bytes or rewrites the entire file from a snapshot. A no-change callback returns without writing.

If an existing global or model selection key is absent, the utility cannot restore that absence after materializing it. Prepare therefore returns a `canonical-global-field-required` or `canonical-model-field-required` prerequisite, and apply refuses. Missing stores also require `existing-store-required`. The coordinator must resolve these through a separately previewed and authorized baseline/provisioning operation; clearing a flag is not a supported workaround. Model profile absence is representable when the utility can safely remove that whole profile during compensation.

## Bounded execution and uncertain outcomes

Python starts Node with an argument array and bounded JSON stdio, without a shell. Requests, stdout and stderr each have a 256 KiB cap. The default subprocess deadline is five seconds, configurable up to fifteen. Node errors expose sanitized reason codes, never utility exceptions containing settings bytes. The installed utility's own two-second lock timeout remains authoritative.

`RuntimeProfileError.reason` explains a refusal. `outcome="refused"` means the bridge did not hand a candidate to the writer. Lock record creation/cleanup may still have occurred. Once the candidate reaches the writer, errors report `outcome="unknown"`. A mutating subprocess timeout, abnormal exit, invalid response or response limit is also unknown, even if it happened while waiting for the lock. There is no blind retry.

The journal coordinator must recover an unknown outcome by inspecting the exact recorded fields and identities under its recovery policy. A field matching `after` is relevant evidence, not proof that this process alone produced it. File replacement and a successful field save are not atomic with catalog/link operations. Apply reports `saved-default`, `unchanged` or `compensated`, with effective state and adoption unknown and a flag when structural effects may remain.

## Required application gates and verification

Before using this API, the coordinator must verify extension/utility versions, supported mode, exact provider/model context, source-to-runtime names, native policy and higher overrides. It must require explicit whole-profile selection/transition and preview every affected Pi/OMP/WebUI/T3 consumer, including cross-project impact. It must neither manufacture T3 process ownership nor edit transcripts, private Pi Context files or launchers. Saved defaults do not establish independent controls or live activation. Refresh, acknowledgement and catalog adoption need separate supported runtime evidence.

Run `python3 -m unittest discover -s tests -p test_runtime_profiles.py -v` through the host build launcher. Set `SKILL_MANAGER_TEST_PI_UTILS` only on that command to the trusted installed test package root, or make it ordinarily resolvable. Tests use isolated temporary settings. Without the actual supported utility they explicitly skip runtime integration tests; those skips are not lock/concurrency evidence.

The suite exercises separate-process/profile saves, same-field drift, drift after queueing behind the real utility lock, lock timeout, missing read-only stores, normalization refusal, path/package guards, guarded compensation and uncertain outcomes. One fault-injection test copies the real utility and delays its return after atomic rename, proving that a timeout can follow an actual save and still require journal recovery. No live client or policy store is used. This establishes the bridge contract, not AC14–17 runtime enforcement or application transaction acceptance.
