"""
@file tools/schema_suite/__init__.py
@brief Modular schema experimentation, static analysis, and corpus evaluation suite for lotm::ini.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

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
    NamedSchemaGroup,
    export_schema_python,
    load_candidate_schema,
)
from .reporter import render_candidate_report

__all__ = [
    "DEFAULT_SCHEMA_HEADER",
    "BaselineFile",
    "CandidateEvaluation",
    "CandidateSchema",
    "CrossGroupOverlap",
    "FileDivergence",
    "GroupStaticReport",
    "GroupUsageStats",
    "NamedSchemaGroup",
    "StaticSchemaReport",
    "analyze_candidate_schema",
    "evaluate_candidate_schema",
    "export_schema_python",
    "load_baseline_corpus",
    "load_candidate_schema",
    "render_candidate_report",
]
