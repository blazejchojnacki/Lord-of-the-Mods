"""
@file src/lotm/ini/cli.py
@brief Command-line interface subcommands for the lotm.ini domain package.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from lotm.ini.diagnostics import (
    _discover_scan_targets,
    _scan_file_diagnostics,
    inspect_ini,
)
from lotm.ini.formatter import IniFormatOptions, format_ini
from lotm.ini.parser import IniParseError

EXIT_SUCCESS = 0
EXIT_ERROR = 1


def _handle_scan(args: argparse.Namespace) -> int:
    """Execute `lotm ini scan` across a target file or directory."""
    candidates = _discover_scan_targets(args.target)
    results: dict[Path, tuple[list[str], list[str]]] = {
        file_path: _scan_file_diagnostics(file_path, strict=False)
        for file_path in candidates
    }

    show_warnings = bool(args.show_warnings or args.warn_as_error)
    total_files = len(results)
    files_with_errors = {p: errs for p, (errs, _) in results.items() if errs}
    files_with_warnings = {p: warns for p, (_, warns) in results.items() if warns}
    clean_files = total_files - len(files_with_errors)

    summary = (
        f"Scanned {total_files} file(s): {clean_files} clean, "
        f"{len(files_with_errors)} with errors"
    )
    if show_warnings:
        summary += f", {len(files_with_warnings)} with warnings"
    summary += "."

    lines: list[str] = [summary]
    for file_path, (errs, warns) in results.items():
        active_warns = warns if show_warnings else []
        if not errs and not active_warns:
            continue
        header_parts: list[str] = []
        if errs:
            header_parts.append(f"{len(errs)} error(s)")
        if active_warns:
            header_parts.append(f"{len(active_warns)} warning(s)")
        lines.append(f"\n[{file_path}] ({', '.join(header_parts)}):")
        for err in errs:
            lines.append(f"  - {err}")
        for warn in active_warns:
            lines.append(f"  - [warning] {warn}")

    report_text = "\n".join(lines) + "\n"
    has_findings = bool(files_with_errors) or (
        show_warnings and bool(files_with_warnings)
    )

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(report_text, encoding="utf-8")
        print(f"Scan report written to '{out_path}'.")
    else:
        stream = sys.stderr if has_findings else sys.stdout
        print(report_text, end="", file=stream)

    if args.strict and files_with_errors:
        raise IniParseError(
            f"Strict scan failed: {len(files_with_errors)} file(s) contain structural errors."
        )
    if args.warn_as_error and files_with_warnings:
        raise IniParseError(
            f"Scan failed: {len(files_with_warnings)} file(s) contain style warnings."
        )

    return EXIT_SUCCESS


def _handle_format(args: argparse.Namespace) -> int:
    """Execute `lotm ini format` on a single configuration file."""
    source_path = Path(args.file)
    dest_path = Path(args.output) if args.output else source_path

    if args.canonical:
        opts = IniFormatOptions.canonical()
    else:
        opts = IniFormatOptions(
            enforce_equals=bool(args.enforce_equals),
            normalize_end_tokens=bool(args.normalize_ends),
            normalize_header_spacing=bool(args.normalize_headers),
            normalize_statement_equals=bool(args.normalize_equals),
            normalize_comments=bool(args.normalize_comments),
            coalesce_blank_lines=bool(args.coalesce_blank_lines),
        )

    format_ini(
        source_path,
        output_path=dest_path,
        strict=args.strict,
        options=opts,
    )

    if args.output:
        print(f"Formatted '{source_path}' -> '{dest_path}'.")
    else:
        print(f"Formatted '{source_path}' in-place.")
    return EXIT_SUCCESS


def _handle_inspect(args: argparse.Namespace) -> int:
    """Execute `lotm ini inspect` and print a structural summary."""
    report = inspect_ini(args.file, strict=args.strict)

    print(f"File:            {report.file_path}")
    print(f"Type:            {report.file_type}")
    print(f"Start Level:     {report.start_level}")
    print(f"Schemas:         {', '.join(report.schemas) if report.schemas else 'None'}")
    print(f"Defines:         {report.define_count}")
    print(f"Includes:        {report.include_count}")
    print(f"Top-Level Items: {report.total_top_level_items}")

    if report.block_counts:
        print("Block Breakdown:")
        for block_cls, count in sorted(report.block_counts.items()):
            print(f"  {block_cls}: {count}")

    if report.warnings and (args.show_warnings or args.warn_as_error):
        print(f"Warnings ({len(report.warnings)}):", file=sys.stderr)
        for warn in report.warnings:
            print(f"  - {warn}", file=sys.stderr)

    if report.errors:
        print(f"Errors ({len(report.errors)}):", file=sys.stderr)
        for err in report.errors:
            print(f"  - {err}", file=sys.stderr)

    if args.warn_as_error and report.warnings:
        raise IniParseError(
            f"Inspect failed: {len(report.warnings)} style warning(s) in '{report.file_path}'."
        )

    return EXIT_SUCCESS


def register_subparser(
    parent_subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> argparse.ArgumentParser:
    """
    Register the `ini` domain subtree (`scan`, `format`, `inspect`) on the umbrella CLI parser.

    Parameters
    ----------
    parent_subparsers : argparse._SubParsersAction[argparse.ArgumentParser]
        Top-level subparsers action from `lotm.cli`.

    Returns
    -------
    argparse.ArgumentParser
        Configured `ini` domain subparser with `scan`, `format`, and `inspect` commands.

    Examples
    --------
    >>> parser = argparse.ArgumentParser(prog="lotm")
    >>> subparsers = parser.add_subparsers(dest="domain", required=True)
    >>> ini_sub = register_subparser(subparsers)
    >>> ini_sub.prog
    'lotm ini'
    """
    ini_parser = parent_subparsers.add_parser(
        "ini",
        help="Parse, validate, format, and inspect SAGE .ini and .inc files.",
        description="SAGE engine configuration (.ini, .inc) utilities.",
    )
    subparsers = ini_parser.add_subparsers(dest="command", required=True)

    scan_parser = subparsers.add_parser(
        "scan",
        help="Scan a file or directory for delimiter and block nesting errors.",
    )
    scan_parser.add_argument(
        "target",
        help="Path to a .ini/.inc file or directory to scan recursively.",
    )
    scan_parser.add_argument(
        "-o",
        "--output",
        default=None,
        help="Optional output file path to write the diagnostic report.",
    )
    scan_parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit with a non-zero error code if any structural errors are found.",
    )
    scan_parser.add_argument(
        "--show-warnings",
        action="store_true",
        help="Include style warnings (such as missing '=' delimiters) in the scan report.",
    )
    scan_parser.add_argument(
        "--warn-as-error",
        action="store_true",
        help="Display style warnings and exit with a non-zero error code if any are found.",
    )
    scan_parser.set_defaults(handler=_handle_scan)

    format_parser = subparsers.add_parser(
        "format",
        help="Format a .ini or .inc file with normalized indentation.",
    )
    format_parser.add_argument(
        "file",
        help="Path to the configuration file to format.",
    )
    format_parser.add_argument(
        "-o",
        "--output",
        default=None,
        help="Destination file path (defaults to overwriting the input file in-place).",
    )
    format_parser.add_argument(
        "--strict",
        action="store_true",
        help="Abort formatting if any delimiter or level mismatch errors exist.",
    )
    format_parser.add_argument(
        "--enforce-equals",
        action="store_true",
        help="Emit canonical '=' for delimiters that canonically expect '='.",
    )
    format_parser.add_argument(
        "--normalize-ends",
        action="store_true",
        help="Normalize closing keywords (END, end) to 'End' and script closures to 'EndScript'.",
    )
    format_parser.add_argument(
        "--normalize-headers",
        action="store_true",
        help="Collapse extra whitespace in block and script headers.",
    )
    format_parser.add_argument(
        "--normalize-equals",
        action="store_true",
        help="Normalize spacing around '=' in key-value statements to 'Key = Value'.",
    )
    format_parser.add_argument(
        "--normalize-comments",
        action="store_true",
        help="Normalize comment prefixes ('//' or ';') to canonical '; '.",
    )
    format_parser.add_argument(
        "--coalesce-blank-lines",
        action="store_true",
        help="Collapse multiple consecutive blank lines into a single blank line.",
    )
    format_parser.add_argument(
        "--canonical",
        action="store_true",
        help="Enable all style normalization rules at once.",
    )
    format_parser.set_defaults(handler=_handle_format)

    inspect_parser = subparsers.add_parser(
        "inspect",
        help="Inspect a configuration file and display AST statistics.",
    )
    inspect_parser.add_argument(
        "file",
        help="Path to the .ini or .inc file to inspect.",
    )
    inspect_parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail with an error if the inspected file contains structural issues.",
    )
    inspect_parser.add_argument(
        "--show-warnings",
        action="store_true",
        help="Display style warnings detected while parsing the file.",
    )
    inspect_parser.add_argument(
        "--warn-as-error",
        action="store_true",
        help="Display style warnings and fail with an error if any are present.",
    )
    inspect_parser.set_defaults(handler=_handle_inspect)

    return ini_parser
