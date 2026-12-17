"""
@file src/lotm/ini/__init__.py
@brief Unified public API for SAGE INI and INC configuration features.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from lotm._core.ini import (
    DEFAULT_END as DEFAULT_END,
)
from lotm._core.ini import (
    LEVEL_INDENT as LEVEL_INDENT,
)
from lotm._core.ini import (
    MAX_INI_DEPTH as MAX_INI_DEPTH,
)
from lotm._core.ini import (
    MAX_INI_FILE_SIZE as MAX_INI_FILE_SIZE,
)
from lotm._core.ini import (
    SAGE_MAX_BLOCK_NAME_LEN as SAGE_MAX_BLOCK_NAME_LEN,
)
from lotm._core.ini import (
    SAGE_MAX_IDENTIFIER_LEN as SAGE_MAX_IDENTIFIER_LEN,
)
from lotm._core.ini import (
    Arity as Arity,
)
from lotm._core.ini import (
    ChildDelimiterSpec as ChildDelimiterSpec,
)
from lotm._core.ini import (
    CommentNode as CommentNode,
)
from lotm._core.ini import (
    ConstructFile as ConstructFile,
)
from lotm._core.ini import (
    ConstructLevel as ConstructLevel,
)
from lotm._core.ini import (
    DefineNode as DefineNode,
)
from lotm._core.ini import (
    DelimiterGroup as DelimiterGroup,
)
from lotm._core.ini import (
    EncodeResult as EncodeResult,
)
from lotm._core.ini import (
    EncodingError as EncodingError,
)
from lotm._core.ini import (
    IncludeNode as IncludeNode,
)
from lotm._core.ini import (
    IniAmbiguousMatchError as IniAmbiguousMatchError,
)
from lotm._core.ini import (
    IniDiagnostic as IniDiagnostic,
)
from lotm._core.ini import (
    IniError as IniError,
)
from lotm._core.ini import (
    IniFormatOptions as IniFormatOptions,
)
from lotm._core.ini import (
    IniIoError as IniIoError,
)
from lotm._core.ini import (
    IniParseError as IniParseError,
)
from lotm._core.ini import (
    IniSecurityError as IniSecurityError,
)
from lotm._core.ini import (
    LuaScriptWarning as LuaScriptWarning,
)
from lotm._core.ini import (
    ScriptNode as ScriptNode,
)
from lotm._core.ini import (
    StatementNode as StatementNode,
)
from lotm._core.ini import (
    load_file as load_file,
)
from lotm._core.ini import (
    scan_file_for_errors as scan_file_for_errors,
)
from lotm._core.ini import (
    validate_include as validate_include,
)

from .diagnostics import (
    DiagnosticSeverity as DiagnosticSeverity,
)
from .diagnostics import (
    IniInspectionReport as IniInspectionReport,
)
from .diagnostics import (
    inspect_ini as inspect_ini,
)
from .diagnostics import (
    scan_ini as scan_ini,
)
from .diagnostics import (
    validate_ini as validate_ini,
)
from .formatter import (
    check_ini_format as check_ini_format,
)
from .formatter import (
    format_ini as format_ini,
)
from .formatter import (
    repair_ini as repair_ini,
)
from .parser import (
    SUPPORTED_EXTENSIONS as SUPPORTED_EXTENSIONS,
)
from .parser import (
    AstNode as AstNode,
)
from .parser import (
    parse_ini as parse_ini,
)
from .parser import (
    recognize_structure as recognize_structure,
)

__all__ = [
    "DEFAULT_END",
    "LEVEL_INDENT",
    "MAX_INI_DEPTH",
    "MAX_INI_FILE_SIZE",
    "SAGE_MAX_BLOCK_NAME_LEN",
    "SAGE_MAX_IDENTIFIER_LEN",
    "SUPPORTED_EXTENSIONS",
    "Arity",
    "AstNode",
    "ChildDelimiterSpec",
    "CommentNode",
    "ConstructFile",
    "ConstructLevel",
    "DefineNode",
    "DelimiterGroup",
    "DiagnosticSeverity",
    "EncodeResult",
    "EncodingError",
    "IncludeNode",
    "IniAmbiguousMatchError",
    "IniDiagnostic",
    "IniError",
    "IniFormatOptions",
    "IniInspectionReport",
    "IniIoError",
    "IniParseError",
    "IniSecurityError",
    "LuaScriptWarning",
    "ScriptNode",
    "StatementNode",
    "check_ini_format",
    "format_ini",
    "inspect_ini",
    "load_file",
    "parse_ini",
    "recognize_structure",
    "repair_ini",
    "scan_file_for_errors",
    "scan_ini",
    "validate_include",
    "validate_ini",
]
