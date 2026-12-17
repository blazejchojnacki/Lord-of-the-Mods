"""
@file src/lotm/lua/parser.py
@brief High-level Python parsing API for SAGE .lua scripts and embedded BeginScript blocks.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
from collections.abc import Buffer
from typing import TypeAlias

from lotm._core import lua as _lua

SUPPORTED_EXTENSIONS: tuple[str, ...] = (".lua",)

DEFAULT_LUA_VERSION = _lua.DEFAULT_LUA_VERSION
LEVEL_INDENT = _lua.LEVEL_INDENT
MAX_LUA_DEPTH = _lua.MAX_LUA_DEPTH
MAX_LUA_SCRIPT_SIZE = _lua.MAX_LUA_SCRIPT_SIZE

EncodeResult = _lua.EncodeResult
EncodingError = _lua.EncodingError
LuaCallSite = _lua.LuaCallSite
LuaDialect = _lua.LuaDialect
LuaDialectInfo = _lua.LuaDialectInfo
LuaDialectInput: TypeAlias = _lua.LuaDialect | str
LuaDocument = _lua.LuaDocument
LuaError = _lua.LuaError
LuaFunctionInfo = _lua.LuaFunctionInfo
LuaIoError = _lua.LuaIoError
LuaLocalInfo = _lua.LuaLocalInfo
LuaParseError = _lua.LuaParseError
LuaParser = _lua.LuaParser
LuaScriptWarning = _lua.LuaScriptWarning
LuaSecurityError = _lua.LuaSecurityError
LuaStringArg = _lua.LuaStringArg
available_dialects = _lua.available_dialects
resolve_dialect = _lua.resolve_dialect


def parse_lua(
    file_path: str | os.PathLike[str],
    *,
    strict: bool = False,
    file_content: str | Buffer | None = None,
    allow_ini_comments: bool = False,
    dialect: LuaDialectInput = DEFAULT_LUA_VERSION,
    max_bytes: int | None = None,
) -> LuaDocument:
    """
    Parse a standalone SAGE `.lua` script file from disk, string, or zero-copy buffer.

    Parameters
    ----------
    file_path : str | os.PathLike[str]
        Path to the `.lua` file.
    strict : bool, default=False
        If True, raises `LuaParseError` on lexical, structural, or dialect-compatibility errors.
    file_content : str | Buffer | None, default=None
        Optional in-memory string or Python Buffer Protocol payload (`bytes`, `bytearray`, `memoryview`).
    allow_ini_comments : bool, default=False
        If True, treats `;` and `//` outside strings as SAGE INI line comments.
    dialect : LuaDialect | str, default="4.0"
        Target Lua version profile (defaults to EA BFME2 / RotWK Lua 4.0).
    max_bytes : int | None, default=None
        Optional upper bound in bytes (between ``0`` and ``MAX_LUA_SCRIPT_SIZE``) checked
        on the opened handle before memory-mapping or parsing.

    Returns
    -------
    LuaDocument
        Parsed structural Lua document retaining source text, encoding, symbols, calls, and diagnostics.

    Raises
    ------
    LuaParseError
        If the extension is not `.lua`, `dialect` is unknown, or strict parsing fails.
    LuaIoError
        If the source file cannot be opened or memory-mapped from disk.
    LuaSecurityError
        If input exceeds `max_bytes`, `MAX_LUA_SCRIPT_SIZE`, or `MAX_LUA_DEPTH`.
    ValueError
        If `max_bytes` is negative or exceeds `MAX_LUA_SCRIPT_SIZE`.

    Examples
    --------
    >>> doc = parse_lua("scripts.lua", file_content="function Hello(x)\\n    return x\\nend\\n")
    >>> [fn.name for fn in doc.functions]
    ['Hello']
    """
    if isinstance(file_content, Buffer):
        return _lua.parse_lua_buffer(
            os.fspath(file_path),
            file_content,
            strict,
            allow_ini_comments,
            dialect,
            max_bytes=max_bytes,
        )
    return LuaParser.parse_file(
        os.fspath(file_path),
        strict,
        file_content,
        allow_ini_comments,
        dialect,
        max_bytes=max_bytes,
    )


def parse_lua_script(
    source: str,
    *,
    source_name: str = "<script>",
    strict: bool = False,
    allow_ini_comments: bool = True,
    dialect: LuaDialectInput = DEFAULT_LUA_VERSION,
) -> LuaDocument:
    """
    Parse an inline Lua script snippet (such as an INI `BeginScript` body).

    Parameters
    ----------
    source : str
        Inline Lua source text.
    source_name : str, default="<script>"
        Logical source label used in error messages.
    strict : bool, default=False
        If True, raises `LuaParseError` on lexical, structural, or dialect-compatibility errors.
    allow_ini_comments : bool, default=True
        If True, treats `;` and `//` outside strings as SAGE INI line comments.
    dialect : LuaDialect | str, default="4.0"
        Target Lua version profile.

    Returns
    -------
    LuaDocument
        Parsed structural Lua document.

    Examples
    --------
    >>> doc = parse_lua_script('CurDrawableShowSubObject("AXE")')
    >>> doc.calls[0].callee
    'CurDrawableShowSubObject'
    """
    return LuaParser.parse_string(
        source,
        source_name,
        strict,
        allow_ini_comments,
        dialect,
    )
