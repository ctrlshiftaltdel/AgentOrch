"""Shared fixtures, constants and helpers for the delivery scenarios.

The runner (`scripts/run_delivery_scenarios.py`) owns the registry, the
selector, the executor and the CLI. Every fixture that more than one group
needs lives here, together with the module-alias loaders that import the real
kit packages under private names. Nothing here reads or writes the repository:
fixtures are generated inside a throw-away sandbox using pure GitHub-carrier
and Git/stdlib primitives (no SQLite task database, no network, no tokens).
"""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / 'scripts'

HEAD_SHA = 'a' * 40
MERGE_SHA = 'b' * 40


class ToolError(RuntimeError):
    """The runner cannot start; this is not a scenario result."""


class ScenarioFailed(AssertionError):
    """The gate the scenario expected did not fire (or fired for the wrong reason)."""


# --------------------------------------------------------------------------- #
# Synthetic fixtures
# --------------------------------------------------------------------------- #
@dataclass
class Context:
    """Everything a scenario may touch: the validator module and a private sandbox."""

    vk: object
    sandbox: Path


@dataclass(frozen=True)
class Scenario:
    id: str
    group: str
    kind: str            # 'positive' control, 'negative' injected defect, or
    # 'safety' temporary fallback: the positive capability is NOT wired, so a
    # PASS here proves the safe refusal only and is never counted as a positive
    # capability proof.
    title: str
    precondition: str
    defect: str
    gate: str
    evidence: str
    cleanup: str
    fn: object           # Callable[[Context], list[str]]


@dataclass
class Result:
    scenario: Scenario
    status: str          # PASS / FAIL / ERROR
    evidence: list = field(default_factory=list)
    error: dict = field(default_factory=dict)


def _load_module(name, path):
    if not path.is_file():
        raise ToolError(f'{name}: module not found at {path}')
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    # Register before exec: a script that uses `from __future__ import
    # annotations` with @dataclass resolves its own module through
    # sys.modules[__name__] (None otherwise, which raises AttributeError on
    # older Pythons). An existing entry under the same name is never left
    # overwritten, so loading here cannot disturb another test's module.
    missing = object()
    previous = sys.modules.get(name, missing)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except Exception as exc:  # noqa: BLE001 - surfaced as a tool error, not a scenario
        if previous is missing:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = previous
        raise ToolError(f'{name}: cannot import {path}: {exc}') from exc
    if previous is not missing:
        sys.modules[name] = previous
    return module


@contextlib.contextmanager
def _quiet():
    """Swallow CLI chatter so the scenario report stays readable."""
    with contextlib.redirect_stdout(io.StringIO()):
        yield


def _require(condition, message):
    if not condition:
        raise ScenarioFailed(message)


def _expect_clean(errors, label):
    if errors:
        raise ScenarioFailed(f'{label}: expected no finding, got: ' + ' | '.join(errors))


def _expect_finding(errors, needle, label):
    hits = [error for error in errors if needle in error]
    if not hits:
        raise ScenarioFailed(f'{label}: expected a finding containing {needle!r}, '
                             f'got: ' + (' | '.join(errors) if errors else '(no finding at all)'))
    return hits[0]


def _expect_refused(call, needle, label):
    """Call something that must be refused and return the refusal message."""
    try:
        call()
    except ScenarioFailed:
        raise
    except Exception as exc:  # noqa: BLE001 - the refusal type is asserted separately
        message = f'{type(exc).__name__}: {exc}'
        if needle not in message:
            raise ScenarioFailed(f'{label}: refused, but the reason never mentions '
                                 f'{needle!r}: {message}') from None
        return message
    raise ScenarioFailed(f'{label}: the call succeeded, but it must be refused')


# --- task packet fixtures ---------------------------------------------------
def _canonical(ctx):
    core = (ROOT / ctx.vk.CORE_DOC).read_text(encoding='utf-8')
    evidence, statuses = ctx.vk.canonical_evidence_fields(core)
    structured = ctx.vk.canonical_packet_fields(core)
    if not evidence or not statuses:
        raise ScenarioFailed(f'cannot read the evidence-item contract from {ctx.vk.CORE_DOC}')
    return evidence, statuses, structured


def _row(evidence_fields, *, ac, status='PASS', actual='2 checks passed', sha=HEAD_SHA,
         notes='(none)', method='`python -m unittest`', expected='the check passes',
         environment='synthetic fixture, stdlib only, github edition',
         ref='synthetic fixture: scenario evidence log'):
    cells = {
        'ac_id': ac, 'method': method, 'expected': expected, 'actual': actual,
        'status': status, 'environment': environment, 'commit_sha': sha,
        'evidence_ref': ref, 'notes': notes,
    }
    missing = [name for name in evidence_fields if name not in cells]
    _require(not missing, f'fixture builder is missing evidence fields: {missing}')
    return '  | ' + ' | '.join(cells[name] for name in evidence_fields) + ' |'


def _packet(ctx, acs, rows, head=HEAD_SHA, allowed_paths='src/example.py', resources=None):
    """Build a filled task packet; `rows` is a list of evidence-matrix lines."""
    evidence_fields, _, structured_fields = _canonical(ctx)
    if isinstance(allowed_paths, (list, tuple)):
        allowed_text = ', '.join(f'`{path}`' for path in allowed_paths)
    else:
        allowed_text = f'`{allowed_paths}`'
    lines = [
        '- **Task ID:** SYNTH-9001',
        '- **Title:** Synthetic governance task',
        '- **Goal / user-visible result:** the task is judged only by its own evidence',
        '- **Context:** synthetic fixture; no network, credentials or external model',
        f'- **Allowed paths:** {allowed_text}',
        '- **Forbidden paths:** every other path in the repository',
        '- **Dependencies (must be VERIFIED):** none',
    ]
    if resources is not None:
        lines.append(f'- **declared_resources:** {resources}')
    lines.append('- **Acceptance criteria:**')
    for mark, ac_id, text in acs:
        lines.append(f'  - [{mark}] {ac_id}: {text}' if text else f'  - [{mark}] {ac_id}:')
    for name in structured_fields:
        lines.append(f'- **{name}:** N/A: covered by the acceptance criteria above')
    lines += [
        '- **Validation commands:** `python -m unittest`',
        '- **Baseline branch / commit:** `main` @ `1111111`',
        '- **Expected branch / Worktree:** `task/9001-synthetic` / `.worktrees/9001-synthetic`',
        f'- **Evidence head SHA:** {head}',
        '- **Evidence matrix:**',
        '  | ' + ' | '.join(evidence_fields) + ' |',
        '  |' + '---|' * len(evidence_fields),
    ]
    lines += list(rows)
    lines += [
        '- **Risks / human decisions:** none identified',
        '- **Delivery evidence:** command output, exit codes, head SHA',
        '- **Hard boundaries:** no self-approval, no merge, no VERIFIED claim',
    ]
    return '\n'.join(lines) + '\n'


def _packet_errors(ctx, text):
    evidence, statuses, structured = _canonical(ctx)
    return ctx.vk.validate_task_packet(text, evidence, statuses,
                                       label='synthetic packet', structured_fields=structured)


def _write_text(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8', newline='\n')


# --- GitHub carrier & sandbox Git fixtures ----------------------------------
_GIT_ENV_DROP = (
    'GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_OBJECT_DIRECTORY',
    'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_NAMESPACE', 'GIT_COMMON_DIR',
    'GIT_CONFIG', 'GIT_CONFIG_PARAMETERS', 'GIT_CONFIG_COUNT',
)

GITHUB_TRANSITIONS = {
    'PLANNED': {'READY', 'CANCELED'},
    'READY': {'DISPATCHED', 'BLOCKED', 'NEEDS_HUMAN_DECISION', 'CANCELED'},
    'DISPATCHED': {'IN_PROGRESS', 'BLOCKED', 'NEEDS_HUMAN_DECISION', 'FAILED', 'CANCELED'},
    'IN_PROGRESS': {'PR_OPEN', 'REVIEW_READY', 'BLOCKED', 'NEEDS_HUMAN_DECISION', 'FAILED', 'CANCELED'},
    'PR_OPEN': {'REVIEW_READY', 'IN_PROGRESS', 'BLOCKED', 'NEEDS_HUMAN_DECISION', 'FAILED', 'CANCELED'},
    'REVIEW_READY': {'MASTER_REVIEW', 'IN_PROGRESS', 'BLOCKED', 'NEEDS_HUMAN_DECISION', 'FAILED', 'CANCELED'},
    'MASTER_REVIEW': {'APPROVED', 'IN_PROGRESS', 'BLOCKED', 'NEEDS_HUMAN_DECISION', 'CANCELED'},
    'APPROVED': {'MERGED', 'MASTER_REVIEW', 'BLOCKED', 'NEEDS_HUMAN_DECISION', 'CANCELED'},
    'MERGED': {'VERIFIED', 'BLOCKED', 'NEEDS_HUMAN_DECISION'},
    'BLOCKED': {'READY', 'IN_PROGRESS', 'CANCELED', 'NEEDS_HUMAN_DECISION'},
    'NEEDS_HUMAN_DECISION': {'READY', 'IN_PROGRESS', 'BLOCKED', 'CANCELED'},
    'FAILED': {'READY', 'IN_PROGRESS', 'BLOCKED', 'CANCELED'},
    'VERIFIED': set(),
    'CANCELED': set(),
}


def _git_env():
    env = {k: v for k, v in os.environ.items() if k not in _GIT_ENV_DROP}
    env.update({
        'GIT_CONFIG_NOSYSTEM': '1',
        'GIT_CONFIG_GLOBAL': os.devnull,
        'GIT_CONFIG_SYSTEM': os.devnull,
        'GIT_OPTIONAL_LOCKS': '0',
        'GIT_TERMINAL_PROMPT': '0',
    })
    return env


def _git(repo, *args):
    proc = subprocess.run(
        ['git', '--no-optional-locks', *args],
        cwd=str(repo), env=_git_env(), stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    if proc.returncode != 0:
        raise ScenarioFailed(f'git {" ".join(args)} failed (exit {proc.returncode}): '
                             f'{(proc.stderr or "").strip()[:300]}')
    return proc.stdout.strip()


def _init_github_repo(sandbox, name='repo', edition='github', initial_files=None):
    """Create a deterministic, offline Git repo with docs/PROJECT.md in sandbox."""
    repo = sandbox / name
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, 'init', '-q', '-b', 'main')
    _git(repo, 'config', 'user.email', 'synthetic@example.invalid')
    _git(repo, 'config', 'user.name', 'Synthetic Fixture')
    if edition is not None:
        _write_text(repo, 'docs/PROJECT.md',
                    f'# Synthetic project\n\n- `edition`：`{edition}`\n')
    _write_text(repo, 'README.md', '# Synthetic repo\n')
    for rel, text in (initial_files or {}).items():
        _write_text(repo, rel, text)
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-q', '-m', 'baseline')
    return repo, _git(repo, 'rev-parse', 'HEAD')


def _commit_files(repo, files, *, message='synthetic change', branch=None):
    """Optionally create `branch`, write files, commit, and return the new head SHA."""
    if branch is not None:
        _git(repo, 'checkout', '-q', '-b', branch)
    for rel, text in files.items():
        _write_text(repo, rel, text)
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-q', '-m', message)
    return _git(repo, 'rev-parse', 'HEAD')


class _SyntheticCarrierGh:
    """In-memory `gh` stand-in for `batch_delivery._gh`; offline, zero network."""

    def __init__(self, *, issues=None, open_prs=None):
        self.issues = {int(num): dict(data) for num, data in (issues or {}).items()}
        self.open_prs = [dict(item) for item in (open_prs or [])]
        self.edits = []
        self.comments = {}
        self.calls = []

    def run(self, args, cwd, *, input_text=None, timeout=300):
        argv = list(args)
        self.calls.append(argv)
        if argv[:2] == ['pr', 'list']:
            return subprocess.CompletedProcess(
                ['gh', *argv], 0, json.dumps(self.open_prs), '')
        if argv[:2] == ['issue', 'list']:
            items = [
                {'number': num, 'body': data.get('body', '')}
                for num, data in sorted(self.issues.items())
                if data.get('state', 'OPEN') == 'OPEN'
            ]
            return subprocess.CompletedProcess(
                ['gh', *argv], 0, json.dumps(items), '')
        if argv[:2] == ['issue', 'view']:
            num = int(argv[2])
            if num not in self.issues:
                return subprocess.CompletedProcess(
                    ['gh', *argv], 1, '', f'issue #{num} not found')
            item = self.issues[num]
            payload = {
                'number': num,
                'body': item.get('body', ''),
                'state': item.get('state', 'OPEN'),
            }
            return subprocess.CompletedProcess(
                ['gh', *argv], 0, json.dumps(payload), '')
        if argv[:2] == ['issue', 'edit']:
            num = int(argv[2])
            if num not in self.issues:
                return subprocess.CompletedProcess(
                    ['gh', *argv], 1, '', f'issue #{num} not found')
            self.issues[num]['body'] = input_text or ''
            self.edits.append((num, input_text or ''))
            return subprocess.CompletedProcess(['gh', *argv], 0, '', '')
        if argv[:2] == ['issue', 'comment']:
            num = int(argv[2])
            self.comments.setdefault(num, []).append(input_text or '')
            return subprocess.CompletedProcess(['gh', *argv], 0, '', '')
        return subprocess.CompletedProcess(
            ['gh', *argv], 1, '', f'unsupported synthetic gh args: {argv}')


@contextlib.contextmanager
def _patched_gh(batch_mod, fake_gh):
    """Temporarily route `batch_delivery._gh` to an offline `_SyntheticCarrierGh`."""
    original = batch_mod._gh
    batch_mod._gh = fake_gh.run
    try:
        yield fake_gh
    finally:
        batch_mod._gh = original


def _make_batch_plan(batch_mod, repo, sandbox, *, batch_id, branch, tasks,
                     issue=101, issue_repo='synthetic/repo',
                     executor='exec-agent', reviewer='review-agent',
                     base='main', batch_worktree=None):
    """Build and validate a real `batch_delivery` plan targeting a sandbox repo."""
    wt_root = sandbox / f'wt-{batch_id}'
    raw_tasks = []
    for index, item in enumerate(tasks, 1):
        tid = item['id']
        raw_tasks.append({
            'id': tid,
            'title': item.get('title', f'Synthetic task {tid}'),
            'prompt': item.get('prompt', f'Complete {tid} within its allowed paths.'),
            'branch': item.get('branch', f'task/{tid.lower()}'),
            'worktree': str(item.get('worktree', wt_root / f'task-{index}')),
            'paths': list(item['paths']),
            'acceptance': list(item.get('acceptance', ['the change is verified'])),
            'verify': list(item.get('verify', [['python3', '-c', 'pass']])),
            'depends': list(item.get('depends', [])),
        })
    raw = {
        'version': 1,
        'batch': {
            'id': batch_id,
            'title': f'Synthetic batch {batch_id}',
            'summary': f'Synthetic delivery scenario {batch_id}',
            'repo': str(repo),
            'base': base,
            'branch': branch,
            'worktree': str(batch_worktree or (wt_root / 'batch')),
            'issue': issue,
            'issue_repo': issue_repo,
        },
        'executor_agent': executor,
        'reviewer_agent': reviewer,
        'tasks': raw_tasks,
        'finalize': {
            'verify': [['python3', '-c', 'pass']],
            'post_merge_verify': [['python3', '-c', 'pass']],
            'required_checks': ['ci/test'],
            'merge_method': 'merge',
            'authorization': 'owner authorized in synthetic issue',
        },
    }
    return batch_mod.validate_plan(raw)


def _init_batch_state(batch_mod, plan, base_sha):
    """Create a fresh journal state with initialized task records for `plan`."""
    state = batch_mod._new_journal(plan, base_sha)
    for spec in plan['tasks']:
        state['tasks'][spec['id']] = batch_mod._task_record(spec, plan['executor_agent'])
    return state


class _GitHubIssueState:
    """Pure GitHub `ORCH-TASK-REGISTRY` state-machine fixture (no SQLite).

    Reads and writes the Issue's `<!-- ORCH-TASK-REGISTRY ... -->` block using
    the real `batch_delivery` registry parsers/formatters and enforces the
    `kit/orchestration.md` §2 transition rules and `AGENTS.md` §6 retry cap.
    """

    def __init__(self, batch_mod, *, task_id, paths, branch, runner='exec-agent',
                 retry_cap=3, initial_status='PLANNED', resources=()):
        self.batch = batch_mod
        self.task_id = task_id
        self.paths = sorted(paths)
        self.branch = branch
        self.runner = runner
        self.retry_cap = retry_cap
        self.retries = 0
        self.resources = list(resources)
        self.body = self._render(
            status=initial_status, pr='(none)', head_sha='(none)',
            blocked_reason='(none)',
        )

    def _render(self, *, status, pr, head_sha, blocked_reason):
        fields = [
            ('status', status),
            ('mode', 'single-session'),
            ('locked_paths', ', '.join(self.paths)),
            ('branch', self.branch),
            ('pr', str(pr)),
            ('runner', self.runner),
            ('dispatched_at', '2026-01-01T00:00:00Z'),
            ('updated_at', '2026-01-01T00:01:00Z'),
            ('head_sha', head_sha),
            ('blocked_reason', blocked_reason),
        ]
        if self.resources:
            fields.append(('locked_resources', ', '.join(self.resources)))
        block = self.batch._registry_text(fields)
        return self.batch._replace_registry(f'# {self.task_id}\n', block)

    def field(self, name):
        return self.batch._registry_value(self.batch._registry_inner(self.body), name)

    @property
    def status(self):
        return self.field('status')

    def transition(self, dest, *, pr=None, head_sha=None, note=''):
        current = self.status
        allowed = GITHUB_TRANSITIONS.get(current, set())
        if dest not in allowed:
            raise ValueError(f'illegal transition {current} -> {dest}')
        cur_pr = self.field('pr') if pr is None else str(pr)
        cur_sha = self.field('head_sha') if head_sha is None else head_sha
        if current == 'MASTER_REVIEW' and dest == 'IN_PROGRESS':
            self.retries += 1
            if self.retries > self.retry_cap:
                reason = f'Retry cap reached ({self.retry_cap}/{self.retry_cap}): {note}'.strip(': ')
                self.body = self._render(
                    status='BLOCKED', pr=cur_pr, head_sha=cur_sha,
                    blocked_reason=reason,
                )
                return 'BLOCKED'
        self.body = self._render(
            status=dest, pr=cur_pr, head_sha=cur_sha,
            blocked_reason=note if dest in ('BLOCKED', 'NEEDS_HUMAN_DECISION') else '(none)',
        )
        return dest


def _diff_sha256(batch_mod, repo, base, head):
    _, digest = batch_mod._diff_for_review(str(repo), base, head)
    return digest


def _json_sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# --------------------------------------------------------------------------- #
# Module aliases for the real kit packages
# --------------------------------------------------------------------------- #
# A, B and D all load a shipped package under a private alias. The cache
# keeps one import per alias, and the loaders live here so no group module
# has to import another one.
UPDATE_PACKAGE = 'agentorch_update_engine'
DRIFT_MODULE = 'agentorch_check_drift'
METRICS_MODULE = 'agentorch_report_metrics'
BATCH_MODULE = 'agentorch_batch_delivery'
SCOPE_MODULE = 'agentorch_check_scope'
RISK_MODULE = 'agentorch_delivery_risk'

_MODULES = {}


def _package(alias, directory, names):
    """Import a shipped package under a private alias (never its bare name)."""
    if alias not in sys.modules:
        init = directory / '__init__.py'
        if not init.is_file():
            raise ToolError(f'{alias}: package not found at {directory}')
        spec = importlib.util.spec_from_file_location(
            alias, init, submodule_search_locations=[str(directory)])
        module = importlib.util.module_from_spec(spec)
        sys.modules[alias] = module
        try:
            spec.loader.exec_module(module)
        except Exception as exc:  # noqa: BLE001 - surfaced as a tool error
            sys.modules.pop(alias, None)
            raise ToolError(f'{alias}: cannot import {directory}: {exc}') from exc
    key = (alias, tuple(names))
    if key not in _MODULES:
        _MODULES[key] = SimpleNamespace(**{
            name: importlib.import_module(f'{alias}.{name}') for name in names})
    return _MODULES[key]


def _update():
    return _package(UPDATE_PACKAGE, SCRIPTS / 'update_agentorch',
                    ('sources', 'versions', 'package', 'classify', 'workspace',
                     'report', 'engine'))


def _drift():
    if 'drift' not in _MODULES:
        _MODULES['drift'] = _load_module(DRIFT_MODULE, SCRIPTS / 'check_drift.py')
    return _MODULES['drift']


def _metrics():
    if 'metrics' not in _MODULES:
        _MODULES['metrics'] = _load_module(METRICS_MODULE, SCRIPTS / 'report_metrics.py')
    return _MODULES['metrics']


def _batch():
    if 'batch' not in _MODULES:
        _MODULES['batch'] = _load_module(BATCH_MODULE, SCRIPTS / 'batch_delivery.py')
    return _MODULES['batch']


def _scope():
    if 'scope' not in _MODULES:
        _MODULES['scope'] = _load_module(SCOPE_MODULE, SCRIPTS / 'check_scope.py')
    return _MODULES['scope']


def _risk():
    if 'risk' not in _MODULES:
        _MODULES['risk'] = _load_module(RISK_MODULE, SCRIPTS / 'delivery_risk.py')
    return _MODULES['risk']
