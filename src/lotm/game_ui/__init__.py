"""
@file src/lotm/game_ui/__init__.py
@brief Public API for SAGE engine game UI (.apt / .const) string extraction.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from .apt import (
    APT_MAGIC_PREFIX as APT_MAGIC_PREFIX,
)
from .apt import (
    CONST_MAGIC as CONST_MAGIC,
)
from .apt import (
    MAX_UI_FILE_SIZE as MAX_UI_FILE_SIZE,
)
from .apt import (
    SUPPORTED_EXTENSIONS as SUPPORTED_EXTENSIONS,
)
from .apt import (
    AptStringReference as AptStringReference,
)
from .apt import (
    GameUiError as GameUiError,
)
from .apt import (
    GameUiIoError as GameUiIoError,
)
from .apt import (
    GameUiSecurityError as GameUiSecurityError,
)
from .apt import (
    SourceKind as SourceKind,
)
from .apt import (
    extract_apt_str_keys as extract_apt_str_keys,
)
from .apt import (
    extract_apt_str_keys_from_file as extract_apt_str_keys_from_file,
)
from .apt import (
    extract_apt_strings as extract_apt_strings,
)
from .apt import (
    extract_apt_strings_from_file as extract_apt_strings_from_file,
)

__all__ = [
    "APT_MAGIC_PREFIX",
    "CONST_MAGIC",
    "MAX_UI_FILE_SIZE",
    "SUPPORTED_EXTENSIONS",
    "AptStringReference",
    "GameUiError",
    "GameUiIoError",
    "GameUiSecurityError",
    "SourceKind",
    "extract_apt_str_keys",
    "extract_apt_str_keys_from_file",
    "extract_apt_strings",
    "extract_apt_strings_from_file",
]
