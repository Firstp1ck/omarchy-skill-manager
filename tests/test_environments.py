from __future__ import annotations

import json
import os
import tempfile
import unittest
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from unittest.mock import patch

from omarchy_skills.common import Context, SkillError, TOOLS
from omarchy_skills.environments import (
    Availability, Client, InstanceSpec, LEGACY_IDS, Mode, Operation, Presence,
    RootKind, RuntimeObservation, Scope, Status, VersionEvidence, client_id,
    detect, guard_snapshot,
)


FIXTURES = Path(__file__).parent / "fixtures/environments"


class EnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.home = Path(self.temporary.name)
        self.bin = self.home / "bin"
        self.bin.mkdir()
        self.ctx = Context(self.home, self.home / ".config", self.home / ".local/share")
        self.env = {"PATH": str(self.bin)}

    def scan(self, *instances, ctx=None, env=None):
        return detect(ctx or self.ctx, instances=tuple(instances), environ=self.env if env is None else env)

    def item(self, snapshot, instance_id):
        return next(item for item in snapshot.environments if item.spec.instance_id == instance_id)

    def binary(self, name):
        binary = self.bin / name
        binary.write_text("#!/bin/sh\ntouch NEVER_EXECUTE_CLIENT\nexit 1\n")
        binary.chmod(0o755)
        return binary

    def runtime(self, **changes):
        return replace(RuntimeObservation(
            extension=Presence.PRESENT, extension_active=True, extension_version="0.3.1", utility_version="0.3.3",
            source="Fixture supported host readback", launcher_store_verified=True,
            process_id=431, ownership_marker="t3-v1:431"), **changes)

    def test_membership_fixtures(self):
        fixture = json.loads((FIXTURES / "membership.json").read_text())
        self.assertEqual(fixture["revision"], 1)
        for case in fixture["cases"]:
            with self.subTest(case["name"]), tempfile.TemporaryDirectory(dir=self.home) as root:
                home = Path(root)
                bins = home / "bin"
                bins.mkdir()
                for directory in case["directories"]:
                    (home / directory).mkdir(parents=True, exist_ok=True)
                for name in case["binaries"]:
                    (bins / name).write_text("must not run")
                    (bins / name).chmod(0o755)
                ctx = Context(home, home / ".config", home / ".local/share")
                result = self.scan(ctx=ctx, env={"PATH": str(bins)})
                self.assertEqual([item.spec.instance_id for item in result.configured_local], case["configured"])
                self.assertEqual([item.spec.instance_id for item in result.environments if item.availability is Availability.LOCAL], case["available"])

    def test_default_registry_is_explicit_and_preserves_v1(self):
        result = self.scan()
        self.assertEqual(LEGACY_IDS, TOOLS)
        self.assertEqual({item.spec.client for item in result.environments}, set(Client) - {Client.T3})
        self.assertTrue(all(not capability.authorizes_write for item in result.environments for capability in item.capabilities))
        self.assertEqual(TOOLS, ("pi", "opencode", "claude", "cursor", "codex"))

    def test_binary_is_not_executed_and_version_stays_unknown(self):
        binary = self.binary("codex")
        with patch("subprocess.Popen", side_effect=AssertionError("No client processes")):
            codex = self.item(self.scan(), "codex")
        self.assertEqual(codex.executable.path, binary)
        self.assertEqual(codex.availability, Availability.LOCAL)
        self.assertIsNone(codex.spec.version.value)
        self.assertFalse(any(root.evidence.kind == "directory" for root in codex.roots))
        self.assertFalse((Path.cwd() / "NEVER_EXECUTE_CLIENT").exists())

    def test_explicit_missing_executable_is_retained_unavailable(self):
        spec = InstanceSpec("work-codex", Client.CODEX, executable=self.bin / "missing")
        result = self.scan(spec)
        item = self.item(result, spec.instance_id)
        self.assertTrue(item.configured)
        self.assertEqual(item.availability, Availability.UNAVAILABLE)
        self.assertEqual(item.executable.kind, "missing")
        self.assertIn(item, result.configured_local)

    def test_non_executable_explicit_file_does_not_count_as_installation(self):
        path = self.binary("wrapper")
        path.chmod(0o644)
        item = self.item(self.scan(InstanceSpec("work", Client.PI, executable=path)), "work")
        self.assertEqual(item.availability, Availability.UNAVAILABLE)

    def test_explicit_profile_paths_override_defaults(self):
        config = self.home / "profiles/work"
        extra = self.home / "extra-skills"
        config.mkdir(parents=True)
        spec = InstanceSpec("work", Client.CLAUDE, config_root=config, skill_roots=(extra,),
                            version=VersionEvidence("2.1.260", "Fixture package metadata; not executed"))
        item = self.item(self.scan(spec), "work")
        self.assertEqual(item.roots[0].evidence.path, config / "skills")
        self.assertIn(config / "settings.json", [entry.path for entry in item.configuration])
        self.assertEqual(item.roots[-1].kind, RootKind.EXPLICIT)
        self.assertEqual(item.spec.version.value, "2.1.260")

    def test_context_pi_codex_and_xdg_paths_are_authoritative(self):
        ctx = replace(self.ctx, pi_agent=self.home / "alternate-pi", codex_home=self.home / "alternate-codex", config=self.home / "xdg")
        result = self.scan(ctx=ctx)
        self.assertEqual(self.item(result, "pi").roots[0].evidence.path, ctx.pi / "skills")
        self.assertEqual(self.item(result, "codex").configuration[0].path, ctx.codex / "config.toml")
        self.assertEqual(self.item(result, "opencode").roots[0].evidence.path, ctx.config / "opencode/skills")

    def test_client_specific_launcher_overrides(self):
        env = {**self.env, "CLAUDE_CONFIG_DIR": str(self.home / "claude-work"),
               "OPENCODE_CONFIG_DIR": str(self.home / "oc"), "OPENCODE_CONFIG": str(self.home / "oc-extra.json"),
               "GEMINI_CLI_HOME": str(self.home / "gcli"), "GEMINI_HOME": str(self.home / "agy")}
        result = self.scan(env=env)
        self.assertEqual(self.item(result, "claude").roots[0].evidence.path, self.home / "claude-work/skills")
        self.assertEqual(self.item(result, "opencode").configuration[-1].path, self.home / "oc-extra.json")
        self.assertEqual(self.item(result, "gemini").roots[0].evidence.path, self.home / "gcli/.gemini/skills")
        self.assertEqual(self.item(result, "antigravity-cli").roots[0].evidence.path, self.home / "agy/config/skills")

    def test_omp_named_profile_and_empty_override_precedence(self):
        env = {**self.env, "OMP_PROFILE": "work", "PI_CODING_AGENT_DIR": str(self.home / "pi-separate")}
        self.assertEqual(self.item(self.scan(env=env), "omp").roots[0].evidence.path, self.home / ".omp/profiles/work/agent/skills")
        env = {**env, "OMP_PROFILE": "", "PI_PROFILE": "ignored"}
        self.assertEqual(self.item(self.scan(env=env), "omp").roots[0].evidence.path, self.home / "pi-separate/skills")
        spec = InstanceSpec("omp-other", Client.OMP, profile="other")
        self.assertEqual(self.item(self.scan(spec), "omp-other").roots[0].evidence.path, self.home / ".omp/profiles/other/agent/skills")
        explicit_default = InstanceSpec("omp-default", Client.OMP, profile="default")
        env = {**self.env, "OMP_PROFILE": "work"}
        result = self.scan(explicit_default, env=env)
        self.assertEqual(self.item(result, "omp").profile, "work")
        self.assertEqual(self.item(result, "omp-default").profile, "default")
        self.assertEqual(self.item(result, "omp-default").roots[0].evidence.path, self.home / ".omp/agent/skills")

    def test_omp_native_yaml_and_overlay_configuration_is_captured(self):
        config = self.home / ".omp/agent/config.yml"
        config.parent.mkdir(parents=True)
        config.write_text("skills:\n  ignoredSkills: [hidden]\n")
        overlay = self.home / "overlay.yml"
        overlay.write_text("skills:\n  enabled: false\n")
        result = self.scan(env={**self.env, "PI_CONFIG_FILES": str(overlay)})
        item = self.item(result, "omp")
        self.assertIn(config, [record.path for record in item.configuration])
        self.assertIsNotNone(next(record.digest for record in item.configuration if record.path == config))
        self.assertIn(overlay, [record.path for record in item.configuration])

    def test_documented_project_ancestor_candidates_respect_client_boundary(self):
        repo = self.home / "repo"
        project = repo / "nested"
        project.mkdir(parents=True)
        (repo / ".git").mkdir()
        result = self.scan(ctx=replace(self.ctx, project=project))
        codex = self.item(result, "codex")
        project_roots = [root.evidence.path for root in codex.roots if root.scope is Scope.PROJECT]
        self.assertEqual(project_roots, [project / ".agents/skills", repo / ".agents/skills"])
        opencode = self.item(result, "opencode")
        self.assertIn(Path("/.opencode/skills"), [root.evidence.path for root in opencode.roots])

    def test_manual_app_config_does_not_invent_a_skill_loader(self):
        config = self.home / "app-profile"
        config.mkdir()
        spec = InstanceSpec("app-work", Client.CHATGPT_LOCAL, config_root=config)
        item = self.item(self.scan(spec), "app-work")
        self.assertEqual(item.roots, ())
        self.assertTrue(item.configured)
        self.assertEqual(item.availability, Availability.MANUAL)

    def test_shared_roots_only_report_configured_readers(self):
        shared = self.home / ".agents/skills"
        shared.mkdir(parents=True)
        self.binary("codex")
        self.binary("gemini")
        result = self.scan()
        self.assertEqual(result.readers_for(shared / "example/SKILL.md"), ("codex", "gemini"))
        self.assertNotIn("pi", result.readers_for(shared))

    def test_unreadable_shared_root_does_not_instantiate_possible_readers(self):
        shared = self.home / ".agents"
        shared.symlink_to(shared, target_is_directory=True)
        result = self.scan()
        self.assertFalse(result.configured_local)
        self.assertTrue(self.item(result, "pi").warnings)
        with self.assertRaisesRegex(SkillError, "reader lookup"):
            result.readers_for(shared)

    def test_physical_root_aliases_preserve_both_reader_identities(self):
        physical = self.home / "shared"
        physical.mkdir()
        pi = self.home / ".pi/agent"
        pi.mkdir(parents=True)
        (pi / "skills").symlink_to(physical, target_is_directory=True)
        other = self.home / "omp-skills"
        other.symlink_to(physical, target_is_directory=True)
        spec = InstanceSpec("omp-work", Client.OMP, skill_roots=(other,))
        result = self.scan(spec)
        self.assertEqual(result.readers_for(physical), ("omp-work", "pi"))
        self.assertEqual(result.readers_for(pi / "skills"), ("omp-work", "pi"))

    def test_preview_is_deterministic_and_json_serializable(self):
        spec = InstanceSpec("work", Client.PI, mode=Mode.TUI)
        before, after = self.scan(spec), self.scan(spec)
        self.assertEqual(before.as_dict(), after.as_dict())
        self.assertEqual(before.fingerprint, after.fingerprint)
        json.dumps(before.as_dict())
        guard_snapshot(before, after)

    def test_new_installation_invalidates_membership_snapshot(self):
        before = self.scan()
        self.binary("omp")
        with self.assertRaisesRegex(SkillError, "evidence changed"):
            guard_snapshot(before, self.scan())

    def test_configuration_content_change_invalidates_preview(self):
        config = self.home / ".pi/agent/settings.json"
        config.parent.mkdir(parents=True)
        config.write_text('{"skills":[]}')
        before = self.scan()
        config.write_text('{"skills":["other"]}')
        self.assertNotEqual(self.item(before, "pi").configuration[0].digest,
                            self.item(self.scan(), "pi").configuration[0].digest)
        with self.assertRaises(SkillError):
            guard_snapshot(before, self.scan())

    def test_client_config_root_identity_is_part_of_detection_evidence(self):
        config = self.home / ".pi/agent"
        config.mkdir(parents=True)
        before = self.scan()
        config.rename(self.home / "old-agent")
        config.mkdir()
        with self.assertRaises(SkillError):
            guard_snapshot(before, self.scan())

    def test_symlink_retarget_and_root_addition_invalidate_preview(self):
        first, second = self.home / "first", self.home / "second"
        first.mkdir()
        second.mkdir()
        config = self.home / ".pi/agent"
        config.parent.mkdir()
        config.symlink_to(first, target_is_directory=True)
        before = self.scan()
        config.unlink()
        config.symlink_to(second, target_is_directory=True)
        with self.assertRaises(SkillError):
            guard_snapshot(before, self.scan())
        before = self.scan()
        (second / "skills").mkdir()
        with self.assertRaises(SkillError):
            guard_snapshot(before, self.scan())

    def test_oversized_and_special_configuration_is_not_read(self):
        config = self.home / ".pi/agent/settings.json"
        config.parent.mkdir(parents=True)
        config.write_bytes(b"x" * (256 * 1024 + 1))
        item = self.item(self.scan(), "pi")
        self.assertIsNone(item.configuration[0].digest)
        self.assertIn("cannot be fingerprinted", item.configuration[0].error)
        config.unlink()
        os.mkfifo(config)
        item = self.item(self.scan(), "pi")
        self.assertEqual(item.configuration[0].kind, "special")

    def test_relative_path_entries_and_empty_path_do_not_search_cwd(self):
        result = self.scan(env={"PATH": ":.:relative"})
        self.assertFalse(result.configured_local)
        with self.assertRaisesRegex(SkillError, "PATH exceeds"):
            self.scan(env={"PATH": ":".join([str(self.bin)] * 65)})

    def test_unknown_environment_secrets_are_not_captured(self):
        result = self.scan(env={**self.env, "SECRET_TOKEN": "never record"})
        self.assertNotIn("never record", json.dumps(result.as_dict()))

    def test_runtime_mode_fixture(self):
        fixture = json.loads((FIXTURES / "runtime-modes.json").read_text())
        self.assertEqual((fixture["extension"], fixture["utility"]), ("0.3.1", "0.3.3"))
        for case in fixture["cases"]:
            with self.subTest(case):
                t3 = case["client"] == "t3"
                spec = InstanceSpec("runtime", Client(case["client"]), mode=Mode(case["mode"]), runtime=self.runtime(),
                                    execution_client=Client(case["execution_client"]) if t3 else None,
                                    provider_instance="pi-primary" if t3 else None)
                item = self.item(self.scan(spec), "runtime")
                self.assertEqual(item.runtime.candidate_status.value, case["status"])
                self.assertFalse(item.capability(Operation.RUNTIME_PROFILE).authorizes_write)

    def test_owned_t3_rpc_needs_exact_self_pid_marker(self):
        for marker in (None, "t3-v1:430", "t3-v1:431-child"):
            with self.subTest(marker=marker):
                spec = InstanceSpec("t3-work", Client.T3, execution_client=Client.PI, provider_instance="primary",
                                    mode=Mode.RPC, runtime=self.runtime(ownership_marker=marker))
                item = self.item(self.scan(spec), "t3-work")
                self.assertEqual(item.runtime.candidate_status, Status.UNSUPPORTED)
                self.assertTrue(any("Pi Context" in layer for layer in item.external_layers))

    def test_present_sources_do_not_imply_extension_activation(self):
        for observation in (RuntimeObservation(), self.runtime(extension_active=None),
                            self.runtime(extension=Presence.DISABLED), self.runtime(extension_version="0.3.2"),
                            self.runtime(launcher_store_verified=False)):
            item = self.item(self.scan(InstanceSpec("work", Client.PI, mode=Mode.TUI, runtime=observation)), "work")
            self.assertNotEqual(item.runtime.candidate_status, Status.CANDIDATE)

    def test_runtime_store_is_independent_of_agent_dir_and_physical_aliases(self):
        self.binary("pi")
        self.binary("omp")
        ctx = replace(self.ctx, pi_agent=self.home / "isolated-pi")
        result = self.scan(ctx=ctx)
        store = self.home / ".pi/webui/settings.json"
        self.assertEqual(self.item(result, "pi").runtime.store.path, store)
        self.assertEqual(result.policy_consumers(store), ("omp", "pi"))
        env = {**self.env, "PI_WEBUI_SETTINGS_FILE": str(self.home / "isolated-policy.json")}
        result = self.scan(ctx=ctx, env=env)
        self.assertEqual(result.policy_consumers(self.home / "isolated-policy.json"), ("omp", "pi"))
        separate = InstanceSpec("work", Client.PI, policy_store=self.home / "separate.json")
        result = self.scan(separate)
        self.assertEqual(result.policy_consumers(self.home / "separate.json"), ("work",))
        self.assertFalse(self.item(result, "work").runtime.observation.launcher_store_verified)

    def test_runtime_whitelist_scope_refresh_and_identity_contract(self):
        result = self.scan(InstanceSpec("work", Client.PI, mode=Mode.TUI, runtime=self.runtime()))
        pi = self.item(result, "work").runtime
        self.assertEqual(pi.precedence, ("session-branch", "exact-provider-model", "global", "native-runtime-default"))
        self.assertNotIn("project", pi.scopes)
        self.assertIn("[] selects none", pi.inherit)
        self.assertIn("External saves", pi.policy_refresh)
        self.assertIn("rediscover", pi.identity)
        self.assertIn("native admitted", self.item(result, "omp").runtime.identity)

    def test_project_runtime_control_blocks_without_user_default_write(self):
        project = self.home / "project"
        project.mkdir()
        ctx = replace(self.ctx, project=project)
        spec = InstanceSpec("work", Client.PI, mode=Mode.TUI, scope=Scope.PROJECT, runtime=self.runtime())
        item = self.item(self.scan(spec, ctx=ctx), "work")
        self.assertEqual(item.runtime.candidate_status, Status.UNSUPPORTED)
        self.assertIn("no project", item.runtime.reason)
        self.assertTrue(any(root.scope is Scope.PROJECT for root in item.roots))
        self.assertTrue(all(root.scope is Scope.PROJECT for root in item.roots if root.destination_candidate))
        self.assertFalse(next(root.destination_candidate for root in item.roots if root.evidence.path == self.ctx.pi / "skills"))

    def test_native_no_skills_does_not_become_runtime_candidate(self):
        spec = InstanceSpec("work", Client.PI, mode=Mode.TUI, runtime=self.runtime(native_no_skills=True))
        self.assertEqual(self.item(self.scan(spec), "work").runtime.candidate_status, Status.UNSUPPORTED)

    def test_model_provider_does_not_select_host_adapter(self):
        spec = InstanceSpec("work", Client.PI, runtime=RuntimeObservation(model_provider="gemini", model_id="gemini-4-neon"))
        item = self.item(self.scan(spec), "work")
        self.assertEqual(item.spec.client, Client.PI)
        self.assertEqual(item.roots[0].evidence.path, self.ctx.pi / "skills")

    def test_user_t3_antigravity_excludes_standalone_cli_global_root(self):
        spec = InstanceSpec("t3-agy", Client.T3, execution_client=Client.ANTIGRAVITY_CLI,
                            provider_instance="agy")
        result = self.scan(spec)
        self.assertEqual([root.evidence.path for root in self.item(result, "t3-agy").roots], [
            self.home / ".gemini/config/skills", self.home / ".gemini/antigravity-cli/skills"])
        self.assertNotIn("t3-agy", result.readers_for(self.home / ".gemini/skills/example/SKILL.md"))
        standalone = self.scan(InstanceSpec("standalone-agy", Client.ANTIGRAVITY_CLI))
        self.assertIn("standalone-agy", standalone.readers_for(self.home / ".gemini/skills/example/SKILL.md"))

    def test_t3_antigravity_uses_driver_order_without_global_agents(self):
        project = self.home / "project"
        project.mkdir()
        spec = InstanceSpec("t3-agy", Client.T3, execution_client=Client.ANTIGRAVITY_CLI,
                            provider_instance="agy", scope=Scope.PROJECT)
        item = self.item(self.scan(spec, ctx=replace(self.ctx, project=project)), "t3-agy")
        self.assertEqual([root.evidence.path for root in item.roots], [
            self.home / ".gemini/config/skills", project / ".gemini/skills",
            self.home / ".gemini/antigravity-cli/skills", project / ".agents/skills", project / ".agent/skills"])
        self.assertFalse(any(root.destination_candidate for root in item.roots))
        self.assertFalse(item.configuration)

    def test_remote_instances_are_retained_without_probing_their_paths(self):
        spec = InstanceSpec("remote", Client.PI, host="vps", config_root=Path("/remote/private"))
        result = self.scan(spec)
        item = self.item(result, "remote")
        self.assertTrue(item.configured)
        self.assertNotIn(item, result.configured_local)
        self.assertEqual(item.roots, ())
        self.assertIsNone(item.runtime)

    def test_manual_cloud_surfaces_remain_visible(self):
        result = self.scan(InstanceSpec("chatgpt-account", Client.CHATGPT_ACCOUNT, scope=Scope.ACCOUNT))
        self.assertEqual(self.item(result, "chatgpt-account").availability, Availability.CLOUD)
        self.assertEqual(self.item(result, "chatgpt-local").availability, Availability.MANUAL)
        self.assertEqual(self.item(result, "claude-code-desktop").availability, Availability.MANUAL)
        self.assertEqual(self.item(result, "gemini-consumer").capability(Operation.ACCOUNT_SYNC).status, Status.MANUAL)
        self.assertFalse(result.configured_local)

    def test_aliases_are_explicit_and_legacy_ids_unchanged(self):
        for alias, expected in (("codex-cli", Client.CODEX), ("claude-code", Client.CLAUDE),
                                ("gemini-cli", Client.GEMINI), ("oh-my-pi", Client.OMP)):
            self.assertEqual(client_id(alias), expected)
        for legacy in LEGACY_IDS:
            self.assertEqual(client_id(legacy).value, legacy)
        for value in ("gemini-model", "antigravity", "", [], None):
            with self.assertRaises(SkillError):
                client_id(value)

    def test_invalid_instance_scope_mode_and_bounds_fail(self):
        constructors = [
            lambda: InstanceSpec("../escape", Client.PI),
            lambda: InstanceSpec("pi", Client.GEMINI),
            lambda: InstanceSpec("work", "pi"),
            lambda: InstanceSpec("work", Client.PI, scope="project"),
            lambda: InstanceSpec("work", Client.PI, mode="tui"),
            lambda: InstanceSpec("work", Client.PI, mode=Mode.IDE),
            lambda: InstanceSpec("work", Client.CURSOR, mode=Mode.RPC),
            lambda: InstanceSpec("work", Client.T3),
            lambda: InstanceSpec("work", Client.PI, provider_instance="other"),
            lambda: InstanceSpec("work", Client.CLAUDE_APP),
            lambda: InstanceSpec("work", Client.PI, config_root=Path("relative")),
            lambda: InstanceSpec("work", Client.PI, profile="../work"),
            lambda: InstanceSpec("work", Client.PI, skill_roots=[]),
            lambda: RuntimeObservation(process_id=True),
            lambda: RuntimeObservation(native_no_skills=1),
            lambda: RuntimeObservation(model_id="without-provider"),
            lambda: RuntimeObservation(extension="present"),
        ]
        for constructor in constructors:
            with self.subTest(constructor=constructor), self.assertRaises(SkillError):
                constructor()
        with self.assertRaises(SkillError):
            self.scan(InstanceSpec("work", Client.PI), InstanceSpec("work", Client.PI))
        with self.assertRaises(SkillError):
            self.scan(InstanceSpec("work", Client.PI, scope=Scope.PROJECT))
        with self.assertRaises(SkillError):
            self.scan(env={**self.env, "OMP_PROFILE": "../escape"})

    def test_records_are_immutable_and_validate_collections(self):
        result = self.scan()
        item = self.item(result, "pi")
        with self.assertRaises(FrozenInstanceError):
            item.configured = True
        with self.assertRaises(SkillError):
            replace(item, roots=[])
        with self.assertRaises(SkillError):
            replace(item, capabilities=())
        with self.assertRaises(SkillError):
            replace(result, inputs=[["PATH", "bad"]])
        with self.assertRaises(SkillError):
            replace(item.runtime, scopes=("project",))
        with self.assertRaises(SkillError):
            replace(item.roots[0], scope="user")


if __name__ == "__main__":
    unittest.main()
