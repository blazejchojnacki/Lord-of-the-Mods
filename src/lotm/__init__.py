"""
@file src/lotm/__init__.py
@brief High-performance SAGE engine archive and configuration manipulation library.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import logging
from importlib.metadata import version

from lotm._core import EncodeResult as EncodeResult
from lotm._core import EncodingError as EncodingError

from . import big, game_ui, hash, ini, lua, map, modstack, pipeline, strings, workspace

# Prevent "No handler found" warnings for users who don't configure logging
logging.getLogger("lotm").addHandler(logging.NullHandler())

__version__ = version("lord-of-the-mods")

__all__ = [
    "EncodeResult",
    "EncodingError",
    "__version__",
    "big",
    "game_ui",
    "hash",
    "ini",
    "lua",
    "map",
    "modstack",
    "pipeline",
    "strings",
    "workspace",
]
