"""
@file src/lotm/strings/__init__.py
@brief Unified public API for SAGE .str localization features.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from lotm._core import strings as _strings

LEVEL_INDENT = _strings.LEVEL_INDENT
DEFAULT_END = _strings.DEFAULT_END
MAX_STR_FILE_SIZE = _strings.MAX_STR_FILE_SIZE
SAGE_MAX_BLOCK_NAME_LEN = _strings.SAGE_MAX_BLOCK_NAME_LEN
SAGE_MAX_IDENTIFIER_LEN = _strings.SAGE_MAX_IDENTIFIER_LEN
StrError = _strings.StrError
StrParseError = _strings.StrParseError
StrIoError = _strings.StrIoError
StrSecurityError = _strings.StrSecurityError
StrAmbiguousMatchError = _strings.StrAmbiguousMatchError
StrFormatOptions = _strings.StrFormatOptions
CommentNode = _strings.CommentNode
StatementNode = _strings.StatementNode
StrEntry = _strings.StrEntry
StrDocument = _strings.StrDocument
StrParser = _strings.StrParser
scan_str_for_errors = _strings.scan_str_for_errors

from .diagnostics import StrInspectionReport, inspect_str, scan_str
from .formatter import check_str_format, format_str
from .parser import SUPPORTED_EXTENSIONS, StrChildNode, StrDocEntry, parse_str

__all__ = [
    "DEFAULT_END",
    "LEVEL_INDENT",
    "MAX_STR_FILE_SIZE",
    "SAGE_MAX_BLOCK_NAME_LEN",
    "SAGE_MAX_IDENTIFIER_LEN",
    "SUPPORTED_EXTENSIONS",
    "CommentNode",
    "StatementNode",
    "StrAmbiguousMatchError",
    "StrChildNode",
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
]
