"""
@file tools/schema_suite/reporter.py
@brief Markdown report renderers for corpus delimiter usage and candidate schema evaluation results.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from .analyzer import StaticSchemaReport
from .evaluator import CandidateEvaluation
from .loader import CandidateSchema
from .usage import _ARITY_BUCKETS, _format_variant_display


def _escape_inline_code(text: str) -> str:
    """Make text safe for single-backtick Markdown inline code spans."""
    return text.replace("`", "'")


def _escape_md_cell(text: str) -> str:
    """Escape pipe characters and backticks for Markdown table cells."""
    return _escape_inline_code(text).replace("|", "\\|")


def _format_file_note(entry: dict[str, Any]) -> str:
    """Format distinct sample file references with the `>3 files` cap."""
    if entry.get("distinct_file_cap_exceeded", False):
        return ">3 files"
    sample_files = entry.get("sample_files", [])
    if sample_files:
        return ", ".join(f"`{_escape_inline_code(str(f))}`" for f in sample_files)
    return "none"


def render_usage_report(report_data: dict[str, Any]) -> str:
    """
    Render a human-readable Markdown report grouped by schema group and level in `schema.hpp` order,
    including unused schema delimiters, an INI/INC arity template summary table, and per-delimiter
    variant and arity histograms.

    Parameters
    ----------
    report_data : dict[str, Any]
        Diagnostic dictionary returned by `analyze_corpus`.

    Returns
    -------
    str
        Formatted Markdown diagnostic report.
    """
    summary = report_data.get("summary", {})
    lines: list[str] = [
        "## Delimiter Usage Report",
        "",
        f"- **Corpus:** `{report_data.get('corpus_dir', '')}`",
        f"- **Files Scanned:** {summary.get('files_scanned', 0)}",
        f"- **By Extension:** `{json.dumps(summary.get('by_extension', {}), sort_keys=True)}`",
        f"- **Unique Delimiter Entries Observed (per group/level/case):** {summary.get('unique_delimiters', 0)}",
        f"- **Files With Parser Errors:** {summary.get('files_with_errors', 0)}",
    ]

    if summary.get("unused_ini_delimiters") is not None:
        lines.append(
            f"- **Unused INI/INC Schema Delimiters:** {summary['unused_ini_delimiters']}"
        )
    if summary.get("schema_extension_mismatch"):
        lines.append(
            "- **Warning:** Compiled `lotm._core` extension tables differ from `schema.hpp`. "
            "Rebuild/reinstall the Python package (`pip install --no-build-isolation --no-deps -e .`) "
            "so parsing uses the updated header."
        )
    lines.append("")

    unused_data = report_data.get("unused_delimiters", {})
    unused_ini = unused_data.get("ini")

    lines.append("### Unused Schema Delimiters")
    lines.append("")
    if unused_ini is None:
        lines.append("_No `.ini` or `.inc` files were scanned._")
        lines.append("")
    elif not unused_ini:
        lines.append("All declared INI/INC schema delimiters were used at least once.")
        lines.append("")
    else:
        lines.append(f"#### INI/INC ({len(unused_ini)} unused)")
        grouped_unused: dict[tuple[int, str, int, bool], list[str]] = defaultdict(list)
        for entry in unused_ini:
            g_key = (
                int(entry["schema_group"]),
                str(entry["schema_group_title"]),
                int(entry["schema_level"]),
                bool(entry.get("is_optional_level", False)),
            )
            grouped_unused[g_key].append(str(entry["delimiter"]))
        for (_grp_idx, grp_title, lvl_idx, is_opt), delim_list in sorted(
            grouped_unused.items()
        ):
            opt_tag = " [optional]" if is_opt else ""
            formatted = ", ".join(f"`{_escape_inline_code(d)}`" for d in delim_list)
            lines.append(f"- **{grp_title}** — `L{lvl_idx}`{opt_tag}: {formatted}")
        lines.append("")

    delimiters = report_data.get("delimiters", [])
    ini_delims_with_arity = [d for d in delimiters if d.get("arity_histogram")]
    if ini_delims_with_arity:
        lines.append("### Arity Template Summary (INI/INC)")
        lines.append("")
        lines.append(
            "| Group | Level | Delimiter | Total | 0 | 1 | 2 | 3+ | Template Hint |"
        )
        lines.append("|---|---|---|---:|---:|---:|---:|---:|---|")
        for delim_entry in ini_delims_with_arity:
            grp_label = str(delim_entry.get("schema_group_name") or "Unmapped")
            lvl_val = delim_entry.get("schema_level")
            lvl_col = f"L{lvl_val}" if lvl_val is not None else "-"
            if delim_entry.get("is_optional_level"):
                lvl_col += " (opt)"
            delim_col = _escape_md_cell(str(delim_entry["delimiter"]))
            total = int(delim_entry["total_count"])
            hist = delim_entry.get("arity_histogram") or {}
            counts = [int(hist.get(b, {}).get("count", 0)) for b in _ARITY_BUCKETS]
            hint = delim_entry.get("template_hint") or ""
            hint_col = f"`{_escape_md_cell(str(hint))}`" if hint else "-"
            lines.append(
                f"| `{_escape_md_cell(grp_label)}` | `{lvl_col}` | `{delim_col}` "
                f"| {total} | {counts[0]} | {counts[1]} | {counts[2]} | {counts[3]} "
                f"| {hint_col} |"
            )
        lines.append("")

    lines.append("---")
    lines.append("")

    if not delimiters:
        lines.append("_No delimiter level openings recorded._")
        return "\n".join(lines) + "\n"

    current_group_heading: str | None = None

    for delim_entry in delimiters:
        group_idx = delim_entry.get("schema_group")
        group_title = delim_entry.get("schema_group_title") or (
            f"Group {group_idx}" if group_idx is not None else "Unmapped"
        )

        if group_title != current_group_heading:
            if current_group_heading is not None:
                lines.append("---")
                lines.append("")
            lines.append(f"### {group_title}")
            lines.append("")
            current_group_heading = group_title

        name = str(delim_entry["delimiter"])
        cat = str(delim_entry.get("schema_category", "UNMAPPED"))
        opt_tag = " [optional]" if delim_entry.get("is_optional_level") else ""
        total = int(delim_entry["total_count"])
        hint = delim_entry.get("template_hint")
        hint_suffix = f" | template: `{_escape_inline_code(str(hint))}`" if hint else ""
        lines.append(
            f"#### `{_escape_inline_code(name)}` (`{_escape_inline_code(cat)}`{opt_tag}) "
            f"— total: {total}{hint_suffix}"
        )

        variants = delim_entry.get("variants", {})
        for var_key in sorted(
            variants.keys(),
            key=lambda k: (int(k.split("|", 1)[0]), k.split("|", 1)[1]),
        ):
            v = variants[var_key]
            level_label = v.get("level", "L0")
            has_eq = bool(v.get("has_equals", False))
            display_label = v.get("display_label") or _format_variant_display(
                name, has_eq
            )
            count = v["count"]
            file_note = _format_file_note(v)

            lines.append(
                f"- `{level_label}` | `{_escape_inline_code(str(display_label))}`: "
                f"**{count}** — files: {file_note}"
            )

        arity_hist = delim_entry.get("arity_histogram")
        if arity_hist:
            for bucket_key in _ARITY_BUCKETS:
                bucket = arity_hist.get(bucket_key)
                if not bucket:
                    continue
                b_count = bucket["count"]
                b_max = bucket.get("max_args")
                max_note = (
                    f" (max {b_max})"
                    if bucket_key == "3+" and isinstance(b_max, int) and b_max > 3
                    else ""
                )
                file_note = _format_file_note(bucket)
                sample_headers = bucket.get("sample_headers", [])
                if sample_headers:
                    rendered_samples = ", ".join(
                        f"`{_escape_inline_code(str(hdr))}`" for hdr in sample_headers
                    )
                    samples_note = f" — samples: {rendered_samples}"
                else:
                    samples_note = ""
                lines.append(
                    f"- Arity `{bucket_key}`{max_note}: **{b_count}** — "
                    f"files: {file_note}{samples_note}"
                )

        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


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
