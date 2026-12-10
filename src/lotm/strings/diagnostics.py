"""
@file src/lotm/strings/diagnostics.py
@brief Structural scanning and AST inspection utilities for SAGE .str localization files.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
from collections.abc import Buffer
from dataclasses import dataclass, field
from pathlib import Path

from lotm._core import strings as _strings

from .parser import SUPPORTED_EXTENSIONS, parse_str

StrEntry = _strings.StrEntry
StrError = _strings.StrError
StrIoError = _strings.StrIoError


@dataclass(frozen=True)
class StrInspectionReport:
    """
    Structured summary of a parsed SAGE `.str` localization document.

    Attributes
    ----------
    file_path : Path
        Path to the inspected localization document.
    entry_count : int
        Total number of `StrEntry` blocks defined in the document.
    total_top_level_items : int
        Total number of top-level nodes (`StrEntry`, `CommentNode`, `StatementNode`).
    category_counts : dict[str, int]
        Frequency map of `StrEntry` categories.
    errors : list[str]
        List of structural or header diagnostics recorded during parsing.

    Examples
    --------
    >>> report = inspect_str("lotr.str", file_content='OBJECT:Sword\\n"Sword"\\nEnd\\n')
    >>> report.entry_count
    1
    >>> report.category_counts["OBJECT"]
    1
    """

    file_path: Path
    entry_count: int
    total_top_level_items: int
    category_counts: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


def _discover_str_targets(
    target_path: str | os.PathLike[str],
    *,
    recursive: bool = True,
) -> list[Path]:
    """Resolve a single file or discover `.str` files under a directory."""
    target = Path(target_path)
    if not target.exists():
        raise StrIoError(f"Target path does not exist: {target}")

    if target.is_file():
        return [target]

    iterator = target.rglob("*") if recursive else target.glob("*")
    return sorted(
        p for p in iterator if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
    )


def _scan_single_str(file_path: Path, *, strict: bool = False) -> list[str]:
    """Parse a single `.str` file and return structural or fatal error strings."""
    if strict:
        doc = parse_str(file_path, strict=True)
        return list(doc.errors)

    try:
        doc = parse_str(file_path, strict=False)
        return list(doc.errors)
    except StrError as exc:
        return [f"Fatal error while processing {file_path}: {exc}"]


def scan_str(
    target_path: str | os.PathLike[str],
    *,
    recursive: bool = True,
    strict: bool = False,
) -> dict[Path, list[str]]:
    """
    Scan a `.str` file or directory tree for structural localization errors.

    Parameters
    ----------
    target_path : str | os.PathLike[str]
        File path or root directory to scan for `.str` files.
    recursive : bool, default=True
        Whether to recurse into subdirectories when `target_path` is a directory.
    strict : bool, default=False
        If True, raises `StrParseError` on the first file containing structural errors.

    Returns
    -------
    dict[Path, list[str]]
        Mapping of scanned file paths to their list of diagnostic strings (empty if clean).

    Raises
    ------
    StrIoError
        If `target_path` does not exist or cannot be read in strict mode.
    StrParseError
        If `strict` is True and a scanned file contains structural errors.

    Examples
    --------
    >>> results = scan_str("lang")  # doctest: +SKIP
    """
    candidates = _discover_str_targets(target_path, recursive=recursive)
    return {
        file_path: _scan_single_str(file_path, strict=strict)
        for file_path in candidates
    }


def inspect_str(
    file_path: str | os.PathLike[str],
    *,
    strict: bool = False,
    file_content: str | Buffer | None = None,
) -> StrInspectionReport:
    """
    Inspect a SAGE `.str` localization file and return a structural summary report.

    Parameters
    ----------
    file_path : str | os.PathLike[str]
        Path to the `.str` file.
    strict : bool, default=False
        If True, raises `StrParseError` if structural errors are present.
    file_content : str | Buffer | None, default=None
        Optional in-memory string or binary buffer protocol object.

    Returns
    -------
    StrInspectionReport
        Structural breakdown of entry counts, categories, and diagnostics.

    Raises
    ------
    StrParseError
        If the extension is invalid or strict mode encounters syntax errors.
    StrIoError
        If `file_content` is `None` and the file cannot be opened from disk.
    StrSecurityError
        If file size or 32-bit SAGE buffer bounds are exceeded.

    Examples
    --------
    >>> report = inspect_str("lotr.str", file_content='GUI:Start\\n"Start"\\nEnd\\n')
    >>> report.category_counts["GUI"]
    1
    """
    path_obj = Path(file_path)
    doc = parse_str(path_obj, strict=strict, file_content=file_content)

    category_counts: dict[str, int] = {}
    entry_count = 0
    for item in doc.entries:
        if isinstance(item, StrEntry):
            entry_count += 1
            key = item.category or "<Uncategorized>"
            category_counts[key] = category_counts.get(key, 0) + 1

    return StrInspectionReport(
        file_path=path_obj,
        entry_count=entry_count,
        total_top_level_items=len(doc.entries),
        category_counts=category_counts,
        errors=list(doc.errors),
    )
