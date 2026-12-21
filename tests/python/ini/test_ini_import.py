"""
@file tests/python/ini/test_ini_import.py
@brief Public namespace and C++ extension binding import tests for lotm.ini.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import lotm
from lotm import _core, ini
from lotm.ini import parser as ini_parser


def test_core_ini_submodule_exists() -> None:
    """Verify that the private C++ extension exposes the ini submodule and top-level lotm exports ini."""
    assert hasattr(_core, "ini")
    assert hasattr(lotm, "ini")
    assert "ini" in lotm.__all__


def test_public_ini_exports_all_symbols() -> None:
    """Verify that every symbol declared in lotm.ini.__all__ is present and bound."""
    expected_exports = {
        "LEVEL_INDENT",
        "DEFAULT_END",
        "MAX_INI_DEPTH",
        "MAX_INI_FILE_SIZE",
        "SAGE_MAX_BLOCK_NAME_LEN",
        "SAGE_MAX_IDENTIFIER_LEN",
        "SUPPORTED_EXTENSIONS",
        "Arity",
        "ChildDelimiterSpec",
        "DiagnosticSeverity",
        "EncodeResult",
        "EncodingError",
        "IniDiagnostic",
        "IniError",
        "IniParseError",
        "IniIoError",
        "IniSecurityError",
        "IniAmbiguousMatchError",
        "LuaScriptWarning",
        "DelimiterGroup",
        "IniFormatOptions",
        "CommentNode",
        "StatementNode",
        "IncludeNode",
        "DefineNode",
        "ScriptNode",
        "ConstructLevel",
        "ConstructFile",
        "AstNode",
        "IniInspectionReport",
        "recognize_structure",
        "validate_include",
        "load_file",
        "scan_file_for_errors",
        "parse_ini",
        "check_ini_format",
        "format_ini",
        "repair_ini",
        "scan_ini",
        "inspect_ini",
        "validate_ini",
    }
    assert set(ini.__all__) == expected_exports
    for symbol in expected_exports:
        assert hasattr(ini, symbol), f"Missing export: {symbol}"

    for reexported in (
        "Arity",
        "IniError",
        "IniParseError",
        "IniIoError",
        "IniSecurityError",
        "IniAmbiguousMatchError",
    ):
        assert getattr(ini_parser, reexported) is getattr(_core.ini, reexported)
        assert getattr(ini, reexported) is getattr(_core.ini, reexported)

    assert ini.IniDiagnostic is _core.ini.IniDiagnostic
    assert ini.EncodeResult is lotm.EncodeResult
    assert ini.EncodingError is lotm.EncodingError
    assert issubclass(ini.EncodingError, ValueError)
    assert ini.LuaScriptWarning is _core.ini.LuaScriptWarning
    assert ini.LuaScriptWarning is _core.lua.LuaScriptWarning
    assert issubclass(ini.LuaScriptWarning, UserWarning)


def test_constants_arity_and_exception_inheritance() -> None:
    """Verify module constants, Arity enum members, and the IniError exception hierarchy."""
    assert ini.LEVEL_INDENT == "    "
    assert ini.DEFAULT_END == "End"
    assert ini.MAX_INI_DEPTH == 16
    assert ini.MAX_INI_FILE_SIZE == 64 * 1024 * 1024
    assert ini.SAGE_MAX_BLOCK_NAME_LEN == 256
    assert ini.SAGE_MAX_IDENTIFIER_LEN == 512
    assert ini.SUPPORTED_EXTENSIONS == (".ini", ".inc")

    assert list(ini.Arity) == [
        ini.Arity.Zero,
        ini.Arity.One,
        ini.Arity.Two,
        ini.Arity.Any,
    ]

    assert issubclass(ini.IniError, ValueError)
    assert issubclass(ini.IniParseError, ini.IniError)
    assert issubclass(ini.IniIoError, ini.IniError)
    assert issubclass(ini.IniSecurityError, ini.IniError)
    assert issubclass(ini.IniAmbiguousMatchError, ini.IniError)
