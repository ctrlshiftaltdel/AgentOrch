"""Tests for the read-only stateless G2 scope check (`scripts/check_scope.py`).

The tool answers one question: is every changed path (committed since an
explicit `--base` SHA, plus working-tree edits, plus untracked files) inside
the declared allowed paths (`--allowed`, `--task-packet`, or `--issue-body`)?
Exit codes mirror `scripts/check_drift.py`: 0 in scope, 2 out of scope, 1
invalid input or undeterminable.

Every test builds its own throwaway Git repository; no SQLite task database is
used and the repository's Git configuration is never touched.
"""
import ast
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import check_scope as check  # noqa: E402

NEVER = '0' * 40
EXPECTED_REPORT_KEYS = sorted((
    'tool',
    'report_schema_version',
    'root',
    'layout',
    'status',
    'exit_code',
    'source',
    'base',
    'changes',
    'in_scope',
    'out_of_scope',
    'summary',
    'notes',
))


def pin_text_handling(git_command):
    """Keep committed bytes and working-tree bytes identical across platforms."""
    git_command('config', 'core.autocrlf', 'false')


class GitFixture:
    """A minimal throwaway Git repository with a known base commit."""

    def __init__(self, tmp):
        self.root = Path(tmp).resolve()
        self.git('init', '-q')
        self.git('config', 'user.name', 'Scope Test')
        self.git('config', 'user.email', 'scope@example.invalid')
        self.git('config', 'commit.gpgsign', 'false')
        pin_text_handling(self.git)
        self.write('docs/PROJECT.md', '# Project\n\n- `edition`: `github`\n')
        self.base = self.commit('base')

    def git(self, *args, check_ok=True):
        return subprocess.run(['git', '-C', str(self.root), *args],
                              capture_output=True, text=True, check=check_ok)

    def commit(self, message='change'):
        self.git('add', '-A')
        self.git('commit', '-q', '-m', message)
        return self.git('rev-parse', 'HEAD').stdout.strip()

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return path

    def remove(self, rel):
        (self.root / rel).unlink()

    def tree_snapshot(self):
        return sorted(p.relative_to(self.root).as_posix()
                      for p in self.root.rglob('*') if p.is_file())


class DecouplingTests(unittest.TestCase):
    """scripts/check_scope.py must not import sqlite3 or scripts.orchestrator."""

    def test_no_sqlite_or_orchestrator_imports(self):
        source = (ROOT / 'scripts' / 'check_scope.py').read_text(encoding='utf-8')
        tree = ast.parse(source)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name)
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imported.add(node.module)
                for alias in node.names:
                    imported.add(f'{node.module}.{alias.name}' if node.module else alias.name)
        for name in imported:
            self.assertNotIn('sqlite3', name)
            self.assertNotIn('orchestrator', name)

    def test_normalize_path_and_overlaps_defined_locally(self):
        self.assertEqual(check.ISOLATED_DIRNAME, 'agentorch')
        self.assertEqual(check.normalize_path('src/'), 'src')
        self.assertEqual(check.normalize_path('src\\a.py'), 'src/a.py')
        self.assertTrue(check.overlaps('src/a.py', 'src/a.py'))
        self.assertTrue(check.overlaps('src/a.py', 'src'))
        self.assertTrue(check.overlaps('src', 'src/a.py'))
        self.assertTrue(check.overlaps('anything.py', '.'))
        self.assertTrue(check.overlaps('.', 'anything.py'))
        self.assertFalse(check.overlaps('src/a.py', 'src/b.py'))
        self.assertFalse(check.overlaps('src2/a.py', 'src'))

        for bad in ('', '   ', '/etc/passwd', 'C:/Windows/win.ini', 'C:\\win\\a',
                    '.', './src', 'src/./a.py', '..', '../secret', 'src/../a.py',
                    'src/*.py', 'src/?.py', 'src/[ab].py'):
            with self.assertRaises(ValueError, msg=bad):
                check.normalize_path(bad)


class CheckScopeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.fx = GitFixture(self.tmp.name)
        self.inputs = Path(tempfile.mkdtemp(prefix='scope-inputs-'))
        self.addCleanup(shutil.rmtree, self.inputs, True)

    def tearDown(self):
        self.tmp.cleanup()

    def write_input(self, name, content):
        path = self.inputs / name
        path.write_text(content, encoding='utf-8')
        return path

    def run_tool(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = check.main(['--root', str(self.fx.root), *args])
        return code, out.getvalue(), err.getvalue()

    def run_json(self, *args):
        code, out, err = self.run_tool('--json', *args)
        return code, json.loads(out), err

    # --- --allowed mode & report schema --------------------------------------
    def test_allowed_single_and_repeated_in_scope_returns_zero(self):
        self.fx.write('src/app.py', 'print("ok")\n')
        self.fx.commit('add app')
        self.fx.write('src/app.py', 'print("ok")\nprint("more")\n')
        self.fx.write('tests/test_app.py', 'assert True\n')

        code, report, _ = self.run_json(
            '--allowed', 'src/', '--allowed', 'tests/test_app.py',
            '--base', self.fx.base)
        self.assertEqual(code, 0, report)
        self.assertEqual(sorted(report), EXPECTED_REPORT_KEYS)
        self.assertEqual(report['report_schema_version'], 3)
        self.assertEqual(report['tool'], 'check_scope')
        self.assertEqual(report['layout'], 'flat')
        self.assertEqual(report['status'], 'in-scope')
        self.assertEqual(report['exit_code'], 0)
        self.assertEqual(report['source'], {
            'kind': 'allowed',
            'allowed_paths': ['src', 'tests/test_app.py'],
        })
        self.assertEqual(report['base'], {'sha': self.fx.base, 'source': '--base'})
        self.assertEqual(report['in_scope'], ['src/app.py', 'tests/test_app.py'])
        self.assertEqual(report['out_of_scope'], [])

    def test_out_of_scope_change_returns_two(self):
        self.fx.write('docs/notes.md', 'unrelated\n')
        code, report, _ = self.run_json('--allowed', 'src/', '--base', self.fx.base)
        self.assertEqual(code, 2)
        self.assertEqual(report['status'], 'out-of-scope')
        self.assertEqual(report['out_of_scope'], ['docs/notes.md'])
        self.assertEqual(report['exit_code'], 2)

    def test_parent_directory_prefix_overlap(self):
        self.fx.write('src/deep/nested/mod.py', 'x\n')
        code, report, _ = self.run_json('--allowed', 'src/', '--base', self.fx.base)
        self.assertEqual(code, 0, report)
        self.assertIn('src/deep/nested/mod.py', report['in_scope'])

    def test_sibling_file_outside_single_file_path_is_out_of_scope(self):
        self.fx.write('src/other.py', 'x\n')
        code, report, _ = self.run_json('--allowed', 'src/core.py', '--base', self.fx.base)
        self.assertEqual(code, 2, report)
        self.assertEqual(report['out_of_scope'], ['src/other.py'])

    def test_untracked_files_are_changes(self):
        self.fx.write('src/new.py', 'x\n')
        self.fx.write('notes.txt', 'x\n')
        code, report, _ = self.run_json('--allowed', 'src/', '--base', self.fx.base)
        self.assertEqual(code, 2, report)
        self.assertIn('src/new.py', report['in_scope'])
        self.assertEqual(report['out_of_scope'], ['notes.txt'])
        sources = {item['path']: item['sources'] for item in report['changes']}
        self.assertEqual(sources['notes.txt'], ['untracked'])

    def test_deleted_files_are_changes(self):
        self.fx.write('src/old.py', 'x\n')
        self.fx.commit('add old')
        self.fx.remove('src/old.py')
        code, report, _ = self.run_json('--allowed', 'src/', '--base', self.fx.base)
        self.assertEqual(code, 0, report)
        self.assertIn('src/old.py', report['in_scope'])
        sources = {item['path']: item['sources'] for item in report['changes']}
        self.assertIn('worktree', sources['src/old.py'])

        self.fx.write('docs/gone.md', 'x\n')
        self.fx.commit('add gone')
        self.fx.remove('docs/gone.md')
        code, report, _ = self.run_json('--allowed', 'src/', '--base', self.fx.base)
        self.assertEqual(code, 2, report)
        self.assertEqual(report['out_of_scope'], ['docs/gone.md'])

    def test_rename_reports_both_sides(self):
        self.fx.write('src/a.py', 'x\n')
        self.fx.commit('add a')
        (self.fx.root / 'other').mkdir()
        self.fx.git('mv', 'src/a.py', 'other/a.py')
        code, report, _ = self.run_json('--allowed', 'src/', '--base', self.fx.base)
        self.assertEqual(code, 2, report)
        self.assertIn('src/a.py', report['in_scope'])
        self.assertEqual(report['out_of_scope'], ['other/a.py'])

    def test_no_changes_against_base_returns_zero_with_note(self):
        code, report, _ = self.run_json('--allowed', 'src/', '--base', self.fx.base)
        self.assertEqual(code, 0, report)
        self.assertEqual(report['changes'], [])
        self.assertTrue(any('no changes' in note for note in report['notes']))

    # --- --task-packet mode --------------------------------------------------
    def test_task_packet_inline_backticked_and_plain(self):
        packet = self.write_input(
            'packet-inline.md',
            '# Task Packet\n\n'
            '- **Task ID:** TASK-319\n'
            '- **Allowed paths:** `src/a.py`, `tests/`\n'
            '- **Forbidden paths:** everything else\n',
        )
        self.fx.write('src/a.py', 'ok\n')
        self.fx.write('tests/test_a.py', 'ok\n')
        code, report, _ = self.run_json('--task-packet', str(packet), '--base', self.fx.base)
        self.assertEqual(code, 0, report)
        self.assertEqual(report['source'], {
            'kind': 'task-packet',
            'allowed_paths': ['src/a.py', 'tests'],
        })

        plain = self.write_input(
            'packet-plain.md',
            '- **Allowed paths:** src/a.py, tests/\n',
        )
        code, report, _ = self.run_json('--task-packet', str(plain), '--base', self.fx.base)
        self.assertEqual(code, 0, report)
        self.assertEqual(report['source']['allowed_paths'], ['src/a.py', 'tests'])

    def test_task_packet_indented_bullet_list(self):
        packet = self.write_input(
            'packet-bullets.md',
            '- **Task ID:** TASK-319\n'
            '- **Allowed paths:**\n'
            '  - `scripts/check_scope.py`\n'
            '  - `scripts/report_metrics.py` — metrics\n'
            '  - tests/test_check_scope.py\n'
            '- **Forbidden paths:** `AGENTS.md`\n',
        )
        self.fx.write('scripts/check_scope.py', 'x\n')
        self.fx.write('tests/test_check_scope.py', 'x\n')
        code, report, _ = self.run_json('--task-packet', str(packet), '--base', self.fx.base)
        self.assertEqual(code, 0, report)
        self.assertEqual(report['source']['allowed_paths'], [
            'scripts/check_scope.py',
            'scripts/report_metrics.py',
            'tests/test_check_scope.py',
        ])

    def test_task_packet_missing_or_empty_field_fails_closed(self):
        missing = self.write_input('missing.md', '- **Task ID:** T-1\n')
        code, out, err = self.run_tool('--task-packet', str(missing), '--base', self.fx.base)
        self.assertEqual(code, 1)
        self.assertIn('Allowed paths', err)

        empty = self.write_input(
            'empty.md',
            '- **Allowed paths:**\n'
            '- **Forbidden paths:** docs/\n',
        )
        code, out, err = self.run_tool('--task-packet', str(empty), '--base', self.fx.base)
        self.assertEqual(code, 1)
        self.assertIn('no allowed paths', err)

    def test_task_packet_invalid_path_fails_without_leaking_content(self):
        secret = '../SECRET_PATH_TOKEN'
        bad = self.write_input('bad.md', f'- **Allowed paths:** `{secret}`\n')
        code, out, err = self.run_tool(
            '--task-packet', str(bad), '--base', self.fx.base, '--json')
        self.assertEqual(code, 1)
        self.assertNotIn(secret, out)
        self.assertNotIn(secret, err)
        self.assertEqual(json.loads(out)['status'], 'error')

    # --- --issue-body mode ---------------------------------------------------
    def test_issue_body_chinese_heading_and_annotations(self):
        body = self.write_input(
            'issue-zh.md',
            '## 目标\n\n解耦 SQLite。\n\n'
            '## 可改路径\n\n'
            '- `scripts/check_scope.py`（删除 SQLite）\n'
            '- `scripts/report_metrics.py` — 纯 JSON 指标\n'
            '- docs/metrics.md\n'
            '- \n'
            '## 禁改路径\n\n'
            '- `scripts/orchestrator.py`\n',
        )
        self.fx.write('scripts/check_scope.py', 'x\n')
        self.fx.write('docs/metrics.md', 'x\n')
        code, report, _ = self.run_json('--issue-body', str(body), '--base', self.fx.base)
        self.assertEqual(code, 0, report)
        self.assertEqual(report['source'], {
            'kind': 'issue-body',
            'allowed_paths': [
                'scripts/check_scope.py',
                'scripts/report_metrics.py',
                'docs/metrics.md',
            ],
        })

        # Ensure paths under `## 禁改路径` were NOT included.
        self.fx.write('scripts/orchestrator.py', 'forbidden\n')
        code, report, _ = self.run_json('--issue-body', str(body), '--base', self.fx.base)
        self.assertEqual(code, 2, report)
        self.assertEqual(report['out_of_scope'], ['scripts/orchestrator.py'])

    def test_issue_body_english_heading(self):
        body = self.write_input(
            'issue-en.md',
            '## Goal\n\nRefactor.\n\n'
            '## Allowed paths\n\n'
            '* `src/a.py` — main module\n'
            '* tests/\n'
            '## Forbidden paths\n\n'
            '* `README.md`\n',
        )
        self.fx.write('src/a.py', 'x\n')
        self.fx.write('tests/test_a.py', 'x\n')
        code, report, _ = self.run_json('--issue-body', str(body), '--base', self.fx.base)
        self.assertEqual(code, 0, report)
        self.assertEqual(report['source'], {
            'kind': 'issue-body',
            'allowed_paths': ['src/a.py', 'tests'],
        })

    def test_issue_body_missing_or_empty_section_fails_closed(self):
        missing = self.write_input('no-section.md', '## 目标\n\n仅描述。\n')
        code, _, err = self.run_tool('--issue-body', str(missing), '--base', self.fx.base)
        self.assertEqual(code, 1)
        self.assertIn('missing', err)

        empty = self.write_input(
            'empty-section.md',
            '## 可改路径\n\n- \n*   \n\n## 禁改路径\n\n- `README.md`\n',
        )
        code, _, err = self.run_tool('--issue-body', str(empty), '--base', self.fx.base)
        self.assertEqual(code, 1)
        self.assertIn('no allowed paths', err)

    def test_issue_body_invalid_path_fails_without_leaking_content(self):
        secret = '/etc/SECRET_ISSUE_TOKEN'
        bad = self.write_input('bad-issue.md', f'## Allowed paths\n\n- `{secret}`\n')
        code, out, err = self.run_tool(
            '--issue-body', str(bad), '--base', self.fx.base, '--json')
        self.assertEqual(code, 1)
        self.assertNotIn(secret, out)
        self.assertNotIn(secret, err)
        self.assertEqual(json.loads(out)['status'], 'error')

    # --- mutual exclusivity & invalid inputs ---------------------------------
    def test_zero_or_multiple_allowed_sources_fail_closed(self):
        packet = self.write_input('p.md', '- **Allowed paths:** `src/`\n')
        issue = self.write_input('i.md', '## Allowed paths\n\n- `src/`\n')

        code, _, err = self.run_tool('--base', self.fx.base)
        self.assertEqual(code, 1)
        self.assertIn('required', err)

        for combo in (
            ('--allowed', 'src/', '--task-packet', str(packet)),
            ('--allowed', 'src/', '--issue-body', str(issue)),
            ('--task-packet', str(packet), '--issue-body', str(issue)),
            ('--allowed', 'src/', '--task-packet', str(packet), '--issue-body', str(issue)),
        ):
            code, _, err = self.run_tool(*combo, '--base', self.fx.base)
            self.assertEqual(code, 1, combo)
            self.assertIn('mutually exclusive', err)

    def test_invalid_allowed_paths_return_one(self):
        for bad in ('../escape', 'src/../escape', '/abs/file.py', 'C:/win/file.py',
                    'src/*.py', 'src/?.py', 'src/[a].py', '.', './src'):
            code, _, err = self.run_tool('--allowed', bad, '--base', self.fx.base)
            self.assertEqual(code, 1, bad)
            self.assertIn('invalid', err.lower())

    def test_missing_or_invalid_base_returns_one(self):
        code, _, err = self.run_tool('--allowed', 'src/')
        self.assertEqual(code, 1)
        self.assertIn('--base', err)

        for bad in ('deadbeef', 'main', self.fx.base[:39], self.fx.base + 'a', 'g' * 40):
            code, _, err = self.run_tool('--allowed', 'src/', '--base', bad)
            self.assertEqual(code, 1, bad)
            self.assertIn('40-hex', err)

        code, _, err = self.run_tool('--allowed', 'src/', '--base', NEVER)
        self.assertEqual(code, 1)
        self.assertIn('not a commit', err)

    def test_invalid_cli_arguments_return_one_not_argparse_two(self):
        with contextlib.redirect_stderr(io.StringIO()):
            code = check.main(['--root', str(self.fx.root), '--nonsense'])
        self.assertEqual(code, 1)

    def test_root_outside_git_work_tree_returns_one(self):
        outside = Path(self.tmp.name) / 'plain'
        outside.mkdir()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = check.main(['--root', str(outside), '--allowed', 'src/',
                               '--base', self.fx.base])
        self.assertEqual(code, 1)
        self.assertIn('git', err.getvalue().lower())

    # --- read-only & Git hardening -------------------------------------------
    def test_run_never_writes_or_touches_git_configuration(self):
        self.fx.write('src/app.py', 'x\n')
        config_path = self.fx.root / '.git' / 'config'
        config_before = config_path.read_bytes()
        hooks_before = sorted(p.name for p in (self.fx.root / '.git' / 'hooks').iterdir())
        hooks_path_before = self.fx.git('config', '--get', 'core.hooksPath', check_ok=False)
        tree_before = self.fx.tree_snapshot()
        status_before = self.fx.git('status', '--porcelain').stdout

        self.assertEqual(self.run_tool('--allowed', 'src/', '--base', self.fx.base)[0], 0)
        self.assertEqual(self.run_tool('--allowed', 'src/', '--base', 'bad')[0], 1)

        self.assertEqual(config_path.read_bytes(), config_before)
        self.assertEqual(sorted(p.name for p in (self.fx.root / '.git' / 'hooks').iterdir()),
                         hooks_before)
        hooks_path_after = self.fx.git('config', '--get', 'core.hooksPath', check_ok=False)
        self.assertEqual(hooks_path_after.returncode, hooks_path_before.returncode)
        self.assertNotEqual(hooks_path_before.returncode, 0)
        self.assertEqual(hooks_path_after.stdout, '')
        self.assertEqual(self.fx.tree_snapshot(), tree_before)
        self.assertEqual(self.fx.git('status', '--porcelain').stdout, status_before)

    def test_flat_default_cwd_uses_current_directory(self):
        self.fx.write('src/app.py', 'x\n')
        previous = os.getcwd()
        os.chdir(self.fx.root)
        try:
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = check.main(['--allowed', 'src/', '--base', self.fx.base, '--json'])
        finally:
            os.chdir(previous)
        self.assertEqual(code, 0, err.getvalue())
        report = json.loads(out.getvalue())
        self.assertEqual(report['root'], str(self.fx.root))
        self.assertEqual(report['layout'], 'flat')

    def test_flat_explicit_root_must_be_work_tree_top_level(self):
        subdir = self.fx.root / 'src'
        subdir.mkdir(exist_ok=True)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = check.main(['--root', str(subdir), '--allowed', 'src/',
                               '--base', self.fx.base])
        self.assertEqual(code, 1)
        self.assertIn('top level', err.getvalue())

    def test_git_environment_redirection_is_ignored(self):
        self.fx.write('src/app.py', 'x\n')
        with tempfile.TemporaryDirectory() as other:
            decoy = GitFixture(other)
            decoy.write('decoy-only.txt', 'x\n')
            saved = {name: os.environ.get(name) for name in ('GIT_DIR', 'GIT_WORK_TREE')}
            os.environ['GIT_DIR'] = str(decoy.root / '.git')
            os.environ['GIT_WORK_TREE'] = str(decoy.root)
            try:
                code, report, err = self.run_json('--allowed', 'src/', '--base', self.fx.base)
            finally:
                for name, value in saved.items():
                    if value is None:
                        os.environ.pop(name, None)
                    else:
                        os.environ[name] = value
        self.assertEqual(code, 0, (report, err))
        self.assertEqual(report['root'], str(self.fx.root))
        self.assertIn('src/app.py', report['in_scope'])
        self.assertNotIn('decoy-only.txt', [item['path'] for item in report['changes']])

    def test_repository_configured_external_program_is_not_run(self):
        self.fx.write('src/app.py', 'x\n')
        with tempfile.TemporaryDirectory() as tools:
            marker = Path(tools) / 'fsmonitor-ran'
            script = Path(tools) / 'fsmonitor.sh'
            script.write_text(f'#!/bin/sh\necho ran >> "{marker}"\nexit 0\n',
                              encoding='utf-8')
            os.chmod(script, 0o755)
            self.fx.git('config', 'core.fsmonitor', str(script))

            code, _, err = self.run_tool('--allowed', 'src/', '--base', self.fx.base)
            self.assertEqual(code, 0, err)
            self.assertFalse(
                marker.exists(),
                'check_scope must not let repository config run an external program')

    def test_git_stderr_and_file_contents_are_never_forwarded(self):
        secret = 'SECRET-FILE-CONTENT-MUST-NOT-LEAK'
        failing = subprocess.CompletedProcess(['git'], 128, stdout=b'',
                                              stderr=secret.encode())
        with mock.patch.object(check.subprocess, 'run', return_value=failing):
            code, out, err = self.run_tool(
                '--allowed', 'src/', '--base', self.fx.base, '--json')
        self.assertEqual(code, 1)
        self.assertNotIn(secret, out)
        self.assertNotIn(secret, err)
        self.assertEqual(json.loads(out)['status'], 'error')


# --- isolated layout ---------------------------------------------------------

AGENTORCH = 'agentorch'


def _git(root, *args, check_ok=True):
    return subprocess.run(['git', '-C', str(root), *args],
                          capture_output=True, text=True, check=check_ok)


def _write(root, rel, text):
    path = Path(root) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    return path


def _commit(root, message):
    _git(root, 'add', '-A')
    _git(root, 'commit', '-q', '-m', message)
    return _git(root, 'rev-parse', 'HEAD').stdout.strip()


def build_host_repo(root):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    _git(root, 'init', '-q')
    _git(root, 'config', 'user.name', 'Scope Test')
    _git(root, 'config', 'user.email', 'scope@example.invalid')
    _git(root, 'config', 'commit.gpgsign', 'false')
    pin_text_handling(lambda *args: _git(root, *args))
    _write(root, 'AGENTS.md', '# Host rules\n')
    _write(root, 'src/app.py', 'v1\n')
    return _commit(root, 'host base')


def build_isolated_host(tmp, linked=False, markers=('VERSION.md', 'MANIFEST.json')):
    """Host H plus ``H/agentorch`` K with ONLY check_scope.py (no orchestrator.py)."""
    tmp = Path(tmp)
    if linked:
        main = tmp / 'main'
        build_host_repo(main)
        host = tmp / 'host'
        _git(main, 'worktree', 'add', '-q', '-b', 'task/wt', str(host))
    else:
        main = None
        host = tmp / 'host'
        build_host_repo(host)
    kit = host / AGENTORCH
    (kit / 'scripts').mkdir(parents=True)
    shutil.copyfile(ROOT / 'scripts' / 'check_scope.py',
                    kit / 'scripts' / 'check_scope.py')
    if 'VERSION.md' in markers:
        _write(kit, 'VERSION.md', '# Agent-Orchestration Starter Kit\n\n- Format version: 4.0\n')
    if 'MANIFEST.json' in markers:
        _write(kit, 'MANIFEST.json', '{"schema_version": 1}\n')
    _write(kit, '.gitignore', '.local/\n__pycache__/\n')
    scaffold = _commit(host, 'install agentorch')
    return main, host, kit, scaffold


def run_isolated(kit, args, cwd):
    env = os.environ.copy()
    for name in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'PYTHONPATH'):
        env.pop(name, None)
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    return subprocess.run(
        [sys.executable, '-B', str(Path(kit) / 'scripts' / 'check_scope.py'), *args],
        cwd=str(cwd), capture_output=True, text=True, env=env)


def _outside(tmp):
    path = Path(tmp) / 'outside'
    path.mkdir(exist_ok=True)
    return path


class IsolatedLayoutTest(unittest.TestCase):
    """Isolated layout pins Git to host H without needing orchestrator.py."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_linked_worktree_works_without_orchestrator_py(self):
        main, host, kit, scaffold = build_isolated_host(self.base, linked=True)
        self.assertTrue((host / '.git').is_file())
        self.assertFalse((kit / 'scripts' / 'orchestrator.py').exists())

        (host / 'src' / 'app.py').write_text('v2\n', encoding='utf-8')
        (host / 'docs').mkdir()
        (host / 'docs' / 'notes.md').write_text('out of scope\n', encoding='utf-8')
        (main / 'src' / 'main_only.py').write_text('decoy\n', encoding='utf-8')

        args = ['--allowed', 'src/', '--base', scaffold, '--json']
        proc = run_isolated(kit, args, _outside(self.base))
        self.assertEqual(proc.returncode, 2, proc.stderr)
        report = json.loads(proc.stdout)
        self.assertEqual(report['status'], 'out-of-scope')
        self.assertEqual(report['layout'], 'isolated')
        self.assertEqual(report['root'], str(host.resolve()))
        self.assertIn('src/app.py', report['in_scope'])
        self.assertEqual(report['out_of_scope'], ['docs/notes.md'])
        paths = [item['path'] for item in report['changes']]
        self.assertNotIn('src/main_only.py', paths)

        explicit = run_isolated(kit, [*args, '--root', str(host)], _outside(self.base))
        self.assertEqual(explicit.returncode, 2, explicit.stderr)

    def test_isolated_accepts_either_version_or_manifest_marker(self):
        for markers in (('VERSION.md',), ('MANIFEST.json',)):
            sub = self.base / f'case-{markers[0]}'
            sub.mkdir()
            _, host, kit, scaffold = build_isolated_host(sub, markers=markers)
            (host / 'src' / 'app.py').write_text('v2\n', encoding='utf-8')
            proc = run_isolated(kit, ['--allowed', 'src/', '--base', scaffold, '--json'],
                                _outside(self.base))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(proc.stdout)['layout'], 'isolated')

    def test_explicit_root_outside_host_is_refused(self):
        main, _, kit, scaffold = build_isolated_host(self.base, linked=True)
        proc = run_isolated(
            kit, ['--allowed', 'src/', '--base', scaffold, '--json', '--root', str(main)],
            _outside(self.base))
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertNotIn('in-scope', proc.stdout)
        self.assertIn('host work-tree top level', proc.stderr)

    def test_missing_version_markers_are_refused(self):
        _, _, kit, scaffold = build_isolated_host(self.base, markers=())
        proc = run_isolated(kit, ['--allowed', 'src/', '--base', scaffold, '--json'],
                            _outside(self.base))
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn('version marker', proc.stderr.lower())

    def test_symlinked_agentorch_root_is_refused(self):
        host = self.base / 'host'
        scaffold = build_host_repo(host)
        real_kit = self.base / 'real-kit'
        (real_kit / 'scripts').mkdir(parents=True)
        shutil.copyfile(ROOT / 'scripts' / 'check_scope.py',
                        real_kit / 'scripts' / 'check_scope.py')
        _write(real_kit, 'VERSION.md', '# Kit\n')
        os.symlink(real_kit, host / AGENTORCH)

        proc = run_isolated(host / AGENTORCH,
                            ['--allowed', 'src/', '--base', scaffold, '--json'],
                            _outside(self.base))
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn('symlink', proc.stderr.lower())

    def test_symlinked_host_root_is_refused(self):
        _, host, _, scaffold = build_isolated_host(self.base)
        host_link = self.base / 'host-link'
        os.symlink(host, host_link)
        proc = run_isolated(host_link / AGENTORCH,
                            ['--allowed', 'src/', '--base', scaffold, '--json'],
                            _outside(self.base))
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn('symlink', proc.stderr.lower())


# --- symlink & _O_NOFOLLOW == 0 fallback tests on input files ----------------

class NoFollowInputFileTest(unittest.TestCase):
    """Hardened regular-file reading for --task-packet and --issue-body."""

    def setUp(self):
        self.repo_tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.repo_tmp.cleanup)
        self.fx = GitFixture(self.repo_tmp.name)
        self.outside = Path(tempfile.mkdtemp(prefix='scope-nofollow-'))
        self.addCleanup(shutil.rmtree, self.outside, True)

    def hide_no_follow(self):
        saved = getattr(os, 'O_NOFOLLOW', None)
        if saved is not None:
            del os.O_NOFOLLOW
            self.addCleanup(setattr, os, 'O_NOFOLLOW', saved)
        patcher = mock.patch.object(check, '_O_NOFOLLOW', 0, create=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_tool(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = check.main(['--root', str(self.fx.root), *args])
        return code, out.getvalue(), err.getvalue()

    def make_packet(self, name='packet.md'):
        path = self.outside / name
        path.write_text('- **Allowed paths:** `src/`\n', encoding='utf-8')
        return path

    def make_issue(self, name='issue.md'):
        path = self.outside / name
        path.write_text('## 可改路径\n\n- `src/`\n', encoding='utf-8')
        return path

    def test_with_o_nofollow_symlink_task_packet_and_issue_body_refused(self):
        packet_target = self.make_packet('real-packet.md')
        packet_link = self.outside / 'packet-link.md'
        os.symlink(packet_target, packet_link)

        issue_target = self.make_issue('real-issue.md')
        issue_link = self.outside / 'issue-link.md'
        os.symlink(issue_target, issue_link)

        for flag, link in (('--task-packet', packet_link), ('--issue-body', issue_link)):
            code, out, err = self.run_tool(flag, str(link), '--base', self.fx.base, '--json')
            self.assertEqual(code, 1, (flag, out, err))
            payload = json.loads(out)
            self.assertEqual(payload['status'], 'error')
            self.assertIn('symlink', payload['error'].lower())

    def test_directory_missing_and_non_utf8_input_files_refused(self):
        subdir = self.outside / 'a-dir'
        subdir.mkdir()
        code, _, err = self.run_tool('--task-packet', str(subdir), '--base', self.fx.base)
        self.assertEqual(code, 1)
        self.assertIn('not a regular file', err)

        missing = self.outside / 'missing.md'
        code, _, err = self.run_tool('--issue-body', str(missing), '--base', self.fx.base)
        self.assertEqual(code, 1)

        bad_utf8 = self.outside / 'binary.md'
        bad_utf8.write_bytes(b'\xff\xfe\x00not-utf8')
        code, _, err = self.run_tool('--issue-body', str(bad_utf8), '--base', self.fx.base)
        self.assertEqual(code, 1)
        self.assertIn('UTF-8', err)

    def test_without_o_nofollow_symlink_refused_and_regular_file_works(self):
        self.hide_no_follow()
        packet = self.make_packet('reg-packet.md')
        issue = self.make_issue('reg-issue.md')
        packet_link = self.outside / 'sym-packet.md'
        issue_link = self.outside / 'sym-issue.md'
        os.symlink(packet, packet_link)
        os.symlink(issue, issue_link)

        self.fx.write('src/app.py', 'x\n')

        for flag, link in (('--task-packet', packet_link), ('--issue-body', issue_link)):
            code, out, _ = self.run_tool(flag, str(link), '--base', self.fx.base, '--json')
            self.assertEqual(code, 1)
            self.assertIn('symlink', json.loads(out)['error'].lower())

        for flag, reg in (('--task-packet', packet), ('--issue-body', issue)):
            code, out, err = self.run_tool(flag, str(reg), '--base', self.fx.base, '--json')
            self.assertEqual(code, 0, (flag, out, err))
            self.assertIn('src/app.py', json.loads(out)['in_scope'])

    def test_without_o_nofollow_missing_identity_fails_closed(self):
        self.hide_no_follow()
        packet = self.make_packet()
        with mock.patch.object(check, '_file_identity', return_value=None, create=True):
            code, out, _ = self.run_tool(
                '--task-packet', str(packet), '--base', self.fx.base, '--json')
        self.assertEqual(code, 1)
        payload = json.loads(out)
        self.assertEqual(payload['status'], 'error')
        self.assertIn('identity', payload['error'].lower())

    def test_without_o_nofollow_mismatched_identity_is_refused(self):
        self.hide_no_follow()
        issue = self.make_issue()
        real = check._file_identity(os.lstat(issue))
        self.assertIsNotNone(real)
        calls = []

        def swapped_identity(info):
            calls.append(info)
            if len(calls) == 1:
                return real
            return (real[0], real[1] + 1)

        with mock.patch.object(check, '_file_identity', side_effect=swapped_identity,
                               create=True):
            with self.assertRaises(check.ScopeError) as caught:
                check._open_regular_file(issue, 'issue body')
        self.assertIn('changed while it was being opened', str(caught.exception))


if __name__ == '__main__':
    unittest.main()
