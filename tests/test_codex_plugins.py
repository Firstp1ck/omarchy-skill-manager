from __future__ import annotations

import json
from pathlib import Path

from test_manager import Sandbox
from omarchy_skills import manager, storage
from omarchy_skills.common import Context, SkillError, snapshot
from omarchy_skills.skills import discover, validate


class CodexPluginTests(Sandbox):
    def configure(self, *, enabled=True, name="sheets", declared="Spreadsheets", source_type="local"):
        market = self.home / "local-market"
        plugin = market / "plugins" / name
        skill = self.skill(plugin / "skills" / name, declared)
        (plugin / ".codex-plugin").mkdir()
        (plugin / ".codex-plugin/plugin.json").write_text(json.dumps({"name": name, "skills": "./skills/"}))
        (market / ".agents/plugins").mkdir(parents=True)
        (market / ".agents/plugins/marketplace.json").write_text(json.dumps({"name": "sample", "plugins": [{"name": name, "source": {"source": "local", "path": "./plugins/" + name}}]}))
        self.ctx.codex.mkdir(parents=True, exist_ok=True)
        (self.ctx.codex / "config.toml").write_text('[marketplaces.sample]\nsource_type = '+json.dumps(source_type)+'\nsource = '+json.dumps(str(market))+'\n[plugins."'+name+'@sample"]\nenabled = '+str(enabled).lower()+'\n')
        return market, plugin, skill

    def test_enabled_local_plugin_found_with_original_case_and_no_writes(self):
        _, _, skill = self.configure()
        before = snapshot(self.home)
        result = discover(self.ctx)
        item = next(s for s in result.skills if s["name"] == "Spreadsheets")
        self.assertEqual(item["tools"], ["codex"])
        self.assertFalse(item["errors"])
        self.assertTrue(any("Non-standard skill name" in w for w in item["warnings"]))
        self.assertTrue(any("Codex plugin skill" in w for w in item["warnings"]))
        self.assertEqual(item["locations"][0]["source"], "Codex plugin sheets@sample")
        self.assertEqual(snapshot(self.home), before)

    def test_uppercase_skill_links_rechecks_and_unlinks_unchanged(self):
        _, _, skill = self.configure()
        original = (skill / "SKILL.md").read_bytes()
        plan = manager.share(self.ctx, [skill], ["opencode"])
        self.assertTrue(any("Non-standard skill name" in w for w in plan.compatibility_warnings))
        self.assertTrue(any("Codex plugin skill" in w for w in plan.compatibility_warnings))
        storage.apply(plan)
        link = self.ctx.target("opencode") / "Spreadsheets"
        self.assertTrue(link.is_symlink())
        self.assertEqual((link / "SKILL.md").read_bytes(), original)
        self.assertIn("Spreadsheets", manager.state(self.ctx)["skills"])
        storage.apply(manager.update(self.ctx, ["Spreadsheets"]))
        storage.apply(manager.remove(self.ctx, ["Spreadsheets"]))
        self.assertEqual((skill / "SKILL.md").read_bytes(), original)

    def test_disabled_plugin_not_claimed_as_discovered(self):
        self.configure(enabled=False)
        self.assertFalse(discover(self.ctx).skills)

    def test_remote_source_is_not_fetched(self):
        self.configure(source_type="git")
        result = discover(self.ctx)
        self.assertFalse(result.skills)
        self.assertTrue(any("not fetched" in w for w in result.warnings))

    def test_missing_or_bad_metadata_is_visible_warning(self):
        _, plugin, _ = self.configure()
        (plugin / ".codex-plugin/plugin.json").write_text('{invalid}')
        result = discover(self.ctx)
        self.assertFalse(result.skills)
        self.assertTrue(any("Cannot inspect Codex plugin" in w for w in result.warnings))

    def test_declared_skills_cannot_escape_plugin_root(self):
        _, plugin, _ = self.configure()
        (plugin / ".codex-plugin/plugin.json").write_text(json.dumps({"name": "sheets", "skills": str(self.source)}))
        result = discover(self.ctx)
        self.assertFalse(result.skills)
        self.assertTrue(any("escapes" in w for w in result.warnings))

    def test_marketplace_plugin_path_cannot_escape_root(self):
        market, _, _ = self.configure()
        manifest = market / ".agents/plugins/marketplace.json"
        manifest.write_text(json.dumps({"plugins": [{"name": "sheets", "source": {"source": "local", "path": str(self.source)}}]}))
        result = discover(self.ctx)
        self.assertFalse(result.skills)
        self.assertTrue(any("escapes" in w for w in result.warnings))

    def test_project_disable_overrides_global_enable(self):
        self.configure()
        project = self.home / "project"
        (project / ".codex").mkdir(parents=True)
        (project / ".git").mkdir()
        (project / ".codex/config.toml").write_text('[plugins."sheets@sample"]\nenabled = false\n')
        ctx = Context(self.home, self.ctx.config, self.ctx.data, project)
        self.assertFalse(discover(ctx).skills)

    def test_bad_project_enable_does_not_inherit_global_true(self):
        self.configure()
        project = self.home / "project"
        (project / ".codex").mkdir(parents=True)
        (project / ".git").mkdir()
        (project / ".codex/config.toml").write_text('[plugins."sheets@sample"]\nenabled = "yes"\n')
        ctx = Context(self.home, self.ctx.config, self.ctx.data, project)
        result = discover(ctx)
        self.assertFalse(result.skills)
        self.assertTrue(any("boolean" in w for w in result.warnings))

    def test_malformed_project_config_fails_plugin_discovery_closed(self):
        self.configure()
        project = self.home / "project"
        (project / ".codex").mkdir(parents=True)
        (project / ".git").mkdir()
        (project / ".codex/config.toml").write_text('[plugins.\n')
        ctx = Context(self.home, self.ctx.config, self.ctx.data, project)
        result = discover(ctx)
        self.assertFalse(result.skills)
        self.assertTrue(any("Cannot inspect Codex plugin configuration" in w for w in result.warnings))

    def test_custom_codex_home_and_relative_market_source(self):
        market, _, _ = self.configure()
        custom = self.home / "custom-codex"
        custom.mkdir()
        (custom / "config.toml").write_text('[marketplaces.sample]\nsource_type = "local"\nsource = "../local-market"\n[plugins."sheets@sample"]\nenabled = true\n')
        ctx = Context(self.home, self.ctx.config, self.ctx.data, codex_home=custom)
        self.assertEqual([s["name"] for s in discover(ctx).skills], ["Spreadsheets"])

    def test_listed_skill_paths_are_supported_and_deduplicated(self):
        _, plugin, skill = self.configure()
        (plugin / ".codex-plugin/plugin.json").write_text(json.dumps({"name": "sheets", "skills": ["./skills", "./skills/sheets/SKILL.md"]}))
        self.assertEqual(len(discover(self.ctx).skills), 1)

    def test_app_only_plugin_needs_no_skills_folder(self):
        _, plugin, skill = self.configure()
        (plugin / ".codex-plugin/plugin.json").write_text(json.dumps({"name": "sheets", "skills": None, "apps": "./.app.json"}))
        self.assertFalse(discover(self.ctx).skills)

    def test_unsafe_imported_names_are_rejected_but_original_is_reported(self):
        for name in ("../escape", "/absolute", "back\\slash", "wild*card", "a\nname"):
            file = self.source / "SKILL.md"
            file.write_text('---\nname: '+json.dumps(name)+'\ndescription: test\n---\n')
            result = validate(file)
            self.assertEqual(result["name"], name)
            self.assertTrue(result["errors"])

    def test_safe_nonstandard_names_are_warnings_not_rewrites(self):
        for name in ("Presentations", "My Skill", "code_review", "code.review"):
            file = self.source / "SKILL.md"
            text = '---\nname: '+json.dumps(name)+'\ndescription: test\n---\n'
            file.write_text(text)
            result = validate(file)
            self.assertEqual(result["name"], name)
            self.assertFalse(result["errors"])
            self.assertTrue(result["warnings"])
            self.assertEqual(file.read_text(), text)

    def test_new_skill_authoring_remains_portable(self):
        with self.assertRaises(SkillError):
            manager.create(self.ctx, self.home / "Spreadsheets", "Spreadsheets", "test")
