"""
@file tools/ini_schema_analyzer.py
@brief Unified INI/INC schema usage analyzer, editable schema exporter, and candidate evaluator CLI.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Sequence
from pathlib import Path

_REPO_ROOT = str(Path(__file__).resolve().parents[1])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from tools.schema_suite import (
    DEFAULT_SCHEMA_HEADER,
    analyze_candidate_schema,
    analyze_corpus,
    evaluate_candidate_schema,
    export_schema_python,
    load_baseline_corpus,
    load_candidate_schema,
    render_candidate_report,
    render_usage_report,
)


def _write_markdown_report(output_path: Path | None, content: str) -> None:
    """Write Markdown `content` to `output_path`, or print to stdout when omitted."""
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(content, encoding="utf-8")
        print(f"Report written to '{output_path}'.")
    else:
        print(content, end="" if content.endswith("\n") else "\n")


def _build_arg_parser() -> argparse.ArgumentParser:
    """Create the unified CLI argument parser for INI/INC schema tooling."""
    parser = argparse.ArgumentParser(
        prog="ini_schema_analyzer.py",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=(
            "Analyze INI/INC delimiter usage and header arity histograms, export built-in "
            "C++ schema tables into editable Python modules, and evaluate candidate schemas "
            "against a real corpus."
        ),
        epilog=(
            "Examples:\n"
            "  python tools/ini_schema_analyzer.py usage data/ini -o delimiter_usage_report.md\n"
            "  python tools/ini_schema_analyzer.py export candidate_schema.py\n"
            "  python tools/ini_schema_analyzer.py evaluate data/ini --schema candidate_schema.py "
            "--check-roundtrip -o schema_report.md\n"
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    usage_parser = subparsers.add_parser(
        "usage",
        help="Analyze delimiter usage and header arity across .ini and .inc files (Markdown output).",
    )
    usage_parser.add_argument(
        "corpus_dir",
        type=Path,
        help="Directory containing .ini and .inc files.",
    )
    usage_parser.add_argument(
        "--schema-header",
        type=Path,
        default=DEFAULT_SCHEMA_HEADER,
        help="Path to schema.hpp for group/level mapping (default: auto-detected include/ini/schema.hpp).",
    )
    usage_parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Optional Markdown report destination path (prints to stdout when omitted).",
    )
    usage_parser.add_argument(
        "--no-recursive",
        action="store_true",
        help="Only scan files directly inside corpus_dir without recursing into subdirectories.",
    )

    export_parser = subparsers.add_parser(
        "export",
        help="Export built-in C++ schema tables into an editable Python schema module.",
    )
    export_parser.add_argument(
        "out_py",
        type=Path,
        help="Destination .py file path to write.",
    )
    export_parser.add_argument(
        "--schema-header",
        type=Path,
        default=DEFAULT_SCHEMA_HEADER,
        help="Path to include/ini/schema.hpp (or schema_tables.hpp) (default: auto-detected).",
    )

    eval_parser = subparsers.add_parser(
        "evaluate",
        help="Evaluate a candidate Python schema against a corpus of .ini and .inc files.",
    )
    eval_parser.add_argument(
        "corpus_dir",
        type=Path,
        help="Directory containing .ini and .inc files to evaluate against.",
    )
    eval_parser.add_argument(
        "--schema",
        type=Path,
        required=True,
        metavar="SCHEMA_PY",
        help="Path to a Python file defining SCHEMA_GROUPS and optional OPTIONAL_LEVELS.",
    )
    eval_parser.add_argument(
        "--check-roundtrip",
        action="store_true",
        help="Re-parse candidate.print() under the candidate schema to verify idempotence.",
    )
    eval_parser.add_argument(
        "--strict-warnings",
        action="store_true",
        help="Treat style warning differences as failure exit code (1).",
    )
    eval_parser.add_argument(
        "--no-recursive",
        action="store_true",
        help="Only scan files directly inside corpus_dir without recursing into subdirectories.",
    )
    eval_parser.add_argument(
        "--max-diffs",
        type=int,
        default=30,
        help="Maximum number of divergent file sections rendered in the report (default: 30).",
    )
    eval_parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Optional Markdown report destination path (prints to stdout when omitted).",
    )

    return parser


def _cmd_usage(args: argparse.Namespace) -> int:
    """Execute the `usage` subcommand."""
    try:
        data = analyze_corpus(
            args.corpus_dir,
            recursive=not args.no_recursive,
            schema_header=args.schema_header,
        )
    except (FileNotFoundError, ValueError, OSError) as exc:
        print(f"Usage analysis failed: {exc}", file=sys.stderr)
        return 1

    report_md = render_usage_report(data)
    _write_markdown_report(args.output, report_md)
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    """Execute the `export` subcommand."""
    try:
        group_count = export_schema_python(
            args.out_py,
            schema_header=args.schema_header,
        )
    except (FileNotFoundError, ValueError, OSError) as exc:
        print(f"Schema export failed: {exc}", file=sys.stderr)
        return 1

    print(
        f"Exported {group_count} schema group(s) from '{args.schema_header}' "
        f"to '{args.out_py}'."
    )
    return 0


def _cmd_evaluate(args: argparse.Namespace) -> int:
    """Execute the `evaluate` subcommand."""
    try:
        candidate = load_candidate_schema(args.schema)
    except (FileNotFoundError, ValueError, TypeError, SyntaxError) as exc:
        print(f"Candidate schema load/validation failed: {exc}", file=sys.stderr)
        return 1

    static_report = analyze_candidate_schema(candidate)

    t_load = time.perf_counter()
    try:
        baseline_files = load_baseline_corpus(
            args.corpus_dir, recursive=not args.no_recursive
        )
    except FileNotFoundError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    load_ms = (time.perf_counter() - t_load) * 1000.0
    print(
        f"Loaded baseline for {len(baseline_files)} .ini/.inc file(s) in {load_ms:.1f} ms; "
        f"evaluating {len(candidate.groups)} candidate group(s) from '{candidate.source_path}'..."
    )

    evaluation = evaluate_candidate_schema(
        baseline_files,
        candidate,
        check_roundtrip=args.check_roundtrip,
        capture_diffs=True,
    )
    report_md = render_candidate_report(
        args.corpus_dir,
        candidate,
        static_report,
        evaluation,
        max_file_details=max(0, args.max_diffs),
    )
    _write_markdown_report(args.output, report_md)

    hard_count = len(evaluation.hard_failures)
    warn_count = len(evaluation.warning_only_diffs)
    print(
        f"Summary: {'SAFE' if evaluation.is_safe else 'UNSAFE'} — "
        f"{hard_count} hard failure(s), {warn_count} warning-only diff(s) "
        f"across {evaluation.files_evaluated} file(s) in {evaluation.elapsed_ms:.1f} ms."
    )
    if hard_count > 0 or (args.strict_warnings and warn_count > 0):
        return 1
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """
    Execute the unified INI/INC schema analysis, export, or candidate evaluation CLI.

    Parameters
    ----------
    argv : Sequence[str] | None, default=None
        Optional CLI arguments (defaults to `sys.argv[1:]`).

    Returns
    -------
    int
        Process exit code (`0` on success, `1` on error or unsafe candidate schema).
    """
    parser = _build_arg_parser()
    args = parser.parse_args(argv)

    if args.command == "usage":
        return _cmd_usage(args)
    if args.command == "export":
        return _cmd_export(args)
    return _cmd_evaluate(args)


if __name__ == "__main__":
    raise SystemExit(main())
