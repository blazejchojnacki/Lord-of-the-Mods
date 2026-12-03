"""
@file tools/schema_suite/analyzer.py
@brief Static pre-flight diffing, within-group conflict detection, and cross-group overlap analysis.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

from lotm.ini import DelimiterGroup

from .loader import CandidateSchema, NamedSchemaGroup

_WS_RE = re.compile(r"\s+")
_EQUALS_TOKEN_RE = re.compile(r"\s*=\s*")
_LEADING_EQUALS_RE = re.compile(r"^=\s*(.+)$")


@dataclass(frozen=True)
class GroupStaticReport:
    """
    Within-group static conflict report for a single named candidate group.

    Attributes
    ----------
    group_name : str
        Name of the candidate schema group.
    level_count : int
        Number of nesting levels declared in this group.
    optional_levels : tuple[int, ...]
        Sorted optional wrapper level indices in this group.
    delimiter_count : int
        Total number of delimiter specifications across all levels.
    same_level_duplicates : list[str]
        Duplicate delimiters appearing more than once on the same level.
    equals_mismatches : list[str]
        Delimiters appearing both with and without `=` on the same level.
    cross_level_shadows : list[str]
        Delimiters appearing on multiple levels inside the same group.
    """

    group_name: str
    level_count: int
    optional_levels: tuple[int, ...]
    delimiter_count: int
    same_level_duplicates: list[str] = field(default_factory=list)
    equals_mismatches: list[str] = field(default_factory=list)
    cross_level_shadows: list[str] = field(default_factory=list)

    @property
    def has_issues(self) -> bool:
        """Return True if any within-group duplicate, `=` mismatch, or shadow exists."""
        return bool(
            self.same_level_duplicates
            or self.equals_mismatches
            or self.cross_level_shadows
        )


@dataclass(frozen=True)
class CrossGroupOverlap:
    """
    Delimiter shared by two or more candidate groups at the same logical depth.

    Attributes
    ----------
    level : int
        Logical mandatory depth where the overlap occurs (`0` affects `.ini` and `.inc`; `>0` affects `.inc`).
    sample_raw : str
        Representative delimiter string.
    group_names : tuple[str, ...]
        Ordered candidate group names containing this delimiter at `level` (first wins recognition).
    """

    level: int
    sample_raw: str
    group_names: tuple[str, ...]


@dataclass(frozen=True)
class StaticSchemaReport:
    """
    Complete static pre-flight analysis of a candidate schema against built-in tables.

    Attributes
    ----------
    builtin_group_count : int
        Number of built-in INI/INC schema groups.
    candidate_group_count : int
        Number of named groups in the candidate schema.
    dropped_delimiters : list[str]
        Delimiters present in built-in schemas that are missing from the candidate schema.
    added_delimiters : list[str]
        New delimiters introduced in the candidate schema that are absent from built-in schemas.
    equals_expectation_changes : list[str]
        Delimiters present in both schemas whose `=` expectation set changed.
    group_reports : list[GroupStaticReport]
        Per-group internal conflict checks.
    cross_group_overlaps : list[CrossGroupOverlap]
        Same-logical-depth overlaps across distinct candidate groups (ordering-sensitive).
    """

    builtin_group_count: int
    candidate_group_count: int
    dropped_delimiters: list[str] = field(default_factory=list)
    added_delimiters: list[str] = field(default_factory=list)
    equals_expectation_changes: list[str] = field(default_factory=list)
    group_reports: list[GroupStaticReport] = field(default_factory=list)
    cross_group_overlaps: list[CrossGroupOverlap] = field(default_factory=list)


def _normalize_ws(text: str) -> str:
    """Collapse internal whitespace runs to single spaces."""
    return _WS_RE.sub(" ", text.strip())


def _canonical_key(raw_delim: str) -> tuple[str, str, bool]:
    """Return `(kind_tag, key_ci, expects_equals)` for static schema comparison."""
    norm = _normalize_ws(_EQUALS_TOKEN_RE.sub(" = ", raw_delim))
    leading = _LEADING_EQUALS_RE.match(norm)
    if leading:
        return ("SV", leading.group(1).strip().lower(), True)

    expects_eq = "=" in norm
    parts = [tok for tok in norm.split(" ") if tok != "="]
    return ("CC", " ".join(parts).lower(), expects_eq)


def _analyze_single_group(group: NamedSchemaGroup) -> GroupStaticReport:
    """Inspect a single candidate group for same-level duplicates, `=` mismatches, and shadows."""
    same_level_duplicates: list[str] = []
    equals_mismatches: list[str] = []
    levels_by_key: dict[tuple[str, str], list[tuple[int, str]]] = defaultdict(list)
    total_delims = 0

    for lvl_idx, level in enumerate(group.raw_levels):
        seen_on_level: dict[tuple[str, str], tuple[str, bool]] = {}
        for raw_delim in level:
            total_delims += 1
            kind_tag, key_ci, expects_eq = _canonical_key(raw_delim)
            dedup_key = (kind_tag, key_ci)
            if dedup_key in seen_on_level:
                prev_raw, prev_eq = seen_on_level[dedup_key]
                if prev_eq != expects_eq:
                    equals_mismatches.append(
                        f"L{lvl_idx}: '{prev_raw}' vs '{raw_delim}'"
                    )
                else:
                    same_level_duplicates.append(
                        f"L{lvl_idx}: '{raw_delim}' (duplicate of '{prev_raw}')"
                    )
                continue
            seen_on_level[dedup_key] = (raw_delim, expects_eq)
            levels_by_key[dedup_key].append((lvl_idx, raw_delim))

    cross_level_shadows: list[str] = []
    for _dedup_key, occurrences in sorted(levels_by_key.items()):
        distinct_levels = sorted({lvl for lvl, _ in occurrences})
        if len(distinct_levels) > 1:
            lvl_list = ", ".join(f"L{lvl}" for lvl in distinct_levels)
            cross_level_shadows.append(f"'{occurrences[0][1]}' appears at {lvl_list}")

    return GroupStaticReport(
        group_name=group.name,
        level_count=len(group.raw_levels),
        optional_levels=group.optional_levels,
        delimiter_count=total_delims,
        same_level_duplicates=same_level_duplicates,
        equals_mismatches=equals_mismatches,
        cross_level_shadows=cross_level_shadows,
    )


def analyze_candidate_schema(candidate: CandidateSchema) -> StaticSchemaReport:
    """
    Perform static pre-flight analysis comparing `candidate` against built-in C++ schemas.

    Parameters
    ----------
    candidate : CandidateSchema
        Loaded and prevalidated candidate schema.

    Returns
    -------
    StaticSchemaReport
        Inventory diff, per-group internal conflict reports, and cross-group overlaps.
    """
    builtin_count = DelimiterGroup.builtin_count()
    builtin_inventory: dict[tuple[str, str], tuple[str, set[bool]]] = {}

    for grp_idx in range(builtin_count):
        grp = DelimiterGroup.from_builtin(grp_idx)
        for level in grp:
            for raw_delim in level:
                kind_tag, key_ci, expects_eq = _canonical_key(raw_delim)
                dedup_key = (kind_tag, key_ci)
                if dedup_key not in builtin_inventory:
                    builtin_inventory[dedup_key] = (raw_delim, {expects_eq})
                else:
                    builtin_inventory[dedup_key][1].add(expects_eq)

    cand_inventory: dict[tuple[str, str], tuple[str, set[bool]]] = {}
    depth_to_groups: dict[tuple[int, str, str], tuple[str, list[str]]] = {}
    group_reports: list[GroupStaticReport] = []

    for group in candidate.groups:
        group_reports.append(_analyze_single_group(group))
        for lvl_idx, raw_level in enumerate(group.raw_levels):
            logical_depth = group.compiled.mandatory_depth_of(lvl_idx)
            for raw_delim in raw_level:
                kind_tag, key_ci, expects_eq = _canonical_key(raw_delim)
                dedup_key = (kind_tag, key_ci)
                if dedup_key not in cand_inventory:
                    cand_inventory[dedup_key] = (raw_delim, {expects_eq})
                else:
                    cand_inventory[dedup_key][1].add(expects_eq)

                overlap_key = (logical_depth, kind_tag, key_ci)
                if overlap_key not in depth_to_groups:
                    depth_to_groups[overlap_key] = (raw_delim, [group.name])
                elif group.name not in depth_to_groups[overlap_key][1]:
                    depth_to_groups[overlap_key][1].append(group.name)

    dropped = sorted(
        sample
        for key, (sample, _) in builtin_inventory.items()
        if key not in cand_inventory
    )
    added = sorted(
        sample
        for key, (sample, _) in cand_inventory.items()
        if key not in builtin_inventory
    )

    eq_changes: list[str] = []
    for key, (base_sample, base_eqs) in sorted(builtin_inventory.items()):
        if key in cand_inventory:
            cand_sample, cand_eqs = cand_inventory[key]
            if base_eqs != cand_eqs:
                eq_changes.append(
                    f"'{base_sample}' (builtin expects_eq={sorted(base_eqs)}) -> "
                    f"'{cand_sample}' (candidate expects_eq={sorted(cand_eqs)})"
                )

    overlaps = [
        CrossGroupOverlap(
            level=logical_depth,
            sample_raw=sample_raw,
            group_names=tuple(names),
        )
        for (logical_depth, _kind_tag, _key_ci), (sample_raw, names) in sorted(
            depth_to_groups.items()
        )
        if len(names) > 1
    ]

    return StaticSchemaReport(
        builtin_group_count=builtin_count,
        candidate_group_count=len(candidate.groups),
        dropped_delimiters=dropped,
        added_delimiters=added,
        equals_expectation_changes=eq_changes,
        group_reports=group_reports,
        cross_group_overlaps=overlaps,
    )
