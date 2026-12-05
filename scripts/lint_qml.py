#!/usr/bin/env python3
"""Lint QML, reporting only verified Omarchy dynamic-token metadata gaps separately."""
from pathlib import Path
import argparse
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
    screen = re.match(r'Warning: (SkillManager\.qml):(\d+):\d+: Member "name" not found on type "QuickshellScreenInfo"', warning)
    if screen:
        # Quickshell 0.3.2 exports ShellScreen.name, and native captureGeometry
        # reads it successfully; qmllint loses this metadata through panel.screen.
        try:
            line = (root / screen[1]).read_text().splitlines()[int(screen[2]) - 1]
        except (OSError, IndexError):
            return False
        return 'screen: panel.screen ? panel.screen.name : ""' in line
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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-omarchy", action="store_true", help="fail when Omarchy wrapper imports are unavailable")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    shell = Path(os.environ.get("OMARCHY_PATH", "/usr/share/omarchy")) / "shell"
    binary = os.environ.get("QMLLINT") or ("/usr/lib/qt6/bin/qmllint" if Path("/usr/lib/qt6/bin/qmllint").is_file() else shutil.which("qmllint") or "")
    if not Path(binary).is_file():
        print(json.dumps({"status": "UNAVAILABLE", "reason": "qmllint is required"}))
        return 2
    shared = [str(p.relative_to(root)) for p in sorted((root / "omarchy_skills/qml").glob("*.qml"))]
    for name in shared:
        if re.search(r"^import (?:Quickshell|qs\.)", (root / name).read_text(), re.MULTILINE):
            print(json.dumps({"status": "FAIL", "reason": "Shared QML imports an Omarchy dependency", "file": name}))
            return 1
    results = [subprocess.run([binary, *shared], cwd=root, capture_output=True, text=True, timeout=60)]
    wrapper = "UNAVAILABLE: Omarchy shell imports are absent"
    if shell.is_dir():
        with tempfile.TemporaryDirectory(prefix="skill-manager-qml-imports-") as directory:
            imports = Path(directory)
            (imports / "qs").symlink_to(shell, target_is_directory=True)
            files = ["SkillManager.qml", "ui/Backend.qml"]
            results.append(subprocess.run([binary, "-I", str(imports), *files], cwd=root, capture_output=True, text=True, timeout=60))
            wrapper = "CHECKED"
    output = "\n".join(result.stdout + result.stderr for result in results)
    warnings = [line for line in output.splitlines() if line.startswith(("Warning:", "Error:"))]
    unexpected = [line for line in warnings if not known_metadata_warning(root, line)]
    passed = all(result.returncode == 0 for result in results) and not unexpected
    missing_wrapper = args.require_omarchy and not shell.is_dir()
    status = "INCOMPLETE" if passed and missing_wrapper else "PASS" if passed else "FAIL"
    print(json.dumps({"status": status, "exitCodes": [result.returncode for result in results], "omarchyWrapper": wrapper,
                      "knownMetadataWarnings": [line for line in warnings if line not in unexpected],
                      "unexpected": unexpected, "diagnostics": output if not passed else ""}, indent=2))
    return (2 if missing_wrapper else 0) if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
