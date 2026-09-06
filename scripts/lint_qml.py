#!/usr/bin/env python3
"""Lint QML, reporting only verified Omarchy dynamic-token metadata gaps separately."""
from pathlib import Path
import json
import os
import re
import shutil
import subprocess
import tempfile


def known_metadata_warning(root: Path, warning: str) -> bool:
    if any(message in warning for message in (
        "Type PanelWindow is not creatable.",
        "Type QProcess::ExitStatus of parameter exitStatus in signal called exited was not found",
    )):
        return True
    match = re.match(r'Warning: (.+\.qml):(\d+):\d+: Member "(\w+)" not found on type "QObject"', warning)
    if not match:
        return False
    # These exact properties exist in the installed Color.qml / Style.qml.
    # The linter sees their nested QtObjects without the runtime property metadata.
    token = {"family": "Style.font.family", "body": "Style.font.body",
             "bodySmall": "Style.font.bodySmall", "caption": "Style.font.caption",
             "scrim": "Color.menu.scrim", "border": "Color.popups.border"}.get(match[3])
    if not token:
        return False
    path = (root / match[1]).resolve()
    if not path.is_relative_to(root.resolve()):
        return False
    try:
        source_line = path.read_text().splitlines()[int(match[2]) - 1]
    except (OSError, IndexError):
        return False
    return re.search(r'\b' + re.escape(token) + r'\b', source_line) is not None


def main():
    root = Path(__file__).resolve().parents[1]
    shell = Path(os.environ.get("OMARCHY_PATH", "/usr/share/omarchy")) / "shell"
    binary = shutil.which("qmllint") or "/usr/lib/qt6/bin/qmllint"
    if not shell.is_dir() or not Path(binary).is_file():
        print(json.dumps({"status": "UNAVAILABLE", "reason": "Omarchy shell imports and qmllint are required"}))
        return 2
    with tempfile.TemporaryDirectory(prefix="skill-manager-qml-imports-") as directory:
        imports = Path(directory)
        (imports / "qs").symlink_to(shell, target_is_directory=True)
        files = ["SkillManager.qml", *[str(p.relative_to(root)) for p in sorted((root / "ui").glob("*.qml"))]]
        result = subprocess.run([binary, "-I", str(imports), *files], cwd=root, capture_output=True, text=True, timeout=60)
    warnings = [line for line in (result.stdout + result.stderr).splitlines() if line.startswith(("Warning:", "Error:"))]
    unexpected = [line for line in warnings if not known_metadata_warning(root, line)]
    passed = result.returncode == 0 and not unexpected
    print(json.dumps({"status": "PASS" if passed else "FAIL", "exitCode": result.returncode,
                      "knownMetadataWarnings": [line for line in warnings if line not in unexpected],
                      "unexpected": unexpected}, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
