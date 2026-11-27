"""
@file src/lotm/workspace/__init__.py
@brief Cross-file workspace and BigOverlay indexing and reference-finding tools for lotm.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from .preprocessor import (
    DefineDefinition,
    DefineRefContext,
    DefineReference,
    FileIndexError,
    IncludeReference,
    PreprocessorIndex,
    find_define_references,
    find_include_references,
    index_preprocessor,
)
from .sources import IncludeStatus, WorkspaceEntry, WorkspaceInput, WorkspaceSource

__all__ = [
    "DefineDefinition",
    "DefineRefContext",
    "DefineReference",
    "FileIndexError",
    "IncludeReference",
    "IncludeStatus",
    "PreprocessorIndex",
    "WorkspaceEntry",
    "WorkspaceInput",
    "WorkspaceSource",
    "find_define_references",
    "find_include_references",
    "index_preprocessor",
]
