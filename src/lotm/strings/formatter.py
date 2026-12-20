"""
@file src/lotm/strings/formatter.py
@brief Formatting, format diff checking, and atomic serialization utilities for SAGE .str files.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import difflib
import os
from collections.abc import Buffer
from pathlib import Path

from lotm._core import strings as _strings
from lotm._io import decode_raw_bytes, write_atomic_text

from .parser import parse_str

StrFormatOptions = _strings.StrFormatOptions


def _merge_format_options(
    options: StrFormatOptions | None,
    *,
    normalize_end_tokens: bool = False,
    normalize_header_spacing: bool = False,
    normalize_comments: bool = False,
    coalesce_blank_lines: bool = False,
) -> StrFormatOptions:
    """OR-merge keyword formatting toggles onto an optional `StrFormatOptions` instance."""
    return StrFormatOptions(
        indent=options.indent if options is not None else _strings.LEVEL_INDENT,
        normalize_end_tokens=bool(
            options.normalize_end_tokens if options is not None else False
        )
        or normalize_end_tokens,
        normalize_header_spacing=bool(
            options.normalize_header_spacing if options is not None else False
        )
        or normalize_header_spacing,
        normalize_comments=bool(
            options.normalize_comments if options is not None else False
        )
        or normalize_comments,
        coalesce_blank_lines=bool(
            options.coalesce_blank_lines if options is not None else False
        )
        or coalesce_blank_lines,
        preserve_trailing_newline=bool(
            options.preserve_trailing_newline if options is not None else False
        ),
    )


def _load_original_text(
    file_path: str | os.PathLike[str],
    file_content: str | Buffer | None,
) -> str:
    """Load normalized original text for unified diff comparison."""
    if file_content is None:
        return decode_raw_bytes(Path(file_path).read_bytes())
    if isinstance(file_content, Buffer):
        return decode_raw_bytes(bytes(file_content))
    text = file_content.removeprefix("\ufeff")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def format_str(
    file_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str] | None = None,
    *,
    strict: bool = False,
    file_content: str | Buffer | None = None,
    options: StrFormatOptions | None = None,
    encoding: str | None = None,
    normalize_end_tokens: bool = False,
    normalize_header_spacing: bool = False,
    normalize_comments: bool = False,
    coalesce_blank_lines: bool = False,
) -> str:
    """
    Parse and format a SAGE `.str` localization file with configurable serialization rules.

    Parameters
    ----------
    file_path : str | os.PathLike[str]
        Source `.str` file path.
    output_path : str | os.PathLike[str] | None, default=None
        Optional destination path to write the formatted text atomically.
    strict : bool, default=False
        If True, raises `StrParseError` if structural errors are encountered.
    file_content : str | Buffer | None, default=None
        Optional in-memory string or binary buffer protocol object.
    options : StrFormatOptions | None, default=None
        Optional pre-configured `StrFormatOptions` instance. Individual boolean keyword
        toggles are OR-merged onto `options` when supplied.
    encoding : str | None, default=None
        Target encoding when writing `output_path`. Defaults to preserving the detected
        `source_encoding` of the parsed document, falling back to UTF-8 with a warning if
        characters cannot be encoded in the original legacy codec.
    normalize_end_tokens : bool, default=False
        If True, normalizes entry closing keywords (`END`, `end`) to canonical `"End"`.
    normalize_header_spacing : bool, default=False
        If True, collapses extra whitespace in entry category and identifier headers.
    normalize_comments : bool, default=False
        If True, normalizes comment prefixes (`//` or `;`) to canonical `; `.
    coalesce_blank_lines : bool, default=False
        If True, collapses runs of multiple consecutive blank lines into a single blank line.

    Returns
    -------
    str
        Formatted localization text.

    Raises
    ------
    StrParseError
        If the extension is invalid or strict mode detects structural errors.
    StrIoError
        If reading the source file from disk fails.
    StrSecurityError
        If file size or 32-bit SAGE buffer limits are exceeded.
    OSError
        If writing or atomically replacing `output_path` fails.

    Examples
    --------
    >>> text = format_str("lotr.str", file_content='OBJECT:Unit\\n"Soldier"\\nEND\\n', normalize_end_tokens=True)
    >>> text.endswith("End\\n\\n")
    True
    """
    doc = parse_str(file_path, strict=strict, file_content=file_content)
    effective_opts = _merge_format_options(
        options,
        normalize_end_tokens=normalize_end_tokens,
        normalize_header_spacing=normalize_header_spacing,
        normalize_comments=normalize_comments,
        coalesce_blank_lines=coalesce_blank_lines,
    )
    formatted = doc.print(effective_opts)

    if output_path is not None:
        target_encoding = encoding if encoding is not None else doc.source_encoding
        write_atomic_text(
            output_path,
            formatted,
            encoding=target_encoding,
            line_ending=doc.source_line_ending,
        )
    return formatted


def check_str_format(
    file_path: str | os.PathLike[str],
    *,
    strict: bool = False,
    file_content: str | Buffer | None = None,
    options: StrFormatOptions | None = None,
    normalize_end_tokens: bool = False,
    normalize_header_spacing: bool = False,
    normalize_comments: bool = False,
    coalesce_blank_lines: bool = False,
) -> tuple[bool, str]:
    """
    Check whether a `.str` file already matches formatted output and return a unified diff.

    Parameters
    ----------
    file_path : str | os.PathLike[str]
        Source `.str` file path.
    strict : bool, default=False
        If True, raises `StrParseError` on structural errors.
    file_content : str | Buffer | None, default=None
        Optional in-memory string or binary buffer protocol object.
    options : StrFormatOptions | None, default=None
        Optional `StrFormatOptions` base configuration.
    normalize_end_tokens : bool, default=False
        Normalize closing tokens to `"End"`.
    normalize_header_spacing : bool, default=False
        Collapse redundant header whitespace.
    normalize_comments : bool, default=False
        Normalize comment prefixes to `; `.
    coalesce_blank_lines : bool, default=False
        Collapse runs of blank lines.

    Returns
    -------
    tuple[bool, str]
        `(is_formatted, unified_diff)` where `is_formatted` is `True` when no changes are
        needed and `unified_diff` is empty when formatted.

    Examples
    --------
    >>> ok, diff = check_str_format("lotr.str", file_content='OBJECT:Unit\\n    "Soldier"\\nEnd\\n\\n')
    >>> ok
    True
    >>> diff
    ''
    """
    formatted = format_str(
        file_path,
        strict=strict,
        file_content=file_content,
        options=options,
        normalize_end_tokens=normalize_end_tokens,
        normalize_header_spacing=normalize_header_spacing,
        normalize_comments=normalize_comments,
        coalesce_blank_lines=coalesce_blank_lines,
    )
    original = _load_original_text(file_path, file_content)
    if original == formatted:
        return True, ""

    label = os.fspath(file_path)
    diff_lines = difflib.unified_diff(
        original.splitlines(keepends=True),
        formatted.splitlines(keepends=True),
        fromfile=f"{label} (original)",
        tofile=f"{label} (formatted)",
    )
    return False, "".join(diff_lines)
