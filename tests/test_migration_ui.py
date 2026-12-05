"""Real Bridge acceptance checks for the shared UI's explicit catalog protocol.

These tests intentionally require the v2 backend. They must fail on the old
backend rather than passing through a compatibility mode or UI fixture.
"""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from omarchy_skills.common import Context, SkillError
from omarchy_skills.gui import Bridge


class MigrationUIBridgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="skill-manager-migration-ui-")
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.ctx = Context(self.home, self.home / ".config", self.home / ".local/share")
        self.bridge = Bridge(self.ctx)
        self.addCleanup(self.bridge.close)

    def apply_preview(self, operation, **fields):
        result = self.bridge.handle({"action": "preview", "operation": operation, **fields})
        self.assertTrue(result["token"])
        return self.bridge.handle({"action": "apply", "token": result["token"]})

    def test_v1_listing_and_cancel_leave_catalog_bytes_until_explicit_migration(self):
        # Released v1's empty on-disk schema is an independent migration baseline.
        self.ctx.state.mkdir(parents=True, mode=0o700)
        path = self.ctx.state / "state.json"
        baseline = b'{"version":1,"skills":{},"policies":[]}\n'
        path.write_bytes(baseline)
        result = self.bridge.handle({"action": "list"})
        self.assertEqual(result["schemaVersion"], 1)
        self.assertTrue(result["migrationRequired"])
        self.assertTrue(result["readOnly"])
        self.assertEqual(path.read_bytes(), baseline)
        preview = self.bridge.handle({"action": "preview", "operation": "migrate"})
        self.assertEqual(path.read_bytes(), baseline)
        self.bridge.handle({"action": "cancel"})
        with self.assertRaises(SkillError):
            self.bridge.handle({"action": "apply", "token": preview["token"]})
        self.assertEqual(path.read_bytes(), baseline)
        self.apply_preview("migrate")
        self.assertEqual(json.loads(path.read_bytes())["version"], 2)
        result = self.bridge.handle({"action": "list"})
        self.assertFalse(result["migrationRequired"])
        self.assertFalse(result["readOnly"])

    def test_registration_duplicate_names_targeted_unlink_and_forget(self):
        self.assertTrue(self.bridge.handle({"action": "list"})["initializationRequired"])
        paths = []
        for number in (1, 2):
            source = self.home / f"original-{number}"
            source.mkdir()
            (source / "SKILL.md").write_text(f"---\nname: same-name\ndescription: Original {number}\n---\n\nIndependent instructions {number}.\n")
            paths.append(str(source / "SKILL.md"))
        with self.assertRaises(SkillError):
            self.bridge.handle({"action": "preview", "operation": "register", "paths": paths})
        self.assertFalse(self.ctx.state.exists())
        self.apply_preview("initialize")
        self.apply_preview("register", paths=paths)
        inventory = self.bridge.handle({"action": "list"})
        rows = inventory["library"]
        self.assertEqual(len(rows), 2)
        self.assertEqual({row["name"] for row in rows}, {"same-name"})
        self.assertEqual(len({row["source_id"] for row in rows}), 2)
        self.assertTrue(all(not row["bindings"] for row in rows))
        chosen = next(row for row in rows if row["source"] == paths[1])
        instance = {"instance_id": "codex", "client": "codex"}
        self.apply_preview("attach", sourceIds=[chosen["source_id"]], environmentIds=["codex"], instances=[instance])
        target = self.home / ".agents/skills/same-name"
        self.assertTrue(target.is_symlink())
        self.assertEqual((target / "SKILL.md").resolve(), Path(paths[1]))
        self.apply_preview("detach", sourceIds=[chosen["source_id"]], environmentIds=["codex"])
        self.assertFalse(target.is_symlink())
        inventory = self.bridge.handle({"action": "list"})
        self.assertEqual(len(inventory["library"]), 2)
        self.assertTrue(all(Path(path).is_file() for path in paths))
        self.apply_preview("forget", sourceIds=[chosen["source_id"]])
        remaining = self.bridge.handle({"action": "list"})["library"]
        self.assertEqual([row["source"] for row in remaining], [paths[0]])
        self.assertTrue(all(Path(path).is_file() for path in paths))


if __name__ == "__main__":
    unittest.main()
