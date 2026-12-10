"""
@file src/lotm/big/cli.py
@brief Command-line interface for BIG archive tools

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import NoReturn

from lotm import __version__
from lotm.big.differ import create_patch, diff
from lotm.big.overlay import load_overlay
from lotm.big.packer import pack
from lotm.big.unpacker import find_overwrites, unpack

EXIT_SUCCESS = 0
EXIT_ERROR = 1

logger = logging.getLogger("lotm.big")


def _setup_logging(verbose: bool) -> None:
    """Configure package logger verbosity and attach stdout stream handler."""
    level = logging.DEBUG if verbose else logging.WARNING
    pkg_logger = logging.getLogger("lotm")
    pkg_logger.setLevel(level)
    if not any(type(h) is logging.StreamHandler for h in pkg_logger.handlers):
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter("%(message)s"))
        pkg_logger.addHandler(handler)


def _configure_subparsers(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    """Attach BIG4 subcommands and dispatch callbacks to a subparsers action."""
    # Subcommand: pack
    pack_parser = subparsers.add_parser(
        "pack",
        help="Pack a directory into an EA BIG4 archive using lotm.",
    )
    pack_parser.add_argument(
        "source_dir", type=Path, help="Path to the directory containing files to pack"
    )
    pack_parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=Path("packed_archive.big"),
        help="Destination .big file path",
    )
    pack_parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable verbose output logging individual files",
    )
    pack_parser.set_defaults(handler=_handle_pack)

    # Subcommand: unpack
    unpack_parser = subparsers.add_parser(
        "unpack",
        help="Extract EA BIG4 archives using lotm.",
    )
    unpack_parser.add_argument("archive", type=Path, help="Path to the .big file")
    unpack_parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=Path("extracted_files"),
        help="Destination directory",
    )
    unpack_parser.add_argument(
        "-f",
        "--filter",
        type=str,
        default=None,
        help="Optional glob pattern to filter extracted files",
    )
    unpack_parser.add_argument(
        "--safe",
        action="store_true",
        help="Stage extracted files and commit transactionally with rollback on cancellation or error",
    )
    unpack_parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable verbose output logging individual files and overwrite collisions",
    )
    unpack_parser.set_defaults(handler=_handle_unpack)

    # Subcommand: diff
    diff_parser = subparsers.add_parser(
        "diff",
        help="Compare two EA BIG4 archives or generate a delta patch using lotm.",
    )
    diff_parser.add_argument(
        "base_archive", type=Path, help="Path to the base .big file"
    )
    diff_parser.add_argument(
        "target_archive", type=Path, help="Path to the target .big file"
    )
    diff_parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Optional destination .big file path to write a delta patch archive",
    )
    diff_parser.add_argument(
        "-f",
        "--filter",
        type=str,
        default=None,
        help="Optional glob pattern to filter compared files",
    )
    diff_parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable verbose output logging individual changes",
    )
    diff_parser.set_defaults(handler=_handle_diff)

    # Subcommand: overlay
    overlay_parser = subparsers.add_parser(
        "overlay",
        help="Inspect SAGE load-order resolution across .big archives using lotm.",
    )
    overlay_parser.add_argument(
        "sources",
        type=Path,
        nargs="+",
        help="Directory containing .big files, or explicit .big archive paths in load order",
    )
    overlay_parser.add_argument(
        "-f",
        "--filter",
        type=str,
        default=None,
        help="Optional glob pattern to filter resolved entries",
    )
    overlay_parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable verbose output logging winning archives and override counts",
    )
    overlay_parser.set_defaults(handler=_handle_overlay)


def register_subparser(
    parent_subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> argparse.ArgumentParser:
    """
    Register the `big` domain subparser onto the top-level `lotm` ArgumentParser.

    Parameters
    ----------
    parent_subparsers : argparse._SubParsersAction[argparse.ArgumentParser]
        Top-level subparsers action from `lotm.cli`.

    Returns
    -------
    argparse.ArgumentParser
        Configured `big` domain subparser with `pack`, `unpack`, `diff`, and `overlay` commands.

    Examples
    --------
    >>> parser = argparse.ArgumentParser(prog="lotm")
    >>> subparsers = parser.add_subparsers(dest="domain", required=True)
    >>> big_sub = register_subparser(subparsers)
    >>> big_sub.prog
    'lotm big'
    """
    big_parser = parent_subparsers.add_parser(
        "big",
        help="EA BIG4 archive packing, extraction, diffing, and load-order overlay tools.",
        description="Command-line interface for EA BIG4 archive manipulation.",
    )
    subparsers = big_parser.add_subparsers(dest="command", required=True)
    _configure_subparsers(subparsers)
    return big_parser


def build_parser() -> argparse.ArgumentParser:
    """
    Construct and return the standalone ArgumentParser for `lotm-big`.

    Returns
    -------
    argparse.ArgumentParser
        Configured standalone parser with `pack`, `unpack`, `diff`, and `overlay` subcommands.

    Examples
    --------
    >>> parser = build_parser()
    >>> parser.prog
    'lotm-big'
    """
    parser = argparse.ArgumentParser(
        prog="lotm-big",
        description="Command-line interface for EA BIG4 archive manipulation.",
    )
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    _configure_subparsers(subparsers)
    return parser


def _handle_pack(args: argparse.Namespace) -> int:
    """Execute `pack` subcommand."""
    _setup_logging(args.verbose)
    pack(args.source_dir, args.output)
    print(f"Packed archive: {args.output}")
    return EXIT_SUCCESS


def _handle_unpack(args: argparse.Namespace) -> int:
    """Execute `unpack` subcommand."""
    _setup_logging(args.verbose)
    if args.verbose:
        overwrites = find_overwrites(
            args.archive, args.output, filter_pattern=args.filter
        )
        for ow in overwrites:
            if ow.is_directory:
                print(f"Overwrite: {ow.name} (directory conflict)")
            else:
                print(f"Overwrite: {ow.name} ({ow.existing_size} B -> {ow.size} B)")

    entries = unpack(
        args.archive,
        args.output,
        filter_pattern=args.filter,
        safe_mode=args.safe,
    )
    print(f"Extracted {len(entries)} entries into: {args.output}")
    return EXIT_SUCCESS


def _handle_diff(args: argparse.Namespace) -> int:
    """Execute `diff` subcommand and optional delta patch generation."""
    _setup_logging(args.verbose)
    result = diff(args.base_archive, args.target_archive, filter_pattern=args.filter)
    print(
        f"Diff summary ({args.base_archive.name} vs {args.target_archive.name}): "
        f"+{len(result.added)} added, -{len(result.removed)} removed, "
        f"~{len(result.modified)} modified, ={len(result.unchanged)} unchanged"
    )
    if args.verbose:
        for entry in result.added:
            print(f"+ {entry.name} ({entry.size} B)")
        for entry in result.removed:
            print(f"- {entry.name} ({entry.size} B)")
        for mod in result.modified:
            print(
                f"~ {mod.name} ({mod.base_entry.size} B -> {mod.size} B, {mod.size_delta:+d} B)"
            )

    if args.output is not None:
        create_patch(
            args.base_archive,
            args.target_archive,
            args.output,
            filter_pattern=args.filter,
        )
        print(f"Generated delta patch: {args.output}")
    return EXIT_SUCCESS


def _handle_overlay(args: argparse.Namespace) -> int:
    """Execute `overlay` load-order resolution subcommand."""
    _setup_logging(args.verbose)
    target_source = (
        args.sources[0]
        if len(args.sources) == 1 and args.sources[0].is_dir()
        else args.sources
    )
    with load_overlay(target_source) as overlay:
        entries = overlay.get_entries(args.filter or "")
        print(
            f"Resolved {len(entries)} effective entries across {len(overlay.mounted_archives)} archives"
        )
        if args.verbose:
            for item in entries:
                print(
                    f"{item.name} -> {item.source_archive.name} (overrides={item.override_count})"
                )
    return EXIT_SUCCESS


def main(argv: Sequence[str] | None = None) -> int:
    """
    Execute the `lotm-big` CLI with structured exception handling.

    Parameters
    ----------
    argv : Sequence[str] | None, default=None
        Command-line arguments (defaults to `sys.argv[1:]` when `None`).

    Returns
    -------
    int
        Process exit code (`0` for success, `1` for runtime error).

    Examples
    --------
    >>> main(["pack", "missing_directory"])
    1
    """
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        handler: Callable[[argparse.Namespace], int] = args.handler
        return handler(args)
    except Exception as exc:  # noqa: BLE001 — top-level CLI entry point converts runtime/native errors into EXIT_ERROR on stderr
        print(f"Command '{args.command}' failed: {exc}", file=sys.stderr)
        return EXIT_ERROR


def cli_entry() -> NoReturn:
    """
    Console script entry point for `pyproject.toml`.

    Raises
    ------
    SystemExit
        Always raised with the integer exit code returned by `main()`.

    Examples
    --------
    >>> cli_entry()  # doctest: +SKIP
    """
    sys.exit(main())


if __name__ == "__main__":  # pragma: no cover
    cli_entry()
