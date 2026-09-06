### Repository URL

https://github.com/Firstp1ck/omarchy-skill-manager

### Category

Developer Tools

### Tags

ai, quickshell, system

### Suggest a missing tag

_No response_

### Maintainer notes

Draft only; not approved for submission. Intended title: `[Plugin]: Skill Manager`.

GUI-only Omarchy Quattro application for discovering and linking unchanged local skills across Pi, OpenCode, Claude Code, Cursor, and Codex CLI. The native layout follows Omarchy Keybindings, with sidebar navigation and focused sharing/workspace views. Requires system Python 3.11+ and PyYAML 6 via `python-yaml`. There are no install/uninstall hooks, automatic package installation, network services, or privilege escalation. The Python child is a private GUI helper, not a public CLI. It uses stdio; modifications require an exact preview and a separate one-use confirmation. New sharing creates symlinks to unchanged originals, preserving names and warning about compatibility and live source updates. No content copies or alias rewriting are performed. Existing copies remain explicit legacy entries. Removing the plugin leaves originals, managed links, private catalog/adapters, and separately added menu entries intact.

Cursor disabling is excluded. Proprietary skill APIs and native policy/version precedence are not universally verified. Screenshots are actual captures with isolated sample data. Development's independent worker/reviewer gates were waived by the owner; local verification is not a marketplace security scan.

Local preparation on 2026-09-06 passed 171 automated tests, source-release checks, Omarchy manifest validation, and QML lint with documented host-metadata warnings. The current marketplace registry contains neither this ID nor the intended repository, including retired-ID records; recheck before submitting. The public GitHub repository has been created with private vulnerability reporting enabled. Check hosted CI and record the final immutable commit before submission. The owner has confirmed source and preview-asset permissions; the final issue still requires confirmation of every checklist statement and explicit submission approval. Submission then triggers the marketplace scan and maintainer approval process.

### Submission checklist

- [ ] The repository is public and contains installation and removal instructions.
- [ ] I have documented the plugin license and any external dependencies.
- [ ] I confirm that I own or have permission to submit this plugin and its preview assets.
- [ ] The plugin does not overwrite user configuration without explicit consent.
- [ ] I understand that approval is for listing and is not a security review.
