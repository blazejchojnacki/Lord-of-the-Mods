"""
@file src/lotm/lua/cli.py
@brief Action-first command-line interface subcommands (`check`, `fix`, `inspect`) for lotm.lua.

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
from lotm.lua.diagnostics import (
    _discover_lua_targets,
    inspect_lua,
    lint_lua,
    validate_lua,
)
from lotm.lua.formatter import (
    LuaFormatOptions,
    check_lua_format,
    minify_lua,
)
from lotm.lua.parser import (
    DEFAULT_LUA_VERSION,
    LuaError,
    LuaIoError,
    LuaParseError,
    parse_lua,
    resolve_dialect,
)

EXIT_SUCCESS = 0
EXIT_ERROR = 1


def _has_style_flags(args: argparse.Namespace) -> bool:
    """Return True if any Lua formatting style flag is enabled."""
    return bool(
        args.canonical
        or args.no_expand_blocks
        or args.no_operator_spacing
        or args.normalize_comments
        or args.coalesce_blank_lines
    )


def _options_from_args(args: argparse.Namespace) -> LuaFormatOptions:
    """Construct `LuaFormatOptions` from parsed CLI flags."""
    dialect = resolve_dialect(args.lua_version)
    allow_ini = bool(args.allow_ini_comments)
    if args.canonical:
        return LuaFormatOptions.canonical(
            allow_ini_comments=allow_ini,
            dialect=dialect,
        )
    return LuaFormatOptions(
        expand_single_line_blocks=not bool(args.no_expand_blocks),
        normalize_operator_spacing=not bool(args.no_operator_spacing),
        normalize_comments=bool(args.normalize_comments),
        coalesce_blank_lines=bool(args.coalesce_blank_lines),
        allow_ini_comments=allow_ini,
        dialect=dialect,
    )


def _add_format_flags(parser: argparse.ArgumentParser) -> None:
    """Attach shared `.lua` formatting and dialect option flags to a subparser."""
    parser.add_argument(
        "--lua-version",
        default=DEFAULT_LUA_VERSION,
        help=f"Target Lua dialect version (default: {DEFAULT_LUA_VERSION}).",
    )
    parser.add_argument(
        "--allow-ini-comments",
        action="store_true",
        help="Treat ';' and '//' outside strings as SAGE INI line comments.",
    )
    parser.add_argument(
        "--no-expand-blocks",
        action="store_true",
        help="Preserve valid single-line control blocks on one line instead of expanding.",
    )
    parser.add_argument(
        "--no-operator-spacing",
        action="store_true",
        help="Preserve original horizontal spacing around operators and punctuation.",
    )
    parser.add_argument(
        "--normalize-comments",
        action="store_true",
        help="Normalise spacing after comment markers (--, ;, //).",
    )
    parser.add_argument(
        "--coalesce-blank-lines",
        action="store_true",
        help="Collapse multiple consecutive blank lines into a single blank line.",
    )
    parser.add_argument(
        "--canonical",
        action="store_true",
        help="Enable all Lua style normalisation rules at once.",
    )


def _handle_check(args: argparse.Namespace) -> int:
    """Execute strictly read-only `lotm lua check` across a file or directory."""
    dialect = resolve_dialect(args.lua_version)
    allow_ini = bool(args.allow_ini_comments)
    candidates = _discover_lua_targets(args.target, recursive=not args.no_recursive)

    format_flags_set = _has_style_flags(args) or bool(args.diff)
    check_format = bool(args.format or format_flags_set)
    check_lint = bool(args.lint)
    check_syntax = bool(args.syntax or not (check_format or check_lint))
    opts = _options_from_args(args)

    syntax_errors: dict[Path, list[str]] = {}
    lint_warnings: dict[Path, list[str]] = {}
    format_diffs: dict[Path, str] = {}

    for file_path in candidates:
        fatal_error = False
        if check_syntax or check_lint:
            try:
                doc = parse_lua(
                    file_path,
                    strict=False,
                    allow_ini_comments=allow_ini,
                    dialect=dialect,
                )
            except LuaError as exc:
                syntax_errors[file_path] = [
                    f"Fatal error while processing {file_path}: {exc}"
                ]
                fatal_error = True
            else:
                diags = (
                    lint_lua(
                        doc.source,
                        allow_ini_comments=allow_ini,
                        dialect=dialect,
                    )
                    if check_lint
                    else validate_lua(
                        doc.source,
                        allow_ini_comments=allow_ini,
                        dialect=dialect,
                    )
                )
                if check_syntax or check_lint:
                    errs = [
                        f"[{d.code}] line {d.line}:{d.column}: {d.message}"
                        for d in diags
                        if d.severity == "error"
                    ]
                    if errs:
                        syntax_errors[file_path] = errs
                if check_lint:
                    warns = [
                        f"[{d.code}] line {d.line}:{d.column}: {d.message}"
                        for d in diags
                        if d.severity == "warning"
                    ]
                    if warns:
                        lint_warnings[file_path] = warns

        if check_format and not fatal_error:
            try:
                is_clean, diff_text = check_lua_format(
                    file_path, strict=False, options=opts
                )
            except LuaError as exc:
                syntax_errors.setdefault(file_path, []).append(
                    f"Fatal error while processing {file_path}: {exc}"
                )
            else:
                if not is_clean:
                    format_diffs[file_path] = diff_text

    total_files = len(candidates)
    issue_files = set(syntax_errors) | set(lint_warnings) | set(format_diffs)
    clean_files = total_files - len(issue_files)

    summary_parts = [f"Checked {total_files} file(s): {clean_files} clean"]
    if check_syntax or syntax_errors:
        summary_parts.append(f"{len(syntax_errors)} with syntax/compat errors")
    if check_lint:
        summary_parts.append(f"{len(lint_warnings)} with lint warnings")
    if check_format:
        summary_parts.append(f"{len(format_diffs)} would reformat")
    lines: list[str] = [", ".join(summary_parts) + "."]

    for file_path in candidates:
        errs = syntax_errors.get(file_path, [])
        warns = lint_warnings.get(file_path, [])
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
    """Execute mutating `lotm lua fix` across a file or directory."""
    do_format = bool(args.format or _has_style_flags(args))
    do_minify = bool(args.minify)
    do_reencode = bool(args.to_utf8)

    if not (do_format or do_minify or do_reencode):
        fix_parser: argparse.ArgumentParser = args._fix_parser
        fix_parser.print_help(sys.stdout)
        return EXIT_SUCCESS

    if do_format and do_minify:
        raise LuaError("Cannot combine --minify with formatting flags.")

    if args.target is None:
        raise LuaIoError("Target file or directory path is required.")

    opts = _options_from_args(args)
    target = Path(args.target)
    candidates = _discover_lua_targets(target, recursive=not args.no_recursive)

    if args.output and (target.is_dir() or len(candidates) != 1):
        raise LuaError("--output can only be used when fixing a single .lua file.")

    changed_count = 0
    for file_path in candidates:
        doc = parse_lua(
            file_path,
            strict=bool(args.strict),
            allow_ini_comments=opts.allow_ini_comments,
            dialect=opts.dialect,
        )
        raw_bytes = file_path.read_bytes()
        original = decode_raw_bytes(raw_bytes)
        if do_minify:
            new_text = minify_lua(
                doc.source,
                allow_ini_comments=opts.allow_ini_comments,
                dialect=opts.dialect,
            )
            target_line_ending: LineEndingLiteral | None = doc.source_line_ending
        elif do_format:
            new_text = doc.print(opts)
            target_line_ending = doc.source_line_ending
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
                if (do_format or do_minify)
                else decode_raw_bytes(raw_bytes, normalize_newlines=False)
            )
            if args.output:
                write_atomic_text(
                    Path(args.output),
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
        print(
            f"[dry-run] Checked {len(candidates)} file(s): {changed_count} would be modified."
        )
    else:
        print(
            f"Fixed {changed_count} of {len(candidates)} file(s) "
            f"({len(candidates) - changed_count} already clean)."
        )
    return EXIT_SUCCESS


def _handle_inspect(args: argparse.Namespace) -> int:
    """Execute `lotm lua inspect` and print a structural summary of a `.lua` file."""
    report = inspect_lua(
        args.file,
        strict=args.strict,
        warn_as_error=False,
        allow_ini_comments=bool(args.allow_ini_comments),
        dialect=args.lua_version,
    )

    print(f"File: {report.file_path}")
    print(f"Encoding: {report.source_encoding}")
    print(f"Lua Dialect: {report.dialect}")
    print(
        f"Functions ({len(report.functions)}): {', '.join(report.functions) if report.functions else 'none'}"
    )
    print(f"Call Sites: {report.call_count}")

    if report.sage_api_calls:
        print("SAGE API Calls:")
        for hook, count in sorted(report.sage_api_calls.items()):
            print(f"  - {hook}: {count}")

    if report.errors:
        print(f"Errors ({len(report.errors)}):", file=sys.stderr)
        for err in report.errors:
            print(f"  - {err}", file=sys.stderr)

    if (args.show_warnings or args.warn_as_error) and report.warnings:
        print(f"Warnings ({len(report.warnings)}):", file=sys.stderr)
        for warn in report.warnings:
            print(f"  - {warn}", file=sys.stderr)

    if args.warn_as_error and report.warnings:
        raise LuaParseError(
            f"Inspect failed: {len(report.warnings)} warning(s) in '{report.file_path}'."
        )

    return EXIT_SUCCESS


def register_subparser(
    parent_subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> argparse.ArgumentParser:
    """
    Register the `lua` domain subtree (`check`, `fix`, `inspect`) on the umbrella CLI parser.

    Parameters
    ----------
    parent_subparsers : argparse._SubParsersAction[argparse.ArgumentParser]
        Top-level subparsers action from `lotm.cli`.

    Returns
    -------
    argparse.ArgumentParser
        Configured `lua` domain subparser with `check`, `fix`, and `inspect` commands.

    Examples
    --------
    >>> parser = argparse.ArgumentParser(prog="lotm")
    >>> subparsers = parser.add_subparsers(dest="domain", required=True)
    >>> lua_sub = register_subparser(subparsers)
    >>> lua_sub.prog
    'lotm lua'
    """
    lua_parser = parent_subparsers.add_parser(
        "lua",
        help="Check, fix, format, minify, and inspect SAGE .lua script files.",
        description="SAGE engine Lua 4.0 and extensible dialect checking, formatting, and inspection utilities.",
    )
    lua_sub = lua_parser.add_subparsers(dest="command", required=True)

    p_check = lua_sub.add_parser(
        "check",
        help="Strictly read-only syntax, dialect-compatibility, lint, and formatting check for .lua files.",
    )
    p_check.add_argument("target", help="Path to a .lua file or directory to check.")
    p_check.add_argument(
        "--no-recursive",
        action="store_true",
        help="Only check .lua files directly inside target when target is a directory.",
    )
    p_check.add_argument(
        "--syntax",
        action="store_true",
        help="Check lexical, structural, and dialect-compatibility errors (default when no check flags given).",
    )
    p_check.add_argument(
        "--lint",
        action="store_true",
        help="Run static analysis and SAGE engine API checks (warnings + errors).",
    )
    p_check.add_argument(
        "--format",
        action="store_true",
        help="Check whether files match formatted output.",
    )
    p_check.add_argument(
        "--diff",
        action="store_true",
        help="Display unified diffs for files needing formatting (implies --format).",
    )
    p_check.add_argument(
        "-o",
        "--output",
        default=None,
        help="Optional destination file path to write the check report atomically.",
    )
    _add_format_flags(p_check)
    p_check.set_defaults(handler=_handle_check)

    p_fix = lua_sub.add_parser(
        "fix",
        help="Format, minify, or re-encode .lua files (prints help when invoked without action flags).",
    )
    p_fix.add_argument(
        "target",
        nargs="?",
        default=None,
        help="Path to a .lua file or directory to fix.",
    )
    p_fix.add_argument(
        "--format",
        action="store_true",
        help="Apply deterministic Lua formatting.",
    )
    p_fix.add_argument(
        "--minify",
        action="store_true",
        help="Strip comments and non-semantic whitespace for compact release packing.",
    )
    p_fix.add_argument(
        "--to-utf8",
        action="store_true",
        help="Re-encode output as UTF-8 instead of preserving detected source_encoding.",
    )
    p_fix.add_argument(
        "--no-recursive",
        action="store_true",
        help="Only fix .lua files directly inside target when target is a directory.",
    )
    p_fix.add_argument(
        "-o",
        "--output",
        default=None,
        help="Destination file path (only valid when fixing a single .lua file).",
    )
    p_fix.add_argument(
        "--strict",
        action="store_true",
        help="Abort on lexical, structural, or dialect-compatibility errors.",
    )
    p_fix.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview changes without modifying files on disk.",
    )
    p_fix.add_argument(
        "--diff",
        action="store_true",
        help="Print unified diffs for files whose text changes.",
    )
    _add_format_flags(p_fix)
    p_fix.set_defaults(handler=_handle_fix, _fix_parser=p_fix)

    p_inspect = lua_sub.add_parser(
        "inspect",
        help="Inspect a .lua file and display functions, call sites, SAGE API usage, and diagnostics.",
    )
    p_inspect.add_argument("file", help="Path to the .lua file to inspect.")
    p_inspect.add_argument(
        "--strict",
        action="store_true",
        help="Fail with a non-zero status code if syntax or dialect errors exist.",
    )
    p_inspect.add_argument(
        "--show-warnings",
        action="store_true",
        help="Display static lint and SAGE API warnings.",
    )
    p_inspect.add_argument(
        "--warn-as-error",
        action="store_true",
        help="Display warnings and fail with a non-zero status code if any are present.",
    )
    p_inspect.add_argument(
        "--allow-ini-comments",
        action="store_true",
        help="Treat ';' and '//' outside strings as SAGE INI line comments.",
    )
    p_inspect.add_argument(
        "--lua-version",
        default=DEFAULT_LUA_VERSION,
        help=f"Target Lua dialect version (default: {DEFAULT_LUA_VERSION}).",
    )
    p_inspect.set_defaults(handler=_handle_inspect)

    return lua_parser
