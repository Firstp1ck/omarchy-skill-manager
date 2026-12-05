from __future__ import annotations

import io
import json
import subprocess
import sys
import unittest
from pathlib import Path

from test_manager import Sandbox
from omarchy_skills.common import SkillError, TOOLS, snapshot
from omarchy_skills.gui import Bridge, MAX_REQUEST, PLAN_TTL, serve


class BridgeTests(Sandbox):
    def setUp(self):
        super().setUp()
        self.now = 0.0
        self.bridge = Bridge(self.ctx, clock=lambda: self.now)
        self.addCleanup(self.bridge.close)
        self.initialize()
        self.initial_snapshot = snapshot(self.home, links=True)

    def initialize(self, project=None):
        preview = self.bridge.handle({"action": "preview", "operation": "initialize", **({"project": project} if project else {})})
        self.bridge.handle({"action": "apply", "token": preview["token"]})

    def preview(self, **values):
        tools = values.pop("tools", list(TOOLS))
        return self.bridge.handle({"action": "preview", "operation": "register", "paths": [str(self.source)],
                                   "environmentIds": tools,
                                   "instances": [{"instance_id": tool, "client": tool, "scope": "project" if values.get("project") else "user"} for tool in tools], **values})

    def test_preview_is_read_only_apply_is_explicit(self):
        before = snapshot(self.home)
        result = self.preview()
        self.assertTrue(result["preview"]["changes"])
        self.assertEqual(snapshot(self.home), before)
        applied = self.bridge.handle({"action": "apply", "token": result["token"]})
        self.assertEqual(applied["applied"]["status"], "committed")
        for tool in TOOLS:
            self.assertTrue((self.ctx.target(tool) / "demo/SKILL.md").is_file())

    def test_token_is_one_use(self):
        result = self.preview()
        self.bridge.handle({"action": "apply", "token": result["token"]})
        with self.assertRaises(SkillError):
            self.bridge.handle({"action": "apply", "token": result["token"]})

    def test_wrong_token_cannot_apply(self):
        self.preview()
        with self.assertRaises(SkillError):
            self.bridge.handle({"action": "apply", "token": "invented"})
        self.assertEqual(snapshot(self.home, links=True), self.initial_snapshot)

    def test_cancel_invalidates_preview(self):
        result = self.preview()
        self.bridge.handle({"action": "cancel"})
        with self.assertRaises(SkillError):
            self.bridge.handle({"action": "apply", "token": result["token"]})
        self.assertEqual(snapshot(self.home, links=True), self.initial_snapshot)

    def test_expired_token_is_refused(self):
        result = self.preview()
        self.now += PLAN_TTL + 1
        with self.assertRaisesRegex(SkillError, "expired"):
            self.bridge.handle({"action": "apply", "token": result["token"]})

    def test_list_or_new_preview_invalidates_old_confirmation(self):
        result = self.preview()
        self.bridge.handle({"action": "list"})
        with self.assertRaises(SkillError):
            self.bridge.handle({"action": "apply", "token": result["token"]})

    def test_source_drift_still_refused(self):
        result = self.preview()
        (self.source / "SKILL.md").write_text("changed")
        with self.assertRaises(SkillError):
            self.bridge.handle({"action": "apply", "token": result["token"]})

    def test_confirmation_cannot_substitute_paths(self):
        result = self.preview()
        self.bridge.handle({"action": "apply", "token": result["token"], "paths": ["/etc"], "operation": "remove"})
        self.assertTrue(self.source.is_dir())
        self.assertTrue((self.ctx.target("cursor") / "demo/SKILL.md").exists())

    def test_context_switch_isolated(self):
        project = self.home / "project"
        project.mkdir()
        self.initialize(str(project))
        result = self.preview(project=str(project))
        self.bridge.handle({"action": "apply", "token": result["token"]})
        self.assertTrue((project / ".cursor/skills/demo/SKILL.md").exists())
        self.assertFalse((self.ctx.target("cursor") / "demo").exists())

    def test_create_validate_update_remove_routes(self):
        folder = self.home / "new-skill"
        preview = self.bridge.handle({"action": "preview", "operation": "create", "name": "new-skill", "path": str(folder), "description": "A new test skill"})
        self.bridge.handle({"action": "apply", "token": preview["token"]})
        self.assertFalse(self.bridge.handle({"action": "validate", "path": str(folder)})["validation"]["errors"])
        result = self.bridge.handle({"action": "preview", "operation": "register", "paths": [str(folder)],
                                     "environmentIds": ["cursor"], "instances": [{"instance_id": "cursor", "client": "cursor"}]})
        self.bridge.handle({"action": "apply", "token": result["token"]})
        source_id = self.bridge.handle({"action": "list"})["library"][0]["source_id"]
        for operation, extra in (("attach", {"environmentIds": ["cursor"]}), ("recheck", {}),
                                 ("detach", {"environmentIds": ["cursor"]}), ("forget", {})):
            result = self.bridge.handle({"action": "preview", "operation": operation, "sourceIds": [source_id], **extra})
            self.bridge.handle({"action": "apply", "token": result["token"]})
        self.assertTrue(folder.exists())

    def test_repeated_link_preview_is_empty_and_cancel_is_read_only(self):
        first = self.preview(tools=["cursor"])
        self.bridge.handle({"action": "apply", "token": first["token"]})
        before = snapshot(self.home, links=True)
        second = self.preview(tools=["cursor"])
        self.assertEqual(second["preview"]["changes"], [])
        self.bridge.handle({"action": "cancel"})
        self.assertEqual(snapshot(self.home, links=True), before)
        with self.assertRaises(SkillError):
            self.bridge.handle({"action": "apply", "token": second["token"]})

    def test_preview_scope_and_path_changes_are_not_skill_counts(self):
        project = self.home / "project"
        project.mkdir()
        self.initialize(str(project))
        before = snapshot(self.home)
        result = self.preview(project=str(project), tools=["cursor"])["preview"]
        self.assertEqual(result["scope"], "project")
        self.assertEqual(result["project"], str(project))
        self.assertEqual(len(result["changes"]), 2)
        link = next(change for change in result["changes"] if change["action"] == "link")
        self.assertEqual(link["path"], str(project / ".cursor/skills/demo"))
        self.assertEqual(link["target"], str(self.source))
        self.assertTrue(any(change["path"].endswith("state.json") for change in result["changes"]))
        self.assertEqual(snapshot(self.home), before)

    def test_catalog_can_have_no_managed_links(self):
        target = self.ctx.target("cursor") / "demo"
        target.parent.mkdir(parents=True)
        target.symlink_to(self.source, target_is_directory=True)
        result = self.preview(tools=["cursor"])
        self.bridge.handle({"action": "apply", "token": result["token"]})
        row = self.bridge.handle({"action": "list"})["library"][0]
        self.assertEqual(row["integrity"], "linked")
        self.assertEqual(row["owned_targets"], [])
        removal = self.bridge.handle({"action": "preview", "operation": "forget", "sourceIds": [row["source_id"]]})
        self.bridge.handle({"action": "apply", "token": removal["token"]})
        self.assertTrue(target.is_symlink())
        self.assertTrue(self.source.is_dir())

    def test_recheck_previews_repair_without_copying_live_source_edits(self):
        first = self.preview(tools=["cursor"])
        self.bridge.handle({"action": "apply", "token": first["token"]})
        target = self.ctx.target("cursor") / "demo"
        source_file = self.source / "SKILL.md"
        source_file.write_text(source_file.read_text() + "\nEdited instructions.\n")
        self.assertEqual((target / "SKILL.md").read_bytes(), source_file.read_bytes())
        target.unlink()
        before = snapshot(self.home, links=True)
        source_id = self.bridge.handle({"action": "list"})["library"][0]["source_id"]
        repair = self.bridge.handle({"action": "preview", "operation": "recheck", "sourceIds": [source_id]})
        self.assertEqual(snapshot(self.home, links=True), before)
        self.assertTrue(any(change["action"] == "link" and change["path"] == str(target)
                            for change in repair["preview"]["changes"]))
        self.bridge.handle({"action": "apply", "token": repair["token"]})
        self.assertTrue(target.is_symlink())
        self.assertEqual((target / "SKILL.md").read_bytes(), source_file.read_bytes())

    def test_inventory_notes_name_current_source_navigation(self):
        result = self.bridge.handle({"action": "list"})
        notes = " ".join(result["warnings"])
        self.assertIn("Scope & sources", notes)
        self.assertNotIn("Additional local source", notes)

    def test_cursor_disable_refused(self):
        with self.assertRaisesRegex(SkillError, "Cursor"):
            self.bridge.handle({"action": "preview", "operation": "disable", "names": ["demo"], "tool": "cursor"})

    def test_bad_request_types_and_unknown_actions(self):
        for request in ([], {"action": "execute", "command": "touch /tmp/no"}, {"action": "list", "sources": "not a list"}, {"action": "preview", "tools": ["bad"]}):
            with self.assertRaises(SkillError):
                self.bridge.handle(request)

    def test_json_protocol_and_error_recovery(self):
        stream = io.BytesIO(b'{invalid}\n' + json.dumps({"id": 2, "action": "list", "sources": [str(self.source)]}).encode() + b'\n')
        output = io.StringIO()
        serve(self.bridge, stream, output)
        replies = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertIn("error", replies[0])
        self.assertEqual(replies[1]["id"], 2)
        self.assertEqual(replies[1]["result"]["skills"][0]["name"], "demo")

    def test_oversized_request_closes_protocol(self):
        output = io.StringIO()
        serve(self.bridge, io.BytesIO(b'x' * (MAX_REQUEST + 1)), output)
        self.assertIn("size limit", json.loads(output.getvalue())["error"])

    def test_demo_never_touches_real_paths(self):
        demo = Bridge(demo=True)
        self.addCleanup(demo.close)
        listing = demo.handle({"action": "list"})
        self.assertTrue(listing["demo"])
        self.assertEqual(len(listing["skills"]), 5)
        with self.assertRaises(SkillError):
            demo.handle({"action": "list", "sources": [str(self.home)]})
        initialization = demo.handle({"action": "preview", "operation": "initialize"})
        demo.handle({"action": "apply", "token": initialization["token"]})
        result = demo.handle({"action": "preview", "operation": "register", "paths": [item["path"] for item in listing["skills"]],
                              "environmentIds": ["cursor"], "instances": [{"instance_id": "cursor", "client": "cursor"}]})
        demo.handle({"action": "apply", "token": result["token"]})
        self.assertEqual(snapshot(self.home, links=True), self.initial_snapshot)

    def test_backend_termination_cleans_demo_state(self):
        helper = Path(__file__).resolve().parents[1] / "bin/sync-agent-skills-backend"
        process = subprocess.Popen([sys.executable, str(helper), "--demo"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            process.stdin.write('{"id":1,"action":"list"}\n')
            process.stdin.flush()
            home = Path(json.loads(process.stdout.readline())["result"]["home"])
            self.assertTrue(home.exists())
            process.terminate()
            self.assertEqual(process.wait(timeout=5), 0)
            self.assertFalse(home.exists())
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
            process.stdin.close()
            process.stdout.close()
            process.stderr.close()

    def test_relocatable_backend_entrypoint(self):
        helper = Path(__file__).resolve().parents[1] / "bin/sync-agent-skills-backend"
        result = subprocess.run([sys.executable, str(helper), "--demo"], input='{"id":1,"action":"list"}\n', text=True, capture_output=True, cwd=self.home, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["result"]["demo"])


if __name__ == "__main__":
    unittest.main()
