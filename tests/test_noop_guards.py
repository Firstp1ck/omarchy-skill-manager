from __future__ import annotations

import json

from test_manager import Sandbox
from omarchy_skills.common import SkillError, digest, snapshot
from omarchy_skills import storage


class NoChangeApplyTests(Sandbox):
    def test_empty_apply_rechecks_preview_guard(self):
        plan = storage.Plan(self.ctx)
        entry = self.source / "SKILL.md"
        plan.guards.append((entry, digest(snapshot(entry)), False))
        entry.write_text(entry.read_text() + "\nChanged after preview.\n")
        with self.assertRaisesRegex(SkillError, "changed since preview"):
            storage.apply(plan)
        self.assertFalse((self.ctx.state / "transaction.json").exists())

    def test_empty_apply_refuses_pending_transaction(self):
        with storage.locked(self.ctx):
            journal = self.ctx.state / "transaction.json"
            journal.write_text(json.dumps({"version": 1, "status": "applying",
                "scope": self.ctx.scope, "state": str(self.ctx.state), "changes": []}))
        before = journal.read_bytes()
        with self.assertRaisesRegex(SkillError, "recovery"):
            storage.apply(storage.Plan(self.ctx))
        self.assertEqual(journal.read_bytes(), before)

    def test_empty_apply_obeys_operation_lock(self):
        with storage.locked(self.ctx):
            with self.assertRaisesRegex(SkillError, "Another skill-manager operation"):
                storage.apply(storage.Plan(self.ctx))

    def test_valid_empty_apply_creates_no_journal(self):
        result = storage.apply(storage.Plan(self.ctx))
        self.assertEqual(result["status"], "unchanged")
        self.assertFalse((self.ctx.state / "transaction.json").exists())
