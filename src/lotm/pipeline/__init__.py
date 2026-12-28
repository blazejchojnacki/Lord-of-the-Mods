"""
@file src/lotm/pipeline/__init__.py
@brief Modular archive-to-AST and asset transformation pipeline for lotm.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from .editor import (
    ArchiveEditor,
    ArchiveHandle,
    ArchiveInput,
    TransformResult,
    transform_archive,
)
from .openers import (
    open_ini_from_big,
    open_lua_from_big,
    open_map_from_big,
    open_str_from_big,
)
from .stages import (
    EntryStage,
    FormatConfigStage,
    IniAstStage,
    LuaAstStage,
    LuaFormatStage,
    LuaValidateStage,
    MapStage,
    StrAstStage,
)

__all__ = [
    "ArchiveEditor",
    "ArchiveHandle",
    "ArchiveInput",
    "EntryStage",
    "FormatConfigStage",
    "IniAstStage",
    "LuaAstStage",
    "LuaFormatStage",
    "LuaValidateStage",
    "MapStage",
    "StrAstStage",
    "TransformResult",
    "open_ini_from_big",
    "open_lua_from_big",
    "open_map_from_big",
    "open_str_from_big",
    "transform_archive",
]
