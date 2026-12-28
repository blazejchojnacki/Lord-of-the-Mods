"""
@file src/lotm/map/cli.py
@brief Action-first command-line interface (check, fix, inspect) for EA SAGE .map files.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from lotm._core import map as _core_map
from lotm.map.diagnostics import _inspect_open_map, scan_maps
from lotm.map.parser import (
    _validate_max_bytes,
    extract_map_references,
    open_map,
    save_map,
)

EXIT_SUCCESS = 0
EXIT_ERROR = 1


def _parse_replace_spec(spec: str) -> tuple[str, str]:
    """Parse an OLD=NEW object template replacement specification."""
    if "=" not in spec:
        raise ValueError(
            f"Invalid --replace-object value {spec!r}; expected 'OLD=NEW'."
        )
    old_name, new_name = spec.split("=", 1)
    if not old_name or not new_name:
        raise ValueError(
            f"Invalid --replace-object value {spec!r}; both OLD and NEW must be non-empty."
        )
    return old_name, new_name


def _toggle_script_lists(
    script_lists: list[_core_map.MapScriptList],
    disable: set[str],
    enable: set[str],
) -> tuple[list[_core_map.MapScriptList], int]:
    """Iteratively enable or disable matching scripts while preserving C++ value semantics."""
    changed = 0
    updated_lists: list[_core_map.MapScriptList] = []

    for sl in script_lists:
        new_scripts: list[_core_map.MapScript] = []
        for script in sl.scripts:
            if script.name in disable and script.is_active:
                script.is_active = False
                changed += 1
            elif script.name in enable and not script.is_active:
                script.is_active = True
                changed += 1
            new_scripts.append(script)
        sl.scripts = new_scripts

        top_groups = list(sl.groups)
        for top_idx, root_group in enumerate(top_groups):
            stack: list[
                tuple[
                    _core_map.MapScriptGroup,
                    list[_core_map.MapScriptGroup],
                    list[_core_map.MapScriptGroup],
                ]
            ] = [(root_group, list(root_group.groups), [])]

            while stack:
                grp, orig_children, rebuilt_children = stack[-1]
                if len(rebuilt_children) < len(orig_children):
                    child = orig_children[len(rebuilt_children)]
                    stack.append((child, list(child.groups), []))
                    continue

                stack.pop()
                grp_scripts: list[_core_map.MapScript] = []
                for script in grp.scripts:
                    if script.name in disable and script.is_active:
                        script.is_active = False
                        changed += 1
                    elif script.name in enable and not script.is_active:
                        script.is_active = True
                        changed += 1
                    grp_scripts.append(script)
                grp.scripts = grp_scripts
                grp.groups = rebuilt_children

                if stack:
                    stack[-1][2].append(grp)
                else:
                    top_groups[top_idx] = grp

        sl.groups = top_groups
        updated_lists.append(sl)

    return updated_lists, changed


def _handle_check(args: argparse.Namespace) -> int:
    """Execute read-only validation of one or more .map files."""
    reports = scan_maps(
        args.target,
        recursive=not args.no_recursive,
        max_bytes=args.max_bytes,
    )
    if not reports:
        print(f"No .map files found under: {args.target}")
        return EXIT_SUCCESS

    clean = 0
    failed = 0
    for report in reports:
        if report.valid:
            clean += 1
        else:
            failed += 1
            for err in report.errors:
                print(f"[ERROR] {report.path}: {err}", file=sys.stderr)

    print(f"Checked {len(reports)} map(s): {clean} clean, {failed} with errors.")
    return EXIT_SUCCESS if failed == 0 else EXIT_ERROR


def _handle_inspect(args: argparse.Namespace) -> int:
    """Print structural metadata and optional chunk/world/object/reference/script details."""
    target = Path(args.target)
    if not target.exists():
        print(f"Error: Map target path does not exist: {target}", file=sys.stderr)
        return EXIT_ERROR

    if target.is_dir():
        reports = scan_maps(
            target,
            recursive=not args.no_recursive,
            max_bytes=args.max_bytes,
        )
        if not reports:
            print(f"No .map files found under: {target}")
            return EXIT_SUCCESS
        failed = 0
        for report in reports:
            dims = (
                f"{report.width}x{report.height}"
                if report.width is not None and report.height is not None
                else "unknown"
            )
            status = "OK" if report.valid else "ERROR"
            fmt = "EAR" if report.was_compressed else "CkMp"
            print(
                f"[{status}] {report.path} | {fmt} | {dims} | "
                f"objects={report.object_count} scripts={report.script_count} "
                f"textures={report.texture_count}"
            )
            if not report.valid:
                failed += 1
                for err in report.errors:
                    print(f"  {err}", file=sys.stderr)
        return EXIT_SUCCESS if failed == 0 else EXIT_ERROR

    limit = _validate_max_bytes(args.max_bytes)
    try:
        map_file = open_map(target, max_bytes=limit)
    except (_core_map.MapError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_ERROR

    report = _inspect_open_map(map_file, os.fspath(target))

    fmt_label = (
        "EAR\\0 RefPack -> CkMp" if report.was_compressed else "CkMp (uncompressed)"
    )
    print(f"Map: {report.path}")
    print(
        f"Format: {fmt_label} | Raw: {report.compressed_size} B | "
        f"Uncompressed: {report.uncompressed_size} B"
    )
    if report.width is not None and report.height is not None:
        print(
            f"HeightMap: {report.width}x{report.height} (border={report.border_size})"
        )
    print(
        f"Summary: TOC={report.toc_count}, Chunks={report.top_chunk_count}, "
        f"Objects={report.object_count} (Waypoints={report.waypoint_count}), "
        f"Triggers={report.trigger_count}, Scripts={report.script_count}, "
        f"Textures={report.texture_count}"
    )

    if args.chunks or args.world_info or args.objects or args.scripts:
        if args.chunks:
            print("Top-Level Chunks:")
            for chunk in map_file.chunks:
                print(
                    f"  - {chunk.name} v{chunk.version} ({chunk.data_size} B, "
                    f"children={len(chunk.children)})"
                )
        if args.world_info:
            print("WorldInfo:")
            for entry in map_file.world_info():
                print(f"  {entry.key_name} = {entry.value!r}")
        if args.objects:
            counts: dict[str, int] = {}
            for obj in map_file.objects():
                counts[obj.type_name] = counts.get(obj.type_name, 0) + 1
            print(f"Object Templates ({len(counts)} unique):")
            for name, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
                print(f"  {count:5d}  {name}")
        if args.scripts:
            listing = _core_map.disassemble_scripts(map_file.player_scripts())
            print("Scripts:")
            print(listing, end="" if listing.endswith("\n") else "\n")

    if args.references:
        refs = extract_map_references(
            map_file.raw_ckmp_bytes, include_terrain=True, max_bytes=limit
        )
        print("References:")
        print(f"  Objects ({len(refs.objects)}): {', '.join(refs.objects)}")
        print(
            f"  Terrain ({len(refs.terrain_textures)}): {', '.join(refs.terrain_textures)}"
        )
        print(f"  Audio ({len(refs.audio_events)}): {', '.join(refs.audio_events)}")
        print(f"  Upgrades ({len(refs.upgrades)}): {', '.join(refs.upgrades)}")
        print(f"  Sciences ({len(refs.sciences)}): {', '.join(refs.sciences)}")
        print(
            f"  SpecialPowers ({len(refs.special_powers)}): {', '.join(refs.special_powers)}"
        )
        print(f"  Strings ({len(refs.string_keys)}): {', '.join(refs.string_keys)}")

    if not report.valid:
        for err in report.errors:
            print(f"[ERROR] {err}", file=sys.stderr)
        return EXIT_ERROR
    return EXIT_SUCCESS


def _handle_fix(args: argparse.Namespace) -> int:
    """Apply explicit mutating operations (compress/decompress, object/script patches) to a .map file."""
    has_action = bool(
        args.compress
        or args.decompress
        or args.replace_object
        or args.disable_script
        or args.enable_script
    )
    if not has_action:
        fix_parser: argparse.ArgumentParser = args._fix_parser
        fix_parser.print_help()
        return EXIT_SUCCESS

    if not args.target:
        print(
            "Error: 'lotm map fix' requires a target .map file path.", file=sys.stderr
        )
        return EXIT_ERROR

    replacements: dict[str, str] = {}
    for spec in args.replace_object or ():
        old_name, new_name = _parse_replace_spec(spec)
        replacements[old_name] = new_name

    disable_set = set(args.disable_script or ())
    enable_set = set(args.enable_script or ())
    overlap = disable_set & enable_set
    if overlap:
        joined = ", ".join(sorted(overlap))
        print(
            f"Error: Script(s) cannot be both enabled and disabled: {joined}",
            file=sys.stderr,
        )
        return EXIT_ERROR

    src_path = Path(args.target)
    dst_path = Path(args.output) if args.output else src_path

    map_file = open_map(src_path, max_bytes=args.max_bytes)
    target_compressed = (
        True
        if args.compress
        else (False if args.decompress else map_file.was_compressed)
    )

    replaced_objects = 0
    if replacements:
        objects = map_file.objects()
        for obj in objects:
            if obj.type_name in replacements:
                obj.type_name = replacements[obj.type_name]
                replaced_objects += 1
        if replaced_objects > 0:
            map_file.set_objects(objects)

    toggled_scripts = 0
    if disable_set or enable_set:
        script_lists = map_file.player_scripts()
        updated_lists, toggled_scripts = _toggle_script_lists(
            script_lists, disable_set, enable_set
        )
        if toggled_scripts > 0:
            map_file.set_player_scripts(updated_lists)

    compression_changed = target_compressed != map_file.was_compressed
    mode_label = "EAR\\0 compressed" if target_compressed else "uncompressed CkMp"

    if args.dry_run:
        print(
            f"[DRY-RUN] {src_path} -> {dst_path} ({mode_label}): "
            f"compression_changed={compression_changed}, "
            f"replaced_objects={replaced_objects}, toggled_scripts={toggled_scripts}"
        )
        return EXIT_SUCCESS

    if (
        not compression_changed
        and replaced_objects == 0
        and toggled_scripts == 0
        and dst_path == src_path
    ):
        print(
            f"No changes needed for {src_path} ({mode_label}): "
            "compression_changed=False, replaced_objects=0, toggled_scripts=0"
        )
        return EXIT_SUCCESS

    save_map(map_file, dst_path, compressed=target_compressed)
    print(
        f"Updated {dst_path} ({mode_label}): "
        f"compression_changed={compression_changed}, "
        f"replaced_objects={replaced_objects}, toggled_scripts={toggled_scripts}"
    )
    return EXIT_SUCCESS


def _configure_map_parser(map_parser: argparse.ArgumentParser) -> None:
    """Attach action-first check, fix, and inspect subcommands to a map parser."""
    subparsers = map_parser.add_subparsers(dest="command", required=True)

    check_parser = subparsers.add_parser(
        "check",
        help="Validate .map file(s) in strictly read-only mode.",
    )
    check_parser.add_argument("target", help="Path to a .map file or directory.")
    check_parser.add_argument(
        "--no-recursive",
        action="store_true",
        help="Do not recurse into subdirectories when checking a directory.",
    )
    check_parser.add_argument(
        "--max-bytes",
        type=int,
        default=None,
        help="Maximum allowed map byte size (1..268435456).",
    )
    check_parser.set_defaults(handler=_handle_check)

    fix_parser = subparsers.add_parser(
        "fix",
        help="Apply explicit transformations (compress/decompress, object/script patches) to a .map file.",
    )
    fix_parser.add_argument(
        "target",
        nargs="?",
        default=None,
        help="Path to the target .map file.",
    )
    comp_group = fix_parser.add_mutually_exclusive_group()
    comp_group.add_argument(
        "--compress",
        action="store_true",
        help="Compress output with EAR\\0 RefPack.",
    )
    comp_group.add_argument(
        "--decompress",
        action="store_true",
        help="Decompress output to raw uncompressed CkMp.",
    )
    fix_parser.add_argument(
        "--replace-object",
        action="append",
        metavar="OLD=NEW",
        help="Replace matching placed object template names in ObjectsList (repeatable).",
    )
    fix_parser.add_argument(
        "--disable-script",
        action="append",
        metavar="NAME",
        help="Set is_active=False on matching script names (repeatable).",
    )
    fix_parser.add_argument(
        "--enable-script",
        action="append",
        metavar="NAME",
        help="Set is_active=True on matching script names (repeatable).",
    )
    fix_parser.add_argument(
        "-o",
        "--output",
        default=None,
        help="Output .map path (defaults to atomic in-place update of target).",
    )
    fix_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report planned edits without writing any file.",
    )
    fix_parser.add_argument(
        "--max-bytes",
        type=int,
        default=None,
        help="Maximum allowed map byte size (1..268435456).",
    )
    fix_parser.set_defaults(handler=_handle_fix, _fix_parser=fix_parser)

    inspect_parser = subparsers.add_parser(
        "inspect",
        help="Inspect structural metadata, chunks, world info, objects, references, or scripts.",
    )
    inspect_parser.add_argument("target", help="Path to a .map file or directory.")
    inspect_parser.add_argument(
        "--no-recursive",
        action="store_true",
        help="Do not recurse into subdirectories when inspecting a directory.",
    )
    inspect_parser.add_argument(
        "--chunks",
        action="store_true",
        help="List top-level CkMp chunks and versions.",
    )
    inspect_parser.add_argument(
        "--world-info",
        action="store_true",
        help="Print decoded WorldInfo Dict entries.",
    )
    inspect_parser.add_argument(
        "--objects",
        action="store_true",
        help="Print placed object template counts.",
    )
    inspect_parser.add_argument(
        "--references",
        action="store_true",
        help="Extract and print cross-file asset references.",
    )
    inspect_parser.add_argument(
        "--scripts",
        action="store_true",
        help="Disassemble PlayerScriptsList scripts.",
    )
    inspect_parser.add_argument(
        "--max-bytes",
        type=int,
        default=None,
        help="Maximum allowed map byte size (1..268435456).",
    )
    inspect_parser.set_defaults(handler=_handle_inspect)


def register_subparser(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    """Register the ``map`` domain subparser under the umbrella ``lotm`` CLI.

    Parameters
    ----------
    subparsers : argparse._SubParsersAction[argparse.ArgumentParser]
        Subparser action group from the root ``lotm`` parser.

    Examples
    --------
    >>> root = argparse.ArgumentParser(prog="lotm")
    >>> register_subparser(root.add_subparsers(dest="domain", required=True))
    """
    map_parser = subparsers.add_parser(
        "map",
        help="Validate, inspect, and transform EA SAGE .map files.",
        description="EA SAGE .map validation, inspection, and patching tools.",
    )
    _configure_map_parser(map_parser)


def build_parser() -> argparse.ArgumentParser:
    """Build a standalone ArgumentParser for ``lotm map``.

    Returns
    -------
    argparse.ArgumentParser
        Configured parser with ``check``, ``fix``, and ``inspect`` subcommands.

    Examples
    --------
    >>> build_parser().prog
    'lotm map'
    """
    parser = argparse.ArgumentParser(
        prog="lotm map",
        description="EA SAGE .map validation, inspection, and patching tools.",
    )
    _configure_map_parser(parser)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the standalone ``lotm map`` CLI.

    Parameters
    ----------
    argv : Sequence[str] | None, optional
        Argument list (defaults to ``sys.argv[1:]`` when ``None``).

    Returns
    -------
    int
        Process exit code (``0`` for success, ``1`` for error).

    Examples
    --------
    >>> main(["fix"])  # doctest: +ELLIPSIS
    usage: lotm map fix ...
    0
    """
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.handler(args))
    except Exception as exc:  # noqa: BLE001 — CLI boundary converts runtime/native errors into EXIT_ERROR on stderr
        print(f"Command 'map {args.command}' failed: {exc}", file=sys.stderr)
        return EXIT_ERROR


__all__ = [
    "EXIT_ERROR",
    "EXIT_SUCCESS",
    "build_parser",
    "main",
    "register_subparser",
]
