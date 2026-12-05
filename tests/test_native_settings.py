from __future__ import annotations

import copy
import json
import tomllib
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from omarchy_skills import jsonc
from omarchy_skills.common import SkillError
from omarchy_skills.native_settings import (
    FORMATS, MAX_TEXT_BYTES, NativeSettingsError, Selector, VersionContract,
    plan_edit, validate_records,
)

FIXTURES = Path(__file__).parent / "fixtures/native_settings"
VERSIONS = {"codex": "0.174.0", "claude": "2.1.337", "pi": "1.8.0", "gemini": "0.71.1",
            "opencode-v1": "1.19.6", "opencode-v2": "2.0.0"}


def contract(client):
    return VersionContract(client, VERSIONS[client], FORMATS[client], "Fixture contract, not release enforcement evidence")


def selector(client, name="imported_name.v2"):
    if client in ("codex", "pi"):
        return Selector("path", f"/fixtures/skills/{name}/SKILL.md")
    return Selector("id" if client == "opencode-v2" else "name", name)


class NativeSettingsTests(unittest.TestCase):
    def edit(self, client, text, selected=None, *, enabled=False, records=(), profile="fixture:user"):
        return plan_edit(contract(client), text, [selected or selector(client)],
                         enabled=enabled, profile=profile, records=records)

    def assertRejected(self, reason, function, *args, **kwargs):
        with self.assertRaises(NativeSettingsError) as raised:
            function(*args, **kwargs)
        self.assertEqual(raised.exception.reason, reason)

    def test_non_lifo_preserves_other_exclusions_and_external_edits(self):
        for client in VERSIONS:
            with self.subTest(client=client):
                fixture = FIXTURES / (client + (".toml" if client == "codex" else ".jsonc"))
                original = fixture.read_text()
                a, b = selector(client, "A_imported"), selector(client, "B.v2")
                off_a = self.edit(client, original, a)
                off_b = self.edit(client, off_a.text, b, records=off_a.records)
                external = off_b.text.replace("keep-external", "keep-new-external")
                on_a = self.edit(client, external, a, enabled=True, records=off_b.records)
                self.assertIn("keep-new-external", on_a.text)
                self.assertIn("// user comment" if client != "codex" else "# user comment", on_a.text)
                self.assertEqual(len(on_a.records), 1)
                self.assertEqual(on_a.records[0]["selector"]["value"], b.value)
                # B's unchanged ownership must still validate after A is removed.
                off_b_again = self.edit(client, on_a.text, b, records=on_a.records)
                self.assertEqual(on_a.text, off_b_again.text)
                on_b = self.edit(client, on_a.text, b, enabled=True, records=on_a.records)
                self.assertEqual(on_b.records, ())
                data = tomllib.loads(on_b.text) if client == "codex" else jsonc.loads(on_b.text)
                self.assertEqual(data["theme"], "keep-new-external")
                self.assertNotIn(a.value, on_b.text)
                self.assertNotIn(b.value, on_b.text)

    def test_missing_settings_and_enable_does_not_create_file(self):
        for client in VERSIONS:
            with self.subTest(client=client):
                result = self.edit(client, None, enabled=True)
                self.assertIsNone(result.text)
                self.assertEqual(result.records, ())
                disabled = self.edit(client, None)
                self.assertTrue(disabled.records[0]["owned"])
                self.assertFalse(disabled.records[0]["prior_present"])
                self.edit(client, disabled.text, enabled=True, records=disabled.records)

    def test_user_deny_is_borrowed_and_never_erased(self):
        for client in VERSIONS:
            with self.subTest(client=client):
                off = self.edit(client, None)
                borrowed = self.edit(client, off.text)
                self.assertFalse(borrowed.records[0]["owned"])
                self.assertEqual(borrowed.text, off.text)
                on = self.edit(client, borrowed.text, enabled=True, records=borrowed.records)
                self.assertEqual(on.text, off.text)
                self.assertTrue(on.impacts[0]["remaining_unmanaged_exclusion"])
                self.assertEqual(on.records, ())

    def test_prior_scalar_restored_without_touching_comment_or_other_fields(self):
        cases = {
            "claude": '{"skillOverrides":{"imported_name.v2": /* prior */ "name-only", "admin":"off"}}',
            "opencode-v1": '{"permission":{"skill":{"imported_name.v2": /* prior */ "ask", "*":"deny"}}}',
            "opencode-v2": '{"permissions":[{"action":"skill", "resource":"imported_name.v2", "effect": /* prior */ "ask"}, {"action":"skill","resource":"*","effect":"deny"}]}',
        }
        for client, original in cases.items():
            with self.subTest(client=client):
                off = self.edit(client, original)
                self.assertTrue(off.records[0]["prior_present"])
                enabled = self.edit(client, off.text, enabled=True, records=off.records)
                self.assertEqual(enabled.text, original)

    def test_target_drift_refuses_disable_and_enable(self):
        for client in VERSIONS:
            with self.subTest(client=client):
                off = self.edit(client, None)
                replacements = {"codex": ("enabled = false", "enabled = true"),
                                "claude": ('"off"', '"on"'), "pi": ("-/fixtures/", "+/fixtures/"),
                                "gemini": ("imported_name.v2", "changed-name"),
                                "opencode-v1": ('"deny"', '"ask"'), "opencode-v2": ('"deny"', '"allow"')}
                before, after = replacements[client]
                changed = off.text.replace(before, after)
                for enabled in (False, True):
                    self.assertRejected("entry-drift", self.edit, client, changed, enabled=enabled, records=off.records)

    def test_unrelated_entry_drift_does_not_block_target_operation(self):
        for client in VERSIONS:
            with self.subTest(client=client):
                a, b = selector(client, "A"), selector(client, "B")
                off_a = self.edit(client, None, a)
                off_b = self.edit(client, off_a.text, b, records=off_a.records)
                changed_value = b.value.replace("/B/", "/B_changed/") if b.kind == "path" else b.value + "_changed"
                external = off_b.text.replace(b.value, changed_value)
                result = self.edit(client, external, a, enabled=True, records=off_b.records)
                self.assertIn(changed_value, result.text)
                self.assertEqual(result.records[0], off_b.records[1])

    def test_serializable_records_defensively_copied(self):
        result = self.edit("claude", None)
        serialized = json.loads(json.dumps(result.as_dict()))
        result2 = self.edit("claude", result.text, enabled=True, records=serialized["records"])
        self.assertEqual(result2.records, ())
        serialized["records"][0]["expected"] = "on"
        self.assertEqual(result.records[0]["expected"], "off")

    def test_record_validation_rejects_replay_and_malformed_values(self):
        good = self.edit("claude", None).records[0]
        changes = [({"owned": 1}, "invalid-record"), ({"revision": True}, "invalid-record"),
                   ({"profile": "other"}, "record-context"), ({"version": "2.1.260"}, "record-context"),
                   ({"client": "pi"}, "record-context"), ({"format_id": "other"}, "record-context"),
                   ({"expected": "on"}, "invalid-record"), ({"prior_present": True}, "invalid-record"),
                   ({"prior": "on"}, "invalid-record"), ({"surprise": True}, "invalid-record"),
                   ({"selector": {"kind": "name", "value": "*"}}, "invalid-selector")]
        for changeset, reason in changes:
            with self.subTest(changeset=changeset):
                changed = copy.deepcopy(good)
                changed.update(changeset)
                self.assertRejected(reason, validate_records, contract("claude"), "fixture:user", [changed])
        self.assertRejected("duplicate-record", validate_records, contract("claude"), "fixture:user", [good, good])
        for records in (None, "records", {}, iter([good])):
            self.assertRejected("invalid-record", validate_records, contract("claude"), "fixture:user", records)

    def test_codex_records_use_typed_boolean_not_integer(self):
        good = copy.deepcopy(self.edit("codex", None).records[0])
        good["expected"]["enabled"] = 0
        self.assertRejected("invalid-record", validate_records, contract("codex"), "fixture:user", [good])

    def test_codex_preserves_external_ordered_name_rules(self):
        original = '# user comment\n[[skills.config]]\nname = "common"\nenabled = false\n'
        result = self.edit("codex", original)
        data = tomllib.loads(result.text)
        self.assertEqual(data["skills"]["config"][0], {"name": "common", "enabled": False})
        self.assertEqual(result.impacts[0]["match_scope"], "path")
        self.assertIn("verify-ordered-selector-impact", result.conditions)
        on = self.edit("codex", result.text, enabled=True, records=result.records)
        self.assertEqual(on.text, original)

    def test_codex_name_selector_reports_name_wide_effect(self):
        result = self.edit("codex", "", Selector("name", "Imported_Name.v2"))
        self.assertEqual(result.records[0]["expected"], {"name": "Imported_Name.v2", "enabled": False})
        self.assertEqual(result.impacts[0]["match_scope"], "all-matching-native-identities")

    def test_codex_refuses_inline_array_existing_enable_and_duplicate(self):
        selected = selector("codex")
        text = f'[[skills.config]]\npath = {json.dumps(selected.value)}\nenabled = true\n'
        self.assertRejected("entry-conflict", self.edit, "codex", text)
        self.assertRejected("ambiguous-entry", self.edit, "codex", text + text)
        self.assertRejected("unsupported-format", self.edit, "codex", '[skills]\nconfig = []\n')
        self.assertRejected("unsupported-shape", self.edit, "codex", '[[skills.config]]\nname="x"\npath="/x/SKILL.md"\nenabled=false\n')

    def test_codex_owned_block_comment_drift_and_table_extension_refused(self):
        off = self.edit("codex", "")
        changed = off.text.replace("enabled = false", "# external comment\nenabled = false")
        self.assertRejected("entry-drift", self.edit, "codex", changed, enabled=True, records=off.records)
        changed = off.text + 'extra = "external"\n'
        self.assertRejected("unsupported-shape", self.edit, "codex", changed, enabled=True, records=off.records)

    def test_codex_external_child_table_cannot_be_reparented_by_removal(self):
        off = self.edit("codex", "")
        changed = off.text + '[skills.config.nested]\nvalue = "external"\n'
        self.assertRejected("unsupported-shape", self.edit, "codex", changed, enabled=True, records=off.records)

    def test_jsonc_comments_inside_owned_array_rule_refuse_removal(self):
        off = self.edit("opencode-v2", None)
        changed = off.text.replace('"effect": "deny"', '"effect": /* external */ "deny"')
        self.assertRejected("unsupported-format", self.edit, "opencode-v2", changed, enabled=True, records=off.records)

    def test_opencode_v2_uses_id_and_never_writes_legacy_field(self):
        original = '{"permission":{"skill":{"display-label":"deny"}},"permissions":[]}'
        result = self.edit("opencode-v2", original, Selector("id", "path-id"))
        data = jsonc.loads(result.text)
        self.assertEqual(data["permissions"], [{"action": "skill", "resource": "path-id", "effect": "deny"}])
        self.assertEqual(data["permission"], {"skill": {"display-label": "deny"}})
        self.assertRejected("invalid-selector", self.edit, "opencode-v2", original, Selector("name", "display-label"))
        self.assertRejected("version-shape-conflict", self.edit, "opencode-v1", original)

    def test_opencode_v2_preserves_rule_order_and_reports_precedence_gate(self):
        original = '{"permissions":[{"action":"*","resource":"*","effect":"deny"},{"action":"skill","resource":"other","effect":"allow"}]}'
        result = self.edit("opencode-v2", original)
        self.assertEqual(jsonc.loads(result.text)["permissions"][:2], jsonc.loads(original)["permissions"])
        self.assertIn("verify-ordered-selector-impact", result.conditions)
        on = self.edit("opencode-v2", result.text, enabled=True, records=result.records)
        self.assertEqual(jsonc.loads(on.text), jsonc.loads(original))

    def test_opencode_v2_cannot_shadow_legacy_only_restrictions(self):
        for original in ('{"permission":{"skill":{"*":"deny"},"edit":"deny"}}',
                         '{"tools":{"skill":false}}'):
            self.assertRejected("version-shape-conflict", self.edit, "opencode-v2", original)

    def test_local_policy_reports_competing_selectors_and_agent_overrides(self):
        original = '{"permissions":[{"action":"skill","resource":"*","effect":"deny"}],"agents":{"custom":{"permissions":[]}}}'
        result = self.edit("opencode-v2", original)
        self.assertEqual(result.local_policy["entries"], jsonc.loads(original)["permissions"])
        self.assertIn("resolve-agent-permission-overrides", result.conditions)
        result = self.edit("codex", '[[skills.config]]\nname="all-matches"\nenabled=false\n')
        self.assertEqual(result.local_policy["ordered_entries"], [{"name": "all-matches", "enabled": False}])
        self.assertIn("resolve-codex-name-path-overlap", result.conditions)

    def test_opencode_duplicate_rule_identity_is_ambiguous(self):
        original = '{"permissions":[{"action":"skill","resource":"x","effect":"deny"},{"action":"skill","resource":"x","effect":"allow"}]}'
        self.assertRejected("ambiguous-entry", self.edit, "opencode-v2", original)

    def test_qualified_and_imported_names_remain_exact(self):
        for client in ("claude", "gemini", "opencode-v1", "opencode-v2"):
            for name in ("imported_name.v2", "team:review", "@org/review", "Übersicht"):
                with self.subTest(client=client, name=name):
                    kind = "id" if client == "opencode-v2" else "name"
                    result = self.edit(client, None, Selector(kind, name))
                    self.assertEqual(result.records[0]["selector"]["value"], name)
                    if client == "claude":
                        self.assertIn("non-plugin-skills-only", result.conditions)
                        self.assertIn("resolve-qualified-names-and-aliases", result.conditions)

    def test_invalid_selectors_and_typed_boundaries(self):
        for selected in (Selector("name", "*"), Selector("name", "a?b"), Selector("name", "\n"),
                         Selector("name", "${EXPAND}"), Selector("name", ""), Selector([], "name"),
                         Selector("name", "\ud800"), None, {"kind": "name", "value": "x"}):
            with self.subTest(selector=selected):
                # Call directly because the convenience helper defaults a missing selector.
                with self.assertRaises(NativeSettingsError):
                    plan_edit(contract("claude"), None, [selected], enabled=False, profile="fixture:user")
        for path in ("relative/SKILL.md", "/path/../other/SKILL.md", "/path/*/SKILL.md", "/path/skill.md"):
            self.assertRejected("invalid-selector", self.edit, "codex", None, Selector("path", path))
        self.assertRejected("invalid-selector", self.edit, "pi", None, Selector("package", "npm:some-package"))
        self.assertRejected("invalid-selector", self.edit, "claude", None, Selector("plugin", "team:review"))
        for selected in ([], "name", {}, iter([selector("claude")]), [selector("claude")] * 129):
            self.assertRejected("invalid-input", plan_edit, contract("claude"), None, selected, enabled=False, profile="fixture:user")
        self.assertRejected("invalid-input", self.edit, "claude", None, enabled=1)
        self.assertRejected("invalid-input", self.edit, "claude", b"{}")
        self.assertRejected("too-large", self.edit, "claude", " " * (MAX_TEXT_BYTES + 1))

    def test_windows_absolute_skill_paths_are_preserved(self):
        selected = Selector("path", r"C:\fixtures\Imported_Name\SKILL.md")
        result = self.edit("codex", "", selected)
        self.assertEqual(tomllib.loads(result.text)["skills"]["config"][0]["path"], selected.value)
        self.edit("codex", result.text, selected, enabled=True, records=result.records)

    def test_unknown_version_format_and_client_fail_closed(self):
        for client in VERSIONS:
            for version in (None, "", "unknown", "1", "1.0.0-beta", "9999999.0.0", "01.8.0"):
                with self.subTest(client=client, version=version):
                    self.assertRejected("unsupported-version", plan_edit, replace(contract(client), version=version), None,
                                        [selector(client)], enabled=False, profile="fixture:user")
        for client, version in (("codex", "0.173.0"), ("pi", "1.7.0"), ("gemini", "0.70.0"),
                                ("claude", "2.1.259"), ("opencode-v1", "2.0.0"), ("opencode-v2", "1.19.6")):
            self.assertRejected("unsupported-version", plan_edit, replace(contract(client), version=version), None,
                                [selector(client)], enabled=False, profile="fixture:user")
        self.assertRejected("unsupported-format", plan_edit, replace(contract("pi"), format_id="other"), None,
                            [selector("pi")], enabled=False, profile="fixture:user")
        for client in ("cursor", "antigravity-app", "chatgpt-account", "claude-app"):
            self.assertRejected("unsupported-client", plan_edit, VersionContract(client, "1.0.0", "unknown", "evidence"), None,
                                [Selector("name", "x")], enabled=False, profile="fixture:user")
        self.assertRejected("unsupported-format", plan_edit, VersionContract("omp", "19.4.4", "yaml", "evidence"), "skills:\n  ignoredSkills: []\n",
                            [Selector("name", "x")], enabled=False, profile="fixture:user")

    def test_invalid_and_unsupported_shapes_are_rejected_even_for_enable(self):
        cases = {"claude": ['{"skillOverrides": []}', '{"skillOverrides":{"x":true}}', '{"skillOverrides":{"x":"unknown"}}'],
                 "pi": ['{"skills":{}}', '{"skills":[1]}', '{"skills":["x","x"]}'],
                 "gemini": ['{"skills":[]}', '{"skills":{"disabled":[false]}}', '{"skills":{"disabled":null}}'],
                 "opencode-v1": ['{"permission":"deny"}', '{"permission":{"skill":"deny"}}'],
                 "opencode-v2": ['{"permissions":{}}', '{"permissions":[{"action":"skill","resource":"x","effect":false}]}',
                                 '{"permissions":[{"action":"skill","resource":"x","effect":"deny","unknown":true}]}']}
        for client, cases_for_client in cases.items():
            for text in cases_for_client + ['[]', '', '{"a":1,"a":2}', '{"a":']:
                with self.subTest(client=client, text=text):
                    with self.assertRaises(NativeSettingsError):
                        self.edit(client, text, enabled=True)

    def test_native_entry_limits_and_escaped_controls_fail_closed(self):
        for client, text in (("claude", '{"skillOverrides":{"bad\\u0000name":"off"}}'),
                             ("pi", '{"skills":["-bad\\u0000path"]}'),
                             ("opencode-v2", '{"permissions":[{"action":"skill","resource":"bad\\u0000id","effect":"deny"}]}')):
            with self.subTest(client=client), self.assertRaises(NativeSettingsError):
                self.edit(client, text)
        self.assertRejected("unsupported-shape", self.edit, "pi", json.dumps({"skills": [str(i) for i in range(4097)]}))

    def test_duplicate_requested_selectors_and_cross_profile_records_refuse(self):
        selected = selector("claude")
        self.assertRejected("duplicate-selector", plan_edit, contract("claude"), None,
                            [selected, selected], enabled=False, profile="fixture:user")
        disabled = self.edit("claude", None)
        self.assertRejected("record-context", self.edit, "claude", disabled.text, records=disabled.records, profile="fixture:project")

    def test_valid_empty_lists_and_comment_only_toml(self):
        for client, original in (("pi", '{"skills":[]}'), ("gemini", '{"skills":{"disabled":[]}}'),
                                 ("opencode-v2", '{"permissions":[]}'), ("codex", '# only a user comment\n')):
            with self.subTest(client=client):
                disabled = self.edit(client, original)
                enabled = self.edit(client, disabled.text, enabled=True, records=disabled.records)
                parse = tomllib.loads if client == "codex" else jsonc.loads
                self.assertEqual(parse(enabled.text), parse(original))

    def test_pure_api_never_reads_files_or_executes_clients(self):
        with patch("builtins.open", side_effect=AssertionError("No filesystem")), patch("subprocess.Popen", side_effect=AssertionError("No clients")):
            for client in VERSIONS:
                result = self.edit(client, None)
                self.assertIn("verify-runtime-overrides", result.conditions)
                self.assertIn("no client enforcement", result.warnings[0])


class JsoncRemovalTests(unittest.TestCase):
    def test_arrays_preserve_comments_for_first_middle_last_and_trailing_items(self):
        texts = ['[ /* before */ "a", // after a\n "b", /* before c */ "c" // after c\n]',
                 '[ /* before */ "a", // after a\n "b", /* before c */ "c", // after c\n]']
        for text in texts:
            for index in range(3):
                with self.subTest(text=text, index=index):
                    result = jsonc.remove_value(text, [index])
                    expected = ["a", "b", "c"]
                    expected.pop(index)
                    self.assertEqual(jsonc.parse(result).value, expected)
                    for comment in ("/* before */", "// after a", "/* before c */", "// after c"):
                        self.assertIn(comment, result)

    def test_members_preserve_surrounding_comments_and_escaped_keys(self):
        text = '{"a":1, /* user */ "b\\u002ec":2, // next\n "z":3, /* end */}'
        result = jsonc.remove_value(text, ["b.c"])
        self.assertEqual(jsonc.loads(result), {"a": 1, "z": 3})
        for comment in ("/* user */", "// next", "/* end */"):
            self.assertIn(comment, result)

    def test_sole_item_and_member_leave_comments_and_empty_container(self):
        result = jsonc.remove_value('{"x": [/* before */ "only", /* after */]}', ["x", 0])
        self.assertEqual(jsonc.loads(result), {"x": []})
        self.assertIn("/* before */", result)
        self.assertIn("/* after */", result)
        result = jsonc.remove_value('{/* before */ "only": 1, /* after */}', ["only"])
        self.assertEqual(jsonc.loads(result), {})
        self.assertIn("/* before */", result)
        self.assertIn("/* after */", result)

    def test_commented_owned_structure_and_invalid_keys_fail_safely(self):
        for text, keys in [('{"x" /* new */ : 1}', ["x"]), ('{"x": { /* new */ "y": 1}}', ["x"]),
                           ('[1]', [True]), ('[1]', [-1]), ('{}', ["missing"]), ('{}', [])]:
            with self.subTest(text=text, keys=keys):
                with self.assertRaises(SkillError):
                    jsonc.remove_value(text, keys)


if __name__ == "__main__":
    unittest.main()
