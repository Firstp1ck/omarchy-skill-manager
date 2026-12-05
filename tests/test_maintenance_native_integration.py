"""Native setting reversal and adapter retirement share live recovery guards."""
from dataclasses import replace
from pathlib import Path

from test_native_activation import NativeSandbox
from omarchy_skills import activation, catalog, maintenance, manager, storage
from omarchy_skills.common import snapshot


class NativeMaintenanceIntegrationTests(NativeSandbox):
    def test_downgrade_reverses_native_config_with_detached_adapter(self):
        self.install("gemini")
        ctx = replace(self.ctx, data=self.home / "legacy-data")
        storage.apply(manager.share(ctx, [self.source], ["cursor"]))
        original_state = snapshot(ctx.state / "state.json")
        original_source = snapshot(self.source)
        storage.apply(catalog.migrate(ctx))
        original_id = next(iter(catalog.load(ctx)["sources"]))
        standalone = self.home / "notes/extra.md"
        standalone.parent.mkdir()
        standalone.write_text("---\nname: extra\ndescription: Extra.\n---\nRead only.\n")
        storage.apply(catalog.register(ctx, [standalone], ["cursor"]))
        data = catalog.load(ctx)
        extra_id = next(key for key, value in data["sources"].items() if value["name"] == "extra")
        adapter = data["sources"][extra_id]["adapter"]["path"]
        storage.apply(catalog.detach(ctx, [extra_id], ["cursor"]))
        config = self.save(self.home / ".gemini/settings.json", '{"other":"keep"}\n')
        storage.apply(activation.activate(ctx, [original_id], ["gemini"], "off"))
        plan = maintenance.downgrade(ctx)
        self.assertIsNotNone(plan.registry)
        self.assertEqual(storage.apply(plan)["status"], "committed")
        self.assertEqual(snapshot(ctx.state / "state.json"), original_state)
        self.assertEqual(snapshot(self.source), original_source)
        self.assertEqual(snapshot(standalone)["kind"], "file")
        self.assertIsNone(snapshot(Path(adapter), links=True))
        self.assertIn('"other":"keep"', config.read_text())
        self.assertNotIn('"demo"', config.read_text())
