"""
@file src/lotm/big/unpacker.py
@brief Unpack files from .BIG archives and scan destination overwrite collisions (Library API)

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TypeAlias

from lotm._core import big

from ._paths import _normalize_entry_path, _prepare_filter_pattern
from .packer import _make_progress_callback

logger = logging.getLogger("lotm.big.unpacker")

ArchiveSource: TypeAlias = str | os.PathLike[str] | big.BigArchive | big.BigOverlay


def _resolve_single_source_filter(
    source: big.BigArchive | big.BigOverlay,
    filter_pattern: str | Sequence[str] | None,
) -> str | list[str]:
    """Resolve a glob or exact entry sequence against an open archive or overlay."""
    if filter_pattern is None or isinstance(filter_pattern, str):
        return filter_pattern or ""
    available_by_key = {
        _normalize_entry_path(e.name): e.name for e in source.get_entries()
    }
    return _prepare_filter_pattern(filter_pattern, available_by_key, stacklevel=4)


def find_overwrites(
    big_archive: ArchiveSource,
    output_dir: str | os.PathLike[str],
    filter_pattern: str | Sequence[str] | None = None,
) -> list[big.BigOverwriteEntry]:
    """
    Scan a destination directory for existing files or directories that would be overwritten by extraction.

    Parameters
    ----------
    big_archive : str | os.PathLike[str] | big.BigArchive | big.BigOverlay
        Path to the source `.big` archive file, an open `BigArchive`, or an open `BigOverlay`.
    output_dir : str | os.PathLike[str]
        Destination directory to inspect for existing collisions. Returns an empty list
        if `output_dir` does not yet exist.
    filter_pattern : str | Sequence[str] | None, default=None
        Optional glob pattern (e.g., `'data/ini/*.ini'`) or explicit sequence of virtual
        entry paths (matched case-insensitively with normalized slashes; missing entries
        emit a `UserWarning` and are skipped).

    Returns
    -------
    list[big.BigOverwriteEntry]
        Collision records detailing each incoming entry, canonical target path, existing
        size in bytes, and whether the target is an existing directory.

    Raises
    ------
    FileNotFoundError
        If `big_archive` is a filesystem path that does not exist.
    ValueError
        If `output_dir` already exists and is not a directory.
    lotm.big.BigFormatError
        If the archive header or index table is malformed.
    lotm.big.BigSecurityError
        If any matching entry fails Zip-Slip, symlink, Win32 prefix, or NTFS validation.
    lotm.big.BigArchiveError
        If an open `BigArchive` or `BigOverlay` handle is closed or cannot be read.

    Examples
    --------
    >>> collisions = find_overwrites("my_mod.big", "extracted_files", filter_pattern="*.ini")  # doctest: +SKIP
    """
    dest_path = Path(output_dir)

    if isinstance(big_archive, big.BigOverlay):
        resolved_filter = _resolve_single_source_filter(big_archive, filter_pattern)
        overwrites = big_archive.find_overwrites(
            dest_path, filter_pattern=resolved_filter
        )
        logger.info(
            "Scanned BigOverlay (%d archives) for overwrites in %s: %d collision(s)",
            len(big_archive.mounted_archives),
            dest_path.resolve(),
            len(overwrites),
        )
        return overwrites

    if isinstance(big_archive, big.BigArchive):
        resolved_filter = _resolve_single_source_filter(big_archive, filter_pattern)
        overwrites = big_archive.find_overwrites(
            dest_path, filter_pattern=resolved_filter
        )
        logger.info(
            "Scanned %s for overwrites in %s: %d collision(s)",
            big_archive.file_path.name,
            dest_path.resolve(),
            len(overwrites),
        )
        return overwrites

    archive_path = Path(big_archive)
    if not archive_path.is_file():
        raise FileNotFoundError(f"Archive not found: {archive_path}")

    with big.BigArchive(archive_path) as archive:
        resolved_filter = _resolve_single_source_filter(archive, filter_pattern)
        overwrites = archive.find_overwrites(dest_path, filter_pattern=resolved_filter)
        logger.info(
            "Scanned %s for overwrites in %s: %d collision(s)",
            archive_path.name,
            dest_path.resolve(),
            len(overwrites),
        )
        return overwrites


def unpack(
    big_path: str | os.PathLike[str],
    output_dir: str | os.PathLike[str],
    filter_pattern: str | Sequence[str] | None = None,
    progress_callback: Callable[[big.ProgressReport], bool | None] | None = None,
    create_directories: bool = True,
    safe_mode: bool = False,
) -> list[big.BigEntry]:
    """
    Unpack an EA BIG4 archive into a target directory.

    Parameters
    ----------
    big_path : str | os.PathLike[str]
        Path to the source `.big` archive file.
    output_dir : str | os.PathLike[str]
        Destination directory where files will be extracted.
    filter_pattern : str | Sequence[str] | None, default=None
        Optional glob pattern (e.g., `'data/ini/*.ini'`) or explicit sequence of virtual
        entry paths (matched case-insensitively with normalized slashes; missing entries
        emit a `UserWarning` and are skipped).
    progress_callback : Callable[[big.ProgressReport], bool | None] | None, default=None
        Optional callback invoked with `ProgressReport`; returning `False` cancels extraction.
    create_directories : bool, default=True
        If `True`, automatically creates `output_dir` if it does not exist. If `False`,
        raises `FileNotFoundError` when `output_dir` is missing.
    safe_mode : bool, default=False
        If `True`, stages all extracted files inside a hidden same-volume temporary directory
        and commits them transactionally with backup-and-rollback on cancellation or I/O errors.

    Returns
    -------
    list[big.BigEntry]
        Metadata records describing the extracted files.

    Raises
    ------
    FileNotFoundError
        If the archive file does not exist, or if `create_directories` is `False` and
        `output_dir` does not exist.
    ValueError
        If `output_dir` already exists and is not a directory.
    lotm.big.BigFormatError
        If the archive header is malformed or entry offsets exceed physical file bounds.
    lotm.big.BigSecurityError
        If Zip-Slip path traversal, reserved Windows device names, Alternate Data Streams,
        symlinks, reserved staging prefixes, or Zip-Bomb amplification limits are triggered.
    lotm.big.BigCancelledError
        If extraction is cancelled by `progress_callback` returning `False`.
    lotm.big.BigArchiveError
        If stream I/O or transactional commit fails.

    Examples
    --------
    >>> entries = unpack("my_mod.big", "extracted_files", filter_pattern="*.ini", safe_mode=True)  # doctest: +SKIP
    """
    archive_path = Path(big_path)
    dest_path = Path(output_dir)

    if not archive_path.is_file():
        raise FileNotFoundError(f"Archive not found: {archive_path}")
    if not create_directories and not dest_path.exists():
        raise FileNotFoundError(
            f"Target output directory '{dest_path}' does not exist."
        )

    with big.BigArchive(archive_path) as archive:
        resolved_filter = _resolve_single_source_filter(archive, filter_pattern)
        # Inspect parsed entries via bindings
        entries = archive.get_entries(resolved_filter)
        logger.info("Loaded %d entries from %s", len(entries), archive_path.name)

        on_progress = _make_progress_callback(logger, "Extracted", progress_callback)

        # Extract all indexed files to the destination folder
        archive.extract_all(
            dest_path,
            progress_callback=on_progress,
            filter_pattern=resolved_filter,
            create_directories=create_directories,
            safe_mode=safe_mode,
        )

    logger.info("Finished extracting into: %s", dest_path.resolve())

    return entries
