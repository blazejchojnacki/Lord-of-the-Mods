"""
@file src/lotm/workspace/__init__.py
@brief Cross-file workspace and BigOverlay indexing and reference-finding tools for lotm.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from .index import (
    ConstructDefinition,
    StrDefinition,
    WorkspaceIndex,
    index_workspace,
)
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
from .tracer import (
    ConstructReference,
    ConstructTraceResult,
    StrReference,
    StrTraceResult,
    UsageContext,
    collect_all_str_references,
    trace_construct_usage,
    trace_str_usage,
)

__all__ = [
    "ConstructDefinition",
    "ConstructReference",
    "ConstructTraceResult",
    "DefineDefinition",
    "DefineRefContext",
    "DefineReference",
    "FileIndexError",
    "IncludeReference",
    "IncludeStatus",
    "PreprocessorIndex",
    "StrDefinition",
    "StrReference",
    "StrTraceResult",
    "UsageContext",
    "WorkspaceEntry",
    "WorkspaceIndex",
    "WorkspaceInput",
    "WorkspaceSource",
    "collect_all_str_references",
    "find_define_references",
    "find_include_references",
    "index_preprocessor",
    "index_workspace",
    "trace_construct_usage",
    "trace_str_usage",
]
