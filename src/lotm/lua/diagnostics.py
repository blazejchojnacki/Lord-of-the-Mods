"""
@file src/lotm/lua/diagnostics.py
@brief Validation, static linting, SAGE API registry, and inspection utilities for lotm.lua.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
from collections.abc import Buffer, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, TypeAlias

from lotm._core import lua as _lua

from .parser import (
    DEFAULT_LUA_VERSION,
    SUPPORTED_EXTENSIONS,
    LuaDialectInput,
    LuaIoError,
    LuaParseError,
    parse_lua,
)

DiagnosticSeverity: TypeAlias = Literal["error", "warning"]
LuaDiagnostic = _lua.LuaDiagnostic
LuaLintOptions = _lua.LuaLintOptions
SAGE_API_VARIADIC = _lua.SAGE_API_VARIADIC
SageApiParamKind = _lua.SageApiParamKind
SageApiSpec = _lua.SageApiSpec
find_sage_api_function = _lua.find_sage_api_function
sage_api_functions = _lua.sage_api_functions


@dataclass(frozen=True)
class LuaInspectionReport:
    """
    Structured summary of a parsed SAGE `.lua` script file.

    Attributes
    ----------
    file_path : Path
        Path to the inspected `.lua` file.
    source_encoding : str
        Detected character encoding (`utf-8`, `utf-8-sig`, `cp1252`, `utf-16-le`, `utf-16-be`).
    dialect : str
        Canonical Lua dialect version used for analysis (e.g. `"4.0"`).
    functions : list[str]
        Ordered function names declared in the script (`"<anonymous>"` for anonymous functions).
    call_count : int
        Total number of extracted function call sites.
    sage_api_calls : dict[str, int]
        Frequency breakdown of known SAGE engine hook calls.
    globals : list[str]
        Deduplicated global identifier references.
    errors : list[str]
        Formatted error diagnostics (lexical, structural, dialect compatibility).
    warnings : list[str]
        Formatted static linting and SAGE API warnings.
    """

    file_path: Path
    source_encoding: str
    dialect: str
    functions: list[str] = field(default_factory=list)
    call_count: int = 0
    sage_api_calls: dict[str, int] = field(default_factory=dict)
    globals: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _discover_lua_targets(
    target_path: str | os.PathLike[str],
    *,
    recursive: bool = True,
) -> list[Path]:
    """Resolve a single file or discover `.lua` files under a directory."""
    target = Path(target_path)
    if not target.exists():
        raise LuaIoError(f"Target path does not exist: {target}")

    if target.is_file():
        return [target]

    iterator = target.rglob("*") if recursive else target.glob("*")
    return sorted(
        p for p in iterator if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
    )


def validate_lua(
    source: str,
    *,
    allow_ini_comments: bool = False,
    dialect: LuaDialectInput = DEFAULT_LUA_VERSION,
) -> list[LuaDiagnostic]:
    """
    Validate Lua lexical, structural, and dialect-compatibility rules.

    Parameters
    ----------
    source : str
        UTF-8 Lua source string.
    allow_ini_comments : bool, default=False
        If True, treats `;` and `//` outside strings as SAGE INI line comments.
    dialect : LuaDialect | str, default="4.0"
        Target Lua version profile.

    Returns
    -------
    list[LuaDiagnostic]
        Structured validation diagnostics in document order.

    Examples
    --------
    >>> [d.code for d in validate_lua("local x = a % b")]
    ['compat-modulo-operator']
    """
    return _lua.validate_lua(source, allow_ini_comments, dialect)


def lint_lua(
    source: str,
    *,
    options: LuaLintOptions | None = None,
    allow_ini_comments: bool | None = None,
    dialect: LuaDialectInput | None = None,
    allowed_globals: Sequence[str] | None = None,
    check_unused_locals: bool | None = None,
    check_shadowed_locals: bool | None = None,
    check_unreachable_code: bool | None = None,
    check_sage_api: bool | None = None,
    check_unknown_globals: bool | None = None,
) -> list[LuaDiagnostic]:
    """
    Run lexical, structural, dialect-compatibility, and static SAGE API linting.

    Parameters
    ----------
    source : str
        UTF-8 Lua source string.
    options : LuaLintOptions | None, default=None
        Optional base `LuaLintOptions`. Explicit keyword arguments override individual fields.

    Returns
    -------
    list[LuaDiagnostic]
        Combined error and warning diagnostics.

    Examples
    --------
    >>> [d.code for d in lint_lua("CurDrawableSetTransitionAnimState()")]
    ['sage-api-arity']
    """
    base = options if options is not None else LuaLintOptions()
    effective = LuaLintOptions(
        allow_ini_comments=(
            allow_ini_comments
            if allow_ini_comments is not None
            else base.allow_ini_comments
        ),
        dialect=dialect if dialect is not None else base.dialect,
        allowed_globals=(
            list(allowed_globals)
            if allowed_globals is not None
            else list(base.allowed_globals)
        ),
        check_unused_locals=(
            check_unused_locals
            if check_unused_locals is not None
            else base.check_unused_locals
        ),
        check_shadowed_locals=(
            check_shadowed_locals
            if check_shadowed_locals is not None
            else base.check_shadowed_locals
        ),
        check_unreachable_code=(
            check_unreachable_code
            if check_unreachable_code is not None
            else base.check_unreachable_code
        ),
        check_sage_api=(
            check_sage_api if check_sage_api is not None else base.check_sage_api
        ),
        check_unknown_globals=(
            check_unknown_globals
            if check_unknown_globals is not None
            else base.check_unknown_globals
        ),
    )
    return _lua.lint_lua(source, effective)


def inspect_lua(
    file_path: str | os.PathLike[str],
    *,
    strict: bool = False,
    warn_as_error: bool = False,
    file_content: str | Buffer | None = None,
    allow_ini_comments: bool = False,
    dialect: LuaDialectInput = DEFAULT_LUA_VERSION,
) -> LuaInspectionReport:
    """
    Inspect a SAGE `.lua` script file and return a structural summary report.

    Parameters
    ----------
    file_path : str | os.PathLike[str]
        Path to the `.lua` file.
    strict : bool, default=False
        If True, raises `LuaParseError` when error diagnostics are present.
    warn_as_error : bool, default=False
        If True, raises `LuaParseError` when static lint warnings are present.
    file_content : str | Buffer | None, default=None
        Optional in-memory string or Buffer Protocol payload.
    allow_ini_comments : bool, default=False
        If True, treats `;` and `//` outside strings as SAGE INI comments.
    dialect : LuaDialect | str, default="4.0"
        Target Lua version profile.

    Returns
    -------
    LuaInspectionReport
        Summary of functions, call counts, SAGE API hooks, globals, errors, and warnings.

    Examples
    --------
    >>> report = inspect_lua("s.lua", file_content='CurDrawableShowSubObject("AXE")\\n')
    >>> report.sage_api_calls["CurDrawableShowSubObject"]
    1
    """
    path_obj = Path(file_path)
    doc = parse_lua(
        path_obj,
        strict=strict,
        file_content=file_content,
        allow_ini_comments=allow_ini_comments,
        dialect=dialect,
    )
    diags = lint_lua(
        doc.source,
        allow_ini_comments=allow_ini_comments,
        dialect=doc.dialect,
    )
    errors = [
        f"[{d.code}] line {d.line}:{d.column}: {d.message}"
        for d in diags
        if d.severity == "error"
    ]
    warnings_list = [
        f"[{d.code}] line {d.line}:{d.column}: {d.message}"
        for d in diags
        if d.severity == "warning"
    ]
    if warn_as_error and warnings_list:
        raise LuaParseError(
            f"Lint warning(s) treated as error in {path_obj}: {warnings_list[0]}"
        )

    known_sage_names = {spec.name for spec in sage_api_functions()}
    sage_counts: dict[str, int] = {}
    for call in doc.calls:
        if call.callee in known_sage_names:
            sage_counts[call.callee] = sage_counts.get(call.callee, 0) + 1

    dialect_ver = DEFAULT_LUA_VERSION
    for info in _lua.available_dialects():
        if info.id == doc.dialect:
            dialect_ver = info.version
            break

    return LuaInspectionReport(
        file_path=path_obj,
        source_encoding=doc.source_encoding,
        dialect=dialect_ver,
        functions=[fn.name or "<anonymous>" for fn in doc.functions],
        call_count=len(doc.calls),
        sage_api_calls=sage_counts,
        globals=list(doc.globals),
        errors=errors,
        warnings=warnings_list,
    )
