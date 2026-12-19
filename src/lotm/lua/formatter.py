"""
@file src/lotm/lua/formatter.py
@brief Formatting, diff checking, atomic writing, and minification utilities for SAGE Lua scripts.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import difflib
import os
import warnings
from collections.abc import Buffer
from pathlib import Path

from lotm._core import lua as _lua
from lotm._io import decode_raw_bytes, write_atomic_text

from .parser import DEFAULT_LUA_VERSION, LuaDialectInput, parse_lua

LuaFormatOptions = _lua.LuaFormatOptions
LuaFormatResult = _lua.LuaFormatResult
LuaParseError = _lua.LuaParseError
LuaScriptWarning = _lua.LuaScriptWarning


def _merge_format_options(
    options: LuaFormatOptions | None,
    *,
    indent: str | None = None,
    expand_single_line_blocks: bool | None = None,
    normalize_operator_spacing: bool | None = None,
    normalize_comments: bool | None = None,
    coalesce_blank_lines: bool | None = None,
    allow_ini_comments: bool | None = None,
    dialect: LuaDialectInput | None = None,
) -> LuaFormatOptions:
    """Merge explicit keyword overrides onto an optional base `LuaFormatOptions` instance."""
    base = options if options is not None else LuaFormatOptions()
    return LuaFormatOptions(
        indent=indent if indent is not None else base.indent,
        expand_single_line_blocks=(
            expand_single_line_blocks
            if expand_single_line_blocks is not None
            else base.expand_single_line_blocks
        ),
        normalize_operator_spacing=(
            normalize_operator_spacing
            if normalize_operator_spacing is not None
            else base.normalize_operator_spacing
        ),
        normalize_comments=(
            normalize_comments
            if normalize_comments is not None
            else base.normalize_comments
        ),
        coalesce_blank_lines=(
            coalesce_blank_lines
            if coalesce_blank_lines is not None
            else base.coalesce_blank_lines
        ),
        allow_ini_comments=(
            allow_ini_comments
            if allow_ini_comments is not None
            else base.allow_ini_comments
        ),
        dialect=dialect if dialect is not None else base.dialect,
    )


def _load_original_text(
    file_path: str | os.PathLike[str],
    file_content: str | Buffer | None,
) -> str:
    """Load normalised original text for unified diff comparison."""
    if file_content is None:
        return decode_raw_bytes(Path(file_path).read_bytes())
    if isinstance(file_content, Buffer):
        return decode_raw_bytes(bytes(file_content))
    text = file_content.removeprefix("\ufeff")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def format_lua_text(
    source: str,
    *,
    options: LuaFormatOptions | None = None,
    base_indent_level: int = 0,
) -> LuaFormatResult:
    """
    Format an in-memory Lua source string deterministically and return the full `LuaFormatResult`.

    Parameters
    ----------
    source : str
        UTF-8 Lua source code.
    options : LuaFormatOptions | None, default=None
        Optional formatting rules.
    base_indent_level : int, default=0
        Number of base indentation levels prepended to every non-empty line.

    Returns
    -------
    LuaFormatResult
        Result containing `formatted_text`, `diagnostics`, and `had_errors`.

    Examples
    --------
    >>> res = format_lua_text("if x==1 then y() end")
    >>> res.had_errors
    False
    >>> res.formatted_text
    'if x == 1 then\\n    y()\\nend\\n'
    """
    return _lua.format_lua(source, options, base_indent_level)


def format_lua(
    file_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str] | None = None,
    *,
    strict: bool = False,
    file_content: str | Buffer | None = None,
    options: LuaFormatOptions | None = None,
    encoding: str | None = None,
    indent: str | None = None,
    expand_single_line_blocks: bool | None = None,
    normalize_operator_spacing: bool | None = None,
    normalize_comments: bool | None = None,
    coalesce_blank_lines: bool | None = None,
    allow_ini_comments: bool | None = None,
    dialect: LuaDialectInput | None = None,
    base_indent_level: int = 0,
) -> str:
    """
    Parse and format a SAGE `.lua` script file with configurable normalisation rules.

    Preserves the detected `source_encoding` when writing `output_path` atomically unless
    `encoding` is supplied. On syntax or dialect errors in non-strict mode, emits
    `LuaScriptWarning` and falls back non-destructively to raw lines.

    Parameters
    ----------
    file_path : str | os.PathLike[str]
        Source `.lua` file path.
    output_path : str | os.PathLike[str] | None, default=None
        Optional destination path to write formatted output atomically.
    strict : bool, default=False
        If True, raises `LuaParseError` on lexical, structural, or dialect-compatibility errors.
    file_content : str | Buffer | None, default=None
        Optional in-memory string or zero-copy Buffer Protocol payload.
    options : LuaFormatOptions | None, default=None
        Optional base `LuaFormatOptions`. Explicit keyword toggles override fields on `options`.
    encoding : str | None, default=None
        Target encoding when writing `output_path` (defaults to `doc.source_encoding`).
    indent : str | None, default=None
        Override indentation unit per nesting level.
    expand_single_line_blocks : bool | None, default=None
        Override single-line control block expansion.
    normalize_operator_spacing : bool | None, default=None
        Override binary operator and punctuation spacing normalisation.
    normalize_comments : bool | None, default=None
        Override comment marker spacing normalisation.
    coalesce_blank_lines : bool | None, default=None
        Override consecutive blank-line collapsing.
    allow_ini_comments : bool | None, default=None
        Override SAGE INI `;` and `//` comment recognition.
    dialect : LuaDialect | str | None, default=None
        Override target Lua dialect version (defaults to `"4.0"`).
    base_indent_level : int, default=0
        Base indentation level prepended to every non-empty line.

    Returns
    -------
    str
        Formatted Lua text (or non-destructive raw fallback on error in non-strict mode).

    Examples
    --------
    >>> format_lua("lib.lua", file_content="if a==1 then b() end\\n")
    'if a == 1 then\\n    b()\\nend\\n'
    """
    effective_opts = _merge_format_options(
        options,
        indent=indent,
        expand_single_line_blocks=expand_single_line_blocks,
        normalize_operator_spacing=normalize_operator_spacing,
        normalize_comments=normalize_comments,
        coalesce_blank_lines=coalesce_blank_lines,
        allow_ini_comments=allow_ini_comments,
        dialect=dialect,
    )
    doc = parse_lua(
        file_path,
        strict=strict,
        file_content=file_content,
        allow_ini_comments=effective_opts.allow_ini_comments,
        dialect=effective_opts.dialect,
    )
    result = _lua.format_lua(doc.source, effective_opts, base_indent_level)
    if result.had_errors:
        label = os.fspath(file_path)
        for diag in result.diagnostics:
            if diag.severity == "error":
                warnings.warn(
                    f"{label}:{diag.line}:{diag.column}: [{diag.code}] {diag.message}",
                    LuaScriptWarning,
                    stacklevel=2,
                )

    if output_path is not None:
        target_encoding = encoding if encoding is not None else doc.source_encoding
        write_atomic_text(
            output_path,
            result.formatted_text,
            encoding=target_encoding,
            line_ending=doc.source_line_ending,
        )
    return result.formatted_text


def check_lua_format(
    file_path: str | os.PathLike[str],
    *,
    strict: bool = False,
    file_content: str | Buffer | None = None,
    options: LuaFormatOptions | None = None,
    indent: str | None = None,
    expand_single_line_blocks: bool | None = None,
    normalize_operator_spacing: bool | None = None,
    normalize_comments: bool | None = None,
    coalesce_blank_lines: bool | None = None,
    allow_ini_comments: bool | None = None,
    dialect: LuaDialectInput | None = None,
) -> tuple[bool, str]:
    """
    Check whether a `.lua` file already matches formatted output and return a unified diff.

    Parameters
    ----------
    file_path : str | os.PathLike[str]
        Source `.lua` file path.
    strict : bool, default=False
        If True, raises `LuaParseError` on syntax or compatibility errors.
    file_content : str | Buffer | None, default=None
        Optional in-memory string or Buffer Protocol payload.
    options : LuaFormatOptions | None, default=None
        Optional base `LuaFormatOptions`.

    Returns
    -------
    tuple[bool, str]
        `(is_formatted, unified_diff)` where `is_formatted` is True when clean.

    Examples
    --------
    >>> ok, diff = check_lua_format("lib.lua", file_content="local x = 1\\n")
    >>> ok
    True
    >>> diff
    ''
    """
    formatted = format_lua(
        file_path,
        strict=strict,
        file_content=file_content,
        options=options,
        indent=indent,
        expand_single_line_blocks=expand_single_line_blocks,
        normalize_operator_spacing=normalize_operator_spacing,
        normalize_comments=normalize_comments,
        coalesce_blank_lines=coalesce_blank_lines,
        allow_ini_comments=allow_ini_comments,
        dialect=dialect,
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


def minify_lua(
    source: str,
    *,
    allow_ini_comments: bool = False,
    dialect: LuaDialectInput = DEFAULT_LUA_VERSION,
) -> str:
    """
    Strip comments and non-semantic whitespace from Lua source for compact release packing.

    Parameters
    ----------
    source : str
        Valid Lua source string.
    allow_ini_comments : bool, default=False
        If True, treats `;` and `//` as SAGE INI comments and avoids `;` separators.
    dialect : LuaDialect | str, default="4.0"
        Target Lua dialect version.

    Returns
    -------
    str
        Minified Lua source string.

    Raises
    ------
    LuaParseError
        If `source` contains lexical, structural, or dialect-compatibility errors.
    LuaSecurityError
        If `source` exceeds `MAX_LUA_SCRIPT_SIZE` or `MAX_LUA_DEPTH`.

    Examples
    --------
    >>> minify_lua("-- comment\\nlocal x = 1 + 2\\n")
    'local x=1+2'
    """
    return _lua.minify_lua(source, allow_ini_comments, dialect)
