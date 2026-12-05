# Skill Manager

Link your unchanged local skills across Pi, OpenCode, Claude Code, Cursor, and Codex CLI from a desktop window on Arch Linux or an Omarchy panel.

## Main Window

![Skill Manager with sidebar navigation and a wide list of sample skills](preview.png)

Actual 0.5.3 Quickshell UI with isolated sample skills, styled to match Omarchy Keybindings.

## What you can do

- Find skills in standard locations, installed Pi packages, enabled local Codex plugins, or another local folder.
- Link selected skills to any of the five coding tools without copying their contents.
- Keep original names, instructions, scripts, references, and permissions unchanged.
- Review potential compatibility problems before confirming links.
- Maintain a user-wide or project catalog, recheck sources, and unlink managed entries without deleting originals.

Skill Manager is GUI-only. Cursor disabling remains excluded; linking, not enforcing isolation, is the main purpose.

## Before you link

**Links use live originals.** Later edits at a source become visible through its links without another approval. Editing through a link edits the original too. Keep that source available and review updates there. Removing or moving it can break its links.

A shared format is not a guarantee of equivalent behavior. Skills can reference harness-specific tools, metadata, runtimes, services, or credentials. The app warns about potential issues; it does not translate instructions, rewrite frontmatter, install integrations, or claim verified compatibility.

The plugin runs unsandboxed with your user permissions. It does not execute skill scripts, contact a server, install packages, elevate privileges, or change project trust. Shared discovery roots may expose a skill to tools you did not explicitly select.

## Requirements

The ordinary desktop window uses Python 3.11+, PyYAML 6, PySide6 6.8+ and Qt Quick Controls. On Arch, the desktop package declares `python`, `python-yaml`, `pyside6`, `qt6-declarative`, `qt6-svg` and `qt6-wayland`. Omarchy and layer-shell are not required for this window. Real X11 and Wayland desktop acceptance checks are still pending; offscreen rendering and sample workflows have been verified.

The Omarchy panel requires:

- Omarchy Quattro with its Quickshell plugin host.
- Python 3.11+ at `/usr/bin/python3`.
- PyYAML 6, provided by Arch's `python-yaml` package.

If missing, install the dependency yourself:

```bash
omarchy pkg add python-yaml
```

The plugin never runs this setup automatically.

## Install and open

For the ordinary Arch desktop app, build the local [Arch package](packaging/arch/README.md) and open **Skill Manager** from the application menu or run `skill-manager`. The launcher opens the GUI and accepts `--demo` for temporary sample skills. It provides no skill-management commands.

From a checkout with the dependencies available, `python3 bin/skill-manager` opens the same window. A Python environment can install the optional GUI extra with `python3 -m pip install '.[gui]'`; use a virtual environment, not the system Python environment.

For the Omarchy panel, install from the public source repository. Marketplace listing approval is pending:

```bash
omarchy plugin add https://github.com/Firstp1ck/omarchy-skill-manager.git --enable
```

Open the GUI through Omarchy's plugin host:

```bash
omarchy-shell shell summon firstpick.skill-manager '{}'
```

No Setup menu entry is needed. The app uses standard harness paths and does not assume that a `.dotfiles` directory exists.

## Link your first skill

1. Browse **All skills**. Search accepts skill names, descriptions, tool labels such as `codex`, and source paths. Use **Scope & sources** to select a project or scan a collection folder.
2. Select skill rows and choose **Link selected…**.
3. Choose the coding tools, then **Review changes**.
4. Check each link's destination, original target, and compatibility warnings. Choose **Apply changes** or **Cancel**.
5. Start fresh coding-tool sessions and verify their skill lists.

Use **Link from path…** for one original skill folder or Markdown file. To browse a collection, enter its folder in **Scope & sources** and choose **Use scope and scan**; scanning does not create links. Use **+ New skill** to create a new original template. **Details…**, or Enter on a focused row, shows full descriptions and warnings.

**Select results** selects valid search results only. Changing the search clears selection. **Found for** labels identify discovery locations, not verified loading in those tools.

### Choose tools without changing the skill

![Focused linking view with five target tools and an unchanged-source warning](images/share-targets.png)

Names are never rewritten. Safe non-standard names such as `Spreadsheets` remain selectable with compatibility warnings. Unsafe or path-like names are rejected. If different sources declare the same skill name, choose one; the app will not invent an alias or choose a winner silently.

### Review exact links and compatibility notes

![Preview showing symbolic-link destinations and their original source targets](images/share-preview.png)

A preview writes nothing. Confirmation applies that exact guarded plan. Symlinked configuration directories are preserved, and changed routes or conflicting entries are refused.

### Maintain links rather than copies

![Catalog view with managed source links and contextual recheck and unlink actions](images/library.png)

Select entries in **Library** to reveal **Recheck links…**, **Unlink…**, and **Link to tools…**. Source content edits already propagate through links; rechecking previews validation updates and repairs for missing managed links. **Rescan** only refreshes the list. The Library is a source catalog, not a list of enabled skills.

Standalone Markdown is exposed using a small directory containing symlinks only, including `SKILL.md` pointing to the unchanged original file. No alias definition or rewritten skill body is generated.

## Existing copies

Entries created by older versions appear as **legacy copies**. They are not automatically converted or overwritten. Select them and choose **Review removal…** to review deletion of unchanged managed copies, then link their original source. Modified copies are protected. Unowned existing entries are never adopted for deletion.

## Update or remove the app

```bash
omarchy plugin update firstpick.skill-manager
omarchy plugin remove firstpick.skill-manager
```

Review upstream changes before updating. Omarchy follows upstream HEAD, not an immutable marketplace-reviewed commit. If old QML components persist after an update, save your work and restart the shell or session.

Removing the app leaves originals, managed links, catalog/recovery data, and manually added menu entries. If you want to remove links, use **Library > Unlink…** before uninstalling. Do not delete catalog storage while standalone adapters or restore operations still depend on it. See [retained data and recovery](TECHNICAL.md#removal-and-retained-data).

## More information

- [GUI workflow, compatibility, and recovery](TECHNICAL.md)
- [Security boundaries](SECURITY.md)
- [Development and tests](DEVELOPMENT.md)
- [Release checklist](RELEASE.md)

## License

[MIT](LICENSE). Copyright 2026 Firstpick.
