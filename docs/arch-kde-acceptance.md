# Arch/KDE acceptance, 2026-12-05

The ordinary Arch desktop application is installed and its bounded GUI journeys pass. Full requested environment parity remains **incomplete**: account integrations, independent controls for coupled clients, and several runtime/platform checks have no passing evidence. This is a local development candidate, not a published release.

## Candidate and environment

- Application source: `ce5775e`, branch `feat/arch-multi-environment-skills`. Later acceptance documentation does not change the installed application. Package version remains `0.5.3-1`; no release tag was created.
- Source archive SHA-256: `76da7d2fd6824add05e605fdb54af85d9b30a9900644a3c9ce86becc68fba951`.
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
- Final guest package check on exact `ce5775e`: 642 pass in 219.879 seconds, zero skips; source release validation passed. This is the exact-tree full-suite evidence for the installed candidate.
- Python 3.11.13: earlier 635-test run passed 633 with two missing-build-tool skips; after installing that tool in the disposable environment, both wheel checks passed separately. All seven later Pi discovery tests pass on 3.11. No single 642-test Python 3.11 run is claimed.
- Shared QML lint, wheel/source packaging and compilation passed. Omarchy-specific imports/runtime are unavailable in this VM.

Native enforcement is directly observed here for Pi TUI and Gemini listing; Codex app-server supplies native listing/source-path evidence. Claude, OMP, OpenCode and other installed clients do not gain fresh-session invocation verification from links or unit tests. ChatGPT requires account login; no account skill operations were attempted. Claude Desktop has no verified supported Arch installation in this run. Gemini consumer apps have no qualified integration.

OMP new-name runtime selection remains blocked without supported host-admitted catalog readback. T3 saved/applied policy, extension ordering and independent launcher/store isolation remain unverified. Cursor/Antigravity strict independent deny, app/account synchronization, GNOME, native Xorg and actual Omarchy lifecycle remain open gates. Earlier isolated Xwayland samples do not satisfy native Xorg acceptance. The plan stays under `plans/planned/` while these gates remain open.


## Post-acceptance council correction

The journeys and exact guest package results above describe `ce5775e`. Final Astra R1 then reproduced a concurrent catalog read/guard race that can erase committed ownership or create invalid migration metadata. That finding blocks accepting the candidate. The correction binds decoded data, retained migration bytes and approval guards to one file snapshot, including catalog-dependent runtime qualification. Three cooperating-writer regressions pass and fail against the prior code. Updated full-suite/package evidence and the bounded final review are pending; earlier GUI evidence is not presented as verification of this correction.
