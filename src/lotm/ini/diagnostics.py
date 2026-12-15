"""
@file src/lotm/ini/diagnostics.py
@brief Structural scanning and AST inspection utilities for SAGE .ini and .inc files.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
from collections.abc import Buffer
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, TypeAlias

from lotm._core import ini as _ini
from lotm._core import lua as _lua

from .parser import SUPPORTED_EXTENSIONS, AstNode, parse_ini

DEFAULT_LUA_VERSION = _lua.DEFAULT_LUA_VERSION
LuaDialectInput: TypeAlias = _lua.LuaDialect | str

ConstructFile = _ini.ConstructFile
ConstructLevel = _ini.ConstructLevel
DefineNode = _ini.DefineNode
DiagnosticSeverity: TypeAlias = Literal["error", "warning"]
IncludeNode = _ini.IncludeNode
IniDiagnostic = _ini.IniDiagnostic
IniError = _ini.IniError
IniIoError = _ini.IniIoError
IniParseError = _ini.IniParseError
ScriptNode = _ini.ScriptNode


@dataclass(frozen=True)
class IniInspectionReport:
    """
    Structured summary of a parsed SAGE .ini or .inc document.

    Attributes
    ----------
    file_path : Path
        Path to the inspected configuration document.
    file_type : str
        Normalized lowercase file extension ('.ini' or '.inc').
    start_level : int
        Recognized starting nesting depth (0 for top-level files, >=0 for .inc).
    define_count : int
        Number of top-level #define macro directives.
    include_count : int
        Total number of #include directives across all nesting levels.
    total_top_level_items : int
        Number of root-level AST nodes.
    block_counts : dict[str, int]
        Frequency map of top-level ConstructLevel classes and BeginScript blocks.
    errors : list[str]
        List of structural or delimiter mismatch diagnostics.
    warnings : list[str]
        List of non-fatal style warnings emitted during parsing (e.g. omitted `=`).
    schemas : list[str]
        Ordered list of detected `DelimiterGroup.name` values observed in the document.

    Examples
    --------
    >>> report = inspect_ini("Armor.ini", file_content="Armor HeroArmor\\nEnd\\n")
    >>> report.file_type
    '.ini'
    >>> report.schemas
    ['SingleLevel']
    >>> report.block_counts["Armor"]
    1
    """

    file_path: Path
    file_type: str
    start_level: int
    define_count: int
    include_count: int
    total_top_level_items: int
    block_counts: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    schemas: list[str] = field(default_factory=list)


def _discover_scan_targets(
    target_path: str | os.PathLike[str],
    *,
    recursive: bool = True,
) -> list[Path]:
    """Resolve a single file or discover supported config files under a directory."""
    target = Path(target_path)
    if not target.exists():
        raise IniIoError(f"Target path does not exist: {target}")

    if target.is_file():
        return [target]

    iterator = target.rglob("*") if recursive else target.glob("*")
    return sorted(
        p for p in iterator if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
    )


def _scan_file_diagnostics(
    file_path: Path,
    *,
    strict: bool = False,
) -> tuple[list[str], list[str]]:
    """Parse a single file and return `(errors, warnings)`."""
    if strict:
        doc = ConstructFile(str(file_path), True)
        return list(doc.errors), list(doc.warnings)

    try:
        doc = ConstructFile(str(file_path), False)
        return list(doc.errors), list(doc.warnings)
    except IniError as exc:
        return [f"Fatal error while processing {file_path}: {exc}"], []


def scan_ini(
    target_path: str | os.PathLike[str],
    *,
    strict: bool = False,
    include_warnings: bool = False,
    warn_as_error: bool = False,
) -> dict[Path, list[str]]:
    """
    Scan a configuration file or directory tree for delimiter, nesting, and style diagnostics.

    Parameters
    ----------
    target_path : str | os.PathLike[str]
        File path or root directory to scan recursively for .ini and .inc files.
    strict : bool, default=False
        If True, raises IniParseError on the first file containing structural errors.
    include_warnings : bool, default=False
        If True, appends style warnings (such as missing `=` delimiters) after structural
        errors in each file's diagnostic list.
    warn_as_error : bool, default=False
        If True, raises IniParseError on the first file containing style warnings.

    Returns
    -------
    dict[Path, list[str]]
        Mapping of file paths to their list of diagnostic strings (empty list if clean).

    Raises
    ------
    IniIoError
        If `target_path` does not exist.
    IniError
        If `strict` is True and a scanned file contains structural, I/O, or security errors,
        or if `warn_as_error` is True and a scanned file contains style warnings.

    Examples
    --------
    >>> results = scan_ini("data/ini", include_warnings=True)  # doctest: +SKIP
    """
    candidates = _discover_scan_targets(target_path)

    report: dict[Path, list[str]] = {}
    for file_path in candidates:
        errors, warnings = _scan_file_diagnostics(file_path, strict=strict)
        if warn_as_error and warnings:
            raise IniParseError(
                f"Style warning(s) treated as error in {file_path}: {warnings[0]}"
            )
        report[file_path] = [*errors, *warnings] if include_warnings else errors

    return report


def _count_defines(items: list[AstNode]) -> int:
    """Count top-level DefineNode instances in a root AST item list."""
    return sum(1 for node in items if isinstance(node, DefineNode))


def _count_includes_iterative(items: list[AstNode]) -> int:
    """Count IncludeNode instances iteratively across an AST item list."""
    count = 0
    stack: list[AstNode] = list(items)
    while stack:
        node = stack.pop()
        if isinstance(node, IncludeNode):
            count += 1
        elif isinstance(node, ConstructLevel):
            stack.extend(node.items)
    return count


def inspect_ini(
    file_path: str | os.PathLike[str],
    *,
    strict: bool = False,
    warn_as_error: bool = False,
    file_content: str | Buffer | None = None,
) -> IniInspectionReport:
    """
    Inspect a SAGE configuration file and return a structural summary report.

    Parameters
    ----------
    file_path : str | os.PathLike[str]
        Path to the .ini or .inc file.
    strict : bool, default=False
        If True, raises IniParseError if structural errors are present.
    warn_as_error : bool, default=False
        If True, raises IniParseError if style warnings are present.
    file_content : str | Buffer | None, default=None
        Optional in-memory string or binary buffer protocol object.

    Returns
    -------
    IniInspectionReport
        Structural breakdown of schemas, blocks, directives, warnings, and errors.

    Raises
    ------
    IniError
        If the file cannot be opened or parsed, if `strict` is True and structural errors exist,
        or if `warn_as_error` is True and style warnings exist.

    Examples
    --------
    >>> report = inspect_ini("Weapon.ini", file_content="Weapon Bow\\nEnd\\n")
    >>> report.schemas
    ['Weapon']
    >>> report.block_counts["Weapon"]
    1
    """
    path_obj = Path(file_path)
    doc = ConstructFile(os.fspath(path_obj), strict, file_content)
    warnings = list(doc.warnings)
    if warn_as_error and warnings:
        raise IniParseError(
            f"Style warning(s) treated as error in {path_obj}: {warnings[0]}"
        )

    top_items = doc.items
    schemas = [group.name for group in doc.delimiters if group.name]

    block_counts: dict[str, int] = {}
    for item in top_items:
        if isinstance(item, ConstructLevel):
            key = item.delimiter or "<AnonymousBlock>"
            block_counts[key] = block_counts.get(key, 0) + 1
        elif isinstance(item, ScriptNode):
            block_counts["BeginScript"] = block_counts.get("BeginScript", 0) + 1

    return IniInspectionReport(
        file_path=path_obj,
        file_type=path_obj.suffix.lower() or ".ini",
        start_level=doc.start_level,
        define_count=_count_defines(top_items),
        include_count=_count_includes_iterative(top_items),
        total_top_level_items=len(top_items),
        block_counts=block_counts,
        errors=list(doc.errors),
        warnings=warnings,
        schemas=schemas,
    )


def validate_ini(
    file_path: str | os.PathLike[str],
    *,
    file_content: str | Buffer | None = None,
    validate_scripts: bool = True,
    lua_dialect: LuaDialectInput = DEFAULT_LUA_VERSION,
) -> list[IniDiagnostic]:
    """
    Parse a SAGE `.ini` or `.inc` file in non-strict mode and run iterative AST validation.

    Parameters
    ----------
    file_path : str | os.PathLike[str]
        Source configuration file path.
    file_content : str | Buffer | None, default=None
        Optional in-memory string or binary buffer protocol object.
    validate_scripts : bool, default=True
        If True (the default), validates embedded `BeginScript`/`EndScript` Lua bodies
        under `lua_dialect` and emits `lua-*` diagnostics alongside INI diagnostics.
        Pass `False` to skip script validation.
    lua_dialect : LuaDialect | str, default="4.0"
        Target Lua version profile used when `validate_scripts=True`.

    Returns
    -------
    list[IniDiagnostic]
        Structured AST validation diagnostics in document order.

    Raises
    ------
    IniIoError
        If reading the source file from disk fails.
    IniSecurityError
        If file size, nesting depth, or 32-bit SAGE buffer limits are exceeded.
    IniParseError
        If the file extension is unsupported.
    LuaParseError
        If `lua_dialect` is not a recognised Lua dialect version.

    Examples
    --------
    >>> diags = validate_ini("Armor.ini", file_content="Armor HeroArmor\\n")
    >>> [d.code for d in diags]
    ['unclosed-block']
    """
    doc = parse_ini(file_path, strict=False, file_content=file_content)
    return doc.validate(validate_scripts=validate_scripts, lua_dialect=lua_dialect)
