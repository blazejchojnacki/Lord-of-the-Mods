"""
@file src/lotm/lua/refactor.py
@brief Byte-offset-accurate programmatic refactoring helpers for SAGE Lua scripts.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from collections.abc import Sequence

from lotm._core import lua as _lua

from .parser import DEFAULT_LUA_VERSION, LuaDialectInput


def rename_string_argument(
    source: str,
    function_names: str | Sequence[str],
    old_value: str,
    new_value: str,
    *,
    allow_ini_comments: bool = False,
    dialect: LuaDialectInput = DEFAULT_LUA_VERSION,
) -> str:
    """
    Replace matching string literal arguments in target function calls using exact byte offsets.

    Preserves quote delimiters (`"..."`, `'...'`, `[[...]]`), comments, and unrelated strings.

    Parameters
    ----------
    source : str
        Lua source text.
    function_names : str | Sequence[str]
        Single function name or sequence of target function names (e.g. `"CurDrawableShowSubObject"`).
    old_value : str
        Decoded string literal value to replace.
    new_value : str
        Replacement string value.
    allow_ini_comments : bool, default=False
        If True, treats `;` and `//` outside strings as SAGE INI line comments.
    dialect : LuaDialect | str, default="4.0"
        Target Lua version profile.

    Returns
    -------
    str
        Updated Lua source string.

    Examples
    --------
    >>> rename_string_argument('CurDrawableShowSubObject("AXE")', "CurDrawableShowSubObject", "AXE", "SWORD")
    'CurDrawableShowSubObject("SWORD")'
    """
    targets = (
        [function_names] if isinstance(function_names, str) else list(function_names)
    )
    return _lua.rename_string_argument(
        source,
        targets,
        old_value,
        new_value,
        allow_ini_comments,
        dialect,
    )


def rename_symbol(
    source: str,
    old_name: str,
    new_name: str,
    *,
    allow_ini_comments: bool = False,
    dialect: LuaDialectInput = DEFAULT_LUA_VERSION,
) -> str:
    """
    Rename standalone identifier tokens using exact lexer byte offsets.

    Never alters keywords, comments, string literals, `.field` / `:method` accesses, or
    table constructor field keys (`{ old_name = 1 }`).

    Parameters
    ----------
    source : str
        Lua source text.
    old_name : str
        Existing identifier name.
    new_name : str
        Replacement identifier name.
    allow_ini_comments : bool, default=False
        If True, treats `;` and `//` outside strings as SAGE INI line comments.
    dialect : LuaDialect | str, default="4.0"
        Target Lua version profile.

    Returns
    -------
    str
        Updated Lua source string.

    Examples
    --------
    >>> rename_symbol("local Prev = 1\\nreturn Prev\\n", "Prev", "PrevState")
    'local PrevState = 1\\nreturn PrevState\\n'
    """
    return _lua.rename_symbol(
        source,
        old_name,
        new_name,
        allow_ini_comments,
        dialect,
    )
