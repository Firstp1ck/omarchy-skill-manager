# Inventory performance

Inventory matches discovered definitions to retained catalog sources using canonical-path indexes. Resolving each discovered path for every source made a 1,000-skill scan take about 13 seconds on the development host. The indexes preserve the first legacy match and every matching v2 discovery row while resolving each discovery path once per identity kind.

The December 5, 2026 measurement used 1,000 independent Pi directory skills, each with a definition and a supporting resource. The same isolated NVMe fixture, Python process setup and host resource limits were used before and after the change. These are first-call and repeated-call measurements; the operating-system cache was not flushed.

| Inventory state | Before, first / repeat | After, first / repeat |
| --- | --- | --- |
| No catalog | 13.063 / 12.877 s | 0.502 / 0.491 s |
| Registered v2 catalog | 12.757 / 12.734 s | 0.614 / 0.628 s |

Registration preview stayed about one second and apply about 0.2 seconds. The change affects inventory matching; source validation, resource fingerprints and transaction guards remain in place. Both new regression checks fail on the preceding code and verify source IDs, inventory membership, read-only behavior and a linear bound on path-resolution work. Existing link, migration and standalone-source checks remain required.

The local regression target for this fixture is two seconds per inventory call. This is not evidence for a cold filesystem cache, large resource trees, the installed guest package or runtime client adoption. Repeat the measurement on the final Arch/KDE candidate and record those results separately.

Retained execution evidence is under `/mnt/SSD_NVME_4TB/Development/Reviews/omarchy-skill-manager/performance-20261205/`: `inventory_probe.py`, `before-nvme.json` and `after-nvme.json`. The baseline imports an isolated copy of revision `7cba61b`; the comparison imports that revision with the inventory indexes. Run the probe through the host build launcher so its temporary fixture remains within the host's resource budget and NVMe scratch directory. No cache flush or host configuration change is needed.
