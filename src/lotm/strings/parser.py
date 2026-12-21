"""
@file src/lotm/strings/parser.py
@brief High-level Python entry points for parsing SAGE .str localization files.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
from collections.abc import Buffer
from typing import TypeAlias

from lotm._core import strings as _strings

CommentNode = _strings.CommentNode
StatementNode = _strings.StatementNode
StrDiagnostic = _strings.StrDiagnostic
StrEntry = _strings.StrEntry
StrDocument = _strings.StrDocument
StrFormatOptions = _strings.StrFormatOptions
StrParser = _strings.StrParser
StrError = _strings.StrError
StrParseError = _strings.StrParseError
StrIoError = _strings.StrIoError
StrSecurityError = _strings.StrSecurityError
StrAmbiguousMatchError = _strings.StrAmbiguousMatchError

StrChildNode: TypeAlias = CommentNode | StatementNode
StrDocEntry: TypeAlias = StrEntry | CommentNode | StatementNode

SUPPORTED_EXTENSIONS = (".str",)


def parse_str(
    file_path: str | os.PathLike[str],
    *,
    strict: bool = False,
    file_content: str | Buffer | None = None,
    max_bytes: int | None = None,
) -> StrDocument:
    """
    Parse a SAGE `.str` localization file into a dedicated `StrDocument` AST.

    Parameters
    ----------
    file_path : str | os.PathLike[str]
        Path to the `.str` localization file.
    strict : bool, default=False
        If True, raises `StrParseError` on unclosed entries, missing identifiers,
        or orphaned statements.
    file_content : str | Buffer | None, default=None
        Optional in-memory string or binary buffer protocol object (`bytes`, `bytearray`,
        `memoryview`). Reads via Win32 memory mapping from disk when `None`.
    max_bytes : int | None, default=None
        Optional upper bound in bytes (between ``0`` and ``MAX_STR_FILE_SIZE``) checked
        on the opened handle before memory-mapping or parsing.

    Returns
    -------
    StrDocument
        Parsed localization document.

    Raises
    ------
    StrParseError
        If the extension is not `.str` or strict mode encounters syntax/nesting errors.
    StrIoError
        If `file_content` is `None` and the file cannot be opened or mapped from disk.
    StrSecurityError
        If the file exceeds `max_bytes`, `MAX_STR_FILE_SIZE`, or legacy 32-bit SAGE buffer limits.
    ValueError
        If `max_bytes` is negative or exceeds `MAX_STR_FILE_SIZE`.

    Examples
    --------
    >>> doc = parse_str("lotr.str", file_content='OBJECT:Unit\\n"Soldier"\\nEnd\\n')
    >>> len(doc.entries)
    1
    """
    if isinstance(file_content, Buffer):
        return _strings.parse_str_buffer(
            os.fspath(file_path), strict, file_content, max_bytes=max_bytes
        )
    return StrParser.parse_file(
        os.fspath(file_path), strict, file_content, max_bytes=max_bytes
    )
