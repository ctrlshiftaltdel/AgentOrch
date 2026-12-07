"""Tests for scripts/run_delivery_scenarios.py.

The runner is the acceptance step that proves the kit stops the failures it
documents, so the runner itself has to be tested: a scenario that crashes must
be recorded and must not end the run, and the exit code has to tell "all gates
held" apart from "a gate failed" and from "the runner could not run at all".
"""
import ast
import contextlib
import importlib.util
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'run_delivery_scenarios.py'
spec = importlib.util.spec_from_file_location('run_delivery_scenarios', SCRIPT)
runner = importlib.util.module_from_spec(spec)
# Register before exec: the runner uses `from __future__ import annotations`,
# and dataclass processing resolves KW_ONLY through sys.modules[__name__].
sys.modules[spec.name] = runner
spec.loader.exec_module(runner)

ROOT = SCRIPT.parents[1]
SCENARIO_DOC = ROOT / runner.SCENARIO_DOC


def scenario(scenario_id, fn, kind='negative'):
    return runner.Scenario(scenario_id, 'D', kind, f'synthetic {scenario_id}',
                           'synthetic precondition', 'synthetic defect',
                           'synthetic gate', 'synthetic evidence',
                           'temporary workdir', fn)


def passing(ctx):
    return ['the gate held']


def crashing(ctx):
    raise ZeroDivisionError('synthetic non-assertion failure')


def failing(ctx):
    raise runner.ScenarioFailed('the expected gate did not fire')


class RegistryTests(unittest.TestCase):
    def test_scenario_ids_are_unique_and_groups_are_complete(self):
        ids = runner.scenario_ids()
        self.assertEqual(len(ids), len(set(ids)))
        for group in 'ABCDE':
            self.assertTrue(any(item.group == group for item in runner.SCENARIOS),
                            f'group {group} has no scenario')

    def test_positive_controls_and_negative_groups_both_exist(self):
        kinds = {item.kind for item in runner.SCENARIOS}
        self.assertEqual(kinds, {'positive', 'negative', 'safety'})
        positives = [item for item in runner.SCENARIOS if item.kind == 'positive']
        self.assertGreaterEqual(len(positives), 4)

    def test_self_improvement_fallbacks_are_not_counted_as_positive_controls(self):
        by_id = {item.id: item for item in runner.SCENARIOS}
        for scenario_id in ('A8', 'A15'):
            self.assertEqual(by_id[scenario_id].kind, 'safety')
            self.assertIn('NOT IMPLEMENTED', by_id[scenario_id].title)
        positives = {item.id for item in runner.SCENARIOS if item.kind == 'positive'}
        self.assertNotIn('A8', positives)
        self.assertNotIn('A15', positives)

    def test_agent_selection_group_keeps_its_positive_control(self):
        group = [item for item in runner.SCENARIOS if item.group == 'E']
        self.assertTrue(any(item.kind == 'positive' for item in group),
                        'group E has no positive control')
        self.assertGreaterEqual(sum(1 for item in group if item.kind == 'negative'), 10,
                                'group E lost negative coverage')

    def test_every_scenario_declares_its_contract(self):
        for item in runner.SCENARIOS:
            for field in ('id', 'group', 'kind', 'title', 'precondition', 'defect',
                          'gate', 'evidence', 'cleanup'):
                self.assertTrue(getattr(item, field), f'{item.id} has an empty {field}')
            self.assertIn(item.kind, ('positive', 'negative', 'safety'))
            self.assertIn(item.group, 'ABCDE')

    def test_select_rejects_unknown_ids(self):
        with self.assertRaises(runner.ToolError):
            runner.select_scenarios(['NOPE'])

    @unittest.skipUnless(SCENARIO_DOC.is_file(), 'repository-only document is not shipped')
    def test_scenario_document_lists_every_scenario(self):
        text = SCENARIO_DOC.read_text(encoding='utf-8')
        for item in runner.SCENARIOS:
            self.assertIn(f'| {item.id} |', text,
                          f'{item.id} is missing from {runner.SCENARIO_DOC}')
        doc_ids = re.findall(r'^\|\s*([A-E]\d+)\s*\|', text, re.M)
        self.assertEqual(doc_ids, runner.scenario_ids(),
                         f'scenario IDs in {runner.SCENARIO_DOC} diverged from registry')

    def test_scenarios_do_not_import_or_call_orchestrator_or_sqlite(self):
        paths = [SCRIPT, *sorted((SCRIPT.parent / 'delivery_scenarios').glob('*.py'))]
        for path in paths:
            source = path.read_text(encoding='utf-8')
            tree = ast.parse(source, filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertNotIn('sqlite', alias.name.lower(), str(path))
                        self.assertNotIn('orchestrator', alias.name.lower(), str(path))
                elif isinstance(node, ast.ImportFrom):
                    mod = (node.module or '').lower()
                    self.assertNotIn('sqlite', mod, str(path))
                    self.assertNotIn('orchestrator', mod, str(path))
            self.assertNotIn('orchestrator.py', source,
                             f'{path.name} still references orchestrator.py')
            self.assertNotIn('sqlite3', source.lower(),
                             f'{path.name} still references sqlite3')


class FullRunTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workdir = tempfile.TemporaryDirectory()
        cls.vk = runner._load_module('test_validate_kit', runner.SCRIPTS / 'validate_kit.py')
        cls.results = runner.run_scenarios(runner.SCENARIOS, cls.workdir.name, vk=cls.vk)

    @classmethod
    def tearDownClass(cls):
        cls.workdir.cleanup()

    def test_every_scenario_passes(self):
        broken = [f'{r.scenario.id}: {r.status} {r.error.get("message", "")}'
                  for r in self.results if r.status != 'PASS']
        self.assertEqual(broken, [])

    def test_each_scenario_leaves_evidence(self):
        for result in self.results:
            self.assertTrue(result.evidence, f'{result.scenario.id} left no evidence')

    def test_sandboxes_are_removed_after_the_run(self):
        leftovers = list(Path(self.workdir.name).iterdir())
        self.assertEqual(leftovers, [], f'temporary sandboxes were not cleaned: {leftovers}')

    def test_exit_code_is_zero_when_all_pass(self):
        self.assertEqual(runner._exit_code(self.results), runner.EXIT_PASS)

    def test_report_totals_match_the_results(self):
        report = runner.build_report(self.results)
        totals = report['totals']
        self.assertEqual(totals['scenarios'], len(self.results))
        self.assertEqual(totals['passed'], len(self.results))
        self.assertEqual(totals['failed'], 0)
        self.assertEqual(totals['errors'], 0)
        self.assertEqual(totals['positive'] + totals['negative'] + totals['safety'],
                         totals['scenarios'])
        self.assertEqual(totals['safety'], 2, 'A8/A15 must stay temporary safety fallbacks')
        self.assertEqual(totals['safety_passed'], totals['safety'])
        self.assertEqual(sum(g['scenarios'] for g in report['groups'].values()),
                         totals['scenarios'])
        for item in report['scenarios']:
            self.assertEqual(item['status'], 'PASS')
            for key in ('id', 'group', 'kind', 'title', 'precondition',
                        'injected_defect', 'expected_gate', 'cleanup'):
                self.assertTrue(item[key], f'{item["id"]} report field {key} is empty')

    def test_human_summary_reports_the_counts(self):
        text = runner.format_human(runner.build_report(self.results))
        self.assertIn('Summary:', text)
        self.assertIn('0 failed', text)
        self.assertIn('all scenarios passed', text)


class IsolationTests(unittest.TestCase):
    """A broken scenario is recorded, and the scenarios after it still run."""

    def setUp(self):
        self.workdir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.workdir.cleanup()

    def test_non_assertion_exception_does_not_stop_later_scenarios(self):
        results = runner.run_scenarios(
            [scenario('X1', passing), scenario('X2', crashing), scenario('X3', passing)],
            self.workdir.name)
        self.assertEqual([r.status for r in results], ['PASS', 'ERROR', 'PASS'])
        error = results[1].error
        self.assertEqual(error['type'], 'ZeroDivisionError')
        self.assertIn('synthetic non-assertion failure', error['message'])
        self.assertIn('Traceback', error['traceback'])
        self.assertEqual(results[2].scenario.id, 'X3')

    def test_expected_failure_is_reported_as_failed_not_errored(self):
        results = runner.run_scenarios(
            [scenario('Y1', failing), scenario('Y2', passing)], self.workdir.name)
        self.assertEqual([r.status for r in results], ['FAIL', 'PASS'])
        self.assertEqual(results[0].error['type'], 'ScenarioFailed')
        self.assertIn('did not fire', results[0].error['message'])
        self.assertIn('Traceback', results[0].error['traceback'])

    def test_failure_changes_the_exit_code(self):
        results = runner.run_scenarios(
            [scenario('Z1', failing), scenario('Z2', crashing)], self.workdir.name)
        self.assertEqual(runner._exit_code(results), runner.EXIT_SCENARIO_FAILURES)

    def test_report_keeps_the_error_for_every_failed_scenario(self):
        results = runner.run_scenarios(
            [scenario('W1', crashing), scenario('W2', passing)], self.workdir.name)
        report = runner.build_report(results)
        self.assertEqual(report['totals']['errors'], 1)
        self.assertEqual(report['totals']['passed'], 1)
        self.assertIn('Traceback', report['scenarios'][0]['error']['traceback'])
        self.assertIsNone(report['scenarios'][1]['error'])

    def test_legacy_orch_keyword_is_ignored_without_loading_orchestrator(self):
        results = runner.run_scenarios(
            [scenario('L1', passing)], self.workdir.name, orch=object())
        self.assertEqual([r.status for r in results], ['PASS'])


class DynamicLoaderTests(unittest.TestCase):
    """_load_module must register the module before exec (dataclass + future
    annotations resolve sys.modules[__name__]) without leaking or clobbering."""

    DATACLASS_SOURCE = (
        'from __future__ import annotations\n'
        'from dataclasses import dataclass\n'
        '\n'
        '@dataclass(frozen=True)\n'
        'class Roots:\n'
        '    name: str\n'
        '    count: int = 0\n'
    )

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.name = 'agentorch_loader_regression'
        self.addCleanup(sys.modules.pop, self.name, None)

    def write(self, source):
        path = Path(self.tmp.name) / 'sample.py'
        path.write_text(source, encoding='utf-8')
        return path

    def test_dataclass_with_future_annotations_loads_after_other_modules(self):
        # Another test module having been imported first must not matter.
        sys.modules.pop(self.name, None)
        module = runner._load_module(self.name, self.write(self.DATACLASS_SOURCE))
        self.assertEqual(module.Roots('x').count, 0)

    def test_shipped_check_scope_loads_under_a_private_alias(self):
        alias = 'agentorch_loader_regression_scope'
        self.addCleanup(sys.modules.pop, alias, None)
        sys.modules.pop(alias, None)
        module = runner._load_module(alias, runner.SCRIPTS / 'check_scope.py')
        self.assertTrue(hasattr(module, 'ScopeRoots'))
        self.assertIs(sys.modules.get(alias), module)

    def test_existing_entry_is_not_clobbered(self):
        sentinel = object()
        sys.modules[self.name] = sentinel
        module = runner._load_module(self.name, self.write(self.DATACLASS_SOURCE))
        self.assertIsNot(module, sentinel)
        self.assertIs(sys.modules[self.name], sentinel)

    def test_failed_import_leaves_no_stale_entry_and_is_a_tool_error(self):
        sys.modules.pop(self.name, None)
        with self.assertRaises(runner.ToolError):
            runner._load_module(self.name, self.write('raise RuntimeError("boom")\n'))
        self.assertNotIn(self.name, sys.modules)

    def test_failed_import_restores_an_existing_entry(self):
        sentinel = object()
        sys.modules[self.name] = sentinel
        with self.assertRaises(runner.ToolError):
            runner._load_module(self.name, self.write('raise RuntimeError("boom")\n'))
        self.assertIs(sys.modules[self.name], sentinel)


class CommandLineTests(unittest.TestCase):
    def run_main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = runner.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_all_pass_exits_zero(self):
        code, out, _ = self.run_main(['--json'])
        self.assertEqual(code, runner.EXIT_PASS)
        report = json.loads(out)
        self.assertEqual(report['schema'], runner.REPORT_SCHEMA)
        self.assertEqual(report['totals']['scenarios'], len(runner.SCENARIOS))

    def test_json_is_machine_readable_and_matches_the_human_summary(self):
        code, out, _ = self.run_main(['--json', '--only', 'A1'])
        self.assertEqual(code, runner.EXIT_PASS)
        report = json.loads(out)
        self.assertEqual([item['id'] for item in report['scenarios']], ['A1'])
        self.assertEqual(report['totals']['passed'], 1)
        self.assertEqual(report['totals']['positive'], 1)

    def test_output_file_is_written_outside_the_kit(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'report.json'
            code, out, _ = self.run_main(['--json', '--only', 'C5', '--output', str(target)])
            self.assertEqual(code, runner.EXIT_PASS)
            self.assertTrue(target.is_file())
            written = json.loads(target.read_text(encoding='utf-8'))
            self.assertEqual(written, json.loads(out))

    def test_unknown_scenario_is_a_tool_error(self):
        code, _, err = self.run_main(['--only', 'NOPE'])
        self.assertEqual(code, runner.EXIT_TOOL_ERROR)
        self.assertIn('unknown scenario id', err)

    def test_unwritable_output_is_a_tool_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'missing-directory' / 'report.json'
            code, _, err = self.run_main(['--only', 'A1', '--output', str(target)])
        self.assertEqual(code, runner.EXIT_TOOL_ERROR)
        self.assertIn('cannot write --output', err)

    def test_list_prints_every_scenario(self):
        code, out, _ = self.run_main(['--list'])
        self.assertEqual(code, runner.EXIT_PASS)
        for scenario_id in runner.scenario_ids():
            self.assertIn(f'{scenario_id}\t', out)

    def test_exit_codes_are_distinct(self):
        self.assertEqual(len({runner.EXIT_PASS, runner.EXIT_SCENARIO_FAILURES,
                              runner.EXIT_TOOL_ERROR}), 3)


if __name__ == '__main__':
    unittest.main()
