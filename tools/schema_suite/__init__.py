"""
@file tools/schema_suite/__init__.py
@brief Modular INI/INC schema usage reporting, static analysis, and candidate evaluation suite for lotm::ini.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from .analyzer import (
    CrossGroupOverlap,
    GroupStaticReport,
    StaticSchemaReport,
    analyze_candidate_schema,
)
from .evaluator import (
    BaselineFile,
    CandidateEvaluation,
    FileDivergence,
    GroupUsageStats,
    evaluate_candidate_schema,
    load_baseline_corpus,
)
from .loader import (
    DEFAULT_SCHEMA_HEADER,
    CandidateSchema,
    DeclaredDelimiter,
    NamedSchemaGroup,
    SchemaCatalog,
    SchemaLocation,
    build_schema_catalog,
    export_schema_python,
    is_extension_in_sync,
    load_candidate_schema,
)
from .reporter import render_candidate_report, render_usage_report
from .usage import (
    ArityBucketStats,
    DelimiterStats,
    VariantStats,
    analyze_corpus,
)

__all__ = [
    "DEFAULT_SCHEMA_HEADER",
    "ArityBucketStats",
    "BaselineFile",
    "CandidateEvaluation",
    "CandidateSchema",
    "CrossGroupOverlap",
    "DeclaredDelimiter",
    "DelimiterStats",
    "FileDivergence",
    "GroupStaticReport",
    "GroupUsageStats",
    "NamedSchemaGroup",
    "SchemaCatalog",
    "SchemaLocation",
    "StaticSchemaReport",
    "VariantStats",
    "analyze_candidate_schema",
    "analyze_corpus",
    "build_schema_catalog",
    "evaluate_candidate_schema",
    "export_schema_python",
    "is_extension_in_sync",
    "load_baseline_corpus",
    "load_candidate_schema",
    "render_candidate_report",
    "render_usage_report",
]
