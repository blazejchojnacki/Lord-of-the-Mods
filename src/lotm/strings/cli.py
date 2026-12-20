"""
@file src/lotm/strings/cli.py
@brief Action-first command-line interface subcommands (`check`, `fix`, `inspect`) for lotm.strings.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import argparse
import difflib
import sys
from pathlib import Path

from lotm._io import LineEndingLiteral, decode_raw_bytes, write_atomic_text
from lotm.strings.diagnostics import (
    _discover_str_targets,
    inspect_str,
)
from lotm.strings.formatter import (
    StrFormatOptions,
    check_str_format,
)
from lotm.strings.parser import StrError, StrIoError, parse_str

EXIT_SUCCESS = 0
EXIT_ERROR = 1


def _options_from_args(args: argparse.Namespace) -> StrFormatOptions:
    """Construct `StrFormatOptions` from parsed CLI formatting flags."""
    if args.canonical:
        return StrFormatOptions.canonical()
    return StrFormatOptions(
        normalize_end_tokens=bool(args.normalize_ends),
        normalize_header_spacing=bool(args.normalize_headers),
        normalize_comments=bool(args.normalize_comments),
        coalesce_blank_lines=bool(args.coalesce_blank_lines),
    )


def _add_format_flags(parser: argparse.ArgumentParser) -> None:
    """Attach shared `.str` formatting option flags to a subparser."""
    parser.add_argument(
        "--normalize-ends",
        action="store_true",
        help="Normalize closing keywords (END, end) to canonical 'End'.",
    )
    parser.add_argument(
        "--normalize-headers",
        action="store_true",
        help="Collapse redundant whitespace in entry category and identifier headers.",
    )
    parser.add_argument(
        "--normalize-comments",
        action="store_true",
        help="Normalize comment prefixes ('//' or ';') to canonical '; '.",
    )
    parser.add_argument(
        "--coalesce-blank-lines",
        action="store_true",
        help="Collapse multiple consecutive blank lines into a single blank line.",
    )
    parser.add_argument(
        "--canonical",
        action="store_true",
        help="Enable all style normalization rules at once.",
    )


def _handle_check(args: argparse.Namespace) -> int:
    """Execute strictly read-only `lotm strings check` across a file or directory."""
    candidates = _discover_str_targets(args.target, recursive=not args.no_recursive)

    format_flags_set = bool(
        args.canonical
        or args.normalize_ends
        or args.normalize_headers
        or args.normalize_comments
        or args.coalesce_blank_lines
        or args.diff
    )
    check_format = bool(args.format or format_flags_set)
    check_warnings = bool(args.warnings)
    check_syntax = bool(args.syntax or not (check_format or check_warnings))
    opts = _options_from_args(args)

    syntax_errors: dict[Path, list[str]] = {}
    style_warnings: dict[Path, list[str]] = {}
    format_diffs: dict[Path, str] = {}

    for file_path in candidates:
        fatal_error = False
        if check_syntax or check_warnings:
            try:
                doc = parse_str(file_path, strict=False)
            except StrError as exc:
                syntax_errors[file_path] = [
                    f"Fatal error while processing {file_path}: {exc}"
                ]
                fatal_error = True
            else:
                if check_syntax and doc.errors:
                    syntax_errors[file_path] = list(doc.errors)
                if check_warnings:
                    warns = [
                        f"[{d.code}] line {d.line}: {d.message}"
                        for d in doc.validate()
                        if d.severity == "warning"
                    ]
                    if warns:
                        style_warnings[file_path] = warns

        if check_format and not fatal_error:
            try:
                is_clean, diff_text = check_str_format(
                    file_path, strict=False, options=opts
                )
            except StrError as exc:
                syntax_errors.setdefault(file_path, []).append(
                    f"Fatal error while processing {file_path}: {exc}"
                )
            else:
                if not is_clean:
                    format_diffs[file_path] = diff_text

    total_files = len(candidates)
    issue_files = set(syntax_errors) | set(style_warnings) | set(format_diffs)
    clean_files = total_files - len(issue_files)

    summary_parts = [f"Checked {total_files} file(s): {clean_files} clean"]
    if check_syntax or syntax_errors:
        summary_parts.append(f"{len(syntax_errors)} with syntax errors")
    if check_warnings:
        summary_parts.append(f"{len(style_warnings)} with warnings")
    if check_format:
        summary_parts.append(f"{len(format_diffs)} would reformat")
    lines: list[str] = [", ".join(summary_parts) + "."]

    for file_path in candidates:
        errs = syntax_errors.get(file_path, [])
        warns = style_warnings.get(file_path, [])
        file_diff = format_diffs.get(file_path)
        if not errs and not warns and file_diff is None:
            continue
        tags: list[str] = []
        if errs:
            tags.append(f"{len(errs)} error(s)")
        if warns:
            tags.append(f"{len(warns)} warning(s)")
        if file_diff is not None:
            tags.append("needs formatting")
        lines.append(f"\n[{file_path}] ({', '.join(tags)}):")
        for err in errs:
            lines.append(f"  - {err}")
        for warn in warns:
            lines.append(f"  - [warning] {warn}")
        if file_diff is not None and args.diff:
            lines.append(file_diff.rstrip("\n"))

    report_text = "\n".join(lines) + "\n"
    has_findings = bool(issue_files)

    if args.output:
        out_path = Path(args.output)
        write_atomic_text(out_path, report_text)
        print(f"Check report written to '{out_path}'.")
    else:
        stream = sys.stderr if has_findings else sys.stdout
        print(report_text, end="", file=stream)

    return EXIT_ERROR if has_findings else EXIT_SUCCESS


def _handle_fix(args: argparse.Namespace) -> int:
    """Execute mutating `lotm strings fix` across a file or directory."""
    do_format = bool(
        args.format
        or args.canonical
        or args.normalize_ends
        or args.normalize_headers
        or args.normalize_comments
        or args.coalesce_blank_lines
    )
    do_reencode = bool(args.to_utf8)

    if not (do_format or do_reencode):
        fix_parser: argparse.ArgumentParser = args._fix_parser
        fix_parser.print_help(sys.stdout)
        return EXIT_SUCCESS

    if args.target is None:
        raise StrIoError("Target file or directory path is required.")

    target = Path(args.target)
    candidates = _discover_str_targets(target, recursive=not args.no_recursive)

    if args.output and (target.is_dir() or len(candidates) != 1):
        raise StrError("--output can only be used when fixing a single .str file.")

    opts = _options_from_args(args)
    changed_count = 0

    for file_path in candidates:
        doc = parse_str(file_path, strict=args.strict)
        raw_bytes = file_path.read_bytes()
        original = decode_raw_bytes(raw_bytes)
        if do_format:
            new_text = doc.print(opts)
            target_line_ending: LineEndingLiteral | None = doc.source_line_ending
        else:
            new_text = original
            target_line_ending = None
        target_encoding = "utf-8" if do_reencode else doc.source_encoding
        text_changed = original != new_text
        encoding_changed = do_reencode and doc.source_encoding != "utf-8"
        changed = text_changed or encoding_changed

        if changed:
            changed_count += 1
            if args.diff and text_changed:
                diff_lines = difflib.unified_diff(
                    original.splitlines(keepends=True),
                    new_text.splitlines(keepends=True),
                    fromfile=f"{file_path} (original)",
                    tofile=f"{file_path} (formatted)",
                )
                print("".join(diff_lines), end="")

        if not args.dry_run:
            payload_text = (
                new_text
                if do_format
                else decode_raw_bytes(raw_bytes, normalize_newlines=False)
            )
            if args.output:
                dest_path = Path(args.output)
                write_atomic_text(
                    dest_path,
                    payload_text,
                    encoding=target_encoding,
                    line_ending=target_line_ending,
                )
            elif changed:
                write_atomic_text(
                    file_path,
                    payload_text,
                    encoding=target_encoding,
                    line_ending=target_line_ending,
                )

    if args.dry_run:
        print(f"Would format {changed_count} of {len(candidates)} file(s) (dry-run).")
    elif args.output:
        print(f"Formatted '{candidates[0]}' -> '{args.output}'.")
    else:
        print(f"Formatted {changed_count} of {len(candidates)} file(s).")

    return EXIT_SUCCESS


def _handle_inspect(args: argparse.Namespace) -> int:
    """Execute `lotm strings inspect` and print a structural summary."""
    report = inspect_str(args.file, strict=args.strict)

    print(f"File:            {report.file_path}")
    print(f"Entries:         {report.entry_count}")
    print(f"Top-Level Items: {report.total_top_level_items}")

    if report.category_counts:
        print("Category Breakdown:")
        for category, count in sorted(report.category_counts.items()):
            print(f"  {category}: {count}")

    if report.errors:
        print(f"Errors ({len(report.errors)}):", file=sys.stderr)
        for err in report.errors:
            print(f"  - {err}", file=sys.stderr)

    return EXIT_SUCCESS


def register_subparser(
    parent_subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> argparse.ArgumentParser:
    """
    Register the `strings` domain subtree (`check`, `fix`, `inspect`) on the umbrella CLI parser.

    Parameters
    ----------
    parent_subparsers : argparse._SubParsersAction[argparse.ArgumentParser]
        Top-level subparsers action from `lotm.cli`.

    Returns
    -------
    argparse.ArgumentParser
        Configured `strings` domain subparser with `check`, `fix`, and `inspect` commands.

    Examples
    --------
    >>> parser = argparse.ArgumentParser(prog="lotm")
    >>> subparsers = parser.add_subparsers(dest="domain", required=True)
    >>> str_sub = register_subparser(subparsers)
    >>> str_sub.prog
    'lotm strings'
    """
    str_parser = parent_subparsers.add_parser(
        "strings",
        help="Parse, check, fix, and inspect SAGE .str localization files.",
        description="SAGE engine localization (.str) utilities.",
    )
    subparsers = str_parser.add_subparsers(dest="command", required=True)

    check_parser = subparsers.add_parser(
        "check",
        help="Read-only syntax, warning, and formatting check for .str files or directories.",
    )
    check_parser.add_argument(
        "target",
        help="Path to a .str file or directory to check.",
    )
    check_parser.add_argument(
        "--no-recursive",
        action="store_true",
        help="Only check files directly inside target when target is a directory.",
    )
    check_parser.add_argument(
        "--syntax",
        action="store_true",
        help="Check for structural and header syntax errors.",
    )
    check_parser.add_argument(
        "--warnings",
        action="store_true",
        help="Check for localisation warnings such as duplicate keys.",
    )
    check_parser.add_argument(
        "--format",
        action="store_true",
        help="Check whether files match formatted output.",
    )
    check_parser.add_argument(
        "--diff",
        action="store_true",
        help="Display unified diffs for files needing formatting (implies --format).",
    )
    check_parser.add_argument(
        "-o",
        "--output",
        default=None,
        help="Optional output file path to write the check report.",
    )
    _add_format_flags(check_parser)
    check_parser.set_defaults(handler=_handle_check)

    fix_parser = subparsers.add_parser(
        "fix",
        help="Format or re-encode one or more .str files in-place or to a destination path.",
    )
    fix_parser.add_argument(
        "target",
        nargs="?",
        default=None,
        help="Path to a .str file or directory to format.",
    )
    fix_parser.add_argument(
        "--format",
        action="store_true",
        help="Apply lossless indentation formatting (combine with style flags for normalization).",
    )
    fix_parser.add_argument(
        "--to-utf8",
        action="store_true",
        help="Re-encode output as UTF-8 instead of preserving detected source encoding.",
    )
    fix_parser.add_argument(
        "--no-recursive",
        action="store_true",
        help="Only fix files directly inside target when target is a directory.",
    )
    fix_parser.add_argument(
        "-o",
        "--output",
        default=None,
        help="Destination file path (only valid for a single input file).",
    )
    fix_parser.add_argument(
        "--strict",
        action="store_true",
        help="Abort if any structural parse errors exist in an input file.",
    )
    fix_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview formatting changes without modifying files on disk.",
    )
    fix_parser.add_argument(
        "--diff",
        action="store_true",
        help="Print unified diffs for files that change.",
    )
    _add_format_flags(fix_parser)
    fix_parser.set_defaults(handler=_handle_fix, _fix_parser=fix_parser)

    inspect_parser = subparsers.add_parser(
        "inspect",
        help="Inspect a .str localization file and display category statistics.",
    )
    inspect_parser.add_argument(
        "file",
        help="Path to the .str file to inspect.",
    )
    inspect_parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail with an error if the inspected file contains structural issues.",
    )
    inspect_parser.set_defaults(handler=_handle_inspect)

    return str_parser
