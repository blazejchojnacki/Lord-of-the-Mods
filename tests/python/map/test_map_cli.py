"""
@file tests/python/map/test_map_cli.py
@brief Unit tests for the action-first lotm map check/fix/inspect CLI.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lotm.map import (
    MapAction,
    MapBuilder,
    MapChunk,
    MapObject,
    MapScript,
    MapScriptGroup,
    MapScriptList,
    is_ear_compressed,
    open_map,
)
from lotm.map import cli as map_cli


def _make_cli_fixture_map(path: Path) -> Path:
    """Write a synthetic compressed .map with placed objects and nested scripts."""

    def _script(name: str, active: bool) -> MapScript:
        sc = MapScript()
        sc.name = name
        sc.is_active = active
        act = MapAction()
        act.name = "NO_OP"
        sc.actions = [act]
        return sc

    inner = MapScriptGroup()
    inner.name = "Inner"
    inner.scripts = [_script("NestedActive", True), _script("NestedInactive", False)]

    outer = MapScriptGroup()
    outer.name = "Outer"
    outer.groups = [inner]

    sl = MapScriptList()
    sl.scripts = [_script("TopActive", True), _script("TopInactive", False)]
    sl.groups = [outer]

    raw = (
        MapBuilder(8, 8, 1)
        .set_name("CliTestMap")
        .add_player_start(1, 10.0, 10.0)
        .add_object(MapObject(type_name="GondorBarracks", x=20.0, y=20.0))
        .set_scripts([sl, MapScriptList(), MapScriptList()])
        .build_bytes(compressed=True)
    )
    path.write_bytes(raw)
    return path


def test_map_cli_check_and_inspect_commands(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify check and inspect across single files, empty dirs, mixed dirs, and flags."""
    assert map_cli.build_parser().prog == "lotm map"

    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    assert map_cli.main(["check", str(empty_dir)]) == map_cli.EXIT_SUCCESS
    assert "No .map files found" in capsys.readouterr().out
    assert map_cli.main(["inspect", str(empty_dir)]) == map_cli.EXIT_SUCCESS
    assert "No .map files found" in capsys.readouterr().out

    maps_dir = tmp_path / "maps"
    sub_dir = maps_dir / "sub"
    sub_dir.mkdir(parents=True)
    valid_map = _make_cli_fixture_map(maps_dir / "ok.map")
    bad_map = sub_dir / "bad.map"
    bad_map.write_bytes(b"NOT_A_MAP")

    assert (
        map_cli.main(["check", str(maps_dir), "--no-recursive"]) == map_cli.EXIT_SUCCESS
    )
    assert "1 clean, 0 with errors." in capsys.readouterr().out

    assert map_cli.main(["check", str(maps_dir)]) == map_cli.EXIT_ERROR
    out, err = capsys.readouterr()
    assert "1 clean, 1 with errors." in out
    assert "[ERROR]" in err

    assert (
        map_cli.main(["inspect", str(tmp_path / "missing.map")]) == map_cli.EXIT_ERROR
    )
    assert "does not exist" in capsys.readouterr().err

    assert map_cli.main(["inspect", str(maps_dir)]) == map_cli.EXIT_ERROR
    out, err = capsys.readouterr()
    assert "[OK]" in out
    assert "[ERROR]" in out
    assert "missing 'CkMp'" in err

    assert map_cli.main(["inspect", str(bad_map)]) == map_cli.EXIT_ERROR
    assert "Error:" in capsys.readouterr().err

    assert (
        map_cli.main(
            [
                "inspect",
                str(valid_map),
                "--chunks",
                "--world-info",
                "--objects",
                "--references",
                "--scripts",
            ]
        )
        == map_cli.EXIT_SUCCESS
    )
    out = capsys.readouterr().out
    assert "EAR\\0 RefPack -> CkMp" in out
    assert "HeightMap: 8x8" in out
    assert "Top-Level Chunks:" in out
    assert "WorldInfo:" in out
    assert "GondorBarracks" in out
    assert "References:" in out
    assert "Scripts:" in out

    # Partially corrupt file (valid CkMp container, corrupt WorldInfo)
    partial_mf = open_map(valid_map)
    partial_mf.chunks = [
        MapChunk(name=c.name, version=c.version, data=b"\x01", id=c.id)
        if c.name == "WorldInfo"
        else c
        for c in partial_mf.chunks
    ]
    partial_path = tmp_path / "partial.map"
    partial_path.write_bytes(partial_mf.to_bytes(compressed=False))
    assert map_cli.main(["inspect", str(partial_path)]) == map_cli.EXIT_ERROR
    assert "[ERROR] WorldInfo:" in capsys.readouterr().err

    # Empty CkMp (no HeightMapData, no scripts) covers optional output branches
    minimal_path = tmp_path / "minimal.map"
    minimal_path.write_bytes(b"CkMp\x00\x00\x00\x00")
    assert (
        map_cli.main(["inspect", str(minimal_path), "--scripts"])
        == map_cli.EXIT_SUCCESS
    )
    out = capsys.readouterr().out
    assert "CkMp (uncompressed)" in out
    assert "HeightMap:" not in out


def test_map_cli_fix_command_variants(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify fix help default, dry-run, compress/decompress, object/script patches, and errors."""
    # Default to help with exit 0 when no action flag is supplied
    assert map_cli.main(["fix"]) == map_cli.EXIT_SUCCESS
    assert "usage: lotm map fix" in capsys.readouterr().out

    assert map_cli.main(["fix", "--compress"]) == map_cli.EXIT_ERROR
    assert "requires a target" in capsys.readouterr().err

    src = _make_cli_fixture_map(tmp_path / "src.map")
    for bad_spec in ("NoEquals", "=NewObj", "OldObj="):
        assert (
            map_cli.main(["fix", str(src), "--replace-object", bad_spec])
            == map_cli.EXIT_ERROR
        )
        assert "failed:" in capsys.readouterr().err

    assert (
        map_cli.main(
            [
                "fix",
                str(src),
                "--disable-script",
                "TopActive",
                "--enable-script",
                "TopActive",
            ]
        )
        == map_cli.EXIT_ERROR
    )
    assert "both enabled and disabled" in capsys.readouterr().err

    dry_out = tmp_path / "never_written.map"
    assert (
        map_cli.main(
            [
                "fix",
                str(src),
                "--decompress",
                "--replace-object",
                "GondorBarracks=RohanBarracks",
                "--disable-script",
                "TopActive",
                "--dry-run",
                "-o",
                str(dry_out),
            ]
        )
        == map_cli.EXIT_SUCCESS
    )
    assert not dry_out.exists()
    out = capsys.readouterr().out
    assert "[DRY-RUN]" in out
    assert "replaced_objects=1" in out
    assert "toggled_scripts=1" in out

    plain_out = tmp_path / "plain.map"
    assert (
        map_cli.main(["fix", str(src), "--decompress", "-o", str(plain_out)])
        == map_cli.EXIT_SUCCESS
    )
    assert not is_ear_compressed(plain_out.read_bytes())
    capsys.readouterr()

    assert map_cli.main(["fix", str(plain_out), "--compress"]) == map_cli.EXIT_SUCCESS
    assert is_ear_compressed(plain_out.read_bytes())
    capsys.readouterr()

    patched = tmp_path / "patched.map"
    assert (
        map_cli.main(
            [
                "fix",
                str(src),
                "--replace-object",
                "GondorBarracks=RohanBarracks",
                "--disable-script",
                "TopActive",
                "--disable-script",
                "NestedActive",
                "--enable-script",
                "TopInactive",
                "--enable-script",
                "NestedInactive",
                "-o",
                str(patched),
            ]
        )
        == map_cli.EXIT_SUCCESS
    )
    out = capsys.readouterr().out
    assert "replaced_objects=1" in out
    assert "toggled_scripts=4" in out

    mf = open_map(patched)
    assert any(obj.type_name == "RohanBarracks" for obj in mf.objects())
    assert not any(obj.type_name == "GondorBarracks" for obj in mf.objects())
    sl = mf.player_scripts()[0]
    assert {s.name: s.is_active for s in sl.scripts} == {
        "TopActive": False,
        "TopInactive": True,
    }
    nested_scripts = sl.groups[0].groups[0].scripts
    assert {s.name: s.is_active for s in nested_scripts} == {
        "NestedActive": False,
        "NestedInactive": True,
    }

    # Re-applying identical patches reports zero edits and leaves file untouched
    before_bytes = patched.read_bytes()
    before_mtime_ns = patched.stat().st_mtime_ns
    assert (
        map_cli.main(
            [
                "fix",
                str(patched),
                "--replace-object",
                "GondorBarracks=RohanBarracks",
                "--disable-script",
                "TopActive",
                "--enable-script",
                "TopInactive",
            ]
        )
        == map_cli.EXIT_SUCCESS
    )
    out = capsys.readouterr().out
    assert "No changes needed" in out
    assert "replaced_objects=0" in out
    assert "toggled_scripts=0" in out
    assert patched.read_bytes() == before_bytes
    assert patched.stat().st_mtime_ns == before_mtime_ns
