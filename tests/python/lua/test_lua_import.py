"""
@file tests/python/lua/test_lua_import.py
@brief Public namespace, constants, enums, exceptions, dialect discovery, and SAGE API query tests for lotm.lua.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import pytest

import lotm
from lotm import _core, ini, lua


def test_core_lua_submodule_exists() -> None:
    """Verify the private C++ extension exposes lua and top-level lotm exports lua."""
    assert hasattr(_core, "lua")
    assert hasattr(lotm, "lua")
    assert "lua" in lotm.__all__


def test_public_lua_exports_all_symbols() -> None:
    """Verify every symbol declared in lotm.lua.__all__ is present and bound."""
    expected_exports = {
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
    }
    assert set(lua.__all__) == expected_exports
    for symbol in expected_exports:
        assert hasattr(lua, symbol), f"Missing export: {symbol}"


def test_constants_enums_and_exception_hierarchy() -> None:
    """Verify module constants, enum members, LuaError hierarchy, and LuaScriptWarning identity."""
    assert lua.LEVEL_INDENT == "    "
    assert lua.MAX_LUA_DEPTH == 32
    assert lua.MAX_LUA_SCRIPT_SIZE == 64 * 1024 * 1024
    assert lua.SAGE_API_VARIADIC > 0
    assert lua.DEFAULT_LUA_VERSION == "4.0"
    assert lua.SUPPORTED_EXTENSIONS == (".lua",)

    assert lua.LuaDialect.Lua40.name == "Lua40"
    expected_kinds = {
        "Any",
        "AnimState",
        "TransitionState",
        "SubObject",
        "Upgrade",
        "AudioEvent",
        "ModelCondition",
        "ObjectStatus",
        "SpecialPower",
        "WeaponName",
        "ScriptAction",
        "ScriptCondition",
        "StringLiteral",
    }
    assert {k.name for k in lua.SageApiParamKind} == expected_kinds

    assert issubclass(lua.LuaError, ValueError)
    assert issubclass(lua.LuaParseError, lua.LuaError)
    assert issubclass(lua.LuaIoError, lua.LuaError)
    assert issubclass(lua.LuaSecurityError, lua.LuaError)
    assert issubclass(lua.LuaScriptWarning, UserWarning)
    assert ini.LuaScriptWarning is lua.LuaScriptWarning
    assert lua.EncodeResult is lotm.EncodeResult
    assert lua.EncodingError is lotm.EncodingError
    assert issubclass(lua.EncodingError, ValueError)


def test_dialect_discovery_and_resolution() -> None:
    """Verify available_dialects() metadata and resolve_dialect() across enum, aliases, and errors."""
    dialects = lua.available_dialects()
    assert len(dialects) >= 1
    lua40 = dialects[0]
    assert isinstance(lua40, lua.LuaDialectInfo)
    assert lua40.id == lua.LuaDialect.Lua40
    assert lua40.version == "4.0"
    assert "4.0" in lua40.display_name
    assert set(lua40.aliases) >= {"4.0", "4.0.1", "lua40", "bfme", "bfme2", "rotwk"}
    assert lua40 == lua.available_dialects()[0]
    assert "LuaDialectInfo" in repr(lua40)

    assert lua.resolve_dialect(lua.LuaDialect.Lua40) == lua.LuaDialect.Lua40
    for alias in ("4.0", "4.0.1", "Lua40", "BFME", "  bfme2  ", "RotWK"):
        assert lua.resolve_dialect(alias) == lua.LuaDialect.Lua40

    with pytest.raises(lua.LuaParseError, match="Unsupported Lua version/dialect"):
        lua.resolve_dialect("5.4")
    with pytest.raises(lua.LuaParseError, match="Unsupported Lua version/dialect"):
        lua.resolve_dialect("   ")
    with pytest.raises(TypeError, match="Expected a LuaDialect enum value"):
        lua.resolve_dialect(40)  # type: ignore[arg-type]


def test_sage_api_registry_queries() -> None:
    """Verify sage_api_functions() and find_sage_api_function() lookup behavior."""
    specs = lua.sage_api_functions()
    assert len(specs) == 25
    names = {spec.name for spec in specs}
    assert "CurDrawableShowSubObject" in names
    assert "ExecuteAction" in names

    show_spec = lua.find_sage_api_function("CurDrawableShowSubObject")
    assert show_spec is not None
    assert isinstance(show_spec, lua.SageApiSpec)
    assert show_spec.name == "CurDrawableShowSubObject"
    assert show_spec.min_args == 1
    assert show_spec.max_args == 1
    assert show_spec.primary_param_kind == lua.SageApiParamKind.SubObject
    assert show_spec.primary_param_index == 0
    assert show_spec.requires_string_arg is True
    assert "CurDrawableShowSubObject" in repr(show_spec)

    exec_spec = lua.find_sage_api_function("ExecuteAction")
    assert exec_spec is not None
    assert exec_spec.min_args == 1
    assert exec_spec.max_args == lua.SAGE_API_VARIADIC
    assert exec_spec.primary_param_kind == lua.SageApiParamKind.ScriptAction

    assert lua.find_sage_api_function("curdrawableshowsubobject") is None
    assert lua.find_sage_api_function("NonExistentSageHook") is None
