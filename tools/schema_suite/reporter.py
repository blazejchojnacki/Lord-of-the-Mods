"""
@file tools/schema_suite/reporter.py
@brief Markdown report renderer for static schema diffs and corpus evaluation results.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from pathlib import Path

from .analyzer import StaticSchemaReport
from .evaluator import CandidateEvaluation
from .loader import CandidateSchema


def render_candidate_report(
    corpus_dir: Path,
    candidate: CandidateSchema,
    static_report: StaticSchemaReport,
    evaluation: CandidateEvaluation,
    *,
    max_file_details: int = 30,
) -> str:
    """
    Render a comprehensive Markdown report combining static schema analysis and corpus diffs.

    Parameters
    ----------
    corpus_dir : Path
        Root directory of the evaluated corpus.
    candidate : CandidateSchema
        Loaded candidate schema metadata.
    static_report : StaticSchemaReport
        Pre-flight static inventory diff, internal conflict, and overlap analysis.
    evaluation : CandidateEvaluation
        Corpus comparison results and per-group usage counts.
    max_file_details : int, default=30
        Maximum number of divergent file sections to render in full.

    Returns
    -------
    str
        Formatted Markdown diagnostic report.
    """
    verdict = "SAFE" if evaluation.is_safe else "UNSAFE"
    hard = evaluation.hard_failures
    warn_only = evaluation.warning_only_diffs

    lines: list[str] = [
        "## Candidate Schema Evaluation Report",
        "",
        f"- **Verdict:** **{verdict}**",
        f"- **Candidate Schema:** `{candidate.source_path}`",
        f"- **Corpus:** `{corpus_dir.resolve()}`",
        (
            f"- **Groups:** {static_report.candidate_group_count} "
            f"(built-in baseline: {static_report.builtin_group_count})"
        ),
        f"- **Files Evaluated:** {evaluation.files_evaluated}",
        f"- **Baseline Fatal Files Skipped:** {evaluation.baseline_fatal_skipped}",
        f"- **Hard Failures (Errors / AST Drift / Start Level / Roundtrip):** {len(hard)}",
        f"- **Warning-Only Differences:** {len(warn_only)}",
        f"- **Elapsed:** {evaluation.elapsed_ms:.1f} ms",
        "",
        "### Static Schema Diff vs. Built-In Baseline",
        "",
        f"- **Dropped delimiters:** {len(static_report.dropped_delimiters)}",
    ]

    for item in static_report.dropped_delimiters:
        lines.append(f"  - `{item}`")
    lines.append(f"- **Added delimiters:** {len(static_report.added_delimiters)}")
    for item in static_report.added_delimiters:
        lines.append(f"  - `{item}`")
    lines.append(
        f"- **`=` expectation changes:** {len(static_report.equals_expectation_changes)}"
    )
    for item in static_report.equals_expectation_changes:
        lines.append(f"  - {item}")
    lines.append("")

    groups_with_issues = [g for g in static_report.group_reports if g.has_issues]
    lines.append("### Within-Group Static Conflicts")
    lines.append("")
    if not groups_with_issues:
        lines.append(
            "No within-group duplicates, `=` mismatches, or cross-level shadows."
        )
        lines.append("")
    else:
        for grp_rep in groups_with_issues:
            opt_suffix = (
                f", optional: {list(grp_rep.optional_levels)}"
                if grp_rep.optional_levels
                else ""
            )
            lines.append(
                f"#### `{grp_rep.group_name}` (levels: {grp_rep.level_count}{opt_suffix})"
            )
            for dup in grp_rep.same_level_duplicates:
                lines.append(f"- Duplicate: {dup}")
            for mismatch in grp_rep.equals_mismatches:
                lines.append(f"- `=` mismatch: {mismatch}")
            for shadow in grp_rep.cross_level_shadows:
                lines.append(f"- Cross-level shadow: {shadow}")
            lines.append("")

    lines.append("### Cross-Group Same-Depth Overlaps (Order-Sensitive)")
    lines.append("")
    if not static_report.cross_group_overlaps:
        lines.append("No same-depth overlaps across candidate groups.")
        lines.append("")
    else:
        lines.append("| Depth | Delimiter | Matching Groups (First Wins) |")
        lines.append("|---|---|---|")
        for ov in static_report.cross_group_overlaps:
            grp_chain = " -> ".join(f"`{name}`" for name in ov.group_names)
            lines.append(f"| `D{ov.level}` | `{ov.sample_raw}` | {grp_chain} |")
        lines.append("")

    lines.append("### Named Group Usage")
    lines.append("")
    lines.append(
        "| Group | Levels | Optional Levels | Files Matched | Top-Level Blocks | Status |"
    )
    lines.append("|---|---:|---|---:|---:|---|")
    for stat in evaluation.group_usage:
        status = "ACTIVE" if stat.files_matched > 0 else "UNUSED"
        opt_col = (
            ", ".join(f"L{idx}" for idx in stat.optional_levels)
            if stat.optional_levels
            else "-"
        )
        lines.append(
            f"| `{stat.group_name}` | {stat.level_count} | {opt_col} | "
            f"{stat.files_matched} | {stat.top_level_blocks} | {status} |"
        )
    lines.append("")

    lines.append("### Corpus Divergences")
    lines.append("")
    if not evaluation.divergences:
        lines.append("Zero divergences detected against the built-in schema baseline.")
        return "\n".join(lines) + "\n"

    shown = evaluation.divergences[:max_file_details]
    for div in shown:
        tags: list[str] = []
        if div.fatal_error:
            tags.append("FATAL")
        if div.new_errors:
            tags.append(f"+{len(div.new_errors)} err")
        if div.resolved_errors:
            tags.append(f"-{len(div.resolved_errors)} err")
        if div.ast_changed:
            tags.append("AST_DIFF")
        if div.start_level_changed:
            tags.append(
                f"START_LVL {div.baseline_start_level}->{div.candidate_start_level}"
            )
        if div.warnings_changed:
            tags.append("WARN_DIFF")
        if div.roundtrip_failed:
            tags.append("ROUNDTRIP_FAIL")

        lines.append(f"#### `{div.rel_path}` ({', '.join(tags)})")
        if div.fatal_error:
            lines.append(f"- Fatal exception: `{div.fatal_error}`")
        for err in div.new_errors:
            lines.append(f"- New error: `{err}`")
        for err in div.resolved_errors:
            lines.append(f"- Resolved error: `{err}`")
        if div.diff_excerpt:
            lines.append("")
            lines.append("```diff")
            lines.append(div.diff_excerpt)
            lines.append("```")
        lines.append("")

    omitted = len(evaluation.divergences) - len(shown)
    if omitted > 0:
        lines.append(f"_... and {omitted} additional divergent file(s) omitted._")

    return "\n".join(lines).rstrip() + "\n"
