"""
@file src/lotm/workspace/__init__.py
@brief Cross-file workspace and BigOverlay indexing and reference-finding tools for lotm.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from .diagnostic_types import (
    CONSTRUCT_REFERENCE_PROPERTIES,
    ENGINE_ROOT_CLASSES,
    EXTERNAL_ENTRYPOINT_CLASSES,
    OBJECT_TEMPLATE_CLASSES,
    REFERENCEABLE_CONSTRUCT_CLASSES,
    ConstructRole,
    DuplicateConstructDiagnostic,
    DuplicateDefineDiagnostic,
    DuplicateStrDiagnostic,
    MissingConstructReference,
    MissingScriptReference,
    OverlayShadowDiagnostic,
    PatchedChildBlock,
    PatchedProperty,
    PropertyOverride,
    ScriptDiagnostic,
    ScriptReferenceKind,
    WorkspaceDiagnosticReport,
    classify_construct_role,
)
from .diagnostics import analyze_workspace
from .index import (
    ConstructDefinition,
    ScriptCallSite,
    StrDefinition,
    SubObjectReference,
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
from .sources import (
    IncludeStatus,
    ProgressCallback,
    WorkspaceCancelledError,
    WorkspaceDocumentsReleasedError,
    WorkspaceEntry,
    WorkspaceInput,
    WorkspacePhase,
    WorkspaceProgress,
    WorkspaceSource,
)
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
    "CONSTRUCT_REFERENCE_PROPERTIES",
    "ENGINE_ROOT_CLASSES",
    "EXTERNAL_ENTRYPOINT_CLASSES",
    "OBJECT_TEMPLATE_CLASSES",
    "REFERENCEABLE_CONSTRUCT_CLASSES",
    "ConstructDefinition",
    "ConstructReference",
    "ConstructRole",
    "ConstructTraceResult",
    "DefineDefinition",
    "DefineRefContext",
    "DefineReference",
    "DuplicateConstructDiagnostic",
    "DuplicateDefineDiagnostic",
    "DuplicateStrDiagnostic",
    "FileIndexError",
    "IncludeReference",
    "IncludeStatus",
    "MissingConstructReference",
    "MissingScriptReference",
    "OverlayShadowDiagnostic",
    "PatchedChildBlock",
    "PatchedProperty",
    "PreprocessorIndex",
    "ProgressCallback",
    "PropertyOverride",
    "ScriptCallSite",
    "ScriptDiagnostic",
    "ScriptReferenceKind",
    "StrDefinition",
    "StrReference",
    "StrTraceResult",
    "SubObjectReference",
    "UsageContext",
    "WorkspaceCancelledError",
    "WorkspaceDiagnosticReport",
    "WorkspaceDocumentsReleasedError",
    "WorkspaceEntry",
    "WorkspaceIndex",
    "WorkspaceInput",
    "WorkspacePhase",
    "WorkspaceProgress",
    "WorkspaceSource",
    "analyze_workspace",
    "classify_construct_role",
    "collect_all_str_references",
    "find_define_references",
    "find_include_references",
    "index_preprocessor",
    "index_workspace",
    "trace_construct_usage",
    "trace_str_usage",
]
