# Whole-profile saved runtime defaults

`runtime_policy` qualifies explicit saved-default edits for future default local Pi 1.8.0 or OMP 19.2.1 terminal launches. `gui.Bridge` retains the qualified transaction and trusted utility bridge behind its existing one-use, five-minute approval token. The installed pi-utils 0.3.3 writer saves the field through the private transaction engine. Profile edits contain zero filesystem changes and leave the catalog and skill links untouched.

A saved default does not establish which extensions a running session loaded. Effective selection, active sessions, session branch pins and adoption remain unknown. Every preview and result reports refresh pending. The UI must ask for approval even when its filesystem change list is empty.

## Qualification

Inventory adds descriptive `runtimeProfiles.candidates`. Listing never launches a client, imports an extension, or executes the utility helper. Explicit `inspect-runtime-profile` independently checks installed package/bin correspondence, the configured setup-skills 0.3.1 entry, its physically resolved pi-utils export, a physical Node executable, native policy, source names and shared-store consumers. Only then can it run the utility's read-only inspection.

Supported setup configuration is deliberately narrow:

- A `packages` entry for `npm:@firstpick/pi-extension-setup-skills` or its exact `@0.3.1` version, physically installed under the client's `agent/npm/node_modules` directory.
- One absolute installed setup-skills package path in `packages`, or its exact absolute `index.ts` entry for Pi or `omp.ts` for OMP in `extensions`.

Each route must resolve to the supported package metadata and entry mapping. Utility resolution follows the configured extension's local `node_modules` ancestry. A global installation alone does not establish loading. An explicitly configured absolute package in a global prefix is supported, including a prefix such as `~/.local/lib/node_modules`. Bare npm references that need legacy global lookup refuse rather than executing npm or guessing its configured prefix.

Custom stores, project scope, remote hosts, T3, RPC, ACP, print/JSON modes, launcher overrides, extra extension/package policy and unresolved native source filters refuse. Caller-supplied versions, runtime flags, executable paths and ownership reports never authorize a mutation. Opaque standalone clients without installed package/bin correspondence need a separate adapter.

Missing stores and noncanonical selected fields are prerequisites. Use the existing upstream `/skills` selector, or OMP's `/firstpick-skills`, to establish the canonical store and fields. This backend does not provision them or write raw settings JSON.

## Private JSON protocol

Public profile objects are `{"scope":"global"}` or `{"scope":"model","provider":"p","modelId":"exact-id"}`. The transaction engine's separate `preview.runtime.profile` keeps its existing internal `model_id` spelling. UI code should use `preview.runtimeProfile.profile`.

```json
{"action":"inspect-runtime-profile","environmentIds":["pi"],"profile":{"scope":"global"}}
```

The response's `runtimeProfile` includes `ready`, `reasons`, `profile`, `environmentIds`, `consumers`, `crossProject`, `before`, `global`, `modelOverrides`, `visible`, `unavailableSavedNames`, `prerequisites`, `store` and the unknown-state labels. `before`, `after` and `global` are exact field objects with `profile_present`, `present`, `value` and `fingerprint`. Model observations contain only provider/model IDs and saved skill selections. No tools or unrelated settings are returned.

Visible entries contain `name`, `sourceIds`, `paths`, `selectable` and `reasons`. Pi plain-local candidates must map to one registered source and one current physical skill definition. Same-name conflicts refuse. Native exclusions remain authoritative even when the extension could rediscover their files. Nonempty `.gitignore`, `.ignore` or `.fdignore` files in scanned skill directories also block qualification: Pi applies them while the extension can rediscover excluded skills. The manager does not duplicate native ignore parsing. Extra packages, roots and unsupported filters refuse rather than inventing a mapping.

OMP's extension consumes its host's admitted catalog. This backend has no supported nonexecuting readback of that catalog, so it refuses new OMP names and namespaces. Existing saved names remain opaque and can be preserved or explicitly removed. Whole inheritance and empty selections remain available where the other prerequisites qualify. Filesystem presence is never described as native OMP admission.

```json
{"action":"preview","operation":"runtime-profile","environmentIds":["pi"],"profile":{"scope":"global"},"desired":["review"],"wholeProfileConfirmed":true,"sharedImpactConfirmed":true,"removeUnavailable":false,"removedNamesConfirmed":[]}
```

`environmentIds` must select every known consumer of the default store, including configured Pi/OMP profiles, retained T3 consumers and evidenced installed Pi WebUI consumers. Unsupported consumer contracts block rather than suggesting independent control. `consumers` discloses the required selections on a shared-impact refusal. Installed Pi WebUI consumers currently block saves because no supported version and launch contract is qualified. A `pi-webui` selection acknowledges shared impact but cannot grant qualification or create a separate WebUI policy.

`desired` is a complete whitelist. `null` restores whole-profile inheritance. `[]` selects no names except unavailable names preserved by the default preservation rule. There is no per-name inherit state. Names saved outside the qualified visible set survive by default, including names from other projects. Removing them requires `removeUnavailable:true` and an exact `removedNamesConfirmed` list. Whole inheritance also requires that separate confirmation when it clears unavailable names. Global previews show exact-model overrides, which remain untouched.

A successful preview returns the ordinary approval token and `preview.runtimeProfile`, including exact `before`/`after`, `preservedNames`, `removedNames` and `structuralEffects`. It also sets `externalChange:true`, `requiresApproval:true` and `ready:true`. Refusals return an error with `runtimeProfile.ready:false` and reasons, without a token or writes.

`apply` accepts only the retained token. Cancellation, expiry, another inspection/list/preview or process exit invalidates it. Apply does not replan from submitted fields. Continuous Plan checks retain all source, native configuration, installed helper and consumer evidence through the external step. Only the selected store's atomic replacement metadata is accounted for in registry comparison. The utility/engine guard its route and selected field separately, allowing cooperating saves to unrelated fields.

## External recovery

A pending version-3 external journal appears in `list.runtimeProfiles.recovery.available`. Its read-only `retainedDispositions` map discloses previously approved preservation paths from validated pending evidence, or `{}` when none exist. After relaunch, present and retain these mandatory choices in the fresh recovery request. This metadata never grants approval; a fresh guarded preview and token are still required. Filesystem-only recovery remains blocked. Preview recovery explicitly:

```json
{"action":"preview","operation":"runtime-recovery","environmentIds":["pi"],"fieldDisposition":"restore-before","dispositions":{}}
```

Choose one independently resolved Pi/OMP helper context. Recovery searches supported installed utility locations and configured local extension ancestry. It does not require the original client, extension or skills to survive. A missing or different utility or Node installation blocks and asks for restoration of the trusted installation. No executable or package path comes from the request or journal.

`fieldDisposition` is `restore-before` or `preserve-external`. Every filesystem conflict needs its exact path mapped to `preserve-external` in `dispositions`. The retained recovery token binds the engine's current field/filesystem observations and evidence. `preview.runtimeRecovery` combines readiness, required dispositions, preserved paths, ownership corrections, readbacks, external progress, field state, selected-field disposition and `evidencePath`. It also requires approval when no filesystem restoration is needed. There is no force-clear operation.

The engine retains uncertain saves for explicit recovery, even when the selected field equals the requested value. Recovery preserves unrelated supported saves and never treats equality as proof of transaction ownership. See [runtime-transactions.md](runtime-transactions.md) and [runtime-profiles.md](runtime-profiles.md) for journal and compensation details.

## Verification

Run `test_runtime_policy.py` with `SKILL_MANAGER_TEST_PI_UTILS` and `SKILL_MANAGER_TEST_PI_PACKAGE` set to trusted installed package roots. Setup-skills sources default to the utility package's sibling `pi-extension-setup-skills`; `SKILL_MANAGER_TEST_SETUP_SKILLS` can select an explicit trusted test source. Fixtures copy the installed utility and setup-skills metadata/source into a disposable home. They never execute a skill or client. The suite verifies real helper saves, stdio/token handling, whole-field semantics, source/native conflicts, shared consumers, qualification drift, unrelated field saves and uncertain-result recovery. Demo routes refuse before host/helper qualification.

Installed client TUI behavior, active-session adoption, OMP admitted-name readback and the final desktop walkthrough remain separate acceptance gates.
