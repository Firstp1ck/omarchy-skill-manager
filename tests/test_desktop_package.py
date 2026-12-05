"""Verify the installed GUI resource layout without requiring Qt in core installs."""
from __future__ import annotations

import configparser
import importlib.util
import email
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
import zipfile
from unittest.mock import patch

from omarchy_skills.common import Context

ROOT = Path(__file__).resolve().parents[1]


class DesktopPackageTests(unittest.TestCase):
    def test_only_desktop_gui_entrypoint_and_optional_qt(self):
        project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
        self.assertEqual(project["name"], "sync-agent-skills")
        self.assertEqual(project["version"], "0.5.3")
        self.assertEqual(project["urls"]["Repository"], "https://github.com/Firstp1ck/sync-agent-skills")
        self.assertFalse(project.get("scripts"))
        self.assertEqual(project["gui-scripts"], {"sync-agent-skills": "omarchy_skills.desktop:main"})
        self.assertFalse(any("pyside" in dependency.lower() for dependency in project["dependencies"]))
        self.assertIn("PySide6>=6.8,<7", project["optional-dependencies"]["gui"])
        probe = '''import sys
class NoQt:
 def find_spec(self, fullname, path=None, target=None):
  if fullname.startswith('PySide6'): raise AssertionError('Qt imported by backend')
sys.meta_path.insert(0, NoQt())
from omarchy_skills import common, gui, manager, paths, policy, skills, storage, desktop
assert desktop.qml_directory().is_dir()
'''
        subprocess.run([sys.executable, "-c", probe], cwd=ROOT, check=True, capture_output=True, timeout=10)

    def test_source_launcher_help_and_private_helper_identity(self):
        result = subprocess.run([str(ROOT / "bin/sync-agent-skills"), "--help"],
                                cwd=ROOT, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("SyncAgentSkills desktop window", result.stdout)
        self.assertIn("--demo", result.stdout)
        self.assertFalse((ROOT / "bin/skill-manager").exists())
        self.assertFalse((ROOT / "bin/skill-manager-backend").exists())
        self.assertIn('bin/sync-agent-skills-backend', (ROOT / "SkillManager.qml").read_text())
        manifest = json.loads((ROOT / "manifest.json").read_text())
        self.assertEqual(manifest["name"], "SyncAgentSkills")
        self.assertEqual(manifest["id"], "firstpick.skill-manager")
        self.assertEqual(manifest["entryPoints"], {"panel": "SkillManager.qml"})

    def test_existing_state_locations_with_default_and_custom_xdg_data(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory).resolve()
            project = home / "project"
            project.mkdir()
            with patch.dict(os.environ, {"HOME": str(home)}, clear=True):
                self.assertEqual(Context.current().state, home / ".local/share/omarchy-skill-manager")
                self.assertEqual(Context.current(str(project)).state, project / ".omarchy-skills")
                custom_data = home / "custom-data"
                os.environ["XDG_DATA_HOME"] = str(custom_data)
                self.assertEqual(Context.current().state, custom_data / "omarchy-skill-manager")
                self.assertEqual(Context.current(str(project)).state, project / ".omarchy-skills")
            self.assertFalse((home / ".local").exists())
            self.assertFalse(custom_data.exists())

    def test_arch_recipe_replaces_only_previous_local_packages(self):
        probe = subprocess.run(["bash", "-c", 'source packaging/arch/PKGBUILD; printf "%s\\n" "$pkgname" "$url" "${source[@]}" "${provides[*]}" "${conflicts[*]}"'],
                               cwd=ROOT, capture_output=True, text=True, check=True, timeout=10)
        self.assertEqual(probe.stdout.splitlines(), ["sync-agent-skills", "https://github.com/Firstp1ck/sync-agent-skills",
            "sync-agent-skills-0.5.3.tar.gz", "skill-manager omarchy-skill-manager", "skill-manager omarchy-skill-manager"])

    def test_shared_qml_has_no_shell_dependencies(self):
        for path in (ROOT / "omarchy_skills/qml").glob("*.qml"):
            with self.subTest(file=path.name):
                self.assertNotIn("import qs.", path.read_text())
                self.assertNotIn("import Quickshell", path.read_text())
        wrapper = (ROOT / "SkillManager.qml").read_text()
        self.assertIn('import "omarchy_skills/qml" as UI', wrapper)
        self.assertIn("UI.SkillContent", wrapper)
        for method in ("open", "close", "toggle", "captureState", "captureGeometry", "sampleView"):
            self.assertIn("function " + method + "(", wrapper)

    @unittest.skipUnless(importlib.util.find_spec("build"), "python-build is required for wheel verification")
    def test_built_wheel_contains_complete_qml_desktop_assets_and_gui_entrypoint(self):
        with tempfile.TemporaryDirectory(prefix="skill-manager-wheel-test-") as directory:
            source = Path(directory) / "source"
            source.mkdir()
            for name in ("omarchy_skills", "packaging"):
                shutil.copytree(ROOT / name, source / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            for name in ("pyproject.toml", "README.md", "LICENSE"):
                shutil.copy2(ROOT / name, source / name)
            output = Path(directory) / "wheels"
            build = subprocess.run([sys.executable, "-m", "build", "--wheel", "--no-isolation", "--outdir", str(output)],
                                   cwd=source, capture_output=True, text=True, timeout=60)
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            wheel, = output.glob("*.whl")
            self.assertEqual(wheel.name, "sync_agent_skills-0.5.3-py3-none-any.whl")
            with zipfile.ZipFile(wheel) as archive:
                names = archive.namelist()
                for resource in (ROOT / "omarchy_skills/qml").iterdir():
                    self.assertIn("omarchy_skills/qml/" + resource.name, names)
                    self.assertEqual(archive.read("omarchy_skills/qml/" + resource.name), resource.read_bytes())
                self.assertTrue(any(name.endswith("/share/applications/sync-agent-skills.desktop") for name in names))
                self.assertTrue(any(name.endswith("/share/icons/hicolor/scalable/apps/sync-agent-skills.svg") for name in names))
                self.assertFalse(any(name.endswith(("/skill-manager.desktop", "/skill-manager.svg")) for name in names))
                metadata = email.message_from_bytes(archive.read("sync_agent_skills-0.5.3.dist-info/METADATA"))
                self.assertEqual(metadata["Name"], "sync-agent-skills")
                self.assertEqual(metadata["Version"], "0.5.3")
                entries = next(name for name in names if name.endswith(".dist-info/entry_points.txt"))
                config = configparser.ConfigParser()
                config.read_string(archive.read(entries).decode())
                self.assertEqual(dict(config["gui_scripts"]), {"sync-agent-skills": "omarchy_skills.desktop:main"})
                self.assertNotIn("console_scripts", config)


if __name__ == "__main__":
    unittest.main()
