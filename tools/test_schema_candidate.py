"""
@file tools/test_schema_candidate.py
@brief CLI entry point for exporting and validating candidate INI/INC schemas against a corpus.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later

Usage Workflow
--------------
1. Export the current built-in C++ schema (`include/ini/schema.hpp` into an editable, commentable Python file:

       python tools/test_schema_candidate.py --export-schema candidate_schema.py

2. Edit `candidate_schema.py` freely:
   - Rename groups (dictionary keys in `SCHEMA_GROUPS`).
   - Fuse groups by combining their level lists.
   - Split a group into multiple named entries in `SCHEMA_GROUPS`.
   - Move delimiters between levels, toggle trailing/leading `'='`, or comment out
     individual delimiters or entire groups with `#`.
   - Mark optional wrapper levels per group in `OPTIONAL_LEVELS` (must be interior
     levels: neither `0` nor the final level of the group).

   Expected Python format inside the candidate schema file::

       SCHEMA_GROUPS: dict[str, list[list[str]]] = {
           "Object": [
               ["Object", "ChildObject", "ObjectReskin"],          # L0
               ["AddModule", "ReplaceModule", "InheritableModule"], # L1 (optional)
               ["Draw =", "Body =", "Behavior ="],                 # L2
               ["= OVERRIDE", "= FCurve"],                         # L3
               ["Animation =", "UnitSpecificSounds"],              # L4
           ],
       }

       OPTIONAL_LEVELS: dict[str, list[int]] = {
           "Object": [1],
       }

3. Validate the candidate schema against a directory of `.ini` / `.inc` files without
   modifying or recompiling C++ `schema.hpp`:

       python tools/test_schema_candidate.py <corpus_dir> --schema candidate_schema.py

4. Optional flags:
   - `--check-roundtrip` : Re-parse `candidate.print()` under the candidate schema to
                           verify serialization idempotence.
   - `--strict-warnings` : Return exit code 1 if style warnings differ from baseline.
   - `--no-recursive`    : Inspect only files directly inside `<corpus_dir>`.
   - `--max-diffs N`     : Cap the number of per-file diff sections in the report (default: 30).
   - `-o <report.md>`    : Write the full Markdown report to a file instead of stdout.

Exit Codes
----------
- `0` : Export succeeded, or candidate schema produced zero hard failures against baseline.
- `1` : Schema validation error, hard corpus failure (new error, fatal exception, AST drift,
        `start_level` shift, or roundtrip fault), or warning drift under `--strict-warnings`.
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Sequence
from pathlib import Path

_TOOLS_DIR = str(Path(__file__).resolve().parent)
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

from schema_suite import (  # noqa: E402
    DEFAULT_SCHEMA_HEADER,
    analyze_candidate_schema,
    evaluate_candidate_schema,
    export_schema_python,
    load_baseline_corpus,
    load_candidate_schema,
    render_candidate_report,
)


def _build_arg_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser for candidate schema export and corpus evaluation."""
    parser = argparse.ArgumentParser(
        prog="test_schema_candidate.py",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=(
            "Export built-in C++ INI/INC schema tables into an editable Python file and "
            "verify candidate schema changes (renaming, fusing, splitting, optional levels) "
            "against a real corpus via ConstructFile.construct_with_metadata()."
        ),
        epilog=(
            "Examples:\n"
            "  python tools/test_schema_candidate.py --export-schema candidate_schema.py\n"
            "  python tools/test_schema_candidate.py data/ini --schema candidate_schema.py\n"
            "  python tools/test_schema_candidate.py data/ini --schema candidate_schema.py "
            "--check-roundtrip -o schema_report.md\n"
        ),
    )
    parser.add_argument(
        "corpus_dir",
        nargs="?",
        type=Path,
        default=None,
        help="Directory containing .ini and .inc files to test against (required with --schema).",
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--export-schema",
        type=Path,
        metavar="OUT_PY",
        help="Export built-in schema tables into an editable Python schema file and exit.",
    )
    mode.add_argument(
        "--schema",
        type=Path,
        metavar="SCHEMA_PY",
        help="Path to a Python file defining SCHEMA_GROUPS and optional OPTIONAL_LEVELS.",
    )
    parser.add_argument(
        "--schema-header",
        type=Path,
        default=DEFAULT_SCHEMA_HEADER,
        help=(
            "Path to include/ini/schema.hpp (or schema_tables.hpp) used by --export-schema "
            "(default: auto-detected include/ini/schema.hpp)."
        ),
    )
    parser.add_argument(
        "--no-recursive",
        action="store_true",
        help="Only scan files directly inside corpus_dir without recursing into subdirectories.",
    )
    parser.add_argument(
        "--check-roundtrip",
        action="store_true",
        help="Re-parse candidate.print() under the candidate schema to verify idempotence.",
    )
    parser.add_argument(
        "--strict-warnings",
        action="store_true",
        help="Treat style warning differences as failure exit code (1).",
    )
    parser.add_argument(
        "--max-diffs",
        type=int,
        default=30,
        help="Maximum number of divergent file sections rendered in the report (default: 30).",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Optional Markdown report destination path (prints to stdout when omitted).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """
    Execute the candidate schema export or corpus validation workflow.

    Parameters
    ----------
    argv : Sequence[str] | None, default=None
        Optional CLI arguments (defaults to `sys.argv[1:]`).

    Returns
    -------
    int
        Process exit code (`0` on success/safe candidate, `1` on validation or corpus failure).
    """
    parser = _build_arg_parser()
    args = parser.parse_args(argv)

    if args.export_schema is not None:
        try:
            group_count = export_schema_python(
                args.export_schema,
                schema_header=args.schema_header,
            )
        except (FileNotFoundError, ValueError, OSError) as exc:
            print(f"Schema export failed: {exc}", file=sys.stderr)
            return 1
        print(
            f"Exported {group_count} schema group(s) from '{args.schema_header}' "
            f"to '{args.export_schema}'."
        )
        return 0

    if args.corpus_dir is None:
        parser.error("corpus_dir is required when using --schema.")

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

    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(report_md, encoding="utf-8")
        print(f"Report written to '{args.output}'.")
    else:
        print(report_md)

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


if __name__ == "__main__":
    raise SystemExit(main())
