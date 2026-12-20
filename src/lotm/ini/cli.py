"""
@file src/lotm/ini/cli.py
@brief Action-first command-line interface subcommands (`check`, `fix`, `inspect`) for lotm.ini.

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
from lotm.ini.diagnostics import (
    _discover_scan_targets,
    inspect_ini,
)
from lotm.ini.formatter import (
    IniFormatOptions,
    check_ini_format,
)
from lotm.ini.parser import IniError, IniIoError, IniParseError, parse_ini
from lotm.lua.formatter import LuaFormatOptions
from lotm.lua.parser import DEFAULT_LUA_VERSION, resolve_dialect

EXIT_SUCCESS = 0
EXIT_ERROR = 1


def _has_style_flags(args: argparse.Namespace) -> bool:
    """Return True if any INI formatting style normalization flag is enabled."""
    return bool(
        args.canonical
        or args.enforce_equals
        or args.normalize_ends
        or args.normalize_headers
        or args.normalize_equals
        or args.normalize_comments
        or args.coalesce_blank_lines
        or args.format_scripts
    )


def _options_from_args(args: argparse.Namespace) -> IniFormatOptions:
    """Construct `IniFormatOptions` from parsed CLI formatting flags."""
    dialect = resolve_dialect(args.lua_version)
    if args.canonical or getattr(args, "tidy", False):
        opts = IniFormatOptions.canonical()
        opts.lua_options = LuaFormatOptions.canonical(
            allow_ini_comments=True,
            dialect=dialect,
        )
        return opts
    format_scripts = bool(args.format_scripts)
    lua_options = (
        LuaFormatOptions(
            normalize_comments=bool(args.normalize_comments),
            coalesce_blank_lines=bool(args.coalesce_blank_lines),
            allow_ini_comments=True,
            dialect=dialect,
        )
        if format_scripts
        else None
    )
    return IniFormatOptions(
        enforce_equals=bool(args.enforce_equals),
        normalize_end_tokens=bool(args.normalize_ends),
        normalize_header_spacing=bool(args.normalize_headers),
        normalize_statement_equals=bool(args.normalize_equals),
        normalize_comments=bool(args.normalize_comments),
        coalesce_blank_lines=bool(args.coalesce_blank_lines),
        format_scripts=format_scripts,
        lua_options=lua_options,
    )


def _add_format_flags(parser: argparse.ArgumentParser) -> None:
    """Attach shared `.ini`/`.inc` style normalization flags to a subparser."""
    parser.add_argument(
        "--enforce-equals",
        action="store_true",
        help="Emit canonical '=' for delimiters that canonically expect '='.",
    )
    parser.add_argument(
        "--normalize-ends",
        action="store_true",
        help="Normalize closing keywords (END, end) to 'End' and script closures to 'EndScript'.",
    )
    parser.add_argument(
        "--normalize-headers",
        action="store_true",
        help="Collapse extra whitespace in block and script headers.",
    )
    parser.add_argument(
        "--normalize-equals",
        action="store_true",
        help="Normalize spacing around '=' in key-value statements to 'Key = Value'.",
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
        "--format-scripts",
        action="store_true",
        help="Format embedded BeginScript/EndScript Lua bodies using lotm.lua.",
    )
    parser.add_argument(
        "--lua-version",
        default=DEFAULT_LUA_VERSION,
        help=f"Target Lua dialect version for embedded BeginScript blocks (default: {DEFAULT_LUA_VERSION}).",
    )
    parser.add_argument(
        "--canonical",
        action="store_true",
        help="Enable all style normalization rules at once (including --format-scripts).",
    )


def _handle_check(args: argparse.Namespace) -> int:
    """Execute strictly read-only `lotm ini check` across a file or directory."""
    lua_dialect = resolve_dialect(args.lua_version)
    candidates = _discover_scan_targets(args.target, recursive=not args.no_recursive)

    format_flags_set = _has_style_flags(args) or bool(args.diff)
    check_format = bool(args.format or format_flags_set)
    check_warnings = bool(args.warnings)
    check_arity = bool(args.arity) and not check_warnings
    check_syntax = bool(
        args.syntax or not (check_format or check_warnings or check_arity)
    )
    opts = _options_from_args(args)

    syntax_errors: dict[Path, list[str]] = {}
    style_warnings: dict[Path, list[str]] = {}
    format_diffs: dict[Path, str] = {}

    for file_path in candidates:
        fatal_error = False
        if check_syntax or check_warnings or check_arity:
            try:
                doc = parse_ini(file_path, strict=False)
            except IniError as exc:
                syntax_errors[file_path] = [
                    f"Fatal error while processing {file_path}: {exc}"
                ]
                fatal_error = True
            else:
                diags = doc.validate(
                    validate_scripts=not bool(args.skip_scripts),
                    lua_dialect=lua_dialect,
                )
                if check_syntax:
                    errs = [
                        f"[{d.code}] line {d.line}: {d.message}"
                        for d in diags
                        if d.severity == "error"
                    ]
                    if errs:
                        syntax_errors[file_path] = errs
                if check_warnings:
                    warns = [
                        f"[{d.code}] line {d.line}: {d.message}"
                        for d in diags
                        if d.severity == "warning"
                    ]
                    if warns:
                        style_warnings[file_path] = warns
                elif check_arity:
                    warns = [
                        f"[{d.code}] line {d.line}: {d.message}"
                        for d in diags
                        if d.code == "arity-mismatch"
                    ]
                    if warns:
                        style_warnings[file_path] = warns

        if check_format and not fatal_error:
            try:
                is_clean, diff_text = check_ini_format(
                    file_path, strict=False, options=opts
                )
            except IniError as exc:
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
    if check_warnings or check_arity:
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
    """Execute mutating `lotm ini fix` across a file or directory."""
    do_format = bool(args.format or args.tidy or _has_style_flags(args))
    do_repair = bool(args.repair or args.unsafe_fixes or args.tidy)
    do_reencode = bool(args.to_utf8)

    if not (do_format or do_repair or do_reencode):
        fix_parser: argparse.ArgumentParser = args._fix_parser
        fix_parser.print_help(sys.stdout)
        return EXIT_SUCCESS

    if args.target is None:
        raise IniIoError("Target file or directory path is required.")

    target = Path(args.target)
    candidates = _discover_scan_targets(target, recursive=not args.no_recursive)

    if args.output and (target.is_dir() or len(candidates) != 1):
        raise IniError(
            "--output can only be used when fixing a single .ini or .inc file."
        )

    opts = _options_from_args(args)
    strict_parse = bool(args.strict and not do_repair)
    changed_count = 0

    for file_path in candidates:
        doc = parse_ini(file_path, strict=strict_parse)
        repairs = doc.repair(unsafe=bool(args.unsafe_fixes)) if do_repair else []
        raw_bytes = file_path.read_bytes()
        original = decode_raw_bytes(raw_bytes)
        if do_format or repairs:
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
                    tofile=f"{file_path} (fixed)",
                )
                print("".join(diff_lines), end="")

        if not args.dry_run:
            payload_text = (
                new_text
                if (do_format or repairs)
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
        print(f"Would fix {changed_count} of {len(candidates)} file(s) (dry-run).")
    elif args.output:
        print(f"Fixed '{candidates[0]}' -> '{args.output}'.")
    else:
        print(f"Fixed {changed_count} of {len(candidates)} file(s).")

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
    Register the `ini` domain subtree (`check`, `fix`, `inspect`) on the umbrella CLI parser.

    Parameters
    ----------
    parent_subparsers : argparse._SubParsersAction[argparse.ArgumentParser]
        Top-level subparsers action from `lotm.cli`.

    Returns
    -------
    argparse.ArgumentParser
        Configured `ini` domain subparser with `check`, `fix`, and `inspect` commands.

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
        help="Parse, check, fix, and inspect SAGE .ini and .inc files.",
        description="SAGE engine configuration (.ini, .inc) utilities.",
    )
    subparsers = ini_parser.add_subparsers(dest="command", required=True)

    check_parser = subparsers.add_parser(
        "check",
        help="Read-only syntax, arity, warning, and formatting check for .ini/.inc files or directories.",
    )
    check_parser.add_argument(
        "target",
        help="Path to a .ini/.inc file or directory to check.",
    )
    check_parser.add_argument(
        "--no-recursive",
        action="store_true",
        help="Only check files directly inside target when target is a directory.",
    )
    check_parser.add_argument(
        "--syntax",
        action="store_true",
        help="Check for structural parse and AST validation errors.",
    )
    check_parser.add_argument(
        "--skip-scripts",
        action="store_true",
        help="Skip validating embedded BeginScript/EndScript Lua bodies during syntax checks.",
    )
    check_parser.add_argument(
        "--format",
        action="store_true",
        help="Check whether files match formatted output.",
    )
    check_parser.add_argument(
        "--arity",
        action="store_true",
        help="Check for block header argument arity mismatches.",
    )
    check_parser.add_argument(
        "--warnings",
        action="store_true",
        help="Check all style warnings (arity mismatches and missing/unexpected '=').",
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
        help="Format, repair, or re-encode one or more .ini/.inc files.",
    )
    fix_parser.add_argument(
        "target",
        nargs="?",
        default=None,
        help="Path to a .ini/.inc file or directory to fix.",
    )
    fix_parser.add_argument(
        "--format",
        action="store_true",
        help="Apply lossless indentation formatting (combine with style flags for normalization).",
    )
    fix_parser.add_argument(
        "--repair",
        action="store_true",
        help="Apply safe non-destructive AST repairs (unclosed blocks, stray Ends, '=' placement).",
    )
    fix_parser.add_argument(
        "--unsafe-fixes",
        action="store_true",
        help="Implies --repair and moves excess header tokens into inline comments.",
    )
    fix_parser.add_argument(
        "--tidy",
        action="store_true",
        help="Shorthand for --canonical --repair (safe repairs only; never implies --unsafe-fixes).",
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
        help="Abort if structural parse errors exist when formatting without --repair.",
    )
    fix_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview changes without modifying files on disk.",
    )
    fix_parser.add_argument(
        "--diff",
        action="store_true",
        help="Print unified diffs for files whose text changes.",
    )
    _add_format_flags(fix_parser)
    fix_parser.set_defaults(handler=_handle_fix, _fix_parser=fix_parser)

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
