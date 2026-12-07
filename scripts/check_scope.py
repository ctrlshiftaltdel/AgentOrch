#!/usr/bin/env python3
"""Read-only G2 scope check: changed paths vs declared allowed paths.

Merge gate G2 asks whether every changed path is inside the allowed paths of
the task under review. A bare ``git diff`` compares worktree to index, so it
ignores work already committed on the branch and silently drops untracked
files. This tool turns the same question into a stateless set judgement:

* **base** - an explicit ``--base <40-hex>`` commit SHA that must exist in the
  repository. Short SHAs, branch names, and missing bases fail closed (exit 1).
* **changes** - three sources, unioned: committed paths in ``base...HEAD``
  (three-dot: only this branch's commits), worktree/staged edits against
  ``HEAD``, and every untracked file (``--exclude-standard``). Rename detection
  is off, so a rename reports both the deleted and the added path, and a
  deletion is never lost.
* **allowed paths** - supplied by exactly one of three mutually exclusive
  inputs: ``--allowed <path>...``, ``--task-packet <file>`` (parses
  ``- **Allowed paths:** ...``), or ``--issue-body <file>`` (parses
  ``## 可改路径`` or ``## Allowed paths``). Missing, ambiguous, empty, or
  invalid path specifications fail closed (exit 1).

Exit codes mirror ``scripts/check_drift.py``:

* ``0`` - every change is inside the allowed paths (``in-scope``)
* ``2`` - at least one change is outside them (``out-of-scope``)
* ``1`` - invalid input, unreadable file, Git error, or a base that cannot be
  resolved to a commit (``error``); undeterminable is never a pass

Two layouts are recognised, and neither is guessed:

* **flat** - the script lives at ``<repository>/scripts/check_scope.py``. The
  repository root is the Git work-tree top level.
* **isolated** - the script lives at
  ``<host>/agentorch/scripts/check_scope.py``. Git commands are pinned to the
  host work-tree top level ``H``, provided ``H`` is the Git top level,
  ``H/agentorch`` carries ``VERSION.md`` or ``MANIFEST.json``, and neither the
  AgentOrch root nor the host root is a symlink. Anything else is exit 1.

The Git calls are ``diff`` / ``ls-files`` / ``rev-parse`` / ``cat-file -e``.
They run with system/global configuration, fsmonitor, external diff, optional
locks and network protocols disabled, and with environment variables that
redirect the repository removed. A Git failure is reported with its exit code
only - never stderr, which could carry file content. Input files are opened
read-only with ``O_NOFOLLOW`` (or an ``lstat``/``fstat`` inode-identity
fallback when ``O_NOFOLLOW`` is unavailable), and file contents are never
echoed in error messages. Nothing under the project root is written, nothing
is staged, committed, checked out or cleaned, no hook is installed, and
``.git/config`` is never modified.

Only the standard library is used.
"""
from __future__ import annotations

import argparse
import errno
import json
import os
import re
import stat
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

# Schema 3 removes legacy SQLite task-database fields (`task_database`, `task`)
# and introduces stateless `source` (`kind` + `allowed_paths`) with explicit
# `--base`.
REPORT_SCHEMA_VERSION = 3

EXIT_IN_SCOPE = 0
EXIT_ERROR = 1
EXIT_OUT_OF_SCOPE = 2

STATUS_IN_SCOPE = 'in-scope'
STATUS_OUT_OF_SCOPE = 'out-of-scope'
STATUS_ERROR = 'error'

# A base must be a full commit SHA. Short SHAs, revision expressions (`main`,
# `HEAD~2`) and prefixes are rejected on purpose: the base is evidence, and a
# moving name is not reproducible.
SHA_RE = re.compile(r'^[0-9a-fA-F]{40}$')

# Open flags are read through ``getattr``: importing this module must not raise
# on a platform that does not define them, and an absent ``O_NOFOLLOW`` must not
# degrade into a plain open that follows a link. Where the flag is missing the
# entry is inspected before the open and the opened descriptor's identity must
# equal the inspected one; an identity the platform cannot report is a stop.
_O_NOFOLLOW = getattr(os, 'O_NOFOLLOW', 0)
_O_BINARY = getattr(os, 'O_BINARY', 0)
_O_CLOEXEC = getattr(os, 'O_CLOEXEC', 0)
_O_NONBLOCK = getattr(os, 'O_NONBLOCK', 0)

ISOLATED_DIRNAME = 'agentorch'
AGENTORCH_DIRNAME = ISOLATED_DIRNAME
LAYOUT_FLAT = 'flat'
LAYOUT_ISOLATED = 'isolated'

SOURCE_ALLOWED = 'allowed'
SOURCE_TASK_PACKET = 'task-packet'
SOURCE_ISSUE_BODY = 'issue-body'

# Markdown patterns for task packets and GitHub Issue bodies.
_PACKET_FIELD_RE = re.compile(
    r'^[-*]\s+\*\*(?P<label>[^*]+?)\*\*\s*[:：]?\s*(?P<value>.*)$'
)
_HEADING_RE = re.compile(r'^(?P<hashes>#{1,6})\s+(?P<title>.+?)\s*#*\s*$')
_BULLET_RE = re.compile(r'^\s*[-*](?:\s+(?P<body>.*)|\s*)$')
_BACKTICK_RE = re.compile(r'`([^`]+)`')
_FENCE_RE = re.compile(r'^\s*(```+|~~~+)')

# Environment variables that make Git ignore ``-C`` and operate on another
# repository, or inject configuration. They are removed, not merely overridden.
GIT_ENV_DROP = frozenset({
    'GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_OBJECT_DIRECTORY',
    'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_NAMESPACE', 'GIT_COMMON_DIR',
    'GIT_EXTERNAL_DIFF', 'GIT_DIFF_OPTS', 'GIT_PREFIX', 'GIT_QUARANTINE_PATH',
    'GIT_CEILING_DIRECTORIES', 'GIT_DISCOVERY_ACROSS_FILESYSTEM',
    'GIT_CONFIG', 'GIT_CONFIG_PARAMETERS', 'GIT_CONFIG_COUNT', 'GIT_EXEC_PATH',
    'GIT_SSH', 'GIT_SSH_COMMAND', 'GIT_PROXY_COMMAND', 'GIT_ASKPASS',
    'SSH_ASKPASS',
})
GIT_CONFIG_ENV_PREFIXES = ('GIT_CONFIG_KEY_', 'GIT_CONFIG_VALUE_')

# Global options that keep the commands plumbing-only. Unknown options or
# values make Git fail, which this tool turns into exit 1 (fail closed).
GIT_HARDENING = (
    '--no-pager',
    '--no-optional-locks',
    '-c', 'protocol.allow=never',
    '-c', 'core.fsmonitor=false',
    '-c', 'core.untrackedCache=false',
)


class ScopeError(Exception):
    """Invalid input, unreadable file, or a Git failure (exit code 1)."""


class GitCommandError(ScopeError):
    """A Git command exited non-zero; stderr is deliberately discarded."""


@dataclass(frozen=True)
class ScopeRoots:
    """Resolved Git work-tree root and layout for this invocation."""

    layout: str
    git_root: Path


# --- path rules --------------------------------------------------------------

def normalize_path(raw):
    """Validate and normalize one repository-relative path.

    Rejects empty paths, absolute paths, Windows drive letters (``C:/``),
    ``.`` or ``..`` path segments, control characters, and glob wildcards
    (``*?[]``). Raises ``ValueError`` on invalid input.
    """
    if not isinstance(raw, str):
        raise ValueError('invalid relative path: expected string')
    text = raw.replace('\\', '/').strip()
    raw_parts = text.split('/')
    posix = PurePosixPath(text)
    if (
        not text
        or '\x00' in text
        or '\n' in text
        or '\r' in text
        or posix.is_absolute()
        or re.match(r'^[A-Za-z]:', text) is not None
        or any(part in ('.', '..') for part in raw_parts)
        or any(part in ('.', '..') for part in posix.parts)
        or any(ch in text for ch in '*?[]')
    ):
        raise ValueError(f'invalid relative path: {raw!r}')
    return str(posix).rstrip('/') or '.'


def overlaps(a, b):
    """True when two normalized repository-relative paths overlap.

    Matches exact path equality, ``.`` whole-tree, or directory prefix.
    """
    if a == b or a == '.' or b == '.':
        return True
    return a.startswith(b.rstrip('/') + '/') or b.startswith(a.rstrip('/') + '/')


# --- hardened regular-file reading -------------------------------------------

def _file_identity(info):
    """``(st_dev, st_ino)`` when the platform reports a usable inode identity."""
    device = getattr(info, 'st_dev', None)
    inode = getattr(info, 'st_ino', None)
    if not isinstance(device, int) or not isinstance(inode, int) or inode == 0:
        return None
    return device, inode


def _inspect_regular_file(path, label):
    """``lstat`` *path* and refuse a symlink; ``(None, None)`` when it is absent."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None, None
    except OSError as exc:
        raise ScopeError(f'cannot inspect the {label}: {exc.strerror or exc}')
    if stat.S_ISLNK(info.st_mode):
        raise ScopeError(f'the {label} is a symlink; refusing to follow it')
    if not stat.S_ISREG(info.st_mode):
        raise ScopeError(f'the {label} is not a regular file')
    return info, _file_identity(info)


def _open_regular_file(source, label):
    """Open *source* read-only and prove no final-component link was followed.

    With ``O_NOFOLLOW`` the kernel refuses the link as part of the open. Without
    it, the entry is inspected first and the opened descriptor's identity must
    equal the inspected one; when the platform reports no identity the call
    fails closed before a byte is read.
    """
    expected = None
    if not _O_NOFOLLOW:
        info, expected = _inspect_regular_file(source, label)
        if info is None:
            raise ScopeError(f'the {label} disappeared before it could be read')
        if expected is None:
            raise ScopeError(
                f'cannot prove the {label} was opened without following a link: '
                'this platform reports no file identity')
    flags = os.O_RDONLY | _O_BINARY | _O_NOFOLLOW | _O_CLOEXEC | _O_NONBLOCK
    try:
        descriptor = os.open(source, flags)
    except FileNotFoundError:
        raise ScopeError(f'the {label} disappeared before it could be read')
    except OSError as exc:
        if getattr(exc, 'errno', None) == errno.ELOOP:
            raise ScopeError(f'the {label} is a symlink; refusing to follow it')
        raise ScopeError(f'cannot read the {label}: {exc.strerror or exc}')
    try:
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode):
            raise ScopeError(f'the {label} is not a regular file')
        if expected is not None and _file_identity(before) != expected:
            raise ScopeError(f'the {label} changed while it was being opened')
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor, before


def _read_regular_text(source, label):
    """Read a regular, non-symlink UTF-8 file without ever echoing its content."""
    if not isinstance(source, (str, os.PathLike)) or not str(source).strip():
        raise ScopeError(f'the {label} path must not be empty')
    descriptor, _ = _open_regular_file(source, label)
    try:
        with os.fdopen(descriptor, 'rb', closefd=False) as stream:
            raw = stream.read()
    except OSError as exc:
        raise ScopeError(f'cannot read the {label}: {exc.strerror or exc}') from None
    finally:
        os.close(descriptor)
    try:
        return raw.decode('utf-8')
    except UnicodeDecodeError:
        raise ScopeError(f'the {label} is not valid UTF-8') from None


# --- allowed-paths parsing ---------------------------------------------------

def _normalize_allowed_list(raw_paths, label, *, echo_value=False):
    if not raw_paths:
        raise ScopeError(f'{label} yielded no allowed paths')
    normalized = []
    seen = set()
    for raw in raw_paths:
        try:
            path = normalize_path(raw)
        except ValueError:
            if echo_value:
                raise ScopeError(f'invalid allowed path: {raw!r}') from None
            raise ScopeError(f'{label} contains an invalid relative path') from None
        if path not in seen:
            seen.add(path)
            normalized.append(path)
    if not normalized:
        raise ScopeError(f'{label} yielded no allowed paths')
    return normalized


def _extract_bullet_paths(body):
    """Extract path token(s) from one Markdown bullet body."""
    text = body.strip()
    if not text:
        return []
    if '`' in text:
        backticked = _BACKTICK_RE.findall(text)
        return [token.strip() for token in backticked if token.strip()]
    return [text]


def _extract_inline_paths(inline):
    """Extract comma-separated backticked or plain paths from an inline field."""
    text = inline.strip()
    if not text:
        return []
    tokens = []
    for piece in re.split(r'[,，、]', text):
        chunk = piece.strip()
        if not chunk:
            continue
        if '`' in chunk:
            backticked = _BACKTICK_RE.findall(chunk)
            tokens.extend(tok.strip() for tok in backticked if tok.strip())
        else:
            tokens.append(chunk)
    return tokens


def parse_task_packet_allowed_paths(text):
    """Parse ``- **Allowed paths:** ...`` from a task packet.

    Supports both inline comma-separated backticked/plain paths and indented
    bullet lines below the field label. Never echoes file contents in errors.
    """
    lines = text.splitlines()
    found = False
    raw_paths = []
    in_fence = False
    i = 0
    while i < len(lines):
        line = lines[i]
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            i += 1
            continue
        if in_fence:
            i += 1
            continue
        match = _PACKET_FIELD_RE.match(line)
        if match:
            field_name = match.group('label').strip().rstrip(':：').strip().lower()
            if field_name == 'allowed paths':
                found = True
                inline = match.group('value').strip()
                if inline:
                    raw_paths.extend(_extract_inline_paths(inline))
                j = i + 1
                while j < len(lines):
                    sub = lines[j]
                    if not sub.strip():
                        j += 1
                        continue
                    if not sub[0].isspace():
                        break
                    bullet = _BULLET_RE.match(sub)
                    if bullet:
                        body = (bullet.group('body') or '').strip()
                        if body:
                            raw_paths.extend(_extract_bullet_paths(body))
                    else:
                        raw_paths.extend(_extract_inline_paths(sub))
                    j += 1
                break
        i += 1

    if not found:
        raise ScopeError('task packet is missing the "Allowed paths" field')
    return _normalize_allowed_list(raw_paths, 'task packet', echo_value=False)


def parse_issue_body_allowed_paths(text):
    """Parse the ``## 可改路径`` or ``## Allowed paths`` section of an Issue body.

    Reads bullet items up to the next ``##`` (or ``#``) heading. For each
    bullet, backticked path token(s) win; otherwise the clean bullet text is
    used. Empty bullets are ignored. Never echoes file contents in errors.
    """
    lines = text.splitlines()
    in_section = False
    found = False
    in_fence = False
    raw_paths = []

    for line in lines:
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        heading = _HEADING_RE.match(line)
        if heading:
            level = len(heading.group('hashes'))
            title = heading.group('title').strip().lower()
            if in_section and level <= 2:
                break
            if not in_section and level == 2 and title in ('可改路径', 'allowed paths'):
                in_section = True
                found = True
            continue
        if not in_section:
            continue
        bullet = _BULLET_RE.match(line)
        if bullet:
            body = (bullet.group('body') or '').strip()
            if body:
                raw_paths.extend(_extract_bullet_paths(body))

    if not found:
        raise ScopeError(
            'issue body is missing a "## 可改路径" or "## Allowed paths" section')
    return _normalize_allowed_list(raw_paths, 'issue body', echo_value=False)


def resolve_allowed_paths(*, allowed=None, task_packet=None, issue_body=None):
    """Resolve allowed paths from exactly one mutually exclusive source."""
    supplied = [
        flag for flag, value in (
            ('--allowed', allowed),
            ('--task-packet', task_packet),
            ('--issue-body', issue_body),
        )
        if value is not None
    ]
    if not supplied:
        raise ScopeError(
            'an allowed-paths source is required: pass exactly one of '
            '--allowed, --task-packet, or --issue-body')
    if len(supplied) > 1:
        raise ScopeError(
            'allowed-paths sources are mutually exclusive; pass only one of '
            f'--allowed, --task-packet, or --issue-body (got {", ".join(supplied)})')

    if allowed is not None:
        return SOURCE_ALLOWED, _normalize_allowed_list(
            list(allowed), '--allowed', echo_value=True)
    if task_packet is not None:
        text = _read_regular_text(task_packet, 'task packet')
        return SOURCE_TASK_PACKET, parse_task_packet_allowed_paths(text)
    text = _read_regular_text(issue_body, 'issue body')
    return SOURCE_ISSUE_BODY, parse_issue_body_allowed_paths(text)


# --- base resolution ---------------------------------------------------------

def _checked_sha(value, label):
    text = (value or '').strip()
    if not SHA_RE.match(text):
        raise ScopeError(f'{label} must be a 40-hex commit SHA, got {value!r}')
    return text.lower()


def resolve_base(explicit):
    """Require an explicit full 40-hex commit SHA."""
    if explicit is None or not str(explicit).strip():
        raise ScopeError(
            'missing required --base <40-hex commit sha>; pass a full commit '
            'SHA so the diff has a fixed anchor')
    return _checked_sha(explicit, '--base'), '--base'


# --- git plumbing (read-only) ------------------------------------------------

def _decode(raw):
    return raw.decode('utf-8', 'surrogateescape')


def _git_environment():
    """A Git environment with every repository redirect and config injection gone.

    ``GIT_CONFIG_GLOBAL`` / ``GIT_CONFIG_SYSTEM`` pointing at the null device and
    ``GIT_CONFIG_NOSYSTEM=1`` keep user/system configuration out. ``GIT_ATTR_NOSYSTEM``
    keeps system attributes out. A Git that does not understand one of these
    settings fails the command, which is exit 1 here - never a silent downgrade.
    """
    env = {}
    for name, value in os.environ.items():
        if name in GIT_ENV_DROP:
            continue
        if any(name.startswith(prefix) for prefix in GIT_CONFIG_ENV_PREFIXES):
            continue
        env[name] = value
    env.update({
        'GIT_CONFIG_NOSYSTEM': '1',
        'GIT_CONFIG_GLOBAL': os.devnull,
        'GIT_CONFIG_SYSTEM': os.devnull,
        'GIT_ATTR_NOSYSTEM': '1',
        'GIT_OPTIONAL_LOCKS': '0',
        'GIT_TERMINAL_PROMPT': '0',
        'GIT_PAGER': 'cat',
        'PAGER': 'cat',
    })
    return env


def _git(root, *args):
    """Run one plumbing command; never forward stderr into the report."""
    command = ['git', *GIT_HARDENING, '-C', str(root), *args]
    try:
        proc = subprocess.run(command, capture_output=True, env=_git_environment())
    except OSError as exc:
        raise ScopeError(f'cannot run git: {exc}')
    if proc.returncode != 0:
        # Only the exit code: stderr is not evidence and could carry file text.
        operation = args[0] if args else 'command'
        raise GitCommandError(f'git {operation} failed (exit {proc.returncode})')
    return proc.stdout


def _z_paths(raw):
    return [path for path in _decode(raw).split('\0') if path]


def work_tree_root(root='.'):
    """Resolve and require the top level of a Git work tree."""
    root_path = Path(root)
    if not root_path.exists():
        raise ScopeError(f'project root does not exist: {root}')
    if not root_path.is_dir():
        raise ScopeError(f'project root is not a directory: {root}')
    root_path = root_path.resolve()
    try:
        top = _decode(_git(root_path, 'rev-parse', '--show-toplevel')).strip()
    except GitCommandError as exc:
        raise ScopeError(f'not inside a git work tree: {root_path} ({exc})')
    if not top:
        raise ScopeError(f'not inside a git work tree: {root_path}')
    top_path = Path(top).resolve()
    if top_path != root_path:
        raise ScopeError(
            f'{root_path} is not the top level of its git work tree ({top_path}); '
            'allowed paths are repository-relative, so pass the repository root')
    return root_path


def _script_under_agentorch(path):
    """True for the isolated script shape; a hint, never an authentication."""
    path = Path(path)
    return (path.name == 'check_scope.py'
            and path.parent.name == 'scripts'
            and path.parent.parent.name == AGENTORCH_DIRNAME)


def _flat_roots(root):
    root_path = work_tree_root('.' if root is None else root)
    return ScopeRoots(LAYOUT_FLAT, root_path)


def resolve_roots(root=None):
    """Resolve (and prove) the Git root and layout.

    A flat checkout keeps the ``--root`` / current-directory contract. An
    isolated install (``<host>/agentorch/scripts/check_scope.py``) derives the
    host work-tree top level ``H`` from the script's own location, verifies
    the AgentOrch version marker (``VERSION.md`` or ``MANIFEST.json``), and
    pins Git operations to ``H``. Symlinked AgentOrch/host roots and explicit
    ``--root`` outside ``H`` are refused.
    """
    lexical = Path(os.path.abspath(__file__))
    actual = Path(__file__).resolve()
    if not (_script_under_agentorch(lexical) or _script_under_agentorch(actual)):
        return _flat_roots(root)

    kit = actual.parent.parent
    if _script_under_agentorch(lexical):
        lexical_kit = lexical.parent.parent
        if lexical_kit.is_symlink() or lexical_kit.parent.is_symlink():
            raise ScopeError('isolated layout refuses a symlinked AgentOrch or host root')
        if lexical_kit.resolve() != kit:
            raise ScopeError(
                'cannot prove the isolated layout: the script path and its resolved '
                'path point at different AgentOrch roots')
    try:
        own_top = Path(_decode(_git(kit, 'rev-parse', '--show-toplevel')).strip()).resolve()
    except GitCommandError as exc:
        raise ScopeError(
            f'cannot prove the isolated layout: the AgentOrch root is not inside a '
            f'Git work tree ({exc})')
    if own_top == kit:
        # A flat checkout that simply lives in a directory named ``agentorch``.
        return _flat_roots(root)

    host = kit.parent
    if kit.is_symlink() or host.is_symlink():
        raise ScopeError('isolated layout refuses a symlinked AgentOrch or host root')
    if own_top != host:
        raise ScopeError(
            'cannot prove the isolated layout: the AgentOrch root is not directly '
            'inside the Git work-tree top level')
    if not ((kit / 'VERSION.md').is_file() or (kit / 'MANIFEST.json').is_file()):
        raise ScopeError(
            'cannot prove the isolated layout: the AgentOrch version marker is missing')
    if root is not None:
        if not str(root).strip():
            raise ScopeError('--root must not be empty')
        given = Path(root)
        if given.is_symlink():
            raise ScopeError('--root must not be a symlink')
        try:
            resolved = given.resolve(strict=True)
        except OSError:
            raise ScopeError(f'--root does not exist: {root}')
        if not resolved.is_dir():
            raise ScopeError(f'--root is not a directory: {root}')
        if resolved != host:
            raise ScopeError(
                'isolated layout pins Git operations to the host work-tree top level; '
                '--root must be that directory')

    return ScopeRoots(LAYOUT_ISOLATED, host)


def require_commit(root, sha, source):
    try:
        _git(root, 'cat-file', '-e', f'{sha}^{{commit}}')
    except GitCommandError:
        raise ScopeError(f'base {sha} (from {source}) is not a commit in this '
                         'repository; pass a full 40-hex SHA of a commit that exists here')


def collect_changes(root, base):
    """{path: [sources]} for committed, worktree and untracked changes."""
    changes = {}

    def add(paths, source):
        for path in paths:
            sources = changes.setdefault(path, [])
            if source not in sources:
                sources.append(source)

    # Three-dot: only the commits on this branch, not the reverse of commits that
    # landed on the base branch after the fork point. External diff and textconv
    # are disabled: neither may run a repository-configured program.
    add(_z_paths(_git(root, 'diff', '--name-only', '--no-renames', '--no-ext-diff',
                       '--no-textconv', '-z', f'{base}...HEAD')), 'committed')
    # Staged + unstaged edits against HEAD. Deletions appear here as well.
    add(_z_paths(_git(root, 'diff', '--name-only', '--no-renames', '--no-ext-diff',
                       '--no-textconv', '-z', 'HEAD')), 'worktree')
    # Every untracked, non-ignored file counts: "no untracked baggage" is exactly
    # what G2 wants to keep visible.
    add(_z_paths(_git(root, 'ls-files', '--others', '--exclude-standard', '-z')), 'untracked')
    return changes


# --- report ------------------------------------------------------------------

def _empty_report(root):
    return {
        'tool': 'check_scope',
        'report_schema_version': REPORT_SCHEMA_VERSION,
        'root': str(root),
        'layout': None,
        'status': STATUS_ERROR,
        'exit_code': EXIT_ERROR,
        'source': None,
        'base': {'sha': None, 'source': None},
        'changes': [],
        'in_scope': [],
        'out_of_scope': [],
        'summary': {'committed': 0, 'worktree': 0, 'untracked': 0,
                    'total': 0, 'in_scope': 0, 'out_of_scope': 0},
        'notes': [],
    }


def check_scope(root=None, *, allowed=None, task_packet=None, issue_body=None, base=None):
    """Return the stable report dict. Never writes anything."""
    roots = resolve_roots(root)
    source_kind, allowed_paths = resolve_allowed_paths(
        allowed=allowed, task_packet=task_packet, issue_body=issue_body)
    base_sha, base_source = resolve_base(base)
    require_commit(roots.git_root, base_sha, base_source)
    changes = collect_changes(roots.git_root, base_sha)

    report = _empty_report(roots.git_root)
    report['layout'] = roots.layout
    report['source'] = {'kind': source_kind, 'allowed_paths': allowed_paths}
    report['base'] = {'sha': base_sha, 'source': base_source}

    entries = []
    for path in sorted(changes):
        in_scope = any(overlaps(path, item) for item in allowed_paths)
        entries.append({'path': path, 'sources': changes[path], 'in_scope': in_scope})
        (report['in_scope'] if in_scope else report['out_of_scope']).append(path)
    report['changes'] = entries

    summary = report['summary']
    summary['total'] = len(entries)
    summary['in_scope'] = len(report['in_scope'])
    summary['out_of_scope'] = len(report['out_of_scope'])
    for entry in entries:
        for source in entry['sources']:
            summary[source] += 1

    out_of_scope = bool(report['out_of_scope'])
    report['status'] = STATUS_OUT_OF_SCOPE if out_of_scope else STATUS_IN_SCOPE
    report['exit_code'] = EXIT_OUT_OF_SCOPE if out_of_scope else EXIT_IN_SCOPE
    if not entries:
        report['notes'].append('no changes against the base: nothing to judge')
    return report


def error_report(root, message):
    try:
        resolved = str(Path(root).resolve())
    except OSError:
        resolved = str(root)
    report = _empty_report(resolved)
    report['error'] = message
    return report


def render_report(report, stream):
    """Human-readable evidence: base SHA, allowed-paths source, changed paths, verdict."""
    print(f"status: {report['status']} (exit {report['exit_code']})", file=stream)
    if report.get('error'):
        print(f"error: {report['error']}", file=stream)
    if report.get('layout'):
        print(f"layout: {report['layout']}", file=stream)
    source = report.get('source')
    if source:
        print(f"source: {source['kind']}, allowed: "
              + (', '.join(source['allowed_paths']) or '(none)'), file=stream)
    base = report['base']
    if base['sha']:
        print(f"base: {base['sha']} (source: {base['source']})", file=stream)
    summary = report['summary']
    print(f"changes: {summary['total']} (committed {summary['committed']}, "
          f"worktree {summary['worktree']}, untracked {summary['untracked']}); "
          f"in scope {summary['in_scope']}, out of scope {summary['out_of_scope']}",
          file=stream)
    for entry in report['changes']:
        label = 'in-scope' if entry['in_scope'] else 'out-of-scope'
        print(f"  [{label}] {entry['path']} ({', '.join(entry['sources'])})", file=stream)
    for note in report['notes']:
        print(f'note: {note}', file=stream)


# --- CLI ---------------------------------------------------------------------

class _Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse would exit 2; here 2 means "out of scope", so a bad invocation
        # must not be mistaken for an out-of-scope verdict.
        raise ScopeError(f'{message} (see --help)')


def build_parser():
    parser = _Parser(
        description='Read-only G2 scope check: changed paths vs declared allowed paths.',
        epilog='Exit codes: 0 in scope, 2 out of scope, 1 invalid input or undeterminable.')
    parser.add_argument('--root', default=None,
                        help='repository root; flat default: current directory; an '
                             'isolated install pins Git to the host work-tree top level')
    parser.add_argument('--allowed', action='extend', nargs='+', default=None,
                        metavar='PATH',
                        help='explicit repository-relative allowed path(s); repeatable')
    parser.add_argument('--task-packet', default=None, metavar='FILE',
                        help='regular UTF-8 task-packet file containing "- **Allowed paths:** ..."')
    parser.add_argument('--issue-body', default=None, metavar='FILE',
                        help='regular UTF-8 GitHub Issue body file containing '
                             '"## 可改路径" or "## Allowed paths"')
    parser.add_argument('--base', default=None,
                        help='required 40-hex commit SHA to diff against')
    parser.add_argument('--json', action='store_true',
                        help='print one JSON document on stdout; human summary goes to stderr')
    return parser


def main(argv=None):
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except ScopeError as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return EXIT_ERROR

    try:
        report = check_scope(
            args.root,
            allowed=args.allowed,
            task_packet=args.task_packet,
            issue_body=args.issue_body,
            base=args.base,
        )
    except ScopeError as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        if args.json:
            print(json.dumps(error_report('.' if args.root is None else args.root, str(exc)),
                             indent=2, sort_keys=True, ensure_ascii=False))
        return EXIT_ERROR

    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False))
        render_report(report, sys.stderr)
    else:
        render_report(report, sys.stdout)
    return report['exit_code']


if __name__ == '__main__':
    sys.exit(main())
