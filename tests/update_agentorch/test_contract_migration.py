"""Format 2.0 (v3.x Format 1.7 -> v4.0.0 Format 2.0) path migration tests.

Format 2.0 eliminates ``editions/`` and consolidates all 6 shipped workflow
files under ``kit/`` (joining the existing ``kit/orchestration.md``), while
keeping ``docs/`` 100% host/project-owned with zero exceptions.

These synthetic fixtures drive the real classification, verification, backup
and rollback code (no network, no credentials) and pin every invariant:

1. legacy ``editions/github/*`` copies are NEVER silently deleted or overwritten;
2. new ``kit/*`` targets are NEVER written while their legacy ``editions/github/*``
   counterparts still exist on disk (no duplicate authorities), and the report
   explicitly names the ``editions/github/* -> kit/*`` migration and manual
   cleanup items;
3. host custom files (``docs/PROJECT.md``, ``docs/custom.md``, ``src/app.py``)
   stay byte-identical throughout;
4. after human review and removal of ``editions/github/*``, the v4.0.0 update
   applies cleanly, rolls back cleanly on fault, refuses to overwrite a
   divergent local ``kit/*`` file, and reruns idempotently;
5. an unsupported / unknown Format (e.g. ``2.1`` / ``3.0``) or dirty worktree
   without isolation fails closed with zero writes.
"""
from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone

from . import support

engine = support.engine
classify = support.classify
package = support.package
migrate = support.migrate
versions = support.versions

NOW = datetime(2026, 12, 8, 10, 0, 0, tzinfo=timezone.utc)

LEGACY_MASTER = 'editions/github/master.md'
NEW_MASTER = 'kit/master.md'
LEGACY_EXECUTION = 'editions/github/execution.md'
NEW_EXECUTION = 'kit/execution.md'

OLD_V3 = {
    'AGENTS.md': b'# AGENTS v3.1.0\n',
    'kit/orchestration.md': b'# orchestration v3.1.0\n',
    'editions/github/active-task-registry.md': b'# registry v3.1.0\n',
    'editions/github/execution.md': b'# execution v3.1.0\n',
    'editions/github/issue-template.md': b'# issue template v3.1.0\n',
    'editions/github/master.md': b'# master v3.1.0\n',
    'editions/github/pr-template.md': b'# pr template v3.1.0\n',
    'templates/task-packet.md': b'# packet v3.1.0\n',
}
NEW_V4 = {
    'AGENTS.md': b'# AGENTS v4.0.0 (Format 2.0)\n',
    'kit/orchestration.md': b'# orchestration v4.0.0 (Format 2.0)\n',
    'kit/active-task-registry.md': b'# registry v4.0.0 (Format 2.0)\n',
    'kit/execution.md': b'# execution v4.0.0 (Format 2.0)\n',
    'kit/issue-template.md': b'# issue template v4.0.0 (Format 2.0)\n',
    'kit/master.md': b'# master v4.0.0 (Format 2.0)\n',
    'kit/pr-template.md': b'# pr template v4.0.0 (Format 2.0)\n',
    'templates/task-packet.md': b'# packet v4.0.0 (Format 2.0)\n',
}
PROJECT_FILES = {
    'docs/PROJECT.md': b'# host project config\n\n- `edition`: github\n',
    'docs/custom.md': b'# host custom doc - never touch\n',
    'docs/orchestration.md': b'# optional legacy pointer in host docs/\n',
    'src/app.py': b'print("host project source")\n',
}


def prepare(tmp, *, baseline=None, target=None, baseline_format='1.7',
            target_format='2.0', tag='v4.0.0', write_manifest=True, git=False):
    project = support.ProjectTree(tmp)
    baseline = dict(OLD_V3 if baseline is None else baseline)
    target = dict(NEW_V4 if target is None else target)
    project.install(baseline, format_version=baseline_format, write_manifest=write_manifest)
    for rel, data in PROJECT_FILES.items():
        if rel not in baseline:
            project.write(rel, data)
    if git:
        support.git_init(project.root)
    manifest = support.build_manifest(target, format_version=target_format)
    payload = support.make_zip(target, manifest)
    source = support.FakeReleaseSource(support.release_info(tag, payload), payload)
    return project, source, target


def run(project, source, mode='APPLY', fault=None,
        supported_formats=versions.DECLARED_SUPPORTED_FORMATS, isolation=True):
    return engine.run_update(
        project.root, mode=mode, source=source, edition='github',
        now=NOW, fault_injector=fault,
        supported_formats=supported_formats, isolation=isolation)


def entry_of(report, path):
    for item in report['classification']['files']:
        if item['path'] == path:
            return item
    raise AssertionError(f'{path} not in classification: '
                         f'{[item["path"] for item in report["classification"]["files"]]}')


class Format2PathMigrationTests(unittest.TestCase):
    def test_v3_to_v4_blocks_with_explicit_migration_and_cleanup_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            project, source, _ = prepare(tmp)
            before = project.snapshot()
            report = run(project, source)

            self.assertEqual(report['result'], 'STOPPED_CONFLICT')
            self.assertEqual(report['human_decisions'][0]['decision_id'], 'HD-09')
            question = report['human_decisions'][0]['question']
            self.assertIn('editions/github/* -> kit/*', question)
            self.assertIn('editions/', question)
            self.assertIn('docs/orchestration.md', question)
            self.assertIn('docs/PROJECT.md', question)
            self.assertEqual(support.report.validate_report(report), [])

            for old_path, new_path in migrate.LEGACY_EDITION_MOVES.items():
                old_item = entry_of(report, old_path)
                new_item = entry_of(report, new_path)
                self.assertEqual((old_item['class'], old_item['decision']),
                                 ('UPSTREAM_RENAME', 'KEPT_LOCAL'))
                self.assertIn(new_path, old_item['notes'])
                self.assertEqual((new_item['class'], new_item['decision']),
                                 ('UPSTREAM_RENAME', 'KEPT_LOCAL'))
                self.assertIn(old_path, new_item['notes'])
                self.assertFalse(project.exists(new_path))

            # Every host file and every legacy file stays byte-identical.
            self.assertEqual(project.snapshot(), before)

    def test_locally_edited_legacy_edition_file_is_never_deleted(self):
        with tempfile.TemporaryDirectory() as tmp:
            project, source, _ = prepare(tmp)
            edited = b'# host local edit to master.md\n'
            project.write(LEGACY_MASTER, edited)
            before = project.snapshot()
            report = run(project, source)

            self.assertEqual(report['result'], 'STOPPED_CONFLICT')
            self.assertEqual(project.read(LEGACY_MASTER), edited)
            self.assertFalse(project.exists(NEW_MASTER))
            self.assertEqual(project.snapshot(), before)

    def test_after_manual_cleanup_v3_to_v4_applies_and_reruns_idempotently(self):
        with tempfile.TemporaryDirectory() as tmp:
            project, source, target = prepare(tmp)
            # Owner reviews and removes legacy editions/github/* before rerunning.
            for old_path in migrate.LEGACY_EDITION_MOVES:
                project.path(old_path).unlink()
            before_project = {rel: project.read(rel) for rel in PROJECT_FILES}

            first = run(project, source)
            self.assertEqual(first['result'], 'APPLIED', first['human_decisions'])
            self.assertEqual(support.report.validate_report(first), [])
            for rel, data in target.items():
                self.assertEqual(project.read(rel), data, rel)
            for old_path in migrate.LEGACY_EDITION_MOVES:
                self.assertFalse(project.exists(old_path))
                self.assertEqual(entry_of(first, old_path)['class'], 'ALREADY_CURRENT')
                self.assertEqual(entry_of(first, old_path)['decision'], 'NOT_APPLICABLE')
            # Host custom files under docs/ and src/ are never modified or deleted.
            for rel, data in before_project.items():
                self.assertEqual(project.read(rel), data, rel)

            # Re-running the same v4.0.0 release is blocked by version monotonicity
            # once baseline is at Format 2.0 (v4.0.0 > 2.0 -> test same-format v2.0.0
            # or same tag): check v2.0.0 against installed Format 2.0 triggers HD-16.
            same_format_manifest = support.build_manifest(target, format_version='2.0')
            same_format_payload = support.make_zip(target, same_format_manifest)
            same_format_source = support.FakeReleaseSource(
                support.release_info('v2.0.0', same_format_payload), same_format_payload)
            before_again = project.snapshot()
            again = run(project, same_format_source)
            self.assertEqual(again['result'], 'BLOCKED')
            self.assertEqual(again['human_decisions'][0]['decision_id'], 'HD-16')
            self.assertEqual(project.snapshot(), before_again)

            # A subsequent Format 2.0 patch release sees unchanged kit/* as ALREADY_CURRENT.
            later = dict(target)
            later['AGENTS.md'] = b'# AGENTS v4.0.1 (Format 2.0)\n'
            manifest_next = support.build_manifest(later, format_version='2.0')
            payload_next = support.make_zip(later, manifest_next)
            next_source = support.FakeReleaseSource(
                support.release_info('v4.0.1', payload_next), payload_next)
            report_next = run(project, next_source)
            self.assertEqual(report_next['result'], 'APPLIED', report_next['human_decisions'])
            self.assertEqual(entry_of(report_next, NEW_MASTER)['class'], 'ALREADY_CURRENT')
            self.assertEqual(entry_of(report_next, NEW_MASTER)['decision'], 'NOT_APPLICABLE')
            self.assertEqual(project.read('AGENTS.md'), later['AGENTS.md'])
            for rel, data in before_project.items():
                self.assertEqual(project.read(rel), data, rel)

    def test_existing_divergent_local_kit_file_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            project, source, _ = prepare(tmp)
            for old_path in migrate.LEGACY_EDITION_MOVES:
                project.path(old_path).unlink()
            local = b'# hand-written local kit/master.md\n'
            project.write(NEW_MASTER, local)

            report = run(project, source)
            self.assertEqual(report['result'], 'APPLIED', report['human_decisions'])
            item = entry_of(report, NEW_MASTER)
            self.assertEqual(item['class'], 'UNKNOWN_FILE')
            self.assertEqual(item['decision'], 'KEPT_LOCAL')
            self.assertEqual(project.read(NEW_MASTER), local)

    def test_unknown_target_format_fails_closed_with_zero_writes(self):
        for bad_format, tag in (('2.1', 'v4.1.0'), ('3.0', 'v5.0.0')):
            with self.subTest(bad_format=bad_format, tag=tag):
                with tempfile.TemporaryDirectory() as tmp:
                    project, source, _ = prepare(tmp, target_format=bad_format, tag=tag)
                    before = project.snapshot()
                    report = run(project, source)

                    self.assertEqual(report['result'], 'STOPPED_UNSAFE_PACKAGE')
                    checks = {c['check']: c['result']
                              for c in report['target']['verification']['checks']}
                    self.assertEqual(checks['VERSION_MATCH'], 'FAIL')
                    self.assertEqual(project.snapshot(), before)

    def test_dirty_worktree_without_isolation_fails_closed_with_zero_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            project, source, _ = prepare(tmp, git=True)
            project.write('src/app.py', b'print("uncommitted local edit")\n')
            before = project.snapshot()
            report = run(project, source, isolation=False)

            self.assertEqual(report['result'], 'STOPPED_DIRTY_WORKTREE')
            self.assertEqual(report['human_decisions'][0]['decision_id'], 'HD-12')
            self.assertEqual(source.fetch_count, 0)
            self.assertEqual(project.snapshot(), before)

    def test_missing_old_manifest_stops_before_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            project, source, _ = prepare(tmp, write_manifest=False)
            before = project.snapshot()
            report = run(project, source)

            self.assertEqual(report['result'], 'STOPPED_INVALID_BASELINE')
            self.assertEqual(source.fetch_count, 0)
            self.assertEqual(source.download_count, 0)
            self.assertEqual(project.snapshot(), before)

    def test_rollback_removes_new_kit_paths_on_write_fault(self):
        with tempfile.TemporaryDirectory() as tmp:
            project, source, _ = prepare(tmp)
            for old_path in migrate.LEGACY_EDITION_MOVES:
                project.path(old_path).unlink()
            before = project.snapshot()
            fault = support.FaultPlan(fail_after_writes=2)
            report = run(project, source, fault=fault)

            self.assertEqual(report['result'], 'ROLLED_BACK')
            self.assertEqual(report['rollback']['result'], 'SUCCEEDED')
            self.assertFalse(project.exists(NEW_MASTER))
            self.assertEqual(project.snapshot(), before)


class Format2OwnershipTests(unittest.TestCase):
    def test_docs_is_strictly_project_owned_and_kit_is_updatable(self):
        for host_path in ('docs/PROJECT.md', 'docs/orchestration.md', 'docs/design/notes.md'):
            with self.subTest(host_path=host_path):
                self.assertTrue(classify.is_project_owned(host_path))
        for kit_path in ('kit/orchestration.md', 'kit/master.md', 'kit/execution.md',
                         'kit/issue-template.md', 'kit/pr-template.md',
                         'kit/active-task-registry.md'):
            with self.subTest(kit_path=kit_path):
                self.assertFalse(classify.is_project_owned(kit_path))

    def test_kit_files_are_core_in_format_2_package_manifest(self):
        self.assertNotIn('edition', package.UPSTREAM_CATEGORIES)
        self.assertEqual(package.classify_upstream('kit/orchestration.md'), 'core')
        self.assertEqual(package.classify_upstream('kit/master.md'), 'core')
        self.assertEqual(package.classify_upstream('templates/task-packet.md'), 'template')
        self.assertEqual(package.classify_upstream('docs/PROJECT.md'), 'project-profile')

    def test_only_the_five_documented_edition_moves_are_recognised(self):
        self.assertEqual(len(migrate.LEGACY_MOVES), 5)
        self.assertEqual(migrate.target_of(LEGACY_MASTER), NEW_MASTER)
        self.assertEqual(migrate.target_of(LEGACY_EXECUTION), NEW_EXECUTION)
        self.assertEqual(migrate.source_of(NEW_MASTER), LEGACY_MASTER)
        self.assertIsNone(migrate.target_of('kit/orchestration.md'))
        self.assertIsNone(migrate.target_of('editions/local/master.md'))
        self.assertIsNone(migrate.target_of('docs/orchestration.md'))

    def test_classification_keeps_both_sides_of_each_move(self):
        baseline = {'AGENTS.md': 'a' * 64, LEGACY_MASTER: 'b' * 64}
        current = dict(baseline)
        target = {'AGENTS.md': 'c' * 64, NEW_MASTER: 'd' * 64}
        result = classify.classify_files(baseline, current, target)

        old = next(item for item in result.files if item['path'] == LEGACY_MASTER)
        new = next(item for item in result.files if item['path'] == NEW_MASTER)
        self.assertEqual((old['class'], old['decision']), ('UPSTREAM_RENAME', 'KEPT_LOCAL'))
        self.assertEqual((new['class'], new['decision']), ('UPSTREAM_RENAME', 'KEPT_LOCAL'))
        self.assertEqual(result.renames, [LEGACY_MASTER])
        self.assertTrue(result.blocked)


if __name__ == '__main__':
    unittest.main()
