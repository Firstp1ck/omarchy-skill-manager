# Native settings edit candidates

`omarchy_skills.native_settings` plans reversible, per-entry exclusions from supplied text. It does not read configuration files, run clients, write settings, modify skills, resolve runtime policy, or certify that a skill is disabled. The native activation coordinator in `activation.py` independently qualifies supported installed-release/default-policy envelopes and wraps accepted text in the existing guarded transaction. See `native-activation.md`; unsupported policy layers remain explicit refusals.

The approved [multi-environment plan](../plans/planned/arch-multi-environment-skills.md) requires independent entry ownership. The [environment contracts](environment-contracts.md) describe discovery, runtime interactions and remaining enforcement gates. Neither document establishes a verified installed-release support matrix.

## API

```python
from omarchy_skills.native_settings import Selector, VersionContract, plan_edit

contract = VersionContract(
    client="codex",
    version="0.174.0",
    format_id="codex-skills-config",
    evidence="Planner's independently verified executable/format evidence",
)
disabled = plan_edit(
    contract,
    current_text,
    [Selector("path", "/fixtures/skills/review/SKILL.md")],
    enabled=False,
    profile="selected-config-identity",
    records=(),
)
enabled = plan_edit(
    contract,
    disabled.text,
    [Selector("path", "/fixtures/skills/review/SKILL.md")],
    enabled=True,
    profile="selected-config-identity",
    records=disabled.records,
)
```

`None` means a missing file. An enable with no owned entry leaves it missing. JSONC empty objects and arrays are supported; empty text is valid TOML but invalid JSONC. Text is limited to 1 MiB of UTF-8, native lists and ownership to 4096 entries, and each call to 128 selectors. Inputs are explicit lists or tuples. Invalid input raises `NativeSettingsError` with a stable `reason`, without returning a partial edit.

`EditResult.as_dict()` returns JSON-serializable text, records, selector impacts, warnings, conditions and the local policy before editing. Local policy includes ordered selectors and flags for conflicting legacy fields or agent overrides. Conditions remain unresolved obligations for the caller. Exact selectors do not establish source identity: name-based selectors affect every matching native identity. Imported underscores, dots, case, Unicode and qualified names are retained. Globs, expansion expressions, relative paths and ambiguous duplicate selectors are refused.

`profile` must identify the exact configuration resource and effective profile selected by the planner. It is opaque to the editor. Do not reuse a display label across different files. All supplied records must match this profile, version and format. The planner still needs physical-file identity and shared-reader checks, locks, apply-time guards, authorization, journaling and recovery.

## Entry ownership

Each record has exactly these fields:

```json
{
  "revision": 1,
  "profile": "selected-config-identity",
  "client": "claude",
  "version": "2.1.337",
  "format_id": "claude-skill-overrides",
  "selector": {"kind": "name", "value": "team:review"},
  "prior_present": true,
  "prior": "name-only",
  "expected": "off",
  "owned": true
}
```

`validate_records` rejects unknown fields, invalid types, impossible native values, duplicate owners and cross-profile/version replay. A record contains one native entry's prior and expected values. It contains no whole-file backup. An existing exclusion is borrowed with `owned=false`, so enable never removes it. Existing scalar visibility/permission values can be restored when the expected managed exclusion still matches. An inserted array item or map member is removed individually. Empty parent objects/arrays remain; the caller must not delete them as cleanup.

The targeted entry must still have its expected managed value. Target drift refuses both repeated disable and enable. Valid unrelated settings edits survive. Drift in another owned entry remains in the returned records for later resolution and does not block releasing an unchanged target. Malformed configuration and ambiguous duplicates still block the entire call. Ownership records are trusted manager state, not signatures; validation cannot prove who originally wrote an entry.

JSONC removal preserves comments and whitespace outside the removed member/item, including comments between array items. A comment inside an inserted structured rule or between a removed key and its value makes removal ambiguous and is refused. Scalar edits preserve adjacent comments. No object or list is reserialized to remove a single entry.

## Inspected formats and version bounds

Research date: 2026-12-05. Fixtures exercise documented shapes. No client was launched, no live settings were read, and no release's enforcement was verified. `VersionContract.evidence` is a required caller assertion, not something this pure module validates against an executable. Unknown versions, format revisions and incompatible shapes fail closed. The format revision is `2026-12-05`.

| Editor client | Format ID | Native entry and edit boundary |
| --- | --- | --- |
| `codex` | `codex-skills-config` | `[[skills.config]]` with exactly one absolute `SKILL.md` path or name and boolean `enabled`. Appends a uniquely marked deny block and removes only the identical owned block. Existing user enable entries, duplicate selectors and incompatible inline arrays are refused. Name/path overlap and last-match impact require catalog preflight. |
| `claude` | `claude-skill-overrides` | JSONC `skillOverrides[name] = "off"`. Existing `on`, `name-only` and `user-invocable-only` values are restored per entry. Caller must resolve qualified identities/aliases and establish that the source is a non-plugin skill. A plugin selector is refused. |
| `pi` | `pi-resource-exclusions` | JSONC `skills` list with an exact `-<absolute-path>` item. Package filters need a separate adapter. Extension rediscovery and runtime whitelists remain gates. |
| `omp` | `omp-ignored-skills` | YAML `skills.ignoredSkills` list of literal native names, pinned to `19.2.1`. Splices marked source ranges using the existing PyYAML scanner and nodes. See the restricted YAML contract below. |
| `gemini` | `gemini-disabled-skills` | JSONC `skills.disabled` list of exact names. Caller must verify scope, inherited list merging, extension identity and refresh behavior. |
| `opencode-v1` | `opencode-v1-permission` | JSONC `permission.skill[name] = "deny"`. Existing scalar permission values are restored. Wildcard and agent rules remain in place for planner evaluation. Presence of a v2 `permissions` field refuses the v1 editor. |
| `opencode-v2` | `opencode-v2-permissions` | JSONC ordered `permissions` rules with string `action`, `resource`, `effect`. Edits an exact `skill`/path-derived-ID rule or appends one. Existing rules retain order. Duplicate action/resource pairs and unknown rule fields are refused. Legacy-only restrictions require a separate migration because introducing v2 rules could shadow them. |

The OpenCode client strings above select editor variants, not new environment-registry IDs. The planner maps the canonical `opencode` client and verified format/version to the appropriate variant. A declared skill name must never substitute for a v2 path-derived ID.

Installed package metadata and bundled references were inspected read-only for Codex `0.174.0`, Pi `1.8.0` and Gemini CLI `0.71.1`. The editor accepts only those exact versions for these three format candidates. Pi's installed resource-filter implementation was inspected; it handles force-exclude paths separately from package filters. Bundled Gemini code did not expose inspectable disabled-list logic, so its field and scope evidence comes from official documentation and the public settings schema, not installed enforcement.

Claude's current public changelog reports `2.1.337`; its skills docs describe the alias boundary at `2.1.260`. The format envelope requires exact three-component versions in major 2 at or above that boundary. OpenCode's public npm metadata reports v1 `1.19.6`; official docs separately define v1 and v2 shapes. OpenCode envelopes require an explicit exact version in their corresponding major. The v2 test version `2.0.0` is a format fixture identifier, not evidence of an installed or enforcement-tested release. These envelopes never authorize a write for an unverified executable. A future planner must supply an independently established exact release/format mapping, including for Claude and OpenCode versions accepted syntactically by the envelope.

## OMP restricted YAML contract

`VersionContract("omp", "19.2.1", "omp-ignored-skills", evidence)` selects this editor. Other OMP versions are refused. The inspected official tag `v19.2.1` resolves to commit `b55cd1bb664d8ab46ddc77f2a34eb47555dbf1ac`; its [package metadata](https://github.com/can1357/oh-my-pi/blob/b55cd1bb664d8ab46ddc77f2a34eb47555dbf1ac/packages/coding-agent/package.json) declares `19.2.1`. The pinned [settings definitions](https://github.com/can1357/oh-my-pi/blob/b55cd1bb664d8ab46ddc77f2a34eb47555dbf1ac/packages/coding-agent/src/extensibility/settings.ts) register `skills.ignoredSkills` as an array. The pinned [skill loader](https://github.com/can1357/oh-my-pi/blob/b55cd1bb664d8ab46ddc77f2a34eb47555dbf1ac/packages/coding-agent/src/extensibility/skills.ts) tests its patterns with `Bun.Glob`, against raw and resolved collision names. This establishes a format candidate, not installed runtime enforcement.

Use `Selector("name", exact_native_name)`. Source IDs and host-qualified display names are separate identities; the editor never converts them into native names. Imported casing, underscores, dots, Unicode and native collision aliases such as `plugin/review~2` stay literal. Glob syntax, expansions and leading/trailing whitespace are refused. An existing identical literal exclusion is borrowed, including its comments. Broader external glob exclusions remain external and are reported for planner evaluation. A successful enable removes only the unchanged owned literal and makes no effective-on claim.

The editor uses the existing PyYAML scanner, scalar/collection nodes and source marks. It never serializes a document or adds a YAML parser. Every candidate is parsed again and compared with the original data plus the requested list change before it returns. The supported grammar is:

- One implicit YAML document with string mapping keys. Empty text, comments, empty root maps and missing `skills`/`ignoredSkills` are supported. Missing fields are inserted canonically before the first key of a block mapping or within a single-line flow mapping. Existing keys retain their order and bytes.
- `skills` must be a mapping and `ignoredSkills` a list. Block lists have one nonempty string scalar per physical line, including indentationless lists. Single-line flow lists, empty lists, single-line flow mappings and trailing commas are supported. Plain, single-quoted and double-quoted list strings are accepted; inserted names use JSON-compatible double quotes.
- Unrelated block/flow collections and block strings stay intact. Scalar values must have a known common interpretation: strings, null, standard true/false spellings, exact decimal integers within the JavaScript safe range, or finite decimal floats. Ambiguous numeric/date strings need quotes. LF and CRLF are preserved; added lines use the document's newline style.

Decoded UTF-16 surrogate code units are refused in keys and values; use literal Unicode for supplementary characters. Duplicate mapping keys anywhere, duplicate exclusion strings, merges, anchors, aliases, explicit tags, directives, document markers, multiple documents, non-string keys and unknown scalar interpretations are refused. Edited flow containers must fit on one line. Multiline exclusion scalars, block-string exclusions, entries whose dash and scalar occupy separate lines, BOMs and alternate YAML line separators are refused. Comments after an owned block-list scalar make its removal unsafe and cause `entry-drift`; surrounding comments and comments on borrowed exclusions remain untouched. Invalid YAML errors suppress the original parser context and omit source lines, which may contain credentials.

For a missing file, disabling `review` previews exactly:

```yaml
skills:
  ignoredSkills:
    - "review"
```

Enable leaves explicit empty containers. Removing the only block-list entry replaces that entry line with `[]`; otherwise it removes only that line. Flow removal removes the scalar and one separator token while retaining surrounding whitespace. Releasing appended flow entries may leave added spaces. Newly inserted mapping fields, a necessary newline after an unterminated line and empty containers remain. Records retain the shared revision-1 shape with string `expected`; they contain no whole-document snapshot or extra OMP ownership schema.

The common 1 MiB text, 4096-entry and 128-selector bounds apply. YAML additionally limits containers to 4096 members, value nodes to 32768, nesting to 64 and scanner tokens to 131072. No source/configuration filesystem I/O or executable invocation occurs in this editor.

`local_policy` reports pre-edit `entries`, the complete local `skills` mapping, and supplied `disabledExtensions`, `enabledProviders`, `extensions` and `discovery` values. It does not resolve inherited settings or evaluate globs. Conditions require the planner to resolve collision impact, include/source/extension filters, inherited list replacement, the actual mode and runtime adoption. These obligations accompany every result, including no-ops. Native exclusions, runtime extension whitelists, selected profiles and session overrides still need independent qualification before exposing an activation control.

Fixtures include representative registered OMP settings and the normal `YAML.stringify(value, null, 2)` layout used by the pinned [OMP serializer](https://github.com/can1357/oh-my-pi/blob/b55cd1bb664d8ab46ddc77f2a34eb47555dbf1ac/packages/utils/src/yaml-config.ts). The serializer fixture was generated with the available Bun 1.4.5 parser, not the installed OMP executable. Tests establish source preservation and per-entry ownership, including A-off/B-off/A-on. They do not qualify OMP's actual advertisement, explicit invocation, profile inheritance, mode behavior or runtime extension interaction.

Cursor, Antigravity and consumer/account interfaces remain unsupported. Frontmatter edits and blanket allow rules are never fallback mechanisms.

## Source evidence

These official sources support the format observations. They are moving documentation, so runtime preflight must bind them to the effective executable version.

- [Codex local skill configuration](https://learn.chatgpt.com/docs/build-skills.md) documents absolute file/name selectors and ordered matches.
- [Claude skills](https://code.claude.com/docs/en/skills) documents `skillOverrides`, non-plugin scope and alias behavior. [Claude changelog](https://raw.githubusercontent.com/anthropics/claude-code/main/CHANGELOG.md) supplies current release context.
- [Pi settings](https://raw.githubusercontent.com/earendil-works/pi/main/packages/coding-agent/docs/settings.md) documents resource path exclusions. [Pi packages](https://raw.githubusercontent.com/earendil-works/pi/main/packages/coding-agent/docs/packages.md) distinguishes package filters.
- [Gemini configuration](https://geminicli.com/docs/reference/configuration/) documents the disabled list and configuration layers. [Gemini skills](https://geminicli.com/docs/cli/skills/) distinguishes user/workspace operations. [Settings schema source](https://raw.githubusercontent.com/google-gemini/gemini-cli/main/packages/cli/src/config/settingsSchema.ts) provides the public field contract.
- [OpenCode v1 skills](https://opencode.ai/v1/docs/skills/) and [v1 permissions](https://opencode.ai/v1/docs/permissions/) document the name map and pattern order. [Npm package metadata](https://registry.npmjs.org/opencode-ai/latest) gives v1 release context.
- [OpenCode v2 migration](https://opencode.ai/docs/migrate-v1/), [permissions](https://opencode.ai/docs/permissions/) and [skills](https://opencode.ai/docs/skills/) document native rule fields, v2 precedence, ordering and path-derived IDs.
- [OMP configuration at v19.2.1](https://github.com/can1357/oh-my-pi/blob/b55cd1bb664d8ab46ddc77f2a34eb47555dbf1ac/docs/config-usage.md) describes configuration discovery and layers. [OMP skills at v19.2.1](https://github.com/can1357/oh-my-pi/blob/b55cd1bb664d8ab46ddc77f2a34eb47555dbf1ac/docs/skills.md) describes source filters, include/exclude patterns and collision names.

Pi extension rediscovery can bypass a native exclusion; a runtime whitelist can hide a natively allowed skill. T3 may apply additional host policy. Returned selectors describe only the native mechanism. The policy planner must resolve every active layer before promising independent activation or an effective off state.
