"""
@file src/lotm/ini/formatter.py
@brief Formatting and atomic serialization utilities for SAGE .ini and .inc files.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import difflib
import os
from collections.abc import Buffer
from pathlib import Path

from lotm._core import ini as _ini
from lotm._core import lua as _lua
from lotm._io import decode_raw_bytes, write_atomic_text

ConstructFile = _ini.ConstructFile
IniDiagnostic = _ini.IniDiagnostic
IniError = _ini.IniError
IniFormatOptions = _ini.IniFormatOptions
IniParseError = _ini.IniParseError
LuaFormatOptions = _lua.LuaFormatOptions


def _merge_format_options(
    options: IniFormatOptions | None,
    *,
    enforce_equals: bool = False,
    normalize_end_tokens: bool = False,
    normalize_header_spacing: bool = False,
    normalize_statement_equals: bool = False,
    normalize_comments: bool = False,
    coalesce_blank_lines: bool = False,
    format_scripts: bool = False,
    lua_options: LuaFormatOptions | None = None,
) -> IniFormatOptions:
    """OR-merge keyword formatting toggles onto an optional `IniFormatOptions` instance."""
    effective_lua_options = (
        lua_options
        if lua_options is not None
        else (options.lua_options if options is not None else None)
    )
    return IniFormatOptions(
        indent=options.indent if options is not None else _ini.LEVEL_INDENT,
        enforce_equals=bool(options.enforce_equals if options is not None else False)
        or enforce_equals,
        normalize_end_tokens=bool(
            options.normalize_end_tokens if options is not None else False
        )
        or normalize_end_tokens,
        normalize_header_spacing=bool(
            options.normalize_header_spacing if options is not None else False
        )
        or normalize_header_spacing,
        normalize_statement_equals=bool(
            options.normalize_statement_equals if options is not None else False
        )
        or normalize_statement_equals,
        normalize_comments=bool(
            options.normalize_comments if options is not None else False
        )
        or normalize_comments,
        coalesce_blank_lines=bool(
            options.coalesce_blank_lines if options is not None else False
        )
        or coalesce_blank_lines,
        format_scripts=bool(options.format_scripts if options is not None else False)
        or format_scripts,
        lua_options=effective_lua_options,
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


def format_ini(
    file_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str] | None = None,
    *,
    strict: bool = False,
    file_content: str | Buffer | None = None,
    options: IniFormatOptions | None = None,
    encoding: str | None = None,
    enforce_equals: bool = False,
    normalize_end_tokens: bool = False,
    normalize_header_spacing: bool = False,
    normalize_statement_equals: bool = False,
    normalize_comments: bool = False,
    coalesce_blank_lines: bool = False,
    format_scripts: bool = False,
    lua_options: LuaFormatOptions | None = None,
) -> str:
    """
    Parse and format a SAGE .ini or .inc file with configurable serialization rules.

    Parameters
    ----------
    file_path : str | os.PathLike[str]
        Source configuration file path.
    output_path : str | os.PathLike[str] | None, default=None
        Optional destination path to write the formatted text atomically.
    strict : bool, default=False
        If True, raises IniParseError if structural errors are encountered.
    file_content : str | Buffer | None, default=None
        Optional in-memory string or binary buffer protocol object.
    options : IniFormatOptions | None, default=None
        Optional pre-configured IniFormatOptions instance. Individual boolean keyword
        toggles are OR-merged onto `options` when supplied.
    encoding : str | None, default=None
        Target encoding when writing `output_path`. Defaults to preserving the detected
        `source_encoding` of the parsed document, falling back to UTF-8 with a warning if
        characters cannot be encoded in the original legacy codec.
    enforce_equals : bool, default=False
        If True, emits canonical `=` for delimiters that canonically expect `=`.
    normalize_end_tokens : bool, default=False
        If True, normalizes block closing keywords (`END`, `end`, `ENd`) to
        canonical `"End"` and script closures to `"EndScript"`.
    normalize_header_spacing : bool, default=False
        If True, normalizes whitespace in block headers (`property`, `delimiter`, `args`,
        and `BeginScript` headers).
    normalize_statement_equals : bool, default=False
        If True, normalizes spacing around `=` in key-value statements to `Key = Value`.
    normalize_comments : bool, default=False
        If True, normalizes comment prefixes (`//` or `;`) to canonical `; `.
    coalesce_blank_lines : bool, default=False
        If True, collapses runs of multiple consecutive blank lines into a single blank line.
    format_scripts : bool, default=False
        If True, formats embedded `BeginScript`/`EndScript` Lua bodies using `lotm.lua`.
        Malformed scripts fall back verbatim and emit `LuaScriptWarning`.
    lua_options : LuaFormatOptions | None, default=None
        Optional explicit Lua formatter configuration used when `format_scripts=True`.

    Returns
    -------
    str
        Formatted configuration text.

    Raises
    ------
    IniError
        If reading or parsing fails, or if strict mode detects delimiter or level mismatches.
    OSError
        If writing or atomically replacing `output_path` fails.

    Examples
    --------
    >>> text = format_ini("Armor.ini", file_content="Armor A\\nArmor = DEFAULT 10%\\nEND\\n", normalize_end_tokens=True)
    >>> text.endswith("End\\n\\n")
    True
    """
    doc = ConstructFile(os.fspath(file_path), strict, file_content)
    effective_opts = _merge_format_options(
        options,
        enforce_equals=enforce_equals,
        normalize_end_tokens=normalize_end_tokens,
        normalize_header_spacing=normalize_header_spacing,
        normalize_statement_equals=normalize_statement_equals,
        normalize_comments=normalize_comments,
        coalesce_blank_lines=coalesce_blank_lines,
        format_scripts=format_scripts,
        lua_options=lua_options,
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


def check_ini_format(
    file_path: str | os.PathLike[str],
    *,
    strict: bool = False,
    file_content: str | Buffer | None = None,
    options: IniFormatOptions | None = None,
    enforce_equals: bool = False,
    normalize_end_tokens: bool = False,
    normalize_header_spacing: bool = False,
    normalize_statement_equals: bool = False,
    normalize_comments: bool = False,
    coalesce_blank_lines: bool = False,
    format_scripts: bool = False,
    lua_options: LuaFormatOptions | None = None,
) -> tuple[bool, str]:
    """
    Check whether a SAGE `.ini` or `.inc` file already matches formatted output and return a unified diff.

    Parameters
    ----------
    file_path : str | os.PathLike[str]
        Source configuration file path.
    strict : bool, default=False
        If True, raises `IniParseError` if structural errors are encountered.
    file_content : str | Buffer | None, default=None
        Optional in-memory string or binary buffer protocol object.
    options : IniFormatOptions | None, default=None
        Optional `IniFormatOptions` base configuration.
    enforce_equals : bool, default=False
        Emit canonical `=` for delimiters that canonically expect `=`.
    normalize_end_tokens : bool, default=False
        Normalize closing tokens to `"End"` / `"EndScript"`.
    normalize_header_spacing : bool, default=False
        Collapse redundant header whitespace.
    normalize_statement_equals : bool, default=False
        Normalize spacing around `=` in key-value statements.
    normalize_comments : bool, default=False
        Normalize comment prefixes to `; `.
    coalesce_blank_lines : bool, default=False
        Collapse runs of consecutive blank lines.
    format_scripts : bool, default=False
        Format embedded `BeginScript`/`EndScript` Lua bodies when comparing.
    lua_options : LuaFormatOptions | None, default=None
        Optional explicit Lua formatter configuration used when `format_scripts=True`.

    Returns
    -------
    tuple[bool, str]
        `(is_formatted, unified_diff)` where `is_formatted` is `True` when no changes are
        needed and `unified_diff` is empty when formatted.

    Examples
    --------
    >>> ok, diff = check_ini_format("Armor.ini", file_content="Armor A\\n    Armor = DEFAULT 10%\\nEnd\\n\\n")
    >>> ok
    True
    >>> diff
    ''
    """
    formatted = format_ini(
        file_path,
        strict=strict,
        file_content=file_content,
        options=options,
        enforce_equals=enforce_equals,
        normalize_end_tokens=normalize_end_tokens,
        normalize_header_spacing=normalize_header_spacing,
        normalize_statement_equals=normalize_statement_equals,
        normalize_comments=normalize_comments,
        coalesce_blank_lines=coalesce_blank_lines,
        format_scripts=format_scripts,
        lua_options=lua_options,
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


def repair_ini(
    file_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str] | None = None,
    *,
    unsafe: bool = False,
    file_content: str | Buffer | None = None,
    options: IniFormatOptions | None = None,
    encoding: str | None = None,
    enforce_equals: bool = False,
    normalize_end_tokens: bool = False,
    normalize_header_spacing: bool = False,
    normalize_statement_equals: bool = False,
    normalize_comments: bool = False,
    coalesce_blank_lines: bool = False,
    format_scripts: bool = False,
    lua_options: LuaFormatOptions | None = None,
) -> tuple[str, list[IniDiagnostic]]:
    """
    Parse a SAGE `.ini` or `.inc` file, apply non-destructive AST repairs, and serialize the result.

    Parameters
    ----------
    file_path : str | os.PathLike[str]
        Source configuration file path.
    output_path : str | os.PathLike[str] | None, default=None
        Optional destination path to write the repaired text atomically.
    unsafe : bool, default=False
        If True, also applies unsafe repairs (commenting out excess header tokens).
    file_content : str | Buffer | None, default=None
        Optional in-memory string or binary buffer protocol object.
    options : IniFormatOptions | None, default=None
        Optional `IniFormatOptions` base configuration.
    encoding : str | None, default=None
        Target encoding when writing `output_path`. Defaults to preserving `doc.source_encoding`.
    enforce_equals : bool, default=False
        Emit canonical `=` for delimiters that canonically expect `=`.
    normalize_end_tokens : bool, default=False
        Normalize closing tokens to `"End"` / `"EndScript"`.
    normalize_header_spacing : bool, default=False
        Collapse redundant header whitespace.
    normalize_statement_equals : bool, default=False
        Normalize spacing around `=` in key-value statements.
    normalize_comments : bool, default=False
        Normalize comment prefixes to `; `.
    coalesce_blank_lines : bool, default=False
        Collapse runs of consecutive blank lines.
    format_scripts : bool, default=False
        Format embedded `BeginScript`/`EndScript` Lua bodies when serialising.
    lua_options : LuaFormatOptions | None, default=None
        Optional explicit Lua formatter configuration used when `format_scripts=True`.

    Returns
    -------
    tuple[str, list[IniDiagnostic]]
        `(repaired_text, applied_repairs)` where `applied_repairs` lists every repair performed.

    Examples
    --------
    >>> text, repairs = repair_ini("Armor.ini", file_content="Armor A\\n    Armor = DEFAULT 10%\\n")
    >>> [r.code for r in repairs]
    ['unclosed-block']
    >>> text.endswith("End\\n\\n")
    True
    """
    doc = ConstructFile(os.fspath(file_path), False, file_content)
    repairs = doc.repair(unsafe=unsafe)
    effective_opts = _merge_format_options(
        options,
        enforce_equals=enforce_equals,
        normalize_end_tokens=normalize_end_tokens,
        normalize_header_spacing=normalize_header_spacing,
        normalize_statement_equals=normalize_statement_equals,
        normalize_comments=normalize_comments,
        coalesce_blank_lines=coalesce_blank_lines,
        format_scripts=format_scripts,
        lua_options=lua_options,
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
    return formatted, repairs
