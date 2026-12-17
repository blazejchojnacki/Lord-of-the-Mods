"""
@file src/lotm/ini/parser.py
@brief High-level Python entry points for parsing SAGE .ini and .inc configuration files.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
from collections.abc import Buffer
from typing import TypeAlias

from lotm._core import ini as _ini

Arity = _ini.Arity
ChildDelimiterSpec = _ini.ChildDelimiterSpec
DelimiterGroup = _ini.DelimiterGroup
CommentNode = _ini.CommentNode
StatementNode = _ini.StatementNode
IncludeNode = _ini.IncludeNode
DefineNode = _ini.DefineNode
ScriptNode = _ini.ScriptNode
ConstructLevel = _ini.ConstructLevel
ConstructFile = _ini.ConstructFile
IniError = _ini.IniError
IniParseError = _ini.IniParseError
IniIoError = _ini.IniIoError
IniSecurityError = _ini.IniSecurityError
IniAmbiguousMatchError = _ini.IniAmbiguousMatchError

AstNode: TypeAlias = (
    CommentNode | StatementNode | IncludeNode | DefineNode | ScriptNode | ConstructLevel
)

SUPPORTED_EXTENSIONS = (".ini", ".inc")


def recognize_structure(
    file_path: str | os.PathLike[str],
    file_content: str | Buffer | None = None,
) -> tuple[DelimiterGroup | None, int]:
    """
    Recognize the delimiter group and starting nesting depth of a SAGE .ini or .inc file.

    Parameters
    ----------
    file_path : str | os.PathLike[str]
        Path to the configuration file (used for extension recognition and disk reading
        when `file_content` is `None`).
    file_content : str | Buffer | None, default=None
        Optional in-memory string or binary buffer protocol object (`bytes`, `bytearray`,
        `memoryview`). Reads from disk when `None`.

    Returns
    -------
    tuple[DelimiterGroup | None, int]
        A tuple of `(group, start_level)` where `group` is the recognized `DelimiterGroup`
        (or `None` if no schema matched) and `start_level` is the detected starting depth.

    Raises
    ------
    IniIoError
        If `file_content` is `None` and the file cannot be opened or mapped from disk.
    IniSecurityError
        If the input exceeds `MAX_INI_FILE_SIZE`.

    Examples
    --------
    >>> group, start_lvl = recognize_structure("Weapon.ini", b"Weapon Sword\\nEnd\\n")
    >>> start_lvl
    0
    >>> group is not None and "Weapon" in group[0]
    True
    """
    if isinstance(file_content, Buffer):
        return _ini.recognize_structure_buffer(os.fspath(file_path), file_content)
    return _ini.recognize_structure(os.fspath(file_path), file_content)


def parse_ini(
    file_path: str | os.PathLike[str],
    *,
    strict: bool = False,
    file_content: str | Buffer | None = None,
    max_bytes: int | None = None,
) -> ConstructFile:
    """
    Parse a SAGE .ini or .inc configuration file into a ConstructFile AST.

    Parameters
    ----------
    file_path : str | os.PathLike[str]
        Path to the configuration file (used for extension dispatch and diagnostics).
    strict : bool, default=False
        If True, raises IniParseError immediately on unclosed blocks or negative levels.
    file_content : str | Buffer | None, default=None
        Optional in-memory string or binary buffer protocol object (e.g. bytes, memoryview).
        Reads from disk when None.
    max_bytes : int | None, default=None
        Optional upper bound in bytes (between ``0`` and ``MAX_INI_FILE_SIZE``) checked
        on the opened handle before memory-mapping or parsing.

    Returns
    -------
    ConstructFile
        Parsed root configuration AST.

    Raises
    ------
    IniParseError
        If the file path extension is invalid or strict mode detects structural mismatches.
    IniIoError
        If `file_content` is `None` and the file cannot be opened or mapped from disk.
    IniSecurityError
        If SAGE engine depth, file-size, or buffer bounds are exceeded.
    ValueError
        If `max_bytes` is negative or exceeds `MAX_INI_FILE_SIZE`.

    Examples
    --------
    >>> doc = parse_ini("Weapon.ini", file_content="Weapon Sword\\n  Damage = 10\\nEnd\\n")
    >>> len(doc)
    1
    """
    return ConstructFile(
        os.fspath(file_path), strict, file_content, max_bytes=max_bytes
    )
