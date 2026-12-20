"""
@file tests/python/strings/test_strings_import.py
@brief Public namespace and C++ extension binding import tests for lotm.strings.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import lotm
from lotm import _core, strings


def test_core_strings_submodule_exists() -> None:
    """Verify the private C++ extension exposes strings and top-level lotm exports strings."""
    assert hasattr(_core, "strings")
    assert hasattr(lotm, "strings")
    assert "strings" in lotm.__all__


def test_public_strings_exports_all_symbols() -> None:
    """Verify every symbol declared in lotm.strings.__all__ is present and bound."""
    expected_exports = {
        "DEFAULT_END",
        "LEVEL_INDENT",
        "MAX_STR_FILE_SIZE",
        "SAGE_MAX_BLOCK_NAME_LEN",
        "SAGE_MAX_IDENTIFIER_LEN",
        "SUPPORTED_EXTENSIONS",
        "CommentNode",
        "EncodeResult",
        "EncodingError",
        "StatementNode",
        "StrAmbiguousMatchError",
        "StrChildNode",
        "StrDiagnostic",
        "StrDocEntry",
        "StrDocument",
        "StrEntry",
        "StrError",
        "StrFormatOptions",
        "StrInspectionReport",
        "StrIoError",
        "StrParseError",
        "StrParser",
        "StrSecurityError",
        "check_str_format",
        "format_str",
        "inspect_str",
        "parse_str",
        "scan_str",
        "scan_str_for_errors",
    }
    assert set(strings.__all__) == expected_exports
    for symbol in expected_exports:
        assert hasattr(strings, symbol), f"Missing export: {symbol}"


def test_constants_and_exception_hierarchy() -> None:
    """Verify module constants and the StrError exception hierarchy."""
    assert strings.LEVEL_INDENT == "    "
    assert strings.DEFAULT_END == "End"
    assert strings.MAX_STR_FILE_SIZE == 64 * 1024 * 1024
    assert strings.SAGE_MAX_BLOCK_NAME_LEN == 256
    assert strings.SAGE_MAX_IDENTIFIER_LEN == 512
    assert strings.SUPPORTED_EXTENSIONS == (".str",)

    assert issubclass(strings.StrError, ValueError)
    assert issubclass(strings.StrParseError, strings.StrError)
    assert issubclass(strings.StrIoError, strings.StrError)
    assert issubclass(strings.StrSecurityError, strings.StrError)
    assert issubclass(strings.StrAmbiguousMatchError, strings.StrError)
    assert strings.EncodeResult is lotm.EncodeResult
    assert strings.EncodingError is lotm.EncodingError
    assert issubclass(strings.EncodingError, ValueError)
