from __future__ import annotations

import copy
import os
from dataclasses import replace
from unittest.mock import patch

from test_manager import Sandbox
from omarchy_skills import catalog, manager, storage
from omarchy_skills.common import SkillError, digest, json_node, snapshot
from omarchy_skills.environments import Client, InstanceSpec, Scope
from omarchy_skills.skills import discover


class CatalogSandbox(Sandbox):
    def setUp(self):
        super().setUp()
        self.environment = patch.dict(os.environ, {"PATH": ""}, clear=True)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        storage.apply(catalog.initialize(self.ctx))

    def register(self, paths=None, destinations=None, *, ctx=None, instances=None):
        ctx = ctx or self.ctx
        if instances is None:
            instances = tuple(InstanceSpec(value, Client(value), scope=Scope(ctx.scope)) for value in destinations or [])
        storage.apply(catalog.register(ctx, paths or [self.source], destinations, instances=instances))
        return list(catalog.load(ctx)["sources"])

    def select(self, *clients):
        return tuple(InstanceSpec(value, Client(value), scope=Scope(self.ctx.scope)) for value in clients)


class CatalogTests(CatalogSandbox):
    def test_concurrent_preview_cannot_erase_committed_source_ownership(self):
        other = self.skill(self.home / "other/second", name="second")
        earlier = catalog.register(self.ctx, [other], ["cursor"], instances=self.select("cursor"))
        real_validate = catalog.validate
        committed = {}
        def interleaved(ctx, data):
            result = real_validate(ctx, data)
            if not committed:
                committed["started"] = True
                storage.apply(earlier)
                committed["home"] = snapshot(self.home, links=True)
                committed["catalog"] = catalog.load(self.ctx)
            return result
        with patch.object(catalog, "validate", side_effect=interleaved):
            stale = catalog.register(self.ctx, [self.source])
        with self.assertRaisesRegex(SkillError, "changed since preview"):
            storage.apply(stale)
        self.assertEqual(snapshot(self.home, links=True), committed["home"])
        self.assertEqual(catalog.load(self.ctx), committed["catalog"])
        self.assertEqual([value["name"] for value in committed["catalog"]["sources"].values()], ["second"])
        self.assertEqual(len(committed["catalog"]["deployments"]), 1)
        self.assertTrue((self.ctx.target("cursor") / "second").is_symlink())

    def test_distinct_same_name_originals_retained_and_aliases_deduplicated(self):
        other = self.skill(self.home / "other/demo")
        alias = self.home / "alias"
        alias.symlink_to(self.source, target_is_directory=True)
        ids = self.register([self.source, other, alias])
        self.assertEqual(len(ids), 2)
        data = catalog.load(self.ctx)
        self.assertEqual([item["name"] for item in data["sources"].values()], ["demo", "demo"])
        self.assertEqual(sorted(len(item["provenance"]) for item in data["sources"].values()), [1, 2])
        self.assertEqual(data["deployments"], {})
        self.assertEqual(len(manager.inventory(self.ctx)["library"]), 2)

    def test_one_preview_preserves_source_resources_and_selective_destinations(self):
        before = snapshot(self.source)
        plan = catalog.register(self.ctx, [self.source], ["omp", "gemini", "antigravity-cli"], instances=self.select("omp", "gemini", "antigravity-cli"))
        self.assertEqual(snapshot(self.source), before)
        self.assertFalse((self.home / ".omp").exists())
        storage.apply(plan)
        for path in (".omp/agent/skills/demo", ".gemini/skills/demo", ".gemini/config/skills/demo"):
            self.assertTrue((self.home / path).is_symlink())
            self.assertEqual((self.home / path / "SKILL.md").read_bytes(), (self.source / "SKILL.md").read_bytes())
            self.assertTrue(os.access(self.home / path / "scripts/check.sh", os.X_OK))
        self.assertEqual(snapshot(self.source), before)
        self.assertFalse((self.home / ".cursor").exists())
        self.assertEqual(plan.preview()["runtimeVerification"], "not verified")

    def test_name_collision_refuses_without_modifying_originals_or_state(self):
        first = self.register(destinations=["cursor"])[0]
        other = self.skill(self.home / "other/demo")
        self.register([other])
        second = next(key for key in catalog.load(self.ctx)["sources"] if key != first)
        before = snapshot(self.home, links=True)
        with self.assertRaisesRegex(SkillError, "Same-name"):
            catalog.attach(self.ctx, [second], ["cursor"])
        self.assertEqual(snapshot(self.home, links=True), before)

    def test_physical_alias_one_owner_last_binding_detaches_and_recheck_does_not_relink(self):
        root = self.home / "shared/skills"
        root.mkdir(parents=True)
        for folder in (".cursor", ".claude"):
            (self.home / folder).mkdir()
            (self.home / folder / "skills").symlink_to(root, target_is_directory=True)
        source_id = self.register(destinations=["cursor", "claude"])[0]
        self.assertEqual(len(catalog.load(self.ctx)["deployments"]), 1)
        storage.apply(catalog.detach(self.ctx, [source_id], ["cursor"]))
        self.assertTrue((root / "demo").is_symlink())
        data = catalog.load(self.ctx)
        self.assertEqual({item["environment_id"]: item["intent"] for item in data["bindings"].values()}, {"cursor": "inherit", "claude": "on"})
        storage.apply(catalog.recheck(self.ctx, [source_id]))
        self.assertEqual(len(catalog.load(self.ctx)["deployments"]), 1)
        storage.apply(catalog.detach(self.ctx, [source_id], ["claude"]))
        self.assertFalse((root / "demo").is_symlink())
        storage.apply(catalog.recheck(self.ctx, [source_id]))
        self.assertFalse((root / "demo").exists())
        self.assertIn(source_id, catalog.load(self.ctx)["sources"])

    def test_borrowed_equivalent_link_and_directory_never_owned_or_deleted(self):
        link = self.ctx.target("cursor") / "demo"
        link.parent.mkdir(parents=True)
        link.symlink_to(self.source, target_is_directory=True)
        directory = self.skill(self.ctx.target("claude") / "demo")
        before = snapshot(directory)
        source_id = self.register(destinations=["cursor", "claude"])[0]
        self.assertFalse(catalog.load(self.ctx)["deployments"])
        storage.apply(catalog.detach(self.ctx, [source_id], ["cursor", "claude"]))
        storage.apply(catalog.forget(self.ctx, [source_id]))
        self.assertTrue(link.is_symlink())
        self.assertEqual(snapshot(directory), before)

    def test_original_native_location_stays_unowned(self):
        original = self.skill(self.ctx.target("cursor") / "demo")
        source_id = self.register([original], ["cursor"])[0]
        self.assertFalse(catalog.load(self.ctx)["deployments"])
        storage.apply(catalog.detach(self.ctx, [source_id], ["cursor"]))
        self.assertTrue(original.is_dir())
        self.assertFalse(original.is_symlink())

    def test_standalone_sources_with_same_name_get_source_id_adapters(self):
        originals = []
        for folder in ("a", "b"):
            path = self.home / folder
            path.mkdir()
            file = path / "instructions.md"
            file.write_bytes((self.source / "SKILL.md").read_bytes())
            (path / "resource.txt").write_text(folder)
            originals.append(file)
        self.register([originals[0]], ["cursor", "claude"])
        self.register([originals[1]], ["gemini"])
        data = catalog.load(self.ctx)
        self.assertEqual(len(data["sources"]), 2)
        for source_id, record in data["sources"].items():
            adapter = self.ctx.state / "adapters" / source_id
            self.assertEqual(record["adapter"]["path"], str(adapter))
            self.assertTrue(all(item.is_symlink() for item in adapter.iterdir()))
            self.assertEqual((adapter / "SKILL.md").read_bytes(), originals[0].read_bytes())

    def test_disappearance_stays_visible_dangling_detach_and_forget_do_not_traverse_source(self):
        source_id = self.register(destinations=["cursor"])[0]
        moved = self.source.with_name("moved")
        self.source.rename(moved)
        row = manager.inventory(self.ctx)["library"][0]
        self.assertEqual(row["source_id"], source_id)
        self.assertEqual(row["integrity"], "needs attention")
        storage.apply(catalog.detach(self.ctx, [source_id], ["cursor"]))
        storage.apply(catalog.forget(self.ctx, [source_id]))
        self.assertTrue(moved.is_dir())
        self.assertFalse(catalog.load(self.ctx)["sources"])

    def test_repeated_attach_is_no_change_and_missing_managed_link_can_repair(self):
        source_id = self.register(destinations=["cursor"])[0]
        self.assertEqual(catalog.attach(self.ctx, [source_id], ["cursor"]).changes, [])
        target = self.ctx.target("cursor") / "demo"
        target.unlink()
        storage.apply(catalog.recheck(self.ctx, [source_id]))
        self.assertTrue(target.is_symlink())

    def test_stale_source_state_root_registry_and_borrowed_entry_are_guarded(self):
        for change in ("source", "state", "root", "registry", "borrowed"):
            with self.subTest(change=change):
                ctx = replace(self.ctx, data=self.home / change / "state")
                storage.apply(catalog.initialize(ctx))
                source = self.skill(self.home / change / "original/demo")
                target = ctx.target("cursor") / "demo"
                if target.is_symlink():
                    target.unlink()
                if change == "borrowed":
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.symlink_to(source, target_is_directory=True)
                plan = catalog.register(ctx, [source], ["cursor"], instances=self.select("cursor"))
                if change == "source":
                    (source / "SKILL.md").write_text("changed")
                elif change == "state":
                    data = catalog.load(ctx); data["instances"] = {"pi": catalog._spec_dict(InstanceSpec("pi", Client.PI))}
                    storage.replace(ctx.state / "state.json", json_node(data))
                elif change == "root":
                    target.parent.mkdir(parents=True, exist_ok=True)
                    renamed = self.home / "retarget"
                    renamed.mkdir()
                    target.parent.rmdir(); target.parent.symlink_to(renamed, target_is_directory=True)
                elif change == "registry":
                    config = self.home / ".claude/settings.json"
                    config.parent.mkdir(parents=True, exist_ok=True); config.write_text("{}")
                else:
                    target.unlink(); target.symlink_to(source, target_is_directory=True)
                with self.assertRaises(SkillError):
                    storage.apply(plan)
                if target.parent.is_symlink():
                    target.parent.unlink()

    def test_project_actions_preserve_user_scope_and_block_physical_alias(self):
        user_id = self.register(destinations=["cursor"])[0]
        project = self.home / "project"; project.mkdir()
        ctx = replace(self.ctx, project=project)
        storage.apply(catalog.initialize(ctx))
        source_id = self.register(destinations=["cursor"], ctx=ctx)[0]
        before = snapshot(self.ctx.state)
        storage.apply(catalog.detach(ctx, [source_id], ["cursor"]))
        self.assertEqual(snapshot(self.ctx.state), before)
        self.assertTrue((self.ctx.target("cursor") / "demo").is_symlink())
        (project / ".claude").mkdir()
        (project / ".claude/skills").symlink_to(self.ctx.target("cursor"), target_is_directory=True)
        with self.assertRaisesRegex(SkillError, "scope|Project"):
            catalog.attach(ctx, [source_id], ["claude"], instances=(InstanceSpec("claude", Client.CLAUDE, scope=Scope.PROJECT),))
        self.assertIn(user_id, catalog.load(self.ctx)["sources"])

    def test_retained_instance_is_validated_and_cloud_remote_t3_block(self):
        source_id = self.register()[0]
        for environment_id, specs in (("chatgpt-account", ()), ("remote", (InstanceSpec("remote", Client.PI, host="elsewhere"),)),
                                      ("hosted", (InstanceSpec("hosted", Client.T3, provider_instance="codex", execution_client=Client.CODEX),))):
            before = snapshot(self.home, links=True)
            with self.assertRaisesRegex(SkillError, "supported local"):
                catalog.attach(self.ctx, [source_id], [environment_id], instances=specs)
            self.assertEqual(snapshot(self.home, links=True), before)

    def test_load_validates_ids_enums_references_hashes_and_paths(self):
        self.register(destinations=["cursor"])
        valid = catalog.load(self.ctx)
        for field in ("source-id", "hash", "path", "intent", "reference", "deployment-id", "instance"):
            data = copy.deepcopy(valid)
            source_id = next(iter(data["sources"]))
            binding = next(iter(data["bindings"].values()))
            deployment_id = next(iter(data["deployments"]))
            if field == "source-id":
                data["sources"]["demo"] = data["sources"].pop(source_id)
            elif field == "hash": data["sources"][source_id]["hash"] = "bad"
            elif field == "path": data["deployments"][deployment_id]["path"] = "relative"
            elif field == "intent": binding["intent"] = "off"
            elif field == "reference": binding["deployment_id"] = "dep_" + "0" * 32
            elif field == "deployment-id": data["deployments"]["demo"] = data["deployments"].pop(deployment_id)
            else: data["instances"]["cursor"]["skill_roots"] = ["relative"]
            storage.replace(self.ctx.state / "state.json", json_node(data))
            with self.subTest(field=field), self.assertRaises(SkillError): catalog.load(self.ctx)
        storage.replace(self.ctx.state / "state.json", json_node(valid))

    def test_registry_discovery_provenance_and_aggregate_bounds(self):
        original = self.skill(self.home / ".omp/agent/skills/demo")
        registry = catalog.envs.detect(self.ctx)
        inventory = discover(self.ctx, registry=registry)
        row = next(item for item in inventory.skills if item["path"] == str(original / "SKILL.md"))
        self.assertIn("omp", row["tools"])
        self.assertTrue(any("environment registry" in item["source"] for item in row["locations"]))
        with patch("omarchy_skills.skills.MAX_FILES", 1):
            self.assertTrue(any("limit" in warning for warning in discover(self.ctx, registry=registry).warnings))

    def test_standalone_retirement_after_disappearance_protects_borrowed_dependencies(self):
        folder = self.home / "standalone"; folder.mkdir()
        original = folder / "instructions.md"
        original.write_bytes((self.source / "SKILL.md").read_bytes())
        source_id = self.register([original], ["cursor"])[0]
        adapter = self.ctx.state / "adapters" / source_id
        borrowed = self.ctx.target("claude") / "borrowed"
        borrowed.parent.mkdir(parents=True)
        borrowed.symlink_to(adapter, target_is_directory=True)
        storage.apply(catalog.detach(self.ctx, [source_id], ["cursor"]))
        original.unlink()
        with self.assertRaisesRegex(SkillError, "Borrowed adapter dependency"):
            catalog.forget(self.ctx, [source_id])
        borrowed.unlink()
        plan = catalog.forget(self.ctx, [source_id])
        replacement = borrowed.parent / "new"
        replacement.symlink_to(adapter, target_is_directory=True)
        with self.assertRaises(SkillError): storage.apply(plan)
        replacement.unlink()
        storage.apply(catalog.forget(self.ctx, [source_id]))
        self.assertFalse(adapter.exists())
        self.assertFalse(catalog.load(self.ctx)["sources"])

    def test_modified_standalone_adapter_never_deleted(self):
        folder = self.home / "standalone"; folder.mkdir()
        original = folder / "instructions.md"
        original.write_bytes((self.source / "SKILL.md").read_bytes())
        source_id = self.register([original], ["cursor"])[0]
        adapter = self.ctx.state / "adapters" / source_id
        storage.apply(catalog.detach(self.ctx, [source_id], ["cursor"]))
        (adapter / "user.txt").write_text("preserve")
        with self.assertRaisesRegex(SkillError, "externally modified"):
            catalog.forget(self.ctx, [source_id])
        self.assertEqual((adapter / "user.txt").read_text(), "preserve")

    def test_retirement_preserves_borrowed_adapter_child_routes(self):
        folder = self.home / "standalone"; folder.mkdir()
        original = folder / "instructions.md"
        original.write_bytes((self.source / "SKILL.md").read_bytes())
        resource = folder / "resource.txt"; resource.write_text("borrowed resource")
        source_id = self.register([original], ["cursor"])[0]
        adapter = self.ctx.state / "adapters" / source_id
        storage.apply(catalog.detach(self.ctx, [source_id], ["cursor"]))
        borrowed = self.ctx.target("claude") / "borrowed"
        borrowed.mkdir(parents=True)
        alias = self.home / "adapter-alias"
        alias.symlink_to(adapter, target_is_directory=True)
        for child, target in (("SKILL.md", adapter / "SKILL.md"),
                              ("resource.txt", adapter / "resource.txt"),
                              ("aliased.md", alias / "SKILL.md")):
            with self.subTest(child=child, target=target):
                link = borrowed / child
                link.symlink_to(os.path.relpath(target, borrowed))
                before = snapshot(self.home, links=True)
                expected = link.read_bytes()
                with self.assertRaisesRegex(SkillError, "Borrowed adapter dependency"):
                    catalog.forget(self.ctx, [source_id])
                self.assertEqual(snapshot(self.home, links=True), before)
                self.assertEqual(link.read_bytes(), expected)
                self.assertTrue(adapter.is_dir())
                link.unlink()

    def test_retirement_guards_intermediate_borrowed_link_routes(self):
        folder = self.home / "standalone"; folder.mkdir()
        original = folder / "instructions.md"
        original.write_bytes((self.source / "SKILL.md").read_bytes())
        source_id = self.register([original], ["cursor"])[0]
        adapter = self.ctx.state / "adapters" / source_id
        storage.apply(catalog.detach(self.ctx, [source_id], ["cursor"]))
        alias = self.home / "outside-alias"
        alias.symlink_to(original)
        borrowed = self.ctx.target("claude") / "borrowed/SKILL.md"
        borrowed.parent.mkdir(parents=True)
        borrowed.symlink_to(alias)
        plan = catalog.forget(self.ctx, [source_id])
        alias.unlink(); alias.symlink_to(adapter / "SKILL.md")
        self.assertEqual(borrowed.read_bytes(), original.read_bytes())
        before = snapshot(self.home, links=True)
        with self.assertRaises(SkillError):
            storage.apply(plan)
        self.assertEqual(snapshot(self.home, links=True), before)
        self.assertTrue(adapter.is_dir())

    def test_logical_source_alias_and_owned_entry_preview_are_exactly_guarded(self):
        alias = self.home / "original-alias"
        alias.symlink_to(self.source, target_is_directory=True)
        plan = catalog.register(self.ctx, [alias], ["cursor"], instances=self.select("cursor"))
        other = self.skill(self.home / "other/demo")
        alias.unlink(); alias.symlink_to(other, target_is_directory=True)
        with self.assertRaises(SkillError): storage.apply(plan)
        source_id = self.register(destinations=["cursor"])[0]
        plan = catalog.attach(self.ctx, [source_id], ["cursor"])
        link = self.ctx.target("cursor") / "demo"
        link.unlink(); link.symlink_to(other, target_is_directory=True)
        with self.assertRaises(SkillError): storage.apply(plan)

    def test_two_directory_originals_sharing_definition_file_remain_separate(self):
        other = self.skill(self.home / "other/demo")
        (other / "SKILL.md").unlink()
        (other / "SKILL.md").symlink_to(self.source / "SKILL.md")
        ids = self.register([self.source, other])
        self.assertEqual(len(ids), 2)
        rows = discover(self.ctx, [self.source, other]).skills
        self.assertEqual(len(rows), 2)

    def test_indirect_main_entry_retarget_and_unchanged_adapter_drift_block_apply(self):
        directory = self.home / "main-entry"
        directory.mkdir()
        (directory / "definition.md").write_bytes((self.source / "SKILL.md").read_bytes())
        alias = self.home / "entry-alias"; alias.symlink_to(directory, target_is_directory=True)
        (self.source / "SKILL.md").unlink()
        (self.source / "SKILL.md").symlink_to(alias / "definition.md")
        plan = catalog.register(self.ctx, [self.source], ["cursor"], instances=self.select("cursor"))
        other = self.home / "other-entry"; other.mkdir()
        (other / "definition.md").write_bytes((directory / "definition.md").read_bytes())
        alias.unlink(); alias.symlink_to(other, target_is_directory=True)
        with self.assertRaises(SkillError): storage.apply(plan)
        standalone = directory / "definition.md"
        source_id = self.register([standalone], ["cursor"])[0]
        plan = catalog.attach(self.ctx, [source_id], ["claude"], instances=self.select("claude"))
        (self.ctx.state / "adapters" / source_id / "user.txt").write_text("keep")
        with self.assertRaises(SkillError): storage.apply(plan)
