"""Inventory must preserve provenance without resolving every pair of rows."""
from pathlib import Path
from unittest.mock import patch

from test_catalog_v2 import CatalogSandbox
from omarchy_skills import catalog, manager, storage
from omarchy_skills.common import snapshot


class InventoryIndexTests(CatalogSandbox):
    def assert_inventory_scales(self, *, initialized, registered):
        paths = [self.skill(self.ctx.target("pi") / f"sample-{index:03d}",
                            name=f"sample-{index:03d}") for index in range(80)]
        if not initialized:
            (self.ctx.state / "state.json").unlink()
        if registered:
            storage.apply(catalog.register(self.ctx, paths, environ={}))
        before = snapshot(self.home, links=True)
        original = Path.resolve
        calls = 0

        def resolve(path, *args, **kwargs):
            nonlocal calls
            calls += 1
            return original(path, *args, **kwargs)

        with patch.object(Path, "resolve", resolve):
            result = manager.inventory(self.ctx, environ={})
        self.assertEqual({row["name"] for row in result["skills"]},
                         {path.name for path in paths})
        self.assertEqual(len(result["library"]), len(paths) if registered else 0)
        if registered:
            identities = {row["source"]: row["source_id"] for row in result["library"]}
            for row in result["skills"]:
                self.assertEqual(row["source_id"], identities[row["path"]])
        self.assertEqual(snapshot(self.home, links=True), before)
        self.assertLess(calls, 40 * len(paths),
                        f"Inventory resolved paths {calls} times for {len(paths)} sources")

    def test_uninitialized_inventory_matching_scales_linearly(self):
        self.assert_inventory_scales(initialized=False, registered=False)

    def test_registered_inventory_matching_scales_linearly(self):
        self.assert_inventory_scales(initialized=True, registered=True)
