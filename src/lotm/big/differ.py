"""
@file src/lotm/big/differ.py
@brief Compare .BIG archives and generate delta patches (Library API)

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import TypeAlias

from lotm._core import big

from ._paths import _normalize_entry_path, _prepare_filter_pattern
from .packer import _make_progress_callback

logger = logging.getLogger("lotm.big.differ")

ArchiveSource: TypeAlias = str | os.PathLike[str] | big.BigArchive | big.BigOverlay


@contextmanager
def _open_archive(
    archive: ArchiveSource, role: str
) -> Iterator[big.BigArchive | big.BigOverlay]:
    """Yield an open BigArchive or BigOverlay, opening from disk when given a filesystem path."""
    if isinstance(archive, (big.BigArchive, big.BigOverlay)):
        yield archive
    else:
        path = Path(archive)
        if not path.is_file():
            raise FileNotFoundError(f"{role} archive not found: {path}")
        with big.BigArchive(path) as opened:
            yield opened


def _source_label(source: big.BigArchive | big.BigOverlay) -> str:
    """Return a concise human-readable label for a BigArchive or BigOverlay."""
    if isinstance(source, big.BigArchive):
        return source.file_path.name
    return f"BigOverlay({len(source.mounted_archives)} archives)"


def _resolve_diff_filter(
    base_arc: big.BigArchive | big.BigOverlay,
    target_arc: big.BigArchive | big.BigOverlay,
    filter_pattern: str | Sequence[str] | None,
) -> str | list[str]:
    """Resolve a glob or exact entry sequence across both base and target handles."""
    if filter_pattern is None or isinstance(filter_pattern, str):
        return filter_pattern or ""
    available_by_key = {
        _normalize_entry_path(e.name): e.name for e in base_arc.get_entries()
    }
    for e in target_arc.get_entries():
        available_by_key[_normalize_entry_path(e.name)] = e.name
    return _prepare_filter_pattern(filter_pattern, available_by_key, stacklevel=4)


def diff(
    base_archive: ArchiveSource,
    target_archive: ArchiveSource,
    filter_pattern: str | Sequence[str] | None = None,
    progress_callback: Callable[[big.ProgressReport], bool | None] | None = None,
) -> big.BigDiffResult:
    """
    Compare two EA BIG4 archives or overlays and categorize entries into added, removed, modified, and unchanged.

    Parameters
    ----------
    base_archive : str | os.PathLike[str] | big.BigArchive | big.BigOverlay
        Path to the baseline `.big` archive file, an open `BigArchive`, or an open `BigOverlay`.
    target_archive : str | os.PathLike[str] | big.BigArchive | big.BigOverlay
        Path to the target `.big` archive file, an open `BigArchive`, or an open `BigOverlay`.
    filter_pattern : str | Sequence[str] | None, default=None
        Optional glob pattern (e.g., `'data/ini/*.ini'`) or explicit sequence of virtual
        entry paths (matched case-insensitively with normalized slashes; missing entries
        emit a `UserWarning` and are skipped).
    progress_callback : Callable[[big.ProgressReport], bool | None] | None, default=None
        Optional callback invoked with `ProgressReport`; returning `False` cancels comparison
        with `BigCancelledError`.

    Returns
    -------
    big.BigDiffResult
        Comparison result containing `added`, `removed`, `modified` (`list[BigDiffModifiedEntry]`),
        and `unchanged` entry lists.

    Raises
    ------
    FileNotFoundError
        If either the base or target archive file does not exist.
    lotm.big.BigFormatError
        If archive headers are malformed or entry bounds exceed physical file size.
    lotm.big.BigSecurityError
        If either archive exceeds the Zip-Bomb amplification ratio quota.
    lotm.big.BigCancelledError
        If comparison is cancelled by `progress_callback` returning `False`.
    lotm.big.BigArchiveError
        If stream reads fail during byte-level comparison or a handle is closed.

    Examples
    --------
    >>> result = diff("vanilla.big", "modded.big", filter_pattern="*.ini")  # doctest: +SKIP
    """
    with (
        _open_archive(base_archive, "Base") as base_arc,
        _open_archive(target_archive, "Target") as target_arc,
    ):
        resolved_filter = _resolve_diff_filter(base_arc, target_arc, filter_pattern)
        on_progress = (
            _make_progress_callback(logger, "Compared", progress_callback)
            if progress_callback is not None
            else None
        )
        result = big.BigDiff.compare(
            base_arc,
            target_arc,
            filter_pattern=resolved_filter,
            progress_callback=on_progress,
        )
        logger.info(
            "Diff complete (%s vs %s): +%d added, -%d removed, ~%d modified, =%d unchanged",
            _source_label(base_arc),
            _source_label(target_arc),
            len(result.added),
            len(result.removed),
            len(result.modified),
            len(result.unchanged),
        )
        return result


def create_patch(
    base_archive: ArchiveSource,
    target_archive: ArchiveSource,
    output_file: str | os.PathLike[str],
    filter_pattern: str | Sequence[str] | None = None,
    progress_callback: Callable[[big.ProgressReport], bool | None] | None = None,
) -> None:
    """
    Compare two EA BIG4 archives or overlays and pack only added and modified entries into a standalone patch archive.

    Parameters
    ----------
    base_archive : str | os.PathLike[str] | big.BigArchive | big.BigOverlay
        Path to the baseline `.big` archive file, an open `BigArchive`, or an open `BigOverlay`.
    target_archive : str | os.PathLike[str] | big.BigArchive | big.BigOverlay
        Path to the target `.big` archive file, an open `BigArchive`, or an open `BigOverlay`.
    output_file : str | os.PathLike[str]
        Destination path for the generated delta patch `.big` archive.
    filter_pattern : str | Sequence[str] | None, default=None
        Optional glob pattern or explicit sequence of virtual entry paths to evaluate and pack.
    progress_callback : Callable[[big.ProgressReport], bool | None] | None, default=None
        Optional callback invoked with `ProgressReport`; returning `False` cancels patch creation.

    Raises
    ------
    FileNotFoundError
        If either the base or target archive file or target output directory does not exist.
    ValueError
        If `output_file` aliases an input archive or resolves to an existing directory.
    lotm.big.BigFormatError
        If archive headers are malformed or the patch exceeds the 4 GiB (32-bit) format limit.
    lotm.big.BigSecurityError
        If either input archive exceeds the Zip-Bomb amplification ratio quota.
    lotm.big.BigCancelledError
        If patch generation is cancelled by `progress_callback` returning `False`.
    lotm.big.BigArchiveError
        If stream I/O fails or a handle is closed.

    Examples
    --------
    >>> create_patch("vanilla.big", "modded.big", "delta_patch.big")  # doctest: +SKIP
    """
    output_path = Path(output_file)

    with (
        _open_archive(base_archive, "Base") as base_arc,
        _open_archive(target_archive, "Target") as target_arc,
    ):
        if not output_path.parent.is_dir():
            raise FileNotFoundError(
                f"Target output directory '{output_path.parent}' does not exist."
            )

        resolved_filter = _resolve_diff_filter(base_arc, target_arc, filter_pattern)
        on_progress = _make_progress_callback(
            logger, "Packed patch entry", progress_callback
        )
        big.BigDiff.create_patch(
            base_arc,
            target_arc,
            output_path,
            filter_pattern=resolved_filter,
            progress_callback=on_progress,
        )
        logger.info(
            "Finished generating delta patch archive: %s", output_path.resolve()
        )


def create_patch_to_memory(
    base_archive: ArchiveSource,
    target_archive: ArchiveSource,
    filter_pattern: str | Sequence[str] | None = None,
    progress_callback: Callable[[big.ProgressReport], bool | None] | None = None,
) -> bytes:
    """
    Compare two EA BIG4 archives or overlays and pack only added and modified entries into an in-memory BIG4 buffer.

    Parameters
    ----------
    base_archive : str | os.PathLike[str] | big.BigArchive | big.BigOverlay
        Path to the baseline `.big` archive file, an open `BigArchive`, or an open `BigOverlay`.
    target_archive : str | os.PathLike[str] | big.BigArchive | big.BigOverlay
        Path to the target `.big` archive file, an open `BigArchive`, or an open `BigOverlay`.
    filter_pattern : str | Sequence[str] | None, default=None
        Optional glob pattern or explicit sequence of virtual entry paths to evaluate and pack.
    progress_callback : Callable[[big.ProgressReport], bool | None] | None, default=None
        Optional callback invoked with `ProgressReport`; returning `False` cancels patch creation.

    Returns
    -------
    bytes
        Serialized delta patch BIG4 archive buffer.

    Raises
    ------
    FileNotFoundError
        If either the base or target archive file does not exist.
    lotm.big.BigFormatError
        If archive headers are malformed or the patch exceeds the 4 GiB (32-bit) format limit.
    lotm.big.BigSecurityError
        If either input archive exceeds the Zip-Bomb amplification ratio quota.
    lotm.big.BigCancelledError
        If patch generation is cancelled by `progress_callback` returning `False`.
    lotm.big.BigArchiveError
        If stream I/O fails or a handle is closed.

    Examples
    --------
    >>> patch_bytes = create_patch_to_memory("vanilla.big", "modded.big")  # doctest: +SKIP
    """
    with (
        _open_archive(base_archive, "Base") as base_arc,
        _open_archive(target_archive, "Target") as target_arc,
    ):
        resolved_filter = _resolve_diff_filter(base_arc, target_arc, filter_pattern)
        on_progress = _make_progress_callback(
            logger, "Packed patch entry to memory", progress_callback
        )
        data = big.BigDiff.create_patch_to_memory(
            base_arc,
            target_arc,
            filter_pattern=resolved_filter,
            progress_callback=on_progress,
        )
        logger.info("Finished generating delta patch in memory (%d bytes)", len(data))
        return data
