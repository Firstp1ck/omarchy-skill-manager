# Local Arch desktop package

This recipe builds a GUI-only package from a reviewed local source bundle. It does not download source or install Omarchy. The package declares Python 3.11+, `python-yaml`, `pyside6`, `qt6-declarative`, `qt6-svg` and `qt6-wayland`; build dependencies are `python-build`, `python-installer`, `python-setuptools` and `python-wheel`.

Optional Pi/OMP saved-profile integration requires Node and an independently qualified existing `@firstpick/pi-utils` 0.3.3 installation. Node is an optional package dependency; the manager does not install npm packages or activate extensions. The relevant setup-skills version, default launch configuration, policy store and consumer scope still require qualification before any profile save.

1. Run the repository tests and `python3 scripts/release.py` on the intended source tree.
2. Run `python3 scripts/release.py --build --output /absolute/path/to/package-build`. Choose a new output directory.
3. Copy `packaging/arch/PKGBUILD` beside the generated `sync-agent-skills-0.5.3.tar.gz` and its `.sha256` file.
4. In that directory, run `sha256sum --check sync-agent-skills-0.5.3.tar.gz.sha256`, then `makepkg --syncdeps --cleanbuild`. With `base-devel` already installed, `--syncdeps` asks Pacman to install missing runtime, build and test dependencies. It does not install optional dependencies. This builds and tests the application package without installing it.
5. Review and install the resulting package yourself, then open **SyncAgentSkills** from the application menu or run `sync-agent-skills`.

The recipe uses `SKIP` for makepkg's checksum field because the archive is generated locally from the reviewed tree. Verify the source builder's checksum before building. A published package must replace this with the exact reviewed release SHA-256; this recipe is not a published repository package. Checks use a private temporary directory beneath the build tree because the runtime helper refuses shared writable ancestors such as `/tmp`.

`sync-agent-skills --demo` uses temporary sample skills and storage. The ordinary window does not use layer-shell. Before the rename, package installation and app workflows passed in an Arch/KDE Plasma Wayland VM. GNOME and native Xorg remain unverified; building the package and offscreen rendering do not establish those integrations. The repository acceptance report is `docs/arch-kde-acceptance.md`.

The [Omarchy source plugin](../../README.md) remains a separate installation option. Both hosts share the same QML presentation and private backend. Existing state locations remain unchanged: `$XDG_DATA_HOME/omarchy-skill-manager` (default `~/.local/share/omarchy-skill-manager`) and project `.omarchy-skills`. The package replaces the prior local `skill-manager` and `omarchy-skill-manager` packages. It does not conflict with the separate `skills-manager` app.
