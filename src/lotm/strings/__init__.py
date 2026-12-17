"""
@file src/lotm/strings/__init__.py
@brief Unified public API for SAGE .str localization features.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from lotm._core.strings import (
    DEFAULT_END as DEFAULT_END,
)
from lotm._core.strings import (
    LEVEL_INDENT as LEVEL_INDENT,
)
from lotm._core.strings import (
    MAX_STR_FILE_SIZE as MAX_STR_FILE_SIZE,
)
from lotm._core.strings import (
    SAGE_MAX_BLOCK_NAME_LEN as SAGE_MAX_BLOCK_NAME_LEN,
)
from lotm._core.strings import (
    SAGE_MAX_IDENTIFIER_LEN as SAGE_MAX_IDENTIFIER_LEN,
)
from lotm._core.strings import (
    CommentNode as CommentNode,
)
from lotm._core.strings import (
    EncodeResult as EncodeResult,
)
from lotm._core.strings import (
    EncodingError as EncodingError,
)
from lotm._core.strings import (
    StatementNode as StatementNode,
)
from lotm._core.strings import (
    StrAmbiguousMatchError as StrAmbiguousMatchError,
)
from lotm._core.strings import (
    StrDiagnostic as StrDiagnostic,
)
from lotm._core.strings import (
    StrDocument as StrDocument,
)
from lotm._core.strings import (
    StrEntry as StrEntry,
)
from lotm._core.strings import (
    StrError as StrError,
)
from lotm._core.strings import (
    StrFormatOptions as StrFormatOptions,
)
from lotm._core.strings import (
    StrIoError as StrIoError,
)
from lotm._core.strings import (
    StrParseError as StrParseError,
)
from lotm._core.strings import (
    StrParser as StrParser,
)
from lotm._core.strings import (
    StrSecurityError as StrSecurityError,
)
from lotm._core.strings import (
    scan_str_for_errors as scan_str_for_errors,
)

from .diagnostics import (
    StrInspectionReport as StrInspectionReport,
)
from .diagnostics import (
    inspect_str as inspect_str,
)
from .diagnostics import (
    scan_str as scan_str,
)
from .formatter import (
    check_str_format as check_str_format,
)
from .formatter import (
    format_str as format_str,
)
from .parser import (
    SUPPORTED_EXTENSIONS as SUPPORTED_EXTENSIONS,
)
from .parser import (
    StrChildNode as StrChildNode,
)
from .parser import (
    StrDocEntry as StrDocEntry,
)
from .parser import (
    parse_str as parse_str,
)

__all__ = [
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
]
