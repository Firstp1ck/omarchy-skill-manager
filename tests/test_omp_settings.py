from __future__ import annotations

import copy
import json
import traceback
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import yaml

from omarchy_skills.native_settings import (
    MAX_ENTRIES, MAX_SELECTORS, MAX_TEXT_BYTES, NativeSettingsError, Selector,
    VersionContract, plan_edit, validate_records,
)

FIXTURE = Path(__file__).parent / "fixtures/omp_settings/typical.yml"
CONTRACT = VersionContract("omp", "19.2.1", "omp-ignored-skills", "v19.2.1 source b55cd1bb664d8ab46ddc77f2a34eb47555dbf1ac")


class OmpSettingsTests(unittest.TestCase):
    def edit(self, text, name="Imported_Name.v2", *, enabled=False, records=(), **kwargs):
        return plan_edit(CONTRACT, text, [Selector("name", name)], enabled=enabled,
                         records=records, profile="fixture:omp:user", **kwargs)

    def assertRefused(self, text, reason=None, **kwargs):
        with self.assertRaises(NativeSettingsError) as raised:
            self.edit(text, **kwargs)
        if reason:
            self.assertEqual(raised.exception.reason, reason)

    def test_typical_config_non_lifo_and_external_edits(self):
        original = FIXTURE.read_text()
        a = self.edit(original, "A")
        b = self.edit(a.text, "B", records=a.records)
        external = b.text.replace("temperature: 0.3", "temperature: 0.7 # user edit")
        on_a = self.edit(external, "A", enabled=True, records=b.records)
        self.assertEqual(on_a.text, external.replace('    - "A"\n', ""))
        self.assertEqual(yaml.safe_load(on_a.text)["skills"]["ignoredSkills"], ["external-*", "B"])
        self.assertEqual(len(on_a.records), 1)
        self.assertEqual(on_a.records[0]["selector"]["value"], "B")
        on_b = self.edit(on_a.text, "B", enabled=True, records=on_a.records)
        self.assertEqual(on_b.text, original.replace("temperature: 0.3", "temperature: 0.7 # user edit"))
        self.assertEqual(on_b.records, ())

    def test_missing_and_empty_document_canonical_preview(self):
        for text in (None, "", "# config\n", "# config"):
            with self.subTest(text=text):
                enabled = self.edit(text, enabled=True)
                self.assertEqual(enabled.text, text)
                disabled = self.edit(text)
                prefix = (text or "") + ("\n" if text and not text.endswith("\n") else "")
                self.assertEqual(disabled.text, prefix + 'skills:\n  ignoredSkills:\n    - "Imported_Name.v2"\n')
                self.assertEqual(yaml.safe_load(disabled.text), {"skills": {"ignoredSkills": ["Imported_Name.v2"]}})
                on = self.edit(disabled.text, enabled=True, records=disabled.records)
                self.assertEqual(yaml.safe_load(on.text), {"skills": {"ignoredSkills": []}})

    def test_missing_parents_preserve_all_existing_bytes(self):
        cases = ["model: test/model", "model: test/model\n# tail\n", "skills:\n  enabled: true\nother: 3\n", "{}", "{ } # root\n", "skills: {} # skills\nother: value\n", '{"skills": {}, "model": "test"}', "{model: test,}"]
        for original in cases:
            with self.subTest(text=original):
                off = self.edit(original)
                wanted = yaml.safe_load(original)
                wanted.setdefault("skills", {})["ignoredSkills"] = ["Imported_Name.v2"]
                self.assertEqual(yaml.safe_load(off.text), wanted)
                on = self.edit(off.text, enabled=True, records=off.records)
                wanted["skills"]["ignoredSkills"] = []
                self.assertEqual(yaml.safe_load(on.text), wanted)
                if "#" in original:
                    self.assertIn(original[original.index("#"):].splitlines()[0], on.text)

    def test_flow_lists_preserve_spacing_quotes_trailing_comma(self):
        for original in ('skills:\n  ignoredSkills: [] # keep\n',
                         "skills:\n  ignoredSkills: [ 'external',  ] # keep\n",
                         'skills: {ignoredSkills: ["external"]} # keep\n',
                         'skills:\n  ignoredSkills: ["external", "last"] # keep\n'):
            with self.subTest(text=original):
                a = self.edit(original, "A")
                b = self.edit(a.text, "B", records=a.records)
                on_a = self.edit(b.text, "A", enabled=True, records=b.records)
                on_b = self.edit(on_a.text, "B", enabled=True, records=on_a.records)
                self.assertEqual(yaml.safe_load(original), yaml.safe_load(on_b.text))
                # Removal preserves all pre-existing bytes, including list whitespace.
                self.assertIn("# keep\n", on_b.text)
                self.assertEqual(on_b.text.replace(" ", ""), original.replace(" ", ""))

    def test_block_list_comments_unicode_crlf_and_no_final_newline(self):
        for original in ('# Übersicht\nskills:\n  ignoredSkills:\n    - external # retain\n    # trailing\nnext: keep\n',
                         'skills:\n  ignoredSkills:\n  - external\nnext: keep\n',
                         'skills:\n  ignoredSkills:\n    - external',
                         'skills:\r\n  ignoredSkills:\r\n    - external\r\n'):
            with self.subTest(text=original):
                off = self.edit(original, "Übersicht")
                on = self.edit(off.text, "Übersicht", enabled=True, records=off.records)
                self.assertEqual(yaml.safe_load(on.text), yaml.safe_load(original))
                self.assertEqual(on.text, original if original.endswith("\n") else original + "\n")
                if "\r\n" in original:
                    self.assertEqual(off.text.count("\n"), off.text.count("\r\n"))

    def test_single_block_entry_becomes_empty_list_without_erasing_comments(self):
        for original in ('skills:\n  ignoredSkills: # heading\n    # before\n    - "A"\n    # after\nother: keep\n',
                         'skills:\n  ignoredSkills:\n  - "A"\n'):
            with self.subTest(text=original):
                owned = self.edit(None, "A").records
                on = self.edit(original, "A", enabled=True, records=owned)
                self.assertEqual(yaml.safe_load(on.text)["skills"]["ignoredSkills"], [])
                for line in original.splitlines():
                    if "#" in line:
                        self.assertIn(line, on.text)
                off = self.edit(on.text, "B")
                self.assertEqual(yaml.safe_load(off.text)["skills"]["ignoredSkills"], ["B"])

    def test_existing_literal_deny_is_borrowed_with_comment(self):
        original = 'skills:\n  ignoredSkills:\n    - Imported_Name.v2 # user deny\n'
        off = self.edit(original)
        self.assertEqual(off.text, original)
        self.assertFalse(off.records[0]["owned"])
        self.assertEqual(off.records[0]["prior"], "Imported_Name.v2")
        on = self.edit(off.text, enabled=True, records=off.records)
        self.assertEqual(on.text, original)
        self.assertTrue(on.impacts[0]["remaining_unmanaged_exclusion"])

    def test_external_glob_is_retained_and_is_not_claimed_as_owned(self):
        original = 'skills: {ignoredSkills: ["Imported_*"]}\n'
        off = self.edit(original)
        self.assertTrue(off.records[0]["owned"])
        on = self.edit(off.text, enabled=True, records=off.records)
        self.assertEqual(yaml.safe_load(on.text)["skills"]["ignoredSkills"], ["Imported_*"])
        self.assertEqual(on.local_policy["entries"], ["Imported_*", "Imported_Name.v2"])
        self.assertIn("resolve-omp-glob-and-collision-impact", on.conditions)

    def test_target_drift_refuses_both_operations(self):
        off = self.edit(None)
        changed = off.text.replace("Imported_Name.v2", "changed")
        for enabled in (False, True):
            self.assertRefused(changed, "entry-drift", records=off.records, enabled=enabled)
        commented = off.text.replace('"Imported_Name.v2"', '"Imported_Name.v2" # external note')
        for enabled in (False, True):
            self.assertRefused(commented, "entry-drift", records=off.records, enabled=enabled)

    def test_unrelated_owned_entry_drift_does_not_block_target_release(self):
        a = self.edit(None, "A")
        b = self.edit(a.text, "B", records=a.records)
        external = b.text.replace('"B"', '"B_changed"')
        on = self.edit(external, "A", enabled=True, records=b.records)
        self.assertEqual(yaml.safe_load(on.text)["skills"]["ignoredSkills"], ["B_changed"])
        self.assertEqual(on.records, (b.records[1],))

    def test_serialized_records_exact_shape_and_defensive_copy(self):
        off = self.edit(None)
        payload = json.loads(json.dumps(off.as_dict()))
        self.assertEqual(set(payload["records"][0]), {"revision", "profile", "client", "version", "format_id", "selector", "prior_present", "prior", "expected", "owned"})
        on = self.edit(off.text, enabled=True, records=payload["records"])
        self.assertEqual(on.records, ())
        payload["records"][0]["expected"] = "mutated"
        self.assertEqual(off.records[0]["expected"], "Imported_Name.v2")

    def test_malformed_records_and_replay_fail_closed(self):
        good = self.edit(None).records[0]
        cases = [({"expected": "other"}, "invalid-record"), ({"owned": 1}, "invalid-record"),
                 ({"revision": True}, "invalid-record"), ({"prior": "other"}, "invalid-record"),
                 ({"prior_present": True, "prior": "on"}, "invalid-record"),
                 ({"prior_present": True, "prior": "Imported_Name.v2"}, "invalid-record"),
                 ({"owned": False}, "invalid-record"), ({"surprise": True}, "invalid-record"),
                 ({"profile": "other"}, "record-context"), ({"version": "19.2.0"}, "record-context"),
                 ({"format_id": "other"}, "record-context"),
                 ({"selector": {"kind": "id", "value": "source-id"}}, "invalid-selector")]
        for changes, reason in cases:
            with self.subTest(changes=changes):
                item = copy.deepcopy(good)
                item.update(changes)
                with self.assertRaises(NativeSettingsError) as raised:
                    validate_records(CONTRACT, "fixture:omp:user", [item])
                self.assertEqual(raised.exception.reason, reason)
        self.assertRefused(None, "duplicate-record", records=[good, good])

    def test_duplicate_keys_entries_merges_anchors_and_tags_refused_even_noop(self):
        cases = ['skills: {}\nskills: {}\n', 'skills: {ignoredSkills: [], ignoredSkills: []}',
                 'other: {x: 1, x: 2}', 'other: {1: value}',
                 'skills: {ignoredSkills: [x, "x"]}',
                 'skills: &s {ignoredSkills: []}', 'other: &s []\nskills: *s',
                 'skills: {<<: {ignoredSkills: []}}',
                 'skills: {ignoredSkills: !!seq []}', 'other: !custom value',
                 'skills: {}\n---\nskills: {}', '%YAML 1.1\n---\nskills: {}']
        for original in cases:
            for enabled in (False, True):
                with self.subTest(text=original, enabled=enabled):
                    self.assertRefused(original, enabled=enabled)

    def test_unknown_scalar_interpretation_refused(self):
        for scalar in ('on', 'Off', 'YES', '012', '0x10', '1:20', '.nan', '.inf', '2026-12-05', '1e3', '9007199254740993'):
            with self.subTest(scalar=scalar):
                self.assertRefused(f"other: {scalar}\nskills: {{ignoredSkills: []}}\n")
        original = 'other: "on"\ninteger: 12\nfloat: 0.3\nnull: null\nskills: {}\n'
        # Keys must be strings too: quote YAML's null keyword.
        original = original.replace('null: null', '"null": null')
        self.edit(original)

    def test_unsupported_target_shapes_and_invalid_strings_refused(self):
        cases = ['[]', 'null', 'skills: null', 'skills: []', 'skills: true',
                 'skills: {ignoredSkills: null}', 'skills: {ignoredSkills: x}',
                 'skills: {ignoredSkills: [true]}', 'skills: {ignoredSkills: [""]}',
                 'skills: {ignoredSkills: ["bad\\u0000name"]}',
                 'skills:\n  ignoredSkills: [\n    "a",\n  ]\n',
                 'skills:\n  ignoredSkills:\n    - |\n      multiline\n',
                 'skills:\n  ignoredSkills:\n    - "multi\n      line"\n',
                 'skills:\n  ignoredSkills:\n    -\n      "a"\n',
                 'skills:\n  ignoredSkills: [a, b\n']
        for original in cases:
            with self.subTest(text=original):
                self.assertRefused(original)

    def test_literal_names_only_without_host_identity_conversion(self):
        for name in ("Imported_Name.v2", "Übersicht", "plugin/review~2", "team:review", "@org/review"):
            with self.subTest(name=name):
                off = self.edit(None, name)
                self.assertEqual(yaml.safe_load(off.text)["skills"]["ignoredSkills"], [name])
                self.assertEqual(off.records[0]["selector"], {"kind": "name", "value": name})
                self.assertEqual(off.impacts[0]["match_scope"], "all-matching-native-identities")
        for name in ('*', 'a?b', '[a]', '{a,b}', '!a', r'a\b', '${ENV}', '(a|b)', ' a', 'a ', '', '\n'):
            with self.subTest(name=name):
                self.assertRefused(None, "invalid-input" if name in ('', '\n') else "invalid-selector", name=name)
        for kind in ('path', 'id', 'source-id', 'host-qualified-name'):
            with self.assertRaises(NativeSettingsError):
                plan_edit(CONTRACT, None, [Selector(kind, "raw")], enabled=False, profile="fixture")

    def test_exact_version_and_format_boundaries(self):
        for version in ('19.2.0', '19.2.2', '19.3.0', '20.0.0', '', 'unknown', '19.2.1-dev', '019.2.1'):
            with self.subTest(version=version), self.assertRaises(NativeSettingsError) as raised:
                plan_edit(replace(CONTRACT, version=version), None, [Selector("name", "A")], enabled=False, profile="fixture")
            self.assertEqual(raised.exception.reason, "unsupported-version")
        for field, value in (("format_id", "unknown"), ("revision", "unknown"), ("evidence", "")):
            with self.assertRaises(NativeSettingsError):
                plan_edit(replace(CONTRACT, **{field: value}), None, [Selector("name", "A")], enabled=False, profile="fixture")

    def test_filters_reported_without_override_or_effective_off_claim(self):
        original = 'enabledProviders: [claude]\nskills:\n  enabled: false\n  enablePiUser: false\n  includeSkills: ["allowed-*"]\n  manualSkills: ["hidden"]\n  customDirectories: ["/fixtures/skills"]\ndisabledExtensions: ["skill:Imported_Name.v2", "setup-skills"]\nextensions: ["setup-skills"]\ndiscovery: {mode: native}\n'
        off = self.edit(original)
        policy = off.local_policy
        self.assertEqual(policy["skills"], yaml.safe_load(original)["skills"])
        for field in ("disabledExtensions", "enabledProviders", "extensions", "discovery"):
            self.assertEqual(policy[field], yaml.safe_load(original)[field])
        for condition in ("verify-omp-inherited-filters-and-list-replacement", "resolve-omp-include-source-and-extension-filters", "verify-runtime-overrides", "verify-omp-mode-and-adoption"):
            self.assertIn(condition, off.conditions)
        self.assertIn("no client enforcement", off.warnings[0])
        self.assertNotIn("effective_off", off.as_dict())
        wanted = yaml.safe_load(original)
        wanted["skills"]["ignoredSkills"] = ["Imported_Name.v2"]
        self.assertEqual(yaml.safe_load(off.text), wanted)

    def test_bounds_and_no_partial_result(self):
        self.assertRefused(" " * (MAX_TEXT_BYTES + 1), "too-large")
        self.assertRefused("skills: {ignoredSkills: [" + ','.join('"x%d"' % i for i in range(MAX_ENTRIES + 1)) + "]}")
        full = "skills: {ignoredSkills: [" + ','.join('"x%d"' % i for i in range(MAX_ENTRIES)) + "]}"
        self.assertRefused(full)
        self.assertRefused(None, "invalid-input", enabled=1)
        for selectors in ([], [Selector("name", "A")] * (MAX_SELECTORS + 1)):
            with self.assertRaises(NativeSettingsError):
                plan_edit(CONTRACT, None, selectors, enabled=False, profile="fixture")
        with self.assertRaises(NativeSettingsError) as raised:
            plan_edit(CONTRACT, None, [Selector("name", "A"), Selector("name", "A")], enabled=False, profile="fixture")
        self.assertEqual(raised.exception.reason, "duplicate-selector")

    def test_shipped_serializer_shape_and_multiline_unrelated_values(self):
        original = (FIXTURE.parent / "serialized.yml").read_text()
        off = self.edit(original)
        on = self.edit(off.text, enabled=True, records=off.records)
        self.assertEqual(on.text, original)
        for original in ('prompt: |\n  no final newline',
                         'skills:\n  note: |\n    no final newline',
                         'other: {nested: [true, null, 1, "on"]}\n',
                         '  model: user/model\n'):
            with self.subTest(text=original):
                off = self.edit(original)
                wanted = yaml.safe_load(original)
                wanted.setdefault("skills", {})["ignoredSkills"] = ["Imported_Name.v2"]
                self.assertEqual(yaml.safe_load(off.text), wanted)
                if original.startswith("skills:"):
                    self.assertEqual(off.text.replace('  ignoredSkills:\n    - "Imported_Name.v2"\n', ""), original)
                else:
                    self.assertIn(original, off.text)

    def test_release_any_owned_flow_position_preserves_all_external_bytes(self):
        owned = self.edit(None, "A").records
        cases = [('skills: {ignoredSkills: ["A",  \'external\',]} # keep\n',
                  'skills: {ignoredSkills: [  \'external\',]} # keep\n'),
                 ('skills: {ignoredSkills: [\'external\', "A",  \'last\']} # keep\n',
                  'skills: {ignoredSkills: [\'external\',   \'last\']} # keep\n'),
                 ('skills: {ignoredSkills: [\'external\', "A",]} # keep\n',
                  'skills: {ignoredSkills: [\'external\' ,]} # keep\n'),
                 ('skills: {ignoredSkills: ["A",]} # keep\n',
                  'skills: {ignoredSkills: []} # keep\n')]
        for original, expected in cases:
            with self.subTest(text=original):
                on = self.edit(original, "A", enabled=True, records=owned)
                self.assertEqual(on.text.encode(), expected.encode())

    def test_multi_selector_call_has_independent_ownership(self):
        names = ["A", "B", "C"]
        off = plan_edit(CONTRACT, None, [Selector("name", n) for n in names], enabled=False, profile="fixture:omp:user")
        on = plan_edit(CONTRACT, off.text, [Selector("name", n) for n in ("A", "C")], enabled=True, profile="fixture:omp:user", records=off.records)
        self.assertEqual(yaml.safe_load(on.text), {"skills": {"ignoredSkills": ["B"]}})
        self.assertEqual([r["selector"]["value"] for r in on.records], ["B"])

    def test_parser_errors_do_not_disclose_config_lines(self):
        private_text = 'privateToken: "fixture-private-value"\nskills: [\n'
        with self.assertRaises(NativeSettingsError) as raised:
            self.edit(private_text)
        self.assertNotIn("fixture-private-value", str(raised.exception))
        self.assertNotIn("privateToken", str(raised.exception))

    def test_decoded_surrogates_refused_in_all_scalar_keys_and_values(self):
        cases = ['other: "\\uD800"\nskills: {}\n',
                 'other: "\\uDC00"\nskills: {}\n',
                 'other: ["\\ud83d\\ude00"]\nskills: {}\n',
                 'other: {"😀": 1, "\\ud83d\\ude00": 2}\nskills: {}\n',
                 '"\\uD800": ordinary\nskills: {}\n']
        for text in cases:
            for enabled in (False, True):
                with self.subTest(text=text, enabled=enabled):
                    self.assertRefused(text, "unsupported-format", enabled=enabled)
        text = 'other: {"😀": "normal Unicode"}\nskills: {}\n'
        off = self.edit(text, "😀")
        self.assertEqual(yaml.safe_load(off.text)["other"], {"😀": "normal Unicode"})
        on = self.edit(off.text, "😀", enabled=True, records=off.records)
        self.assertEqual(yaml.safe_load(on.text)["skills"]["ignoredSkills"], [])

    def test_formatted_parser_tracebacks_suppress_configuration_context(self):
        private_text = 'privateToken: [fixture-private-value\nskills: {ignoredSkills: []}\n'
        try:
            self.edit(private_text)
        except NativeSettingsError as error:
            rendered = "".join(traceback.format_exception(error))
            self.assertNotIn("fixture-private-value", rendered)
            self.assertNotIn("privateToken", rendered)
            self.assertTrue(error.__suppress_context__)
        else:
            self.fail("Malformed settings must refuse")

    def test_structure_and_string_bounds(self):
        for original in ('root: ' + '[' * 70 + '0' + ']' * 70,
                         'skills: {ignoredSkills: ["' + 'x' * 4097 + '"]}',
                         '\ufeffskills: {}', 'skills: {}\r', 'other: |\n  x\u2028y'):
            with self.subTest(text=original[:80]):
                self.assertRefused(original)
        self.assertRefused(None, "invalid-input", name="x" * 4097)

    def test_pure_api_has_no_source_config_or_client_io(self):
        with patch("builtins.open", side_effect=AssertionError("no config/source reads")), patch("pathlib.Path.read_text", side_effect=AssertionError("no config/source reads")), patch("subprocess.Popen", side_effect=AssertionError("no client")):
            off = self.edit(None)
            self.edit(off.text, enabled=True, records=off.records)


if __name__ == "__main__":
    unittest.main()
