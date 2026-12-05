from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

from omarchy_skills import common, manager, storage
from omarchy_skills.common import Context, SkillError, digest, file_node, snapshot, symlink_node


class RecoveryStatusTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.home = self.root / 'home'
        self.home.mkdir()
        self.ctx = Context(self.home, self.home / '.config', self.home / '.local/share')
        self.path = self.home / '.agents/skills/demo'
        self.before = file_node(b'original settings', 0o600)
        self.after = file_node(b'updated settings', 0o600)

    def change(self, path=None, before=..., after=..., **fields):
        return {'path': str(self.path if path is None else path), 'before': self.before if before is ... else before,
                'after': self.after if after is ... else after, 'reason': 'test interrupted change', **fields}

    def journal(self, changes=None, ctx=None, **fields):
        ctx = ctx or self.ctx
        ctx.state.mkdir(parents=True, mode=0o700, exist_ok=True)
        record = {'version': 1, 'status': 'applying', 'state': str(ctx.state),
                  'scope': ctx.scope, 'changes': changes if changes is not None else [self.change()], **fields}
        (ctx.state / 'transaction.json').write_text(json.dumps(record))
        return record

    def put(self, path, node):
        storage.replace(path, node, links=True)

    def inspect(self, ctx=None, during=None):
        """Every ordinary inspection must preserve all sandbox entries and bytes."""
        before = snapshot(self.root, links=True)
        with (patch.object(storage, 'locked', side_effect=AssertionError('inspection acquired lock')),
              patch.object(storage, 'replace', side_effect=AssertionError('inspection wrote state')),
              patch.object(storage, '_journal', side_effect=AssertionError('inspection wrote journal')),
              during or nullcontext()):
            result = storage.recovery_status(ctx or self.ctx)
        self.assertEqual(snapshot(self.root, links=True), before)
        json.dumps(result)
        return result

    def test_absent_journal_does_not_create_state_or_lock(self):
        result = self.inspect()
        self.assertEqual(result['status'], 'absent')
        self.assertFalse(result['pending'])
        self.assertFalse(result['writes_blocked'])
        self.assertIsNone(result['write_block_reason'])
        self.assertFalse(self.ctx.state.exists())
        self.ctx.state.mkdir(parents=True, mode=0o700)
        self.assertEqual(self.inspect()['status'], 'absent')
        self.assertEqual(list(self.ctx.state.iterdir()), [])

    def test_completed_journals_validate_without_reading_destinations(self):
        for status in ('committed', 'rolled-back'):
            with self.subTest(status=status):
                self.journal(status=status)
                with patch.object(storage, 'snapshot', side_effect=AssertionError('completed destination read')):
                    result = self.inspect()
                self.assertEqual(result['status'], 'completed')
                self.assertFalse(result['pending'])
                self.assertFalse(result['writes_blocked'])
                self.assertTrue(result['context']['valid'])
                self.assertEqual(result['paths'][0]['observed_state'], 'uninspected')
                self.assertFalse(result['paths'][0]['restore_eligible'])

    def test_recoverable_before_after_and_missing_with_guards_without_bytes(self):
        unchanged, written, missing = [self.home / name for name in ('unchanged', 'written', 'missing')]
        self.put(unchanged, self.before)
        self.put(written, self.after)
        self.journal([self.change(path) for path in (unchanged, written, missing)])
        result = self.inspect()
        self.assertEqual(result['status'], 'recoverable')
        self.assertTrue(result['pending'])
        self.assertTrue(result['writes_blocked'])
        self.assertIn('interrupted transaction', result['write_block_reason'])
        self.assertEqual(result['version'], 1)
        self.assertEqual(result['journal_status'], 'applying')
        self.assertTrue(result['context']['valid'])
        raw = (self.ctx.state / 'transaction.json').read_bytes()
        self.assertEqual(result['journal_hash'], hashlib.sha256(raw).hexdigest())
        self.assertEqual([p['observed_state'] for p in result['paths']], ['before', 'after', 'missing'])
        self.assertEqual([p['restore_required'] for p in result['paths']], [False, True, True])
        self.assertTrue(all(p['restore_eligible'] for p in result['paths']))
        for entry in result['paths']:
            self.assertEqual(entry['before_hash'], digest(self.before))
            self.assertEqual(entry['after_hash'], digest(self.after))
            self.assertEqual(entry['observed_hash'], digest(snapshot(Path(entry['path']))))
        serialized = json.dumps(result)
        self.assertNotIn(self.before['data'], serialized)
        self.assertNotIn(self.after['data'], serialized)
        self.assertNotIn('original settings', serialized)
        self.assertIsNotNone(result['paths'][0]['observed_identity'])
        self.assertIsNone(result['paths'][-1]['observed_identity'])

    def test_drift_retains_all_path_results_and_apply_remains_gated(self):
        other = self.home / 'safe'
        self.put(self.path, file_node(b'external edit'))
        self.put(other, self.after)
        self.journal([self.change(), self.change(other)], status='needs-recovery')
        result = self.inspect()
        self.assertEqual(result['status'], 'conflicted')
        self.assertTrue(result['pending'])
        self.assertTrue(result['writes_blocked'])
        self.assertIn('interrupted transaction', result['write_block_reason'])
        self.assertEqual(result['conflicts'], [{'path': str(self.path), 'code': 'intervening-edit',
            'message': 'Recovery would overwrite an intervening edit'}])
        self.assertEqual(result['paths'][0]['observed_state'], 'conflict')
        self.assertFalse(result['paths'][0]['restore_eligible'])
        self.assertTrue(result['paths'][1]['restore_eligible'])
        with self.assertRaisesRegex(SkillError, 'intervening edit'):
            storage.recovery_plan(self.ctx)
        plan = storage.Plan(self.ctx)
        plan.add(self.home / 'new', file_node(b'new'), 'ordinary mutation')
        with self.assertRaisesRegex(SkillError, 'interrupted transaction'):
            storage.apply(plan)
        self.assertFalse((self.home / 'new').exists())
        self.assertEqual((self.ctx.state / 'transaction.json').read_text(), json.dumps(
            {'version': 1, 'status': 'needs-recovery', 'state': str(self.ctx.state), 'scope': 'user',
             'changes': [self.change(), self.change(other)]}))

    def test_existing_manager_journal_with_physical_paths_remains_inspectable(self):
        source = self.home / 'sources/demo'
        source.mkdir(parents=True)
        (source / 'SKILL.md').write_text('---\nname: demo\ndescription: Recovery fixture\n---\nInstructions\n')
        physical = self.home / '.dotfiles/cursor'
        physical.mkdir(parents=True)
        logical = self.home / '.cursor'
        logical.symlink_to(physical, target_is_directory=True)
        plan = manager.share(self.ctx, [source], ['cursor'])
        self.journal([change.record() for change in plan.changes])
        for change in plan.changes:
            self.put(change.path, change.after)
        logical.unlink()
        logical.symlink_to(self.root / 'outside-user-scope', target_is_directory=True)
        result = self.inspect()
        self.assertEqual(result['status'], 'recoverable')
        self.assertTrue(all(path['restore_eligible'] for path in result['paths']))
        self.assertTrue(all(path['observed_state'] == 'after' for path in result['paths']))
        self.assertIn(str(physical / 'skills/demo'), [path['path'] for path in result['paths']])
        self.assertNotIn(str(logical / 'skills/demo'), [path['path'] for path in result['paths']])

    def test_legacy_scope_and_links_defaults_preserve_valid_records(self):
        record = self.journal()
        del record['scope']
        (self.ctx.state / 'transaction.json').write_text(json.dumps(record))
        result = self.inspect()
        self.assertEqual(result['status'], 'recoverable')
        self.assertTrue(result['context']['valid'])
        self.assertFalse(result['paths'][0]['links'])
        self.assertTrue(result['paths'][0]['restore_eligible'])

    def test_source_links_are_opaque_including_dangling_and_nested_links(self):
        source = self.root / 'outside-source'
        source.mkdir()
        (source / 'secret').write_text('never read this source')
        for target in (source, self.root / 'missing-source'):
            with self.subTest(target=target):
                node = {'kind': 'dir', 'mode': 0o700,
                        'entries': {'resource': symlink_node(str(target))}}
                self.put(self.path, node)
                self.journal([{'path': str(self.path), 'before': None, 'after': node,
                               'reason': 'link adapter', 'links': True}])
                real_read = common.read_bytes
                def guarded_read(path, *args):
                    self.assertFalse(path.is_relative_to(source))
                    return real_read(path, *args)
                result = self.inspect(during=patch.object(common, 'read_bytes', side_effect=guarded_read))
                self.assertEqual(result['status'], 'recoverable')
                self.assertEqual(result['paths'][0]['observed_state'], 'after')
                self.assertNotIn('never read this source', json.dumps(result))
                self.assertNotIn(str(target), json.dumps(result))

    def test_recorded_leaf_link_restores_as_opaque_entry(self):
        source = self.root / 'external-source'
        source.mkdir()
        node = symlink_node(source)
        self.path.parent.mkdir(parents=True)
        self.path.symlink_to(source, target_is_directory=True)
        self.journal([self.change(before=None, after=node, links=True)])
        with patch.object(storage, 'read_bytes', wraps=storage.read_bytes) as read:
            result = self.inspect()
        self.assertEqual(read.call_count, 1)
        self.assertEqual(result['status'], 'recoverable')
        self.assertEqual(result['paths'][0]['observed_kind'], 'symlink')
        self.assertEqual(result['paths'][0]['observed_hash'], digest(node))
        self.assertTrue(result['paths'][0]['restore_eligible'])
        self.assertNotIn(str(source), json.dumps(result))

    def test_unexpected_link_is_observed_without_reading_its_target(self):
        self.path.parent.mkdir(parents=True)
        self.path.symlink_to('/unreadable/outside/source')
        self.journal()
        result = self.inspect()
        self.assertEqual(result['status'], 'conflicted')
        self.assertEqual(result['paths'][0]['observed_kind'], 'symlink')
        self.assertEqual(result['conflicts'][0]['code'], 'unexpected-link')
        self.assertFalse(result['paths'][0]['restore_eligible'])

    def test_link_ancestor_is_not_traversed(self):
        self.path.parent.mkdir(parents=True)
        outside = self.root / 'outside'
        outside.mkdir()
        self.path.symlink_to(outside, target_is_directory=True)
        self.journal([self.change(self.path / 'sensitive')])
        with patch.object(storage, 'snapshot', side_effect=AssertionError('unsafe ancestor traversed')):
            result = self.inspect()
        self.assertEqual(result['status'], 'conflicted')
        self.assertEqual(result['conflicts'][0]['code'], 'path-unreadable')

    def test_project_scope_never_inspects_user_paths_even_when_under_home(self):
        project = self.home / 'project'
        project.mkdir()
        ctx = Context(self.home, self.ctx.config, self.ctx.data, project)
        for outside in (self.path, ctx.config / 'settings', self.ctx.state / 'state.json'):
            with self.subTest(outside=outside):
                self.journal([self.change(outside)], ctx)
                with patch.object(storage, 'snapshot', side_effect=AssertionError('out of project read')):
                    result = self.inspect(ctx)
                self.assertEqual(result['status'], 'invalid')
                self.assertTrue(result['writes_blocked'])
                self.assertEqual(result['conflicts'][0]['path'], str(outside))
                self.assertEqual(result['conflicts'][0]['code'], 'outside-scope')
        self.journal([self.change(project / '.agents/skills/demo')], ctx)
        self.assertEqual(self.inspect(ctx)['status'], 'recoverable')

    def test_foreign_record_and_paths_rejected_before_any_destination_reads(self):
        cases = [({'state': str(self.root / 'foreign')}, 'context-mismatch'),
                 ({'scope': 'project'}, 'context-mismatch'),
                 ({'version': 2}, 'unsupported-version'), ({'version': True}, 'unsupported-version'),
                 ({'version': '1'}, 'unsupported-version'), ({'status': 'unknown'}, 'invalid-status'),
                 ({'changes': {}}, 'invalid-changes')]
        for fields, code in cases:
            with self.subTest(fields=fields):
                self.journal(**fields)
                with patch.object(storage, 'snapshot', side_effect=AssertionError('invalid record inspected')):
                    result = self.inspect()
                self.assertEqual(result['status'], 'invalid')
                self.assertTrue(result['writes_blocked'])
                self.assertEqual(result['conflicts'][0]['code'], code)
        for path in ('relative', str(self.home / '../foreign'), str(self.home) + '/./entry',
                     str(self.home) + '//entry', str(self.home / 'control\nentry'), '/foreign/entry',
                     str(self.ctx.state), str(self.ctx.state / 'transaction.json'), str(self.ctx.state / 'lock')):
            with self.subTest(path=path):
                self.journal([self.change(path)])
                with patch.object(storage, 'snapshot', side_effect=AssertionError('invalid path inspected')):
                    result = self.inspect()
                self.assertEqual(result['status'], 'invalid')
                self.assertTrue(result['writes_blocked'])

    def test_duplicate_and_overlapping_paths_rejected_in_both_orders(self):
        for paths in ((self.path, self.path), (self.path, self.path / 'child'),
                      (self.path / 'child', self.path)):
            with self.subTest(paths=paths):
                self.journal([self.change(path) for path in paths])
                with patch.object(storage, 'snapshot', side_effect=AssertionError('overlap inspected')):
                    result = self.inspect()
                self.assertEqual(result['status'], 'invalid')
                self.assertEqual(result['conflicts'][0]['code'], 'overlapping-paths')

    def test_malformed_nodes_flags_and_all_changes_validated_before_reading(self):
        invalid_nodes = [1, [], {}, {'kind': 'special'}, {'kind': []},
            {**self.before, 'mode': True}, {**self.before, 'mode': 0o1000},
            {**self.before, 'data': '%%%invalid%%%'}, {**self.before, 'data': 1},
            {'kind': 'dir', 'mode': 0o700, 'entries': []},
            {'kind': 'dir', 'mode': 0o700, 'entries': {'../escape': self.before}},
            {'kind': 'dir', 'mode': 0o700, 'entries': {'control\n': self.before}},
            symlink_node('/source'), {'kind': 'symlink', 'target': ''}]
        invalid_changes = [self.change(before=node) for node in invalid_nodes]
        invalid_changes += [self.change(links='true'), self.change(links=1), self.change(reason=None),
                            {'path': str(self.path), 'before': None, 'after': None}]
        for change in invalid_changes:
            with self.subTest(change=change):
                # A valid earlier entry must not be inspected before a bad later entry is rejected.
                self.journal([self.change(self.home / 'valid'), change])
                with patch.object(storage, 'snapshot', side_effect=AssertionError('partial validation')):
                    result = self.inspect()
                self.assertEqual(result['status'], 'invalid')
                self.assertEqual(result['paths'], [])

    def test_invalid_json_top_level_and_duplicate_json_fields_do_not_crash(self):
        self.journal()
        for raw in ('{', '[]', 'null', 'true', '{"version":1,"version":2}', '\ud800'):
            with self.subTest(raw=repr(raw)):
                (self.ctx.state / 'transaction.json').write_bytes(raw.encode('utf-8', errors='surrogatepass'))
                result = self.inspect()
                self.assertEqual(result['status'], 'invalid')
                self.assertIsNone(result['pending'])
                self.assertTrue(result['writes_blocked'])

    def test_unreadable_or_unsafe_journal_leaves_original_evidence(self):
        self.journal()
        for error in (PermissionError('injected permission failure'), SkillError('injected bounded read failure')):
            with self.subTest(error=error):
                with patch.object(storage, 'read_bytes', side_effect=error):
                    result = self.inspect()
                self.assertEqual(result['status'], 'unreadable')
                self.assertIsNone(result['pending'])
                self.assertTrue(result['writes_blocked'])
        journal = self.ctx.state / 'transaction.json'
        journal.unlink()
        journal.symlink_to('/never/open/this')
        with patch.object(storage, 'read_bytes', side_effect=AssertionError('symlink journal opened')):
            self.assertEqual(self.inspect()['status'], 'unreadable')

    def test_journal_and_saved_tree_limits_refuse_before_destination_reads(self):
        self.journal()
        with patch.object(storage, 'MAX_BYTES', 1):
            self.assertEqual(self.inspect()['status'], 'unreadable')
        tree = {'kind': 'dir', 'mode': 0o700, 'entries': {'a': self.before, 'b': self.after}}
        self.journal([self.change(before=tree)])
        with (patch.object(storage, 'MAX_FILES', 2),
              patch.object(storage, 'snapshot', side_effect=AssertionError('oversized tree inspected'))):
            self.assertEqual(self.inspect()['conflicts'][0]['code'], 'node-limit')
        with (patch.object(storage, 'MAX_DEPTH', 0),
              patch.object(storage, 'snapshot', side_effect=AssertionError('deep tree inspected'))):
            self.assertEqual(self.inspect()['conflicts'][0]['code'], 'node-limit')
        self.journal([self.change(before=file_node(b'x' * 101))])
        with (patch.object(storage, 'MAX_BYTES', 100),
              patch.object(storage, 'snapshot', side_effect=AssertionError('large saved bytes inspected'))):
            self.assertEqual(self.inspect()['conflicts'][0]['code'], 'node-limit')
        self.journal([self.change(self.home / 'a'), self.change(self.home / 'b')])
        with patch.object(storage, 'MAX_FILES', 1):
            self.assertEqual(self.inspect()['conflicts'][0]['code'], 'invalid-changes')

    def test_observed_tree_limits_remain_conflicts_without_mutation(self):
        self.journal()
        self.put(self.path, file_node(b'x' * 101))
        result = self.inspect(during=patch.object(common, 'MAX_BYTES', 100))
        self.assertEqual(result['status'], 'conflicted')
        self.assertEqual(result['paths'][0]['observed_state'], 'unreadable')
        self.path.unlink()
        self.put(self.path, {'kind': 'dir', 'mode': 0o700, 'entries': {
            'a': file_node(b'a'), 'b': file_node(b'b')}})
        result = self.inspect(during=patch.object(common, 'MAX_FILES', 2))
        self.assertEqual(result['status'], 'conflicted')
        self.assertFalse(result['paths'][0]['restore_eligible'])
        self.assertIn('entries', result['conflicts'][0]['message'])

    def test_aggregate_observation_budget_bounds_multiple_paths(self):
        paths = [self.home / name for name in ('one', 'two', 'three')]
        node = file_node(b'x' * 60)
        self.journal([self.change(path, before=node, after=self.after) for path in paths])
        for path in paths:
            self.put(path, node)
        real_snapshot = storage.snapshot
        with (patch.object(storage, 'MAX_BYTES', 100),
              patch.object(storage, 'snapshot', wraps=real_snapshot) as probe):
            result = self.inspect()
        self.assertEqual(probe.call_count, 2)
        self.assertEqual(result['status'], 'conflicted')
        self.assertEqual(result['conflicts'][0]['code'], 'inspection-limit')
        self.assertFalse(result['paths'][-1]['restore_eligible'])

    def test_failed_tree_walk_exhausts_unknown_budget_before_more_paths(self):
        other = self.home / 'other'
        self.journal([self.change(), self.change(other)])
        self.put(self.path, {'kind': 'dir', 'mode': 0o700, 'entries': {
            'a': file_node(b'a'), 'b': file_node(b'b')}})
        self.put(other, self.after)
        with patch.object(storage, 'snapshot', wraps=storage.snapshot) as probe:
            result = self.inspect(during=patch.object(common, 'MAX_FILES', 2))
        self.assertEqual(probe.call_count, 1)
        self.assertEqual(result['status'], 'conflicted')
        self.assertEqual(result['paths'][0]['observed_state'], 'unreadable')
        self.assertEqual(result['paths'][1]['observed_state'], 'uninspected')
        self.assertEqual(result['paths'][1]['conflicts'][0]['code'], 'inspection-limit')
        self.assertFalse(result['paths'][1]['restore_eligible'])

    def test_destination_identity_change_is_reported(self):
        self.journal()
        self.put(self.path, self.after)
        with patch.object(storage, 'entry_identity', side_effect=[(1, 1), (1, 2)]):
            result = self.inspect()
        self.assertEqual(result['status'], 'conflicted')
        self.assertEqual(result['conflicts'][0]['code'], 'observation-changed')
        self.assertFalse(result['paths'][0]['restore_eligible'])


if __name__ == '__main__':
    unittest.main()
