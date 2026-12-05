# Arch/KDE acceptance, 2026-12-05

The ordinary Arch desktop application is installed and its bounded GUI journeys pass. Full requested environment parity remains **incomplete**: account integrations, independent controls for coupled clients, and several runtime/platform checks have no passing evidence. This is a local development candidate, not a published release.

## Candidate and environment

- Installed source: `9578706`, branch `feat/arch-multi-environment-skills` (application code `76741c7`; later commit changes a timeout test and acceptance records). The 14 journeys below were executed on `ce5775e`; post-review checks below cover both council corrections. Package version remains `0.5.3-1`; no release tag was created.
- Installed source archive SHA-256: `d2784da697d2c2fae58619941c44fab04b823da122398060916fa43be8787e3b`. Earlier `844f08d` archive: `162b44858fe8f429c621cc7b371de309175cec2c3162bc558f654a0425ce348c`; `ce5775e`: `76da7d2fd6824add05e605fdb54af85d9b30a9900644a3c9ce86becc68fba951`.
- Isolated official Arch cloud image, kernel `7.3.6-arch1-2`, Plasma `6.8.3-1`, Wayland, Python `3.14.10`, PySide6/Qt `6.12.1`.
- Codex `0.174.0`, Pi `1.8.0`, Gemini CLI `0.71.1`, OMP `19.2.1`, Claude Code `2.1.337`, OpenCode `1.19.6`, T3 `0.1.13`, Antigravity CLI `1.5.25`, Bun `1.4.5`. ChatGPT `26.1201.41126-1`, Cursor `3.33`, Antigravity App `2.38` and IDE `2.10` payloads are installed. Installation alone does not verify skill support.
- Matt Pocock skills commit `f72828b1963140a33111a18bb3c4c64ebac305bc`: 40 skills, 122 skill/resource files initially placed only in Pi. The final SHA-256, mode and size manifest exactly matches that baseline.

VM writable state and retained screenshots/readbacks are under `Development/VMs/skill-manager-arch-plasma/` on the development NVMe. The emulator inherits the checked host memory/IO budget; all writable VM paths passed `t3-vm-check`. Provisioning and automation used the host resource launcher. No host desktop, client configuration or installed package changed. No credentials were copied into the guest.

## Executed journeys

The detailed 14-journey ledger is `Development/Reviews/omarchy-skill-manager/arch-kde/journeys.json`. Screenshots refer to the VM evidence directory above.

| Journey | Observed result |
| --- | --- |
| Install and first launch | Arch `makepkg` built the package after all 642 checks passed. The desktop launcher opened a normal KDE window. Discovery preceded explicit initialization; Cancel wrote no state. |
| One destination | GUI linked original `ask-matt` to Codex. Cancel left no deployment. Apply created one source link; fresh actual Codex app-server `skills/list` returned the original definition with `enabled=true`. |
| Several sources/destinations | GUI linked two originals to Claude, Gemini, OMP and OpenCode. Eight physical links were checked. Actual Gemini and OpenCode listing returned the selected sources. |
| All/only refusal | Both all-configured Off and only-Codex On retained all 11 captured local cells and refused unsupported combinations without an approval token. Catalog/Pi/Gemini hashes stayed unchanged. This passes refusal behavior, not unsupported enablement. |
| Origin Off | GUI Pi Off covered both original and shared logical routes. A fresh real Pi TUI omitted the skill; explicit invocation sent no skill body. Enabled control sent the exact body. Fresh Codex still exposed the original as enabled. |
| Arbitrary toggle order | Gemini Off A, Off B, Inherit A preserved B, an external deny and an unrelated editor setting. Fresh Gemini listed A enabled and B disabled. Inherit released only owned policy. |
| Detach and retirement | Selected binding removal retained other links. Recheck planned no repair. Last detach retained the catalog until explicit Forget; originals/resources survived adapter retirement. |
| Source edit | A labeled guest-editor change appeared through the existing link. Recheck changed metadata only. Restored original bytes and verified all 122 baseline entries. |
| Standalone/collision | Standalone definition/resource adapters resolved to unchanged originals. A distinct same-name source refused without overwriting the deployment. |
| Stale approval | A guest settings edit after preview caused Apply to refuse. The external edit survived; a fresh preview then worked. |
| Migration/downgrade | A labeled valid legacy-engine fixture stayed inspectable. Cancel preserved v1 bytes. GUI migration retained links; after v2 activity, guarded downgrade restored exact v1 metadata and retained originals. |
| Filesystem recovery | An intentional process exit after a durable write plus an external config edit produced a read-only banner. GUI explicit preservation restored unchanged paths, retained the edit and immutable evidence, and unblocked writes. |
| Runtime profiles/recovery | Actual upstream `/skills` provisioned canonical fields. GUI required Pi+OMP shared consumers, saved global `[]`, restored `null`, and changed an exact-model selection to `[]` without changing the catalog. Fresh Pi TUI extension rejected explicit invocation under `[]`; a captured normal prompt contained no skill advertisement. A labeled actual utility save followed by exit 98 left a pending v3 journal. GUI Cancel preserved it; fresh restore-before approval restored prior JSON and retained immutable evidence. |
| Layout/keyboard | Actual KDE window inspected at 1120×760 and 760×640 frame sizes, light/dark. Tab/Space opened the context menu and selected a skill; Enter opened details; Escape closed menu/editor/details. Wrapping and scrolling remained usable. Busy-close behavior has QProcess test evidence, without a timed guest busy-close experiment. |

Pi invocation used its real TUI and extension with a deterministic guest-loopback model transport, no tools/MCP and no vendor inference. Captured requests establish instruction loading/filtering. They do not establish model compliance or a filesystem security boundary. Pi's startup resource listing can still show the installed catalog while the extension filters prompt advertisement and rejects invocation.

## Checks and limits

- Host full suite: 642 pass in 166.462 seconds, zero skips. It began on `055d93c`; fixture-only `ce5775e` landed during execution. Those two isolated-project fixture changes also passed separately.
- Earlier guest package check on exact `ce5775e`: 642 pass in 219.879 seconds, zero skips; source release validation passed. Final installed-candidate checks are recorded below.
- Python 3.11.13: earlier 635-test run passed 633 with two missing-build-tool skips; after installing that tool in the disposable environment, both wheel checks passed separately. All seven later Pi discovery tests pass on 3.11. No single 642-test Python 3.11 run is claimed.
- Shared QML lint, wheel/source packaging and compilation passed. Omarchy-specific imports/runtime are unavailable in this VM.

Native enforcement is directly observed here for Pi TUI and Gemini listing; Codex app-server supplies native listing/source-path evidence. Claude, OMP, OpenCode and other installed clients do not gain fresh-session invocation verification from links or unit tests. ChatGPT requires account login; no account skill operations were attempted. Claude Desktop has no verified supported Arch installation in this run. Gemini consumer apps have no qualified integration.

OMP new-name runtime selection remains blocked without supported host-admitted catalog readback. T3 saved/applied policy, extension ordering and independent launcher/store isolation remain unverified. Cursor/Antigravity strict independent deny, app/account synchronization, GNOME, native Xorg and actual Omarchy lifecycle remain open gates. Earlier isolated Xwayland samples do not satisfy native Xorg acceptance. The plan stays under `plans/planned/` while these gates remain open.


## Post-acceptance council correction

The journeys and earlier package results above describe `ce5775e`. Final Astra R1 reproduced a concurrent catalog read/guard race that could erase committed ownership or create invalid migration metadata. Correction `844f08d` binds decoded data, retained migration bytes and approval guards to one file snapshot, including catalog-dependent runtime qualification. Three actual cooperating-writer regressions pass and fail against the prior code. The same three pass on Python 3.11.

- Exact `844f08d` host suite: **645 pass in 159.240 seconds, zero skips**. The earlier quiet host run ended with unexplained SIGTERM/143 and an empty log; it is not counted as passing. Budget counters recorded no OOM or memory-pressure events. A diagnostic repeat added per-test output and signal stack tracing, passed normally, and left the termination cause unresolved.
- Exact guest `844f08d` `makepkg`: **645 pass in 248.092 seconds, zero skips**, release validation passed for 116 files, and package creation succeeded. The package was installed in the same KDE guest. Installed catalog/runtime-policy module hashes match the reviewed checkout.
- Fresh desktop-entry launch retained the 40-source library. Recheck of `ask-matt` planned zero path changes; Cancel returned without writing. Explicit shared Pi/OMP runtime inspection read the global inherited selection (`null`). Catalog and runtime-store hashes stayed unchanged; all 122 original files still exactly match baseline hashes, sizes and modes. Screenshots `147`–`154`, `844f08d-smoke-readback.txt` and `guest-source-844f08d.json` retain these checks.
- Astra R2 accepted the bounded correction, **9/10**: 58 focused tests and four additional cooperating-writer/output-validation probes passed. Fresh retries preserve ownership, exact legacy backups and runtime compatibility. R1-1 is resolved.

## Shared-profile correction after Neon R1

Neon R1 scored the earlier candidate **8.5/10**, subject to one functional correction: retaining an already-saved local Pi skill was incorrectly treated as adding a new name when OMP shared the profile. The parent reproduced the rejection in both the real utility/Bridge tests and the installed KDE app (`161-old-shared-preservation-refused.png`). The failed preview wrote nothing.

Correction `76741c7` permits retaining a saved name only when the sole blocking reason is missing OMP admission for new names. New names, ambiguous sources and native-excluded sources remain blocked. All 27 runtime-policy tests pass; the three new checks also pass on Python 3.11. Neon R2 accepted at **9/10**, independently verifying real before/after saves and the safety boundaries. Both council seats are complete.

The first new guest full run executed all 648 checks in 441.411 seconds, with one failure in a timeout fixture that assumed the actual write occurred within 400ms. Disk contention instead caused a pre-write timeout. The fixture now synchronizes its injected deadline to an actual post-rename marker, retains the real write/unknown-outcome/compensation assertions, and deliberately delays pre-rename work beyond 400ms. Removing synchronization reproduces the failure. Production timeout code is unchanged. Further host runs ended SIGTERM/143 without a test failure; streaming output did not resolve the cause. Final host/package runs were then performed sequentially to reduce observed I/O contention; their passing results and installed GUI verification follow below.

Three non-blocking Neon findings remain recorded in the plan: repeated provenance paths without reader labels, a red external-writer explanation after completed recovery, and generic/duplicated unsupported-client diagnostics. Saved state, blocked-cell evidence and mutation/recovery gates remain correct. Wayland acceptance wording and the **Legacy cleanup…** documentation label are corrected. Full parity remains incomplete.

Final council rounds (scoped development candidate, two explicitly requested inference providers):

| Delegate | Round 1 | Round 2 |
| --- | --- | --- |
| GPT Astra 6 | 7/10, catalog race | 9/10, resolved |
| Gemini 4 Neon | 8.5/10, shared-profile preservation | 9/10, resolved |

The provider reported running `gemini-4-neon-high` for the requested `gemini-4-neon` high-effort seat. Neither score establishes full client/platform parity.

## Final installed candidate

- Exact `9578706` host suite: **648 pass in 168.562 seconds, zero skips**. Log: `Development/Reviews/omarchy-skill-manager/arch-kde/post-rename-final-host.log`. Qt teardown emitted two `busy`-of-null diagnostics after the successful suite; no assertion failed.
- Exact `9578706` guest `makepkg`: **648 pass in 296.495 seconds, zero skips**; 116-file release validation and package creation passed. Log: `Development/Reviews/omarchy-skill-manager/arch-kde/9578706-makepkg.log`. Running host and guest checks sequentially reduced the measured guest duration from 441.411 seconds under contention; assertions, production deadlines and resource limits were retained. This comparison includes the repaired test fixture and different cache conditions, so it is not a controlled performance benchmark.
- Package installed and launched through KDE. The same prepopulated shared Pi/OMP selection rejected by the old package now produced a ready preview and committed while preserving `ask-matt` and `neon-unavailable`. The installed runtime-policy module hash equals the reviewed source. Catalog hash remained `3ea804e12da1f50c238d1774a160f1d301bd718c4d44854f2dbb247a72c5347d`.
- The labeled profile fixture was then restored through the GUI to whole-profile inheritance (`null`), with exact unavailable-name removal and shared-impact confirmations. Independent readback equals the original complete settings JSON, preserves the exact-model override, and confirms a completed journal. All 40 original skills/122 files still match the baseline hashes, sizes and permissions. The app closed normally.
- Retained VM evidence: `161-old-shared-preservation-refused.png`, `165-final-shared-preservation-ready.png`, `170-profile-reset-preview.png`, `172-final-library-verified.png`, `neon-f1-final-preservation-readback.json`, `neon-f1-final-restored.json`, and `guest-source-9578706.json`.

Both final council corrections are resolved for this bounded candidate. No further review round, push, release or publication was performed. Full requested parity remains incomplete for the client/account/platform gates above, and the plan remains under `plans/planned/`.
