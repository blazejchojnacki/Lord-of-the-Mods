"""
@file src/lotm/big/__init__.py
@brief Unified public API for BIG archive features.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from lotm._core.big import BigArchive as BigArchive
from lotm._core.big import BigArchiveError as BigArchiveError
from lotm._core.big import BigCancelledError as BigCancelledError
from lotm._core.big import BigDiff as BigDiff
from lotm._core.big import BigDiffModifiedEntry as BigDiffModifiedEntry
from lotm._core.big import BigDiffResult as BigDiffResult
from lotm._core.big import BigEntry as BigEntry
from lotm._core.big import BigEntryNotFoundError as BigEntryNotFoundError
from lotm._core.big import BigFormatError as BigFormatError
from lotm._core.big import BigOverlay as BigOverlay
from lotm._core.big import BigOverlayEntry as BigOverlayEntry
from lotm._core.big import BigOverwriteEntry as BigOverwriteEntry
from lotm._core.big import BigPacker as BigPacker
from lotm._core.big import BigSecurityError as BigSecurityError
from lotm._core.big import ProgressReport as ProgressReport

from .differ import create_patch as create_patch
from .differ import create_patch_to_memory as create_patch_to_memory
from .differ import diff as diff
from .overlay import load_overlay as load_overlay
from .packer import pack as pack
from .packer import pack_to_memory as pack_to_memory
from .unpacker import find_overwrites as find_overwrites
from .unpacker import unpack as unpack

__all__ = [
    "BigArchive",
    "BigArchiveError",
    "BigCancelledError",
    "BigDiff",
    "BigDiffModifiedEntry",
    "BigDiffResult",
    "BigEntry",
    "BigEntryNotFoundError",
    "BigFormatError",
    "BigOverlay",
    "BigOverlayEntry",
    "BigOverwriteEntry",
    "BigPacker",
    "BigSecurityError",
    "ProgressReport",
    "create_patch",
    "create_patch_to_memory",
    "diff",
    "find_overwrites",
    "load_overlay",
    "pack",
    "pack_to_memory",
    "unpack",
]
