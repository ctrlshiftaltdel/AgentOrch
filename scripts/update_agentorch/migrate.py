"""Format 2.0 (v3.x -> v4.0.0) path migration rules for the safe updater.

Format 2.0 eliminates ``editions/`` and consolidates all 6 shipped workflow
files under ``kit/`` (joining the existing ``kit/orchestration.md``). ``docs/``
remains strictly host/project-owned with zero exceptions: the updater never
writes, overwrites or deletes any file under ``docs/``.

When upgrading a Format 1.7 (v3.x) installation to Format 2.0 (v4.0.0):

1. **Path moves (``editions/github/* -> kit/*``)**: because the migrated files
   also updated relative links and prose, byte-identical rename detection alone
   would treat them as unrelated removals + additions. The closed mapping below
   identifies all five moves explicitly.
2. **Never silently delete or overwrite**: while any legacy ``editions/github/*``
   file still exists on disk, the updater stops with ``STOPPED_CONFLICT`` and
   ``HD-09``, explicitly reporting each ``editions/github/* -> kit/*`` move and
   the manual cleanup items (removing ``editions/``, removing any residual
   ``docs/orchestration.md`` pointer, and removing the obsolete ``edition`` key
   from ``docs/PROJECT.md``). Host custom files are never modified or deleted.
3. **Clean path after human review**: once the owner reviews and removes the
   legacy ``editions/github/*`` copies, rerunning the updater installs the new
   ``kit/*`` files cleanly (while still refusing to overwrite any conflicting
   local file already sitting at ``kit/*``).
"""
from __future__ import annotations

LEGACY_EDITION_MOVES = {
    'editions/github/active-task-registry.md': 'kit/active-task-registry.md',
    'editions/github/execution.md': 'kit/execution.md',
    'editions/github/issue-template.md': 'kit/issue-template.md',
    'editions/github/master.md': 'kit/master.md',
    'editions/github/pr-template.md': 'kit/pr-template.md',
}
LEGACY_MOVES = dict(LEGACY_EDITION_MOVES)
_LEGACY_SOURCES = {new: old for old, new in LEGACY_MOVES.items()}

LEGACY_CLEANUP_ITEMS = (
    'remove editions/ after reviewing any local edits in editions/github/*',
    'remove legacy docs/orchestration.md pointer if present (kit/orchestration.md is authoritative)',
    'remove the obsolete `edition` key from docs/PROJECT.md manually (project-owned)',
)

CONTRACT_OPTIONS = {
    'HD-09': [
        'keep legacy editions/github/* files and migrate manually (default)',
        'review and remove editions/github/* (plus obsolete editions/, docs/orchestration.md, and docs/PROJECT.md edition key), then rerun',
    ],
    'HD-10': [
        'keep the local file (default)',
        'review the difference and accept the shipped file',
    ],
}

CLEAR_DECISIONS = ('APPLIED', 'DEFERRED', 'NOT_APPLICABLE')


def is_legacy_move(path: str) -> bool:
    return path in LEGACY_MOVES


def target_of(path: str) -> str | None:
    """New Format 2.0 path for a legacy Format 1.x path, or ``None``."""
    return LEGACY_MOVES.get(path)


def source_of(path: str) -> str | None:
    """Legacy Format 1.x path for a migrated Format 2.0 path, or ``None``."""
    return _LEGACY_SOURCES.get(path)


def legacy_note(old: str, new: str) -> str:
    """Report note for the old side of a Format 2.0 move (kept, never deleted)."""
    return (f'Format 2.0 (v3.x -> v4.0.0) moved {old!r} -> {new!r}; '
            'old copy kept locally (never silently deleted) and requires HD-09 cleanup')


def new_side_note(old: str, new: str) -> str:
    """Report note for the new side while the old copy is still on disk."""
    return (f'Format 2.0 migration target of {old!r} -> {new!r}; '
            f'not created while {old!r} still exists on disk (resolve via HD-09)')


def pending_moves(*, current_paths, target_paths) -> list[tuple[str, str]]:
    """Return sorted ``(old, new)`` moves whose old path is still on disk."""
    current = set(current_paths)
    target = set(target_paths)
    return [
        (old, new)
        for old, new in sorted(LEGACY_MOVES.items())
        if old in current and old not in target and new in target
    ]


def migration_conflict(*, current_paths, target_paths, entries) -> tuple[str, str] | None:
    """Return ``(decision_id, question)`` when a Format 1.x -> 2.0 move needs HD-09.

    Nothing is written while any ``editions/github/*`` path still exists on disk
    for a target package that ships ``kit/*`` instead. The question explicitly
    names the ``editions/github/* -> kit/*`` migration and cleanup items while
    staying within the 500-character schema ceiling.
    """
    moves = pending_moves(current_paths=current_paths, target_paths=target_paths)
    if not moves:
        return None
    sample = ', '.join(old.rsplit('/', 1)[-1] for old, _ in moves)
    question = (
        f'MAJOR upgrade (v3.x Format 1.7 -> v4.0.0 Format 2.0) moves '
        f'editions/github/* -> kit/* ({sample}). Nothing was written and no '
        f'host file was deleted. Cleanup after review: remove editions/, '
        f'remove legacy docs/orchestration.md if present, and drop the '
        f'obsolete edition key from docs/PROJECT.md, then rerun.'
    )
    return ('HD-09', question[:500])


# Historical alias kept for callers importing the previous symbol name.
contract_conflict = migration_conflict
