# Omarchy panel and helper smoke test, 2026-12-06

The actual Omarchy shell loaded SyncAgentSkills, scanned five isolated sample
skills, previewed and cancelled catalog changes, initialized a demo catalog and
closed/reopened the panel. Real Quickshell process tests passed malformed-stream
EOF handling and unexpected helper exit followed by a fresh backend request.
This covers the native panel and process integration. It does not establish a
complete Omarchy/Hyprland desktop acceptance run or full agent-client parity.

## Environment and boundaries

- Omarchy Quattro source: `79174f40fe7e78a8195bde0bed1f21c549d0f499`, unchanged.
- Plugin: `df5d93b` plus the namespace/transport/lint correction recorded with
  this report. Manifest ID remains `firstpick.skill-manager`.
- Existing Arch acceptance guest: kernel 7.3.6, Quickshell 0.3.2, Qt 6.12.1.
- Separate labwc headless compositor using wlroots headless outputs and the
  Pixman renderer, 1280 × 720, separate runtime directory and isolated home.
- The existing KDE acceptance session, catalog and Matt Pocock corpus were not
  used or changed by these tests. No host desktop window was opened.

Hyprland could not acquire a usable allocator in this software-rendered guest.
The real Omarchy host was therefore tested on labwc, which supports the panel's
native layer-shell protocol. Hyprland shortcuts/session integration, unrelated
Omarchy services and a complete Omarchy distribution installation remain
unverified. Missing Hyprland, power and audio services emit expected host
warnings in this isolated session. Arch's Quickshell package also reports that
it was built against Qt 6.12.0 while the guest has 6.12.1; the exercised processes
completed without a crash. These conditions are not plugin compatibility claims.

## Executed checks

| Check | Result |
| --- | --- |
| Native `omarchy-plugin-validate` | Passed against the source tree. |
| Full wrapper/shared QML lint with actual Omarchy imports | Passed; verified dynamic metadata warnings are reported separately. |
| Real shell registry/IPC | Reported SyncAgentSkills under the unchanged third-party plugin ID; enable and summon succeeded. |
| Native scan | Five sample skills; idle, no error, read-only first inventory. |
| Keyboard interaction | Search filtered to `debugging`; Shift+Tab and Space opened the initialization preview. |
| Initialization preview/cancel | One catalog change; cancellation cleared the preview and reported no applied changes. |
| Initialization apply | Demo catalog initialized through the actual retained approval token. |
| Multi-source registration preview/cancel | Five selected sources, catalog-only preview, then cancellation; no library entries created. |
| Panel close/reopen | Fresh backend PID, five sample skills, no error. |
| Screen metadata | Native `captureGeometry` returned `HEADLESS-1` and the actual panel/screen dimensions. |
| Malformed helper response | Real Quickshell closed stdin, kept busy and rejected new apply/reset attempts until exit; the helper confirmed EOF. |
| Post-fault restart | The renamed real backend handled a new request and returned five skills. |
| Unexpected clean helper exit | Reported no confirmed response; a new real backend request succeeded. |

The native run reproduced a theme failure before the correction: unqualified
`Color` references yielded undefined colors and a white panel. Explicit
`Commons.Color` references restore the Omarchy palette. The corrected fresh shell
has no plugin color/type errors. Before/after screenshots retain that evidence.
The block-scoped JavaScript declaration now uses `const`; the screen-name lint
exception is restricted to the exact property and wrapper exercised at runtime.

## Retained evidence

Evidence is under `Development/Reviews/omarchy-skill-manager/publish/`:
`panel-initial.png`, `panel-fixed.png`, `keyboard.png`,
`native-setup-preview.png`, `native-link-preview.png`, `native-reopened.png`,
`native-smoke.json` and `transport.log`. The latter two record real host states,
helper PIDs and ordered fault/retry events. The registration screenshot is a
catalog-only preview despite its historical artifact filename.

The bounded launch, keyboard/IPC and transport harnesses are retained with the
local publication build artifacts. They run the actual upstream shell and plugin
files; only the malformed/early-exit helper programs are injected fault fixtures.
