"""Group D - orchestration base and evidence decay scenarios (D1-D9).

Edition fail-closed behaviour, GitHub carrier locks and resource declarations,
stale SHAs, retry caps, audit classification and metric honesty. Every fixture
is synthetic and lives in the scenario sandbox (pure GitHub carrier, no SQLite).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from .common import (
    HEAD_SHA,
    MERGE_SHA,
    _GitHubIssueState,
    _SyntheticCarrierGh,
    _batch,
    _canonical,
    _commit_files,
    _diff_sha256,
    _expect_clean,
    _expect_finding,
    _expect_refused,
    _init_batch_state,
    _init_github_repo,
    _make_batch_plan,
    _metrics,
    _packet,
    _packet_errors,
    _patched_gh,
    _require,
    _risk,
    _row,
    _scope,
)


def _drive_issue_to_master_review(carrier, head_sha=HEAD_SHA):
    carrier.transition('READY')
    carrier.transition('DISPATCHED')
    carrier.transition('IN_PROGRESS')
    carrier.transition('PR_OPEN', pr=405, head_sha=head_sha)
    carrier.transition('REVIEW_READY', head_sha=head_sha)
    carrier.transition('MASTER_REVIEW', head_sha=head_sha)


# --------------------------------------------------------------------------- #
# Group D - orchestration base and evidence decay
# --------------------------------------------------------------------------- #
def scenario_d1(ctx):
    """Positive control: legal github edition, resource declaration and carrier closeout."""
    batch = _batch()
    scope = _scope()
    risk = _risk()

    repo, base_sha = _init_github_repo(ctx.sandbox, 'd1-repo')
    head_sha = _commit_files(repo, {'src/d1.py': 'RESOURCE_OK = True\n'},
                             message='d1 implementation', branch='batch/d1')
    config = batch.project_config(repo)
    batch._require_edition(config)
    edition = config['edition']
    _require(edition == 'github', f'expected edition github, got {edition!r}')

    fields = _canonical(ctx)[0]
    packet_text = _packet(
        ctx, [('x', 'AC-1', 'declared resource and path pass validation')],
        [_row(fields, ac='AC-1', sha=head_sha)],
        head=head_sha, allowed_paths='src/d1.py',
        resources='`db:test/main:exclusive`',
    )
    _expect_clean(_packet_errors(ctx, packet_text), 'D1 task packet')
    _expect_clean(ctx.vk.resource_declaration_errors(packet_text, 'D1 packet'),
                  'D1 resource declaration')

    packet_path = ctx.sandbox / 'packet-d1.md'
    packet_path.write_text(packet_text, encoding='utf-8')
    scope_report = scope.check_scope(repo, task_packet=packet_path, base=base_sha)
    _require(scope_report['status'] == 'in-scope' and scope_report['exit_code'] == 0,
             f'D1 in-scope commit rejected: {scope_report}')
    risk_report = risk.classify(repo, base_sha, head_sha)
    _require(risk_report['level'] == 'L1', f'expected L1, got {risk_report["level"]}')

    plan = _make_batch_plan(
        batch, repo, ctx.sandbox, batch_id='D1', branch='batch/d1', issue=301,
        tasks=[{'id': 'TASK-D1', 'paths': ['src/d1.py']}],
    )
    fake_gh = _SyntheticCarrierGh(issues={301: {'body': '# Batch D1\n', 'state': 'OPEN'}})
    journal = ctx.sandbox / 'journal-d1.json'
    state = _init_batch_state(batch, plan, base_sha)
    with _patched_gh(batch, fake_gh):
        _require(batch._open_pr_conflicts(plan, 'batch/d1') == {},
                 'clean D1 carrier reported conflicts')
        batch._dispatch_github(plan, state, journal)
        inner = batch._registry_inner(fake_gh.issues[301]['body'])
        _require(batch._registry_value(inner, 'status') == 'DISPATCHED',
                 'D1 dispatch did not write DISPATCHED')

        state['risk'] = risk_report
        state['review'] = {'verdict': 'APPROVE'}
        state['pr'] = {'number': 601}
        state['tasks']['TASK-D1']['head'] = head_sha
        state['tasks']['TASK-D1']['verify'] = [{'argv_sha256': '0' * 64, 'exit': 0}]
        batch._carrier_github(state, plan, MERGE_SHA)

        verified_inner = batch._registry_inner(fake_gh.issues[301]['body'])
        _require(batch._registry_value(verified_inner, 'status') == 'VERIFIED',
                 'D1 closeout did not write VERIFIED')
        followup = _make_batch_plan(
            batch, repo, ctx.sandbox, batch_id='D1NEXT', branch='batch/d1-next', issue=302,
            tasks=[{'id': 'TASK-D1N', 'paths': ['src/d1.py']}],
        )
        _require(batch._open_pr_conflicts(followup, 'batch/d1-next') == {},
                 'VERIFIED carrier still held path lock')

    return [f'edition: {edition}',
            'resource declaration db:test/main:exclusive: 0 findings',
            f'check_scope: {scope_report["status"]}; risk: {risk_report["level"]}',
            'GitHub carrier: DISPATCHED -> VERIFIED, 0 conflicts after release']


def scenario_d2(ctx):
    """An illegal, missing, duplicated, retired or switched edition fails closed."""
    batch = _batch()
    cases = []
    for label, body, needle in (
        ('missing key', '# Synthetic project\n\nno edition line here\n', 'found 0 declaration'),
        ('illegal value', '# Synthetic project\n\n- `edition`：`gitlab`\n', 'gitlab'),
        ('duplicate key', '# Synthetic project\n\n- `edition`：`local`\n- `edition`：`github`\n',
         'found 2 declaration'),
    ):
        root = ctx.sandbox / f'edition-{label.replace(" ", "-")}'
        (root / 'docs').mkdir(parents=True, exist_ok=True)
        (root / 'docs' / 'PROJECT.md').write_text(body, encoding='utf-8')
        message = _expect_refused(
            lambda root=root: batch._require_edition(batch.project_config(root)),
            needle, label)
        _require('docs/PROJECT.md' in message, f'{label} refusal omitted docs/PROJECT.md: {message}')
        cases.append(f'{label}: {message}')

    broken = ctx.sandbox / 'edition-absent'
    broken.mkdir(parents=True, exist_ok=True)
    cases.append('missing file: ' + _expect_refused(
        lambda: batch.project_config(broken), 'docs/PROJECT.md is required', 'missing file'))

    retired = ctx.sandbox / 'edition-retired'
    (retired / 'docs').mkdir(parents=True, exist_ok=True)
    (retired / 'docs' / 'PROJECT.md').write_text(
        '# Synthetic project\n\n- `edition`：`local`\n', encoding='utf-8')
    retired_msg = _expect_refused(
        lambda: batch._require_edition(batch.project_config(retired)),
        'v2.0.0', 'retired local edition')
    _require('retired' in retired_msg.lower() or 'not supported' in retired_msg.lower(),
             f'retired edition refusal did not state retirement: {retired_msg}')
    cases.append(f'retired local: {retired_msg}')

    valid = ctx.sandbox / 'edition-switched'
    (valid / 'docs').mkdir(parents=True, exist_ok=True)
    (valid / 'docs' / 'PROJECT.md').write_text(
        '# Synthetic project\n\n- `edition`：`github`\n', encoding='utf-8')
    cases.append('switched edition: ' + _expect_refused(
        lambda: batch._require_edition(batch.project_config(valid), expected='other'),
        'switched edition', 'mid-run edition switch'))
    return cases


def scenario_d3(ctx):
    """Conflicting carrier locks, intra-batch path overlaps and bad resources are refused."""
    batch = _batch()
    repo, _ = _init_github_repo(ctx.sandbox, 'd3-repo')

    overlap_msg = _expect_refused(
        lambda: _make_batch_plan(
            batch, repo, ctx.sandbox, batch_id='D3OV', branch='batch/d3-overlap', issue=310,
            tasks=[
                {'id': 'TASK-D3A', 'paths': ['src/shared/']},
                {'id': 'TASK-D3B', 'paths': ['src/shared/mod.py']},
            ],
        ),
        'overlapping paths', 'intra-batch path overlap')

    plan = _make_batch_plan(
        batch, repo, ctx.sandbox, batch_id='D3', branch='batch/d3', issue=311,
        tasks=[{'id': 'TASK-D3', 'paths': ['src/d3.py']}],
    )
    active_block = batch._registry_text([
        ('status', 'DISPATCHED'), ('mode', 'single-session'),
        ('locked_paths', 'src/d3.py'), ('branch', 'task/d3-active'),
        ('pr', '(none)'), ('runner', 'exec-a'),
        ('dispatched_at', '2026-01-01T00:00:00Z'), ('updated_at', '2026-01-01T00:00:00Z'),
        ('head_sha', '(none)'), ('blocked_reason', '(none)'),
    ])
    fake_gh = _SyntheticCarrierGh(
        issues={
            301: {'body': f'# Active Lock\n\n{active_block}\n', 'state': 'OPEN'},
            303: {'body': f'# Duplicate Blocks\n\n{active_block}\n\n{active_block}\n',
                  'state': 'OPEN'},
            311: {'body': '# Candidate Batch\n', 'state': 'OPEN'},
        },
        open_prs=[{'number': 302, 'headRefName': 'task/d3-other',
                   'files': [{'path': 'src/d3.py'}]}],
    )
    with _patched_gh(batch, fake_gh):
        conflicts = batch._open_pr_conflicts(plan, 'batch/d3')
    _require('TASK-D3' in conflicts and 'open PR #302' in conflicts['TASK-D3'],
             f'open PR conflict missing: {conflicts}')
    _require('issue-301' in conflicts and 'active issue #301' in conflicts['issue-301'],
             f'active issue registry conflict missing: {conflicts}')
    _require('issue-303' in conflicts and '2 ORCH-TASK-REGISTRY blocks' in conflicts['issue-303'],
             f'duplicate registry blocks not failed closed: {conflicts}')

    fields = _canonical(ctx)[0]
    bad_mode = _packet(ctx, [('x', 'AC-1', 'resource check')], [_row(fields, ac='AC-1')],
                       resources='`db:test/main:bogus`')
    bad_mode_finding = _expect_finding(
        ctx.vk.resource_declaration_errors(bad_mode, 'D3 bad mode'),
        'mode shared or exclusive', 'invalid resource mode')
    dup_res = _packet(ctx, [('x', 'AC-1', 'resource check')], [_row(fields, ac='AC-1')],
                      resources='`db:test/main:exclusive`, `db:test/main:shared`')
    dup_finding = _expect_finding(
        ctx.vk.resource_declaration_errors(dup_res, 'D3 dup resource'),
        'more than once', 'duplicate resource declaration')

    return [f'intra-batch overlap refused: {overlap_msg}',
            f'open PR conflict: {conflicts["TASK-D3"]}',
            f'active registry conflict: {conflicts["issue-301"]}',
            f'duplicate registry fail-closed: {conflicts["issue-303"]}',
            f'resource syntax gates: {bad_mode_finding} | {dup_finding}']


def scenario_d4(ctx):
    """A new head invalidates the old approval; stale SHA and mismatched PR base are refused."""
    batch = _batch()
    risk = _risk()

    repo, base_sha = _init_github_repo(ctx.sandbox, 'd4-repo')
    head_1 = _commit_files(repo, {'src/d4.py': 'VERSION = 1\n'},
                           message='reviewed commit', branch='batch/d4')
    digest_1 = _diff_sha256(batch, repo, base_sha, head_1)
    risk_1 = risk.classify(repo, base_sha, head_1)

    plan = _make_batch_plan(
        batch, repo, ctx.sandbox, batch_id='D4', branch='batch/d4', issue=314,
        tasks=[{'id': 'TASK-D4', 'paths': ['src/d4.py'],
                'acceptance': ['d4 change is verified']}],
    )
    verdict_1 = {
        'verdict': 'APPROVE', 'base': base_sha, 'head': head_1,
        'diff_sha256': digest_1, 'risk': risk_1['level'],
        'tasks': [{
            'id': 'TASK-D4',
            'acceptance': [{'id': 'AC-1', 'criterion': 'd4 change is verified',
                            'status': 'PASS', 'evidence': 'check exited 0 at head_1'}],
        }],
        'findings': [],
    }
    _require(batch._verdict_problem(verdict_1, plan, base_sha, head_1, digest_1, risk_1) is None,
             'baseline head_1 review verdict was rejected')
    state = _init_batch_state(batch, plan, base_sha)
    state['review'] = {'head': head_1, 'diff_sha256': digest_1,
                       'risk': risk_1['level'], 'verdict': 'APPROVE'}
    batch._prove_review_current(state, plan, head_1, digest_1)

    att_path = ctx.sandbox / 'attestation-head1.json'
    att_path.write_text(json.dumps({
        'schema': 'batch-acceptance/1', 'head': head_1, 'diff_sha256': digest_1,
        'tasks': {'TASK-D4': [{'id': 'AC-1', 'status': 'PASS', 'evidence': 'verified at head_1'}]},
    }), encoding='utf-8')
    batch._load_attestation(att_path, plan, head_1, digest_1)

    head_2 = _commit_files(repo, {'src/d4.py': 'VERSION = 2\n'},
                           message='post-review commit')
    digest_2 = _diff_sha256(batch, repo, base_sha, head_2)
    risk_2 = risk.classify(repo, base_sha, head_2)
    _require(head_2 != head_1 and digest_2 != digest_1, 'second commit did not advance head/diff')

    stale_review = _expect_refused(
        lambda: batch._prove_review_current(state, plan, head_2, digest_2),
        'head or diff changed after review', 'stale review after new commit')
    verdict_problem = batch._verdict_problem(
        verdict_1, plan, base_sha, head_2, digest_2, risk_2)
    _require(verdict_problem and 'different base or head' in verdict_problem,
             f'stale verdict was not rejected: {verdict_problem}')
    stale_att = _expect_refused(
        lambda: batch._load_attestation(att_path, plan, head_2, digest_2),
        'binds a different head', 'stale attestation after new commit')
    wrong_base = _expect_refused(
        lambda: batch._pr_from_item(plan, {
            'number': 44, 'headRefName': 'batch/d4', 'baseRefName': 'develop',
            'headRefOid': head_2, 'state': 'OPEN', 'isDraft': False,
        }, head_2),
        'pull request base is', 'PR targeting wrong base branch')

    return [f'review freshness gate: {stale_review}',
            f'verdict head-binding gate: {verdict_problem}',
            f'attestation head-binding gate: {stale_att}',
            f'PR base gate: {wrong_base}']


def scenario_d5(ctx):
    """The review-fix cap is enforced; the fourth round becomes BLOCKED and retry refuses it."""
    batch = _batch()
    repo, base_sha = _init_github_repo(ctx.sandbox, 'd5-repo')

    carrier = _GitHubIssueState(
        batch, task_id='TASK-D5', paths=['src/d5.py'], branch='task/d5', retry_cap=3,
    )
    _drive_issue_to_master_review(carrier)
    for round_no in range(1, 4):
        result = carrier.transition('IN_PROGRESS', note=f'review-fix round {round_no}')
        _require(result == 'IN_PROGRESS', f'round {round_no} unexpectedly became {result}')
        carrier.transition('PR_OPEN', pr=405, head_sha=HEAD_SHA)
        carrier.transition('REVIEW_READY', head_sha=HEAD_SHA)
        carrier.transition('MASTER_REVIEW', head_sha=HEAD_SHA)

    fourth = carrier.transition('IN_PROGRESS', note='fourth review-fix round requested')
    _require(fourth == 'BLOCKED' and carrier.status == 'BLOCKED',
             f'expected BLOCKED after the cap, got {carrier.status}')
    _require(carrier.retries > 3, f'retry counter is {carrier.retries}, expected > 3')
    reason = carrier.field('blocked_reason') or ''
    _require('Retry cap reached' in reason,
             f'blocked_reason does not explain the cap: {reason!r}')

    plan = _make_batch_plan(
        batch, repo, ctx.sandbox, batch_id='D5', branch='batch/d5', issue=315,
        tasks=[{'id': 'TASK-D5', 'paths': ['src/d5.py']}],
    )
    state = _init_batch_state(batch, plan, base_sha)
    state['tasks']['TASK-D5']['status'] = 'BLOCKED'
    state['tasks']['TASK-D5']['error'] = reason
    retry_refused = _expect_refused(
        lambda: batch._apply_retry(state, plan, ['TASK-D5'], base_sha),
        '--retry only accepts FAILED tasks or BLOCKED tasks',
        'retrying a hard-BLOCKED task')

    return [f'retries={carrier.retries} (cap=3), fourth round -> ORCH-TASK-REGISTRY BLOCKED',
            f'blocked_reason: {reason}',
            f'batch retry gate: {retry_refused}']


def scenario_d6(ctx):
    """BLOCKING / NEEDS_HUMAN_DECISION in the audit forbid a closeout claim."""
    header = '| 检查项 | verdict | 依据 |\n|---|---|---|\n'
    clean = header + ('| functional completeness | PASS | task 1 evidence, head aaaa |\n'
                      '| cross-module invariants | NON_BLOCKING_HARDENING | tracked as hardening |\n'
                      '| residual items | NOT_APPLICABLE | N/A: no legacy data in this stage |\n')
    _expect_clean(ctx.vk.audit_conclusion_errors('## 阶段审计结论\n\n' + clean),
                  'clean audit closeout')

    blocking = clean + '| permissions and security | BLOCKING | probe missing |\n'
    finding = _expect_finding(ctx.vk.audit_conclusion_errors('## 阶段审计结论\n\n' + blocking),
                              'BLOCKING', 'blocking audit row')
    _require('不得标记为完成' in finding or 'not be claimed complete' in finding,
             f'the BLOCKING finding does not forbid the closeout: {finding}')

    human = clean + '| legacy data migration | NEEDS_HUMAN_DECISION | owner has not decided |\n'
    human_finding = _expect_finding(ctx.vk.audit_conclusion_errors('## 阶段审计结论\n\n' + human),
                                    'NEEDS_HUMAN_DECISION', 'human-decision audit row')
    return ['clean audit: 0 findings (PASS / NON_BLOCKING_HARDENING / NOT_APPLICABLE)',
            f'gate fired: {finding}', f'gate fired: {human_finding}']


def scenario_d7(ctx):
    """An executor's unbacked 'done' claim cannot pass packet, verdict, attestation or carrier gates."""
    batch = _batch()
    fields = _canonical(ctx)[0]
    text = _packet(ctx, [('x', 'AC-1', 'the change is verified')], [])
    findings = _packet_errors(ctx, text)
    empty = _expect_finding(findings, 'evidence matrix has no evidence items', 'empty matrix')
    no_evidence = _expect_finding(findings, 'AC-1 has no evidence item', 'unbacked AC')

    repo, base_sha = _init_github_repo(ctx.sandbox, 'd7-repo')
    plan = _make_batch_plan(
        batch, repo, ctx.sandbox, batch_id='D7', branch='batch/d7', issue=317,
        tasks=[{'id': 'TASK-D7', 'paths': ['src/d7.py'],
                'acceptance': ['the change is verified']}],
    )
    digest = 'd' * 64
    unbacked_verdict = {
        'verdict': 'APPROVE', 'base': base_sha, 'head': HEAD_SHA,
        'diff_sha256': digest, 'risk': 'L1',
        'tasks': [{'id': 'TASK-D7', 'acceptance': [
            {'id': 'AC-1', 'criterion': 'the change is verified',
             'status': 'PASS', 'evidence': '   '},
        ]}],
        'findings': [],
    }
    verdict_problem = batch._verdict_problem(
        unbacked_verdict, plan, base_sha, HEAD_SHA, digest, {'level': 'L1'})
    _require(verdict_problem and 'AC-1 has no evidence' in verdict_problem,
             f'unbacked verdict was accepted: {verdict_problem}')

    att_path = ctx.sandbox / 'unbacked-attestation.json'
    att_path.write_text(json.dumps({
        'schema': 'batch-acceptance/1', 'head': HEAD_SHA, 'diff_sha256': digest,
        'tasks': {'TASK-D7': [{'id': 'AC-1', 'status': 'PASS', 'evidence': ''}]},
    }), encoding='utf-8')
    att_refused = _expect_refused(
        lambda: batch._load_attestation(att_path, plan, HEAD_SHA, digest),
        'AC-1 has no evidence', 'unbacked attestation')

    state = _init_batch_state(batch, plan, base_sha)
    unintegrated = _expect_refused(
        lambda: batch._require_tasks_integrated(state, plan),
        'not every task is integrated', 'unintegrated finalize')

    carrier = _GitHubIssueState(
        batch, task_id='TASK-D7', paths=['src/d7.py'], branch='task/d7',
        initial_status='PLANNED',
    )
    verify = _expect_refused(lambda: carrier.transition('VERIFIED'),
                             'illegal transition PLANNED -> VERIFIED', 'direct VERIFIED')
    _require(carrier.status == 'PLANNED', f'carrier moved despite refusal: {carrier.status}')
    _require(fields, 'evidence contract is empty')
    return [f'packet gates: {empty} | {no_evidence}',
            f'verdict gate: {verdict_problem}',
            f'attestation gate: {att_refused}',
            f'finalize / registry gates: {unintegrated} | {verify}']


# --------------------------------------------------------------------------- #
# Group D, second family - metric honesty
# --------------------------------------------------------------------------- #
METRIC_KEYS = ('sample_size', 'eligible', 'missing', 'missing_rate', 'coverage')
FORBIDDEN_SCORE_TERMS = ('coupling', 'cohesion', 'cohesion score', '内聚', '耦合')


def scenario_d8(ctx):
    """Positive control: the report carries window, sample and missing for every metric."""
    metrics = _metrics()
    dataset = metrics.load_gold_sample()
    window = metrics.resolve_window(dataset['events'], '2026-01-01', '2026-02-01',
                                    datetime(2026, 2, 2, tzinfo=timezone.utc))
    report = metrics.build_report(dataset, window, 3, 14.0)
    _require(len(report['metrics']) == 7, len(report['metrics']))
    _require(report['window']['start'] == '2026-01-01T00:00:00Z', report['window'])
    _require(report['window']['end'] == '2026-02-01T00:00:00Z', report['window'])
    for metric in report['metrics']:
        for key in METRIC_KEYS:
            _require(key in metric, f'{metric["id"]} is missing {key}')
        _require(metric['coverage'] is not None, f'{metric["id"]} has no coverage')
        _require(metric['missing_rate'] is not None, f'{metric["id"]} has no missing rate')
        _require(metric['sample_size'] >= 0, metric)
    _require(report['summary']['metrics_with_data'] == 7, report['summary'])
    _require(report['summary']['overall_coverage'] > 0, report['summary'])
    text = json.dumps(report, ensure_ascii=False).lower()
    for term in FORBIDDEN_SCORE_TERMS:
        _require(term not in text, f'the report invented a score term: {term}')
    _require(all(not metric['id'].startswith('M8') for metric in report['metrics']),
             'the report grew a metric outside the documented seven')
    rendered = metrics.render(report)
    _require('not a ranking' in rendered, 'the human output dropped its no-ranking limit')
    return [f'metrics: {len(report["metrics"])} with data, '
            f'sample sizes {[m["sample_size"] for m in report["metrics"]]}',
            f'window: {report["window"]["start"]} .. {report["window"]["end"]} '
            f'({report["window"]["timezone"]})',
            f'missing / coverage present on every row; overall coverage '
            f'{report["summary"]["overall_coverage"]}',
            'no coupling/cohesion score term in the JSON or the human output']


def scenario_d9(ctx):
    """Empty input is "no data"; a missing event is missing, never a zero value."""
    metrics = _metrics()
    empty_path = ctx.sandbox / 'empty-events.json'
    empty_path.write_text(json.dumps({'events': []}), encoding='utf-8')
    empty = metrics.load_fixture(empty_path)
    window = metrics.resolve_window(empty['events'], '2026-01-01', '2026-02-01',
                                    datetime(2026, 2, 2, tzinfo=timezone.utc))
    report = metrics.build_report(empty, window, 3, 14.0)
    for metric in report['metrics']:
        _require(metric['status'] == 'no_data',
                 f'{metric["id"]} on an empty input is {metric["status"]}')
        _require(metric['value'] is None, f'{metric["id"]} fabricated a value')
        _require(metric['sample_size'] == 0, metric)
        _require(metric['coverage'] == 0.0, metric)
    _require(report['summary']['headline'] == 'no data', report['summary'])
    _require('no data' in metrics.render(report), 'the human output hides the empty state')

    partial_path = ctx.sandbox / 'one-ready.json'
    partial_path.write_text(json.dumps({'events': [{
        'task_id': 'T-1', 'at': '2026-01-02T09:00:00Z', 'action': 'STATUS_CHANGED',
        'from_status': 'PLANNED', 'to_status': 'READY', 'data': {}}]}), encoding='utf-8')
    partial = metrics.load_fixture(partial_path)
    window = metrics.resolve_window(partial['events'], '2026-01-01', '2026-02-01',
                                    datetime(2026, 2, 2, tzinfo=timezone.utc))
    partial_report = metrics.build_report(partial, window, 3, 14.0)
    elapsed = next(metric for metric in partial_report['metrics'] if metric['id'] == 'M1')
    _require(elapsed['status'] == 'partial', elapsed['status'])
    _require(elapsed['sample_size'] == 0 and elapsed['missing'] == 1, elapsed)
    _require(elapsed['value'] is None,
             'a task with no end event produced a zero-hour duration')
    _require(elapsed['detail']['missing_tasks'] == ['T-1'], elapsed['detail'])
    return [f'empty input: {len(report["metrics"])} metrics all no_data with coverage 0.0',
            f'headline: {report["summary"]["headline"]}',
            f'READY without VERIFIED: M1 {elapsed["status"]} sample={elapsed["sample_size"]} '
            f'missing={elapsed["missing"]} value={elapsed["value"]}']
