from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import shutil
import tarfile
import tempfile
import tomllib
import unittest

from omarchy_skills import __version__

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("release_checker", ROOT / "scripts/release.py")
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)


class ReleaseTests(unittest.TestCase):
    def test_source_contract(self):
        result = release.check(ROOT)
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["version"], __version__)

    def test_machine_local_evidence_not_exported(self):
        names = [p.relative_to(ROOT).as_posix() for p in release.public_files(ROOT)]
        self.assertFalse(any(name.startswith(("plans/", "reports/", "artifacts/", "dist/")) for name in names))
        self.assertFalse(any("__pycache__" in name or name.endswith(".pyc") for name in names))
        self.assertIn("manifest.json", names)
        self.assertIn("preview.png", names)

    def test_reproducible_archive_and_refuse_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            first = release.build(ROOT, Path(temp) / "first")
            second = release.build(ROOT, Path(temp) / "second")
            self.assertEqual(first["sha256"], second["sha256"])
            self.assertEqual(Path(first["archive"]).name, "sync-agent-skills-0.5.3.tar.gz")
            stage = Path(first["sourceFolder"])
            self.assertEqual(stage.name, "sync-agent-skills-0.5.3")
            self.assertEqual(release.check(stage)["errors"], [])
            with tarfile.open(first["archive"]) as archive:
                for member in archive.getmembers():
                    self.assertEqual(Path(member.name).parts[0], "sync-agent-skills-0.5.3")
                    self.assertFalse(member.issym() or member.islnk())
                    self.assertFalse(member.name.startswith("/"))
                    self.assertNotIn("..", Path(member.name).parts)
            with self.assertRaises(ValueError):
                release.build(ROOT, Path(temp) / "first")

    def test_symlink_directory_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "ui").symlink_to(ROOT / "ui", target_is_directory=True)
            with self.assertRaises(ValueError):
                release.public_files(root)

    def test_version_mismatch_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for path in release.public_files(ROOT):
                destination = root / path.relative_to(ROOT)
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, destination)
            manifest = json.loads((root / "manifest.json").read_text())
            manifest["version"] = "9.9.9"
            (root / "manifest.json").write_text(json.dumps(manifest))
            self.assertIn("Manifest, package and backend versions differ", release.check(root)["errors"])

    def test_gui_only_has_no_public_cli(self):
        for name in release.FORBIDDEN_CLI:
            self.assertFalse((ROOT / name).exists(), name)
        project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
        self.assertFalse(project.get("scripts"))
        self.assertEqual(project.get("gui-scripts"), {"sync-agent-skills": "omarchy_skills.desktop:main"})
        self.assertTrue((ROOT / "bin/sync-agent-skills-backend").is_file())

    def test_reintroduced_cli_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for path in release.public_files(ROOT):
                destination = root / path.relative_to(ROOT)
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, destination)
            forbidden = root / "omarchy_skills/cli.py"
            forbidden.write_text("# Removed entrypoint must not ship.\n")
            self.assertIn("GUI-only release contains a removed CLI file: omarchy_skills/cli.py", release.check(root)["errors"])

    def test_unapproved_entrypoints_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for path in release.public_files(ROOT):
                destination = root / path.relative_to(ROOT)
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, destination)
            project = root / "pyproject.toml"
            project.write_text(project.read_text() + '\n[project.scripts]\nmanage-skills = "omarchy_skills.gui:main"\n')
            self.assertIn("GUI-only distribution must not publish Python console entrypoints", release.check(root)["errors"])
            project.write_text(project.read_text().replace('sync-agent-skills = "omarchy_skills.desktop:main"',
                                                          'sync-agent-skills = "omarchy_skills.gui:main"'))
            self.assertIn("Only the sync-agent-skills desktop GUI entrypoint is allowed", release.check(root)["errors"])

    def test_broken_public_identities_and_duplicate_assets_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for path in release.public_files(ROOT):
                destination = root / path.relative_to(ROOT)
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, destination)
            manifest_file = root / "manifest.json"
            manifest = json.loads(manifest_file.read_text())
            for field, wrong, expected in (
                ("id", "firstpick.sync-agent-skills", "Unexpected plugin schema or identity"),
                ("name", "Skill Manager", "Unexpected public application or distribution name"),
                ("entryPoints", {"panel": "SyncAgentSkills.qml"}, "The manifest must declare the tested native panel"),
            ):
                with self.subTest(field=field):
                    manifest_file.write_text(json.dumps({**manifest, field: wrong}))
                    self.assertIn(expected, release.check(root)["errors"])
            manifest_file.write_text(json.dumps(manifest))
            project = root / "pyproject.toml"
            original = project.read_text()
            project.write_text(original.replace('name = "sync-agent-skills"', 'name = "omarchy-skill-manager"'))
            self.assertIn("Unexpected public application or distribution name", release.check(root)["errors"])
            project.write_text(original)
            desktop = root / "packaging/sync-agent-skills.desktop"
            desktop.write_text(desktop.read_text().replace("Exec=sync-agent-skills", "Exec=skill-manager"))
            self.assertIn("Desktop application identity is inconsistent", release.check(root)["errors"])
            (root / "bin/skill-manager").write_text("# duplicate legacy launcher\n")
            self.assertIn("Release contains a duplicate legacy asset: bin/skill-manager", release.check(root)["errors"])

    def test_existing_listing_update_is_unapproved_draft(self):
        text = (ROOT / "marketplace/submission.md").read_text()
        self.assertEqual(text.count("- [ ]"), 1)
        self.assertNotIn("- [x]", text)
        headings = [line for line in text.splitlines() if line.startswith("### ")]
        self.assertEqual(headings, ["### Verification action", "### Plugin ID", "### Repository URL",
                                   "### Target commit", "### Verification acknowledgment",
                                   "### Standard installation acknowledgment"])
        self.assertIn("\nVerify and publish a newer upstream commit\n", text)
        self.assertIn("\nfirstpick.skill-manager\n", text)
        self.assertIn("\nhttps://github.com/Firstp1ck/sync-agent-skills\n", text)
        self.assertIn("REPLACE_WITH_FULL_40_CHARACTER_PUBLIC_DEFAULT_BRANCH_HEAD_SHA", text)
        self.assertIn("- [ ] I understand that only the exact target commit can become a verified marketplace snapshot and that verification is not a security audit.", text)


if __name__ == "__main__":
    unittest.main()
