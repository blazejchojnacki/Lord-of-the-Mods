"""
@file tests/python/test_umbrella_cli.py
@brief Integration tests for the lotm umbrella CLI runner.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest

from lotm import cli
from lotm.map import MapBuilder


def test_umbrella_main_module_import() -> None:
    """Verify that python -m lotm entry module is discoverable and exports cli_entry."""
    main_mod = importlib.import_module("lotm.__main__")
    assert hasattr(main_mod, "cli_entry")
    assert callable(main_mod.cli_entry)


def test_umbrella_cli_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify that the umbrella CLI reports its version correctly."""
    with pytest.raises(SystemExit) as exc_info:
        cli.main(["--version"])

    assert exc_info.value.code == 0
    stdout, _ = capsys.readouterr()
    assert "lotm" in stdout


def test_umbrella_cli_big_pack_execution(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify that lotm routes 'big pack' commands correctly through the umbrella parser."""
    src_dir = tmp_path / "sample_src"
    src_dir.mkdir()
    (src_dir / "sample.txt").write_text("data", encoding="utf-8")

    out_big = tmp_path / "umbrella_test.big"
    argv = ["big", "pack", str(src_dir), "-o", str(out_big)]

    assert cli.main(argv) == cli.EXIT_SUCCESS
    assert out_big.exists()
    assert out_big.stat().st_size > 0
    stdout, _ = capsys.readouterr()
    assert "Packed archive:" in stdout


def test_umbrella_cli_ini_inspect_execution(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify that lotm routes 'ini inspect' commands correctly through the umbrella parser."""
    ini_file = tmp_path / "weapon.ini"
    ini_file.write_text("Weapon GondorSword\n    Damage = 40\nEnd\n", encoding="utf-8")

    argv = ["ini", "inspect", str(ini_file)]

    assert cli.main(argv) == cli.EXIT_SUCCESS
    stdout, _ = capsys.readouterr()
    assert "Weapon: 1" in stdout


def test_umbrella_cli_missing_domain_exits_with_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify that lotm fails cleanly when an invalid top-level domain is provided."""
    argv = ["unknown_domain", "pack"]

    with pytest.raises(SystemExit) as exc_info:
        cli.main(argv)

    assert exc_info.value.code != 0
    _, stderr = capsys.readouterr()
    assert "invalid choice: 'unknown_domain'" in stderr


def test_umbrella_cli_exception_handling(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify that lotm traps runtime errors gracefully and logs the failed domain/command."""
    missing_dir = tmp_path / "void"
    argv = ["big", "pack", str(missing_dir)]

    assert cli.main(argv) == cli.EXIT_ERROR
    _, stderr = capsys.readouterr()
    assert "Command 'big pack' failed:" in stderr


def test_umbrella_cli_entry_invokes_sys_exit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify cli_entry() parses sys.argv directly via python -m lotm execution."""
    src_dir = tmp_path / "entry_src"
    src_dir.mkdir()
    (src_dir / "file.txt").write_text("hello", encoding="utf-8")

    out_big = tmp_path / "entry.big"
    monkeypatch.setattr(
        sys, "argv", ["lotm", "big", "pack", str(src_dir), "-o", str(out_big)]
    )

    with pytest.raises(SystemExit) as exc_info:
        cli.cli_entry()

    assert exc_info.value.code == cli.EXIT_SUCCESS
    assert out_big.is_file()


def test_umbrella_cli_strings_inspect_execution(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify that lotm routes 'strings inspect' commands correctly through the umbrella parser."""
    str_file = tmp_path / "lotr.str"
    str_file.write_text('OBJECT:GondorSword\n    "Sword"\nEnd\n', encoding="utf-8")

    argv = ["strings", "inspect", str(str_file)]

    assert cli.main(argv) == cli.EXIT_SUCCESS
    stdout, _ = capsys.readouterr()
    assert "OBJECT: 1" in stdout


def test_umbrella_cli_lua_inspect_execution(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify that lotm routes 'lua inspect' and 'lua check' commands through the umbrella parser."""
    lua_file = tmp_path / "script.lua"
    lua_file.write_text(
        'function Init()\n    CurDrawableShowSubObject("SWORD")\nend\n',
        encoding="utf-8",
    )

    assert cli.main(["lua", "inspect", str(lua_file)]) == cli.EXIT_SUCCESS
    stdout_insp, _ = capsys.readouterr()
    assert "Functions (1): Init" in stdout_insp
    assert "CurDrawableShowSubObject: 1" in stdout_insp

    assert cli.main(["lua", "check", str(lua_file)]) == cli.EXIT_SUCCESS
    stdout_chk, _ = capsys.readouterr()
    assert "1 clean, 0 with syntax/compat errors." in stdout_chk


def test_umbrella_cli_map_execution(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify that lotm routes 'map check', 'map inspect', and 'map fix' through the umbrella parser."""
    map_file = tmp_path / "sample.map"
    map_file.write_bytes(MapBuilder(8, 8, 1).build_bytes(compressed=True))

    assert cli.main(["map", "check", str(map_file)]) == cli.EXIT_SUCCESS
    stdout_chk, _ = capsys.readouterr()
    assert "1 clean, 0 with errors." in stdout_chk

    assert cli.main(["map", "inspect", str(map_file)]) == cli.EXIT_SUCCESS
    stdout_insp, _ = capsys.readouterr()
    assert "HeightMap: 8x8" in stdout_insp

    assert cli.main(["map", "fix"]) == cli.EXIT_SUCCESS
    stdout_fix, _ = capsys.readouterr()
    assert "usage: lotm map fix" in stdout_fix


def test_umbrella_cli_modstack_execution(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify that lotm routes 'modstack' subcommands and --json errors cleanly."""
    game_dir = tmp_path / "game"
    store_dir = tmp_path / "store"
    game_dir.mkdir()

    assert (
        cli.main(
            [
                "modstack",
                "init",
                "--store",
                str(store_dir),
                "--root",
                f"game={game_dir}",
                "--json",
            ]
        )
        == cli.EXIT_SUCCESS
    )
    init_payload = json.loads(capsys.readouterr().out)
    assert init_payload["ok"] is True

    assert (
        cli.main(["modstack", "list", "--store", str(store_dir), "--json"])
        == cli.EXIT_SUCCESS
    )
    list_payload = json.loads(capsys.readouterr().out)
    assert list_payload["ok"] is True
    assert list_payload["mods"] == []

    # Structured JSON error on missing store never leaks plain stderr text
    assert (
        cli.main(
            ["modstack", "list", "--store", str(tmp_path / "missing_store"), "--json"]
        )
        == cli.EXIT_ERROR
    )
    captured = capsys.readouterr()
    assert captured.err == ""
    err_payload = json.loads(captured.out)
    assert err_payload["ok"] is False
    assert "type" in err_payload["error"]
