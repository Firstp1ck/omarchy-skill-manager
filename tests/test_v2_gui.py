from __future__ import annotations

from unittest.mock import patch

from test_catalog_v2 import CatalogSandbox
from omarchy_skills import catalog, manager, storage
from omarchy_skills.common import SkillError, snapshot
from omarchy_skills.gui import Bridge, PLAN_TTL


class V2BridgeTests(CatalogSandbox):
    def setUp(self):
        super().setUp()
        self.now = 0
        self.bridge = Bridge(self.ctx, clock=lambda: self.now)
        self.addCleanup(self.bridge.close)

    def request(self, operation, **values):
        return self.bridge.handle({"action": "preview", "operation": operation, **values})

    def apply(self, preview, **values):
        return self.bridge.handle({"action": "apply", "token": preview["token"], **values})

    def sharing(self):
        return self.request("register", paths=[str(self.source)], environmentIds=["cursor"], instances=[{"instance_id": "cursor", "client": "cursor"}])

    def test_one_read_only_preview_shares_paths_and_destinations_then_exact_token(self):
        before = snapshot(self.home)
        preview = self.sharing()
        self.assertEqual(snapshot(self.home), before)
        self.assertTrue(any(change["action"] == "link" for change in preview["preview"]["changes"]))
        self.apply(preview, paths=["/etc"], environmentIds=["gemini"])
        listing = self.bridge.handle({"action": "list"})
        self.assertEqual(listing["schemaVersion"], 2)
        self.assertFalse(listing["migrationRequired"])
        self.assertEqual(listing["library"][0]["linked_targets"], ["cursor"])
        row = listing["library"][0]
        self.assertEqual(row["id"], row["source_id"])
        self.assertEqual(row["runtime_status"], "not verified")
        binding = listing["bindings"][0]
        self.assertEqual(binding["source_id"], row["source_id"])
        self.assertEqual(binding["environment_id"], "cursor")
        self.assertEqual(binding["intent"], "on")
        self.assertEqual(binding["deployment_id"], listing["deployments"][0]["id"])
        with self.assertRaises(SkillError): self.apply(preview)

    def test_expiry_cancel_wrong_token_and_list_all_consume_confirmation(self):
        for mode in ("expired", "cancel", "wrong", "list"):
            preview = self.sharing()
            if mode == "expired": self.now += PLAN_TTL + 1
            elif mode == "cancel": self.bridge.handle({"action": "cancel"})
            elif mode == "wrong":
                with self.assertRaises(SkillError): self.bridge.handle({"action": "apply", "token": "invented"})
            else: self.bridge.handle({"action": "list"})
            with self.subTest(mode=mode), self.assertRaises(SkillError): self.apply(preview)
        self.assertFalse((self.ctx.target("cursor") / "demo").exists())

    def test_more_than_five_registry_instances_and_same_list_selection(self):
        instances = [{"instance_id": f"cursor-{number}", "client": "cursor"} for number in range(7)]
        listed = self.bridge.handle({"action": "list", "instances": instances})
        self.assertTrue({item["instance_id"] for item in instances}.issubset(listed["configuredLocal"]))
        preview = self.request("register", paths=[str(self.source)], environmentIds=[item["instance_id"] for item in instances], instances=instances)
        self.apply(preview)
        data = catalog.load(self.ctx)
        self.assertEqual(len(data["bindings"]), 7)
        self.assertEqual(len(data["deployments"]), 1)

    def test_unsupported_bulk_and_old_protocol_refuse_without_writes(self):
        for values in ({"only": True}, {"all": True}, {"bulk": "strict"}, {"intent": "off"}, {"names": ["demo"]}, {"tools": ["cursor"]}, {"alias": "renamed"}):
            before = snapshot(self.home)
            with self.assertRaises(SkillError): self.request("register", paths=[str(self.source)], **values)
            self.assertEqual(snapshot(self.home), before)
        for operation in ("share", "sync", "update", "remove", "disable", "enable", "enable-only", "disable-all"):
            with self.assertRaisesRegex(SkillError, "source-ID"):
                self.request(operation, names=["demo"])

    def test_cloud_in_mixed_selection_refuses_whole_preflight(self):
        before = snapshot(self.home)
        with self.assertRaises(SkillError):
            self.request("register", paths=[str(self.source)], environmentIds=["cursor", "chatgpt-account"], instances=[{"instance_id": "cursor", "client": "cursor"}])
        self.assertEqual(snapshot(self.home), before)

    def test_selective_detach_retains_source_and_then_forget(self):
        self.apply(self.sharing())
        source_id = self.bridge.handle({"action": "list"})["library"][0]["source_id"]
        self.apply(self.request("detach", sourceIds=[source_id], environmentIds=["cursor"]))
        self.assertIn(source_id, catalog.load(self.ctx)["sources"])
        self.apply(self.request("recheck", sourceIds=[source_id]))
        self.assertFalse((self.ctx.target("cursor") / "demo").exists())
        self.apply(self.request("forget", sourceIds=[source_id]))
        self.assertFalse(catalog.load(self.ctx)["sources"])
        self.assertTrue(self.source.is_dir())

    def test_existing_v1_requires_explicit_migration_and_never_changes_on_list(self):
        other = self.ctx.__class__(self.home, self.ctx.config, self.home / "legacy-state")
        storage.apply(manager.share(other, [self.source], ["cursor"]))
        bridge = Bridge(other); self.addCleanup(bridge.close)
        before = snapshot(self.home, links=True)
        self.assertTrue(bridge.handle({"action": "list"})["migrationRequired"])
        with self.assertRaisesRegex(SkillError, "migrate"):
            bridge.handle({"action": "preview", "operation": "share", "paths": [str(self.source)]})
        self.assertEqual(snapshot(self.home, links=True), before)
        preview = bridge.handle({"action": "preview", "operation": "migrate"})
        bridge.handle({"action": "apply", "token": preview["token"]})
        self.assertEqual(bridge.handle({"action": "list"})["schemaVersion"], 2)

    def test_demo_ignores_live_launcher_roots_and_rejects_external_instance_paths(self):
        external = self.skill(self.home / "skills/outside", "outside")
        before = snapshot(self.home, links=True)
        demo = Bridge(self.ctx, demo=True); self.addCleanup(demo.close)
        with patch.dict("os.environ", {"PI_CONFIG_DIR": str(self.home), "PI_CODING_AGENT_DIR": str(self.home),
                                      "CLAUDE_CONFIG_DIR": str(self.home), "GEMINI_CLI_HOME": str(self.home)}):
            listing = demo.handle({"action": "list"})
            self.assertEqual(len(listing["skills"]), 5)
            self.assertFalse(any(item["path"].startswith(str(self.home)) for item in listing["skills"]))
            init = demo.handle({"action": "preview", "operation": "initialize"})
            demo.handle({"action": "apply", "token": init["token"]})
            share = demo.handle({"action": "preview", "operation": "register", "paths": [listing["skills"][0]["path"]],
                                 "environmentIds": ["omp", "claude", "gemini"],
                                 "instances": [{"instance_id": value, "client": value} for value in ("omp", "claude", "gemini")]})
            demo.handle({"action": "apply", "token": share["token"]})
            with self.assertRaisesRegex(SkillError, "Demo mode"):
                demo.handle({"action": "list", "instances": [{"instance_id": "custom", "client": "pi", "config_root": str(external)}]})
        self.assertEqual(snapshot(self.home, links=True), before)
