"""
@file src/lotm/lua/__init__.py
@brief Unified public API for SAGE Lua 4.0 and extensible dialect features.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from .diagnostics import (
    SAGE_API_VARIADIC as SAGE_API_VARIADIC,
)
from .diagnostics import (
    DiagnosticSeverity as DiagnosticSeverity,
)
from .diagnostics import (
    LuaDiagnostic as LuaDiagnostic,
)
from .diagnostics import (
    LuaInspectionReport as LuaInspectionReport,
)
from .diagnostics import (
    LuaLintOptions as LuaLintOptions,
)
from .diagnostics import (
    SageApiParamKind as SageApiParamKind,
)
from .diagnostics import (
    SageApiSpec as SageApiSpec,
)
from .diagnostics import (
    find_sage_api_function as find_sage_api_function,
)
from .diagnostics import (
    inspect_lua as inspect_lua,
)
from .diagnostics import (
    lint_lua as lint_lua,
)
from .diagnostics import (
    sage_api_functions as sage_api_functions,
)
from .diagnostics import (
    validate_lua as validate_lua,
)
from .formatter import (
    LuaFormatOptions as LuaFormatOptions,
)
from .formatter import (
    LuaFormatResult as LuaFormatResult,
)
from .formatter import (
    check_lua_format as check_lua_format,
)
from .formatter import (
    format_lua as format_lua,
)
from .formatter import (
    format_lua_text as format_lua_text,
)
from .formatter import (
    minify_lua as minify_lua,
)
from .parser import (
    DEFAULT_LUA_VERSION as DEFAULT_LUA_VERSION,
)
from .parser import (
    LEVEL_INDENT as LEVEL_INDENT,
)
from .parser import (
    MAX_LUA_DEPTH as MAX_LUA_DEPTH,
)
from .parser import (
    MAX_LUA_SCRIPT_SIZE as MAX_LUA_SCRIPT_SIZE,
)
from .parser import (
    SUPPORTED_EXTENSIONS as SUPPORTED_EXTENSIONS,
)
from .parser import (
    EncodeResult as EncodeResult,
)
from .parser import (
    EncodingError as EncodingError,
)
from .parser import (
    LuaCallSite as LuaCallSite,
)
from .parser import (
    LuaDialect as LuaDialect,
)
from .parser import (
    LuaDialectInfo as LuaDialectInfo,
)
from .parser import (
    LuaDialectInput as LuaDialectInput,
)
from .parser import (
    LuaDocument as LuaDocument,
)
from .parser import (
    LuaError as LuaError,
)
from .parser import (
    LuaFunctionInfo as LuaFunctionInfo,
)
from .parser import (
    LuaIoError as LuaIoError,
)
from .parser import (
    LuaLocalInfo as LuaLocalInfo,
)
from .parser import (
    LuaParseError as LuaParseError,
)
from .parser import (
    LuaParser as LuaParser,
)
from .parser import (
    LuaScriptWarning as LuaScriptWarning,
)
from .parser import (
    LuaSecurityError as LuaSecurityError,
)
from .parser import (
    LuaStringArg as LuaStringArg,
)
from .parser import (
    available_dialects as available_dialects,
)
from .parser import (
    parse_lua as parse_lua,
)
from .parser import (
    parse_lua_script as parse_lua_script,
)
from .parser import (
    resolve_dialect as resolve_dialect,
)
from .refactor import (
    rename_string_argument as rename_string_argument,
)
from .refactor import (
    rename_symbol as rename_symbol,
)

__all__ = [
    "DEFAULT_LUA_VERSION",
    "LEVEL_INDENT",
    "MAX_LUA_DEPTH",
    "MAX_LUA_SCRIPT_SIZE",
    "SAGE_API_VARIADIC",
    "SUPPORTED_EXTENSIONS",
    "DiagnosticSeverity",
    "EncodeResult",
    "EncodingError",
    "LuaCallSite",
    "LuaDialect",
    "LuaDialectInfo",
    "LuaDialectInput",
    "LuaDocument",
    "LuaError",
    "LuaFormatOptions",
    "LuaFormatResult",
    "LuaFunctionInfo",
    "LuaInspectionReport",
    "LuaIoError",
    "LuaLintOptions",
    "LuaLocalInfo",
    "LuaParseError",
    "LuaParser",
    "LuaScriptWarning",
    "LuaSecurityError",
    "LuaStringArg",
    "SageApiParamKind",
    "SageApiSpec",
    "available_dialects",
    "check_lua_format",
    "find_sage_api_function",
    "format_lua",
    "format_lua_text",
    "inspect_lua",
    "lint_lua",
    "minify_lua",
    "parse_lua",
    "parse_lua_script",
    "rename_string_argument",
    "rename_symbol",
    "resolve_dialect",
    "sage_api_functions",
    "validate_lua",
]
