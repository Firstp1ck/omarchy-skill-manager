# SyncAgentSkills

Previously Skill Manager. The desktop command and Arch package are now
`sync-agent-skills`. Existing catalogs, links and recovery data keep their
original locations. The Omarchy plugin ID remains `firstpick.skill-manager`
so installed plugins and the existing marketplace listing retain their identity.

Discover local Agent Skills, share unchanged originals across coding environments, and manage supported native settings from an Arch desktop window or Omarchy panel.

## Main Window

![SyncAgentSkills with sidebar navigation and a wide list of sample skills](preview.png)

Standalone desktop app with isolated sample skills. The Omarchy panel uses the same shared views.

## What you can do

- Find skills in standard locations, installed Pi packages, enabled local Codex plugins, or another local folder.
- Discover environment-specific locations for Pi, OMP, Codex, Claude Code, Gemini CLI, Cursor, OpenCode, Antigravity and supported T3 provider roots.
- Register one original, then link it to one or several selected local environments without copying its contents.
- Keep original names, instructions, scripts, references, and permissions unchanged.
- Review potential compatibility problems before confirming links.
- Set supported native On, Off or Inherit intent for selected skills and environments, with exact batch previews.
- Review and save a supported Pi/OMP whole runtime profile, with shared-consumer checks and explicit recovery.
- Maintain a user-wide or project catalog, detach selected bindings, recheck links and retire catalog records without deleting originals.
- Inspect interrupted operations, explicitly preserve conflicting external edits and prepare a guarded downgrade to saved v1 state.

SyncAgentSkills is GUI-only. Native controls depend on the installed client version, scope and policy. Shared roots and account-only surfaces can prevent independent controls; a batch containing an unsupported cell refuses before writes. Full parity across every app and account is not established.

## Before you link

**Links use live originals.** Later edits at a source become visible through its links without another approval. Editing through a link edits the original too. Keep that source available and review updates there. Removing or moving it can break its links.

A shared format is not a guarantee of equivalent behavior. Skills can reference harness-specific tools, metadata, runtimes, services, or credentials. The app warns about potential issues; it does not translate instructions, rewrite frontmatter, install integrations, or claim verified compatibility.

The app runs unsandboxed with your user permissions. It does not execute skill scripts, install packages, elevate privileges or change project trust. Explicit native version inspection runs a supported installed client with `--version` in an isolated temporary home; scans and ordinary previews do not execute clients. Shared discovery roots may expose a skill to tools you did not explicitly select.

## Requirements

The ordinary desktop window uses Python 3.11+, PyYAML 6, PySide6 6.8+ and Qt Quick Controls. On Arch, the desktop package declares `python`, `python-yaml`, `pyside6`, `qt6-declarative`, `qt6-svg` and `qt6-wayland`. Omarchy and layer-shell are not required for this window. Installation and app workflows have been verified in an Arch/KDE Plasma Wayland VM. GNOME and native Xorg checks remain pending; see the repository acceptance report at `docs/arch-kde-acceptance.md` for tested client behavior and limits.

The Omarchy panel requires:

- Omarchy Quattro with its Quickshell plugin host.
- Python 3.11+ at `/usr/bin/python3`.
- PyYAML 6, provided by Arch's `python-yaml` package.

If missing, install the dependency yourself:

```bash
omarchy pkg add python-yaml
```

The plugin never runs this setup automatically.

Optional Pi/OMP saved-profile integration also needs Node, a supported existing setup-skills installation and `@firstpick/pi-utils` 0.3.3. These are separate from the desktop GUI dependencies. The manager qualifies the installed configuration and reports missing prerequisites; it does not install or activate them.

## Install and open

For the ordinary Arch desktop app, build the local [Arch package](packaging/arch/README.md) and open **SyncAgentSkills** from the application menu or run `sync-agent-skills`. The launcher opens the GUI and accepts `--demo` for temporary sample skills. It provides no skill-management commands.

From a checkout with the dependencies available, `python3 bin/sync-agent-skills` opens the same window. A Python environment can install the optional GUI extra with `python3 -m pip install '.[gui]'`; use a virtual environment, not the system Python environment.

For the Omarchy panel, install from the public source repository. The existing
marketplace listing is being prepared for the repository rename and a new
exact-commit review; its older snapshot does not verify this candidate:

```bash
omarchy plugin add https://github.com/Firstp1ck/sync-agent-skills.git --enable
```

Open the GUI through Omarchy's plugin host:

```bash
omarchy-shell shell summon firstpick.skill-manager '{}'
```

No Setup menu entry is needed. The app uses standard harness paths and does not assume that a `.dotfiles` directory exists.

## Link your first skill

1. Review **Preview initialization…** for a new catalog, or **Preview migration…** for existing v1 state. Scanning works before either approval and changes nothing.
2. Browse **All skills**. Search accepts skill names, descriptions, tool labels such as `codex`, and source paths. Use **Scope & sources** to select a project or scan a collection folder.
3. Select skill rows and choose **Link selected…**, or use **Add to catalog…** to retain sources without deploying them.
4. Choose the local environments, then **Review changes**.
5. Check each link's destination, original target and compatibility warnings. Choose **Apply changes** or **Cancel**.
6. Start fresh coding-tool sessions and verify their skill lists.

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

Select entries in **Library** to reveal **Recheck links…**, **Unlink…**, **Forget…**, **Link to environments…** and **Native activation…**. Unlink detaches selected bindings and keeps the source record; a shared physical link remains while another binding needs it. Forget requires owned links and native restrictions to be released first. Source content edits already propagate through links; rechecking previews validation updates and eligible repairs. **Rescan** only refreshes the list.

Standalone Markdown is exposed using a small directory containing symlinks only, including `SKILL.md` pointing to the unchanged original file. No alias definition or rewritten skill body is generated.

### Configure supported native intent

In **Library**, select one or several sources and choose **Native activation…**. Choose On, Off or Inherit and the selected environments. **All configured local** captures the current local set. **Only selected · others off** requests On for the chosen environments and Off for every other configured local cell; one unsupported cell blocks that entire request.

On can add links and release this manager's owned exclusions. Off retains originals and links while configuring supported native exclusions. Inherit releases this scope's owned settings and bindings; external restrictions remain. Project operations never edit user-scope settings. Pi project filters cannot disable inherited user skills, and link repair cannot create a path that bypasses saved native Off.

The preview separates saved intent, native configuration, link exposure and runtime verification. **Inspect native versions…** is a separate explicit action where installed-package evidence is insufficient. A saved setting or observed version does not establish live adoption: use a fresh session or the client's documented reload, then verify actual loading and invocation. Cursor, consumer/account apps, unresolved T3 profiles and unsupported client versions remain capability-gated.

### Edit a whole saved runtime profile

Open **Recovery & legacy > Edit saved runtime profile…**, choose the installed context and shared consumers, then **Inspect saved profile**. This separate editor uses the existing setup-skills and pi-utils installation for supported default Pi/OMP terminal launches. It changes a whole global or exact provider/model selection: inherit the whole profile, select none, or save an explicit name list. It does not change links or provide per-name inheritance.

Review current and proposed selections, model overrides, unavailable saved names and cross-project impact. Unavailable names are preserved unless you separately confirm their removal. Confirm the complete replacement and shared impact, then review and approve the exact preview. Saving reports refresh pending; current sessions, branch pins and adoption remain unknown.

Missing prerequisites and unresolved native policy block saves. Nonempty Pi ignore files, unqualified WebUI/T3 consumers and new OMP names without native catalog readback remain unsupported. The manager never installs or activates the required extensions. Interrupted profile writes use **Review runtime recovery…**, which requires an explicit field choice, any retained preservation choices, and a fresh approval.

### Recover without overwriting external edits

Open **Recovery & legacy** when startup reports a pending operation. Strict recovery restores only unchanged recorded paths. **Review recovery conflicts…** requires an explicit preservation choice for every conflicting path and a new approved preview. Original recovery evidence remains in private state. **Prepare downgrade to 0.5.3…** is available only when the retained v1 state and resources can be restored safely; it does not install an older application.

## Existing copies

Entries created by older versions appear as **legacy copies**. They are not automatically converted or overwritten. Select them and choose **Legacy cleanup…** to review deletion of unchanged managed copies, then link their original source. Modified copies are protected. Unowned existing entries are never adopted for deletion.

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
