"""
@file tools/delimiter_usage_report.py
@brief Standalone diagnostic tool to report delimiter usage across .ini, .inc, and .str files.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lotm.ini import (
    SUPPORTED_EXTENSIONS,
    ConstructFile,
    ConstructLevel,
    IniParseError,
    StrDocument,
    StrEntry,
    parse_ini,
    parse_str,
    recognize_structure,
)

_EQUALS_SUFFIX_RE = re.compile(r"\s*=\s*$")


@dataclass
class VariantStats:
    """
    Usage statistics for a specific (level, case_variant, equals_variant) combination.

    Attributes
    ----------
    count : int
        Total number of times this variant opened a level across scanned files.
    files : list[str]
        Distinct file paths where this variant occurred (capped at 4 entries internally
        so >3 files can be detected while only surfacing up to 3 in reports).
    """

    count: int = 0
    files: list[str] = field(default_factory=list)

    def record(self, file_label: str) -> None:
        """Record a single occurrence in `file_label`."""
        self.count += 1
        if file_label not in self.files and len(self.files) < 4:
            self.files.append(file_label)

    def to_dict(self) -> dict[str, Any]:
        """Serialize variant statistics for JSON output."""
        exceeds_cap = len(self.files) > 3
        return {
            "count": self.count,
            "distinct_file_cap_exceeded": exceeds_cap,
            "sample_files": [] if exceeds_cap else list(self.files),
        }


@dataclass
class DelimiterStats:
    """
    Aggregated usage statistics for a single canonical delimiter specification.

    Attributes
    ----------
    delimiter : str
        Canonical delimiter string (e.g., ``"Object"``, ``"Draw ="``, ``"OBJECT"``).
    source_kind : str
        Source table family (``"INI"`` or ``"STR"``).
    total_count : int
        Total level-opening occurrences across all variants.
    variants : dict[str, VariantStats]
        Keyed by ``"L<level>|<case_variant>|<equals_presence>"`` where ``equals_presence``
        is ``"with_equals"`` or ``"without_equals"``.
    """

    delimiter: str
    source_kind: str
    total_count: int = 0
    variants: dict[str, VariantStats] = field(default_factory=dict)

    def record_hit(
        self,
        level: int,
        case_variant: str,
        has_equals: bool,
        file_label: str,
    ) -> None:
        """Record a level-opening match for a schema level, case variant, and '=' presence."""
        eq_label = "with_equals" if has_equals else "without_equals"
        variant_key = f"L{level}|{case_variant}|{eq_label}"
        stats = self.variants.get(variant_key)
        if stats is None:
            stats = VariantStats()
            self.variants[variant_key] = stats
        stats.record(file_label)
        self.total_count += 1

    def to_dict(self) -> dict[str, Any]:
        """Serialize delimiter statistics into a JSON-compatible dictionary."""
        formatted_variants: dict[str, dict[str, Any]] = {}
        for key in sorted(self.variants.keys()):
            lvl_part, case_part, eq_part = key.split("|", 2)
            entry = self.variants[key].to_dict()
            entry["level"] = lvl_part
            entry["case_variant"] = case_part
            entry["equals_variant"] = eq_part
            formatted_variants[key] = entry
        return {
            "delimiter": self.delimiter,
            "source_kind": self.source_kind,
            "total_count": self.total_count,
            "variants": formatted_variants,
        }


def _strip_trailing_equals(text: str) -> tuple[str, bool]:
    """Return `(cleaned_text, had_trailing_equals)`."""
    cleaned = _EQUALS_SUFFIX_RE.sub("", text).strip()
    return cleaned, cleaned != text.strip()


def _normalize_token_key(text: str) -> str:
    """Return a case-folded key ignoring trailing '=' for matching schema delimiters."""
    cleaned, _ = _strip_trailing_equals(text)
    return " ".join(cleaned.lower().split())


def _extract_case_variant(block: ConstructLevel) -> tuple[str, bool]:
    """Extract `(case_variant, has_equals)` from a `ConstructLevel` node."""
    raw_class = block._class.strip()
    cleaned, had_eq = _strip_trailing_equals(raw_class)
    if not cleaned and block.canonical_class:
        cleaned, had_eq = _strip_trailing_equals(block.canonical_class)
    has_equals = had_eq or (not block.missing_equals and "=" in raw_class)
    return cleaned, has_equals


def _collect_ini_or_inc_hits(
    doc: ConstructFile,
    file_label: str,
    stats_map: dict[str, DelimiterStats],
    file_errors: list[str],
) -> None:
    """Walk a parsed `.ini` or `.inc` AST, tracking `start_level` and `ReplaceModule` shifts."""
    for err in doc.errors:
        file_errors.append(err)

    base_level = max(0, doc.start_level)

    def _walk(items: Any, depth_offset: int, replace_module_shift: int) -> None:
        for item in items:
            if not isinstance(item, ConstructLevel):
                continue

            # Mirror ConstructFile::get_lookup_level(): max(0, current_level - shift).
            effective_level = max(0, (base_level + depth_offset) - replace_module_shift)

            case_variant, has_equals = _extract_case_variant(item)
            norm_key = _normalize_token_key(case_variant)

            stat = stats_map.get(norm_key)
            if stat is None:
                stat = DelimiterStats(delimiter=case_variant, source_kind="INI")
                stats_map[norm_key] = stat
            stat.record_hit(
                level=effective_level,
                case_variant=case_variant,
                has_equals=has_equals,
                file_label=file_label,
            )

            next_shift = replace_module_shift
            if norm_key == "replacemodule":
                next_shift += 1

            _walk(item.items, depth_offset + 1, next_shift)

    _walk(doc.items, 0, 0)


def _collect_str_hits(
    doc: StrDocument,
    file_label: str,
    stats_map: dict[str, DelimiterStats],
    file_errors: list[str],
) -> None:
    """Collect `.str` localization category delimiters (`StrEntry.category`)."""
    for err in doc.errors:
        file_errors.append(err)

    for entry in doc.entries:
        if not isinstance(entry, StrEntry):
            continue
        category = entry.category.strip()
        if not category:
            continue
        cleaned, has_equals = _strip_trailing_equals(category)
        norm_key = f"str:{_normalize_token_key(cleaned)}"

        stat = stats_map.get(norm_key)
        if stat is None:
            stat = DelimiterStats(delimiter=cleaned, source_kind="STR")
            stats_map[norm_key] = stat
        stat.record_hit(
            level=0,
            case_variant=cleaned,
            has_equals=has_equals,
            file_label=file_label,
        )


def _iter_target_files(corpus_dir: Path, recursive: bool) -> list[Path]:
    """Return sorted `.ini`, `.inc`, and `.str` files under `corpus_dir`."""
    iterator = corpus_dir.rglob("*") if recursive else corpus_dir.glob("*")
    matched: list[Path] = []
    for path in iterator:
        if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS:
            matched.append(path)
    matched.sort(key=lambda p: str(p).lower())
    return matched


def analyze_corpus(
    corpus_dir: str | os.PathLike[str],
    *,
    recursive: bool = True,
) -> dict[str, Any]:
    """
    Analyze delimiter usage across `.ini`, `.inc`, and `.str` files in a directory.

    Parameters
    ----------
    corpus_dir : str | os.PathLike[str]
        Directory containing `.ini`, `.inc`, and/or `.str` files to inspect.
    recursive : bool, default=True
        Whether to search subdirectories recursively.

    Returns
    -------
    dict[str, Any]
        Structured diagnostic payload ready for JSON serialization and report rendering.

    Raises
    ------
    FileNotFoundError
        If `corpus_dir` does not exist or is not a directory.

    Examples
    --------
    >>> import tempfile
    >>> from pathlib import Path
    >>> with tempfile.TemporaryDirectory() as tmp:
    ...     p = Path(tmp) / "sample.ini"
    ...     _ = p.write_text("Weapon TestSword\\n  Damage = 10\\nEnd\\n", encoding="utf-8")
    ...     data = analyze_corpus(tmp)
    ...     data["summary"]["files_scanned"]
    1
    """
    root = Path(corpus_dir)
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Corpus directory not found: {root}")

    files = _iter_target_files(root, recursive=recursive)
    stats_map: dict[str, DelimiterStats] = {}
    file_records: list[dict[str, Any]] = []
    ext_counts: dict[str, int] = defaultdict(int)

    for file_path in files:
        ext = file_path.suffix.lower()
        ext_counts[ext] += 1
        file_label = file_path.relative_to(root).as_posix()
        file_errors: list[str] = []
        recognized_start_level: int | None = None

        try:
            if ext == ".str":
                str_doc = parse_str(file_path, strict=False)
                _collect_str_hits(str_doc, file_label, stats_map, file_errors)
                recognized_start_level = 0
            else:
                if ext == ".inc":
                    _, recognized_start_level = recognize_structure(file_path)
                else:
                    recognized_start_level = 0
                ini_doc = parse_ini(file_path, strict=False)
                _collect_ini_or_inc_hits(ini_doc, file_label, stats_map, file_errors)
        except IniParseError as exc:
            file_errors.append(str(exc))

        file_records.append(
            {
                "file": file_label,
                "extension": ext,
                "start_level": recognized_start_level,
                "errors": file_errors,
            }
        )

    sorted_delims = sorted(
        stats_map.values(),
        key=lambda d: (-d.total_count, d.source_kind, d.delimiter.lower()),
    )

    return {
        "corpus_dir": str(root.resolve()),
        "recursive": recursive,
        "summary": {
            "files_scanned": len(files),
            "by_extension": dict(sorted(ext_counts.items())),
            "unique_delimiters": len(sorted_delims),
            "files_with_errors": sum(1 for r in file_records if r["errors"]),
        },
        "delimiters": [d.to_dict() for d in sorted_delims],
        "files": file_records,
    }


def render_readable_report(report_data: dict[str, Any]) -> str:
    """
    Render a human-readable Markdown report from diagnostic data produced by `analyze_corpus`.

    Parameters
    ----------
    report_data : dict[str, Any]
        Diagnostic dictionary returned by `analyze_corpus` (or loaded from its JSON output).

    Returns
    -------
    str
        Formatted Markdown report showing per-delimiter counts split by level, case variant,
        and `=` presence variant, listing file paths only when a variant occurs in at most 3 files.

    Examples
    --------
    >>> text = render_readable_report({
    ...     "corpus_dir": "/tmp/mod",
    ...     "summary": {"files_scanned": 1, "by_extension": {".ini": 1}, "unique_delimiters": 1, "files_with_errors": 0},
    ...     "delimiters": [{
    ...         "delimiter": "Weapon",
    ...         "source_kind": "INI",
    ...         "total_count": 1,
    ...         "variants": {
    ...             "L0|Weapon|without_equals": {
    ...                 "count": 1,
    ...                 "distinct_file_cap_exceeded": False,
    ...                 "sample_files": ["weapon.ini"],
    ...                 "level": "L0",
    ...                 "case_variant": "Weapon",
    ...                 "equals_variant": "without_equals",
    ...             }
    ...         },
    ...     }],
    ...     "files": [],
    ... })
    >>> "## Delimiter Usage Report" in text
    True
    """
    summary = report_data.get("summary", {})
    lines: list[str] = [
        "## Delimiter Usage Report",
        "",
        f"- **Corpus:** `{report_data.get('corpus_dir', '')}`",
        f"- **Files Scanned:** {summary.get('files_scanned', 0)}",
        f"- **By Extension:** `{json.dumps(summary.get('by_extension', {}), sort_keys=True)}`",
        f"- **Unique Delimiters Observed:** {summary.get('unique_delimiters', 0)}",
        f"- **Files With Parser Errors:** {summary.get('files_with_errors', 0)}",
        "",
        "### Delimiters by Level, Case, and `=` Variant",
        "",
    ]

    delimiters = report_data.get("delimiters", [])
    if not delimiters:
        lines.append("_No delimiter level openings recorded._")
        return "\n".join(lines) + "\n"

    for delim_entry in delimiters:
        name = delim_entry["delimiter"]
        kind = delim_entry["source_kind"]
        total = delim_entry["total_count"]
        lines.append(f"#### `{name}` ({kind}) — total: {total}")

        variants = delim_entry.get("variants", {})
        for var_key in sorted(variants.keys()):
            v = variants[var_key]
            level_label = v.get("level", "L0")
            case_var = v["case_variant"]
            eq_var = v["equals_variant"]
            count = v["count"]
            exceeded = v.get("distinct_file_cap_exceeded", False)
            sample_files = v.get("sample_files", [])

            if exceeded:
                file_note = ">3 files"
            elif sample_files:
                file_note = ", ".join(f"`{f}`" for f in sample_files)
            else:
                file_note = "none"

            lines.append(
                f"- `{level_label}` | `{case_var}` (`{eq_var}`): **{count}** — files: {file_note}"
            )

        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _build_arg_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser for the delimiter usage reporter."""
    parser = argparse.ArgumentParser(
        description="Analyze delimiter usage across .ini, .inc, and .str files."
    )
    parser.add_argument(
        "corpus_dir",
        type=Path,
        help="Directory containing .ini, .inc, and .str files.",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=Path("delimiter_usage.json"),
        help="Path to write temporary/intermediate JSON output (default: delimiter_usage.json).",
    )
    parser.add_argument(
        "--report-out",
        type=Path,
        default=Path("delimiter_usage_report.md"),
        help="Path to write the human-readable Markdown report (default: delimiter_usage_report.md).",
    )
    parser.add_argument(
        "--no-recursive",
        action="store_true",
        help="Only scan files directly inside corpus_dir without recursing into subdirectories.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for generating JSON and human-readable delimiter usage reports."""
    args = _build_arg_parser().parse_args(argv)
    data = analyze_corpus(args.corpus_dir, recursive=not args.no_recursive)

    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(json.dumps(data, indent=2), encoding="utf-8")

    readable = render_readable_report(data)
    args.report_out.parent.mkdir(parents=True, exist_ok=True)
    args.report_out.write_text(readable, encoding="utf-8")

    # sys.stdout.write(readable)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
