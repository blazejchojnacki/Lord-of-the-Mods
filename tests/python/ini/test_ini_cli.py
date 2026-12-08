"""
@file tests/python/ini/test_ini_cli.py
@brief Tests for the command-line interface subcommands of lotm.ini.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from pathlib import Path

import pytest

import lotm.cli as umbrella_cli


def test_ini_cli_scan_clean_directory(
    ini_mod_directory: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify `lotm ini scan` succeeds on a clean directory and prints summary to stdout."""
    rc = umbrella_cli.main(["ini", "scan", str(ini_mod_directory), "--strict"])
    assert rc == umbrella_cli.EXIT_SUCCESS

    stdout, stderr = capsys.readouterr()
    assert "Scanned 2 file(s): 2 clean, 0 with errors." in stdout
    assert stderr == ""


def test_ini_cli_scan_with_errors_non_strict_and_strict(
    malformed_ini_file: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify `lotm ini scan` reports errors to stderr in non-strict mode and fails in --strict mode."""
    # Non-strict scan outputs diagnostics to stderr and returns EXIT_SUCCESS
    rc_lenient = umbrella_cli.main(["ini", "scan", str(malformed_ini_file)])
    assert rc_lenient == umbrella_cli.EXIT_SUCCESS
    stdout, stderr = capsys.readouterr()
    assert stdout == ""
    assert "1 with errors" in stderr
    assert "negative level reached" in stderr

    # Non-strict scan with -o / --output writes report to disk
    report_file = tmp_path / "reports" / "scan_report.txt"
    rc_out = umbrella_cli.main(
        ["ini", "scan", str(malformed_ini_file), "-o", str(report_file)]
    )
    assert rc_out == umbrella_cli.EXIT_SUCCESS
    assert report_file.is_file()
    assert "negative level reached" in report_file.read_text(encoding="utf-8")
    stdout_out, _ = capsys.readouterr()
    assert "Scan report written to" in stdout_out

    # Strict scan exits with EXIT_ERROR when errors are detected
    rc_strict = umbrella_cli.main(["ini", "scan", str(malformed_ini_file), "--strict"])
    assert rc_strict == umbrella_cli.EXIT_ERROR
    _, stderr_strict = capsys.readouterr()
    assert "Command 'ini scan' failed: Strict scan failed:" in stderr_strict

    # Missing target fails cleanly with IniIoError message on stderr
    rc_missing = umbrella_cli.main(["ini", "scan", str(tmp_path / "does_not_exist")])
    assert rc_missing == umbrella_cli.EXIT_ERROR
    _, stderr_missing = capsys.readouterr()
    assert "Command 'ini scan' failed: Target path does not exist:" in stderr_missing


def test_ini_cli_scan_warnings_and_warn_as_error(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify `lotm ini scan` with --show-warnings and --warn-as-error flags."""
    warn_dir = tmp_path / "warn_scan"
    warn_dir.mkdir()
    (warn_dir / "clean.ini").write_text("Armor A\nEnd\n", encoding="utf-8")
    (warn_dir / "missing_eq.ini").write_text(
        "Object GondorGuard\n    Draw W3DScriptedModelDraw ModuleTag_01\n    End\nEnd\n",
        encoding="utf-8",
    )

    # Without --show-warnings, warning-only file scans cleanly on stdout
    rc_default = umbrella_cli.main(["ini", "scan", str(warn_dir)])
    assert rc_default == umbrella_cli.EXIT_SUCCESS
    stdout_def, stderr_def = capsys.readouterr()
    assert "Scanned 2 file(s): 2 clean, 0 with errors." in stdout_def
    assert stderr_def == ""

    # With --show-warnings, prints warning count and [warning] lines to stderr and exits 0
    rc_show = umbrella_cli.main(["ini", "scan", str(warn_dir), "--show-warnings"])
    assert rc_show == umbrella_cli.EXIT_SUCCESS
    stdout_show, stderr_show = capsys.readouterr()
    assert stdout_show == ""
    assert "2 clean, 0 with errors, 1 with warnings." in stderr_show
    assert "(1 warning(s)):" in stderr_show
    assert "[warning] Style warning: missing '='" in stderr_show

    # With --warn-as-error, prints warnings and exits EXIT_ERROR
    rc_fail = umbrella_cli.main(["ini", "scan", str(warn_dir), "--warn-as-error"])
    assert rc_fail == umbrella_cli.EXIT_ERROR
    _, stderr_fail = capsys.readouterr()
    assert "[warning] Style warning: missing '='" in stderr_fail
    assert (
        "Command 'ini scan' failed: Scan failed: 1 file(s) contain style warnings."
        in stderr_fail
    )


def test_ini_cli_format_to_output_in_place_and_canonical_flags(
    tmp_path: Path,
    malformed_ini_file: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify `lotm ini format` with -o, in-place overwriting, and --enforce-equals / --canonical flags."""
    unformatted = tmp_path / "unformatted.ini"
    unformatted.write_text(
        "Object   GondorSoldier // header\n  Draw W3DScriptedModelDraw ModuleTag_01\n    Damage=25 // slash\n  End\nEND\n",
        encoding="utf-8",
    )
    formatted_dest = tmp_path / "out" / "formatted.ini"

    # Format to separate output file
    rc_out = umbrella_cli.main(
        [
            "ini",
            "format",
            str(unformatted),
            "-o",
            str(formatted_dest),
            "--strict",
            "--canonical",
        ]
    )
    assert rc_out == umbrella_cli.EXIT_SUCCESS
    assert formatted_dest.is_file()
    rendered = formatted_dest.read_text(encoding="utf-8")
    assert "Object GondorSoldier ; header\n" in rendered
    assert "    Draw = W3DScriptedModelDraw ModuleTag_01\n" in rendered
    assert "        Damage = 25 ; slash\n" in rendered
    assert rendered.endswith("End\n\n")
    stdout_out, _ = capsys.readouterr()
    assert "->" in stdout_out

    # Format in-place
    rc_inplace = umbrella_cli.main(
        [
            "ini",
            "format",
            str(unformatted),
            "--enforce-equals",
            "--normalize-ends",
            "--normalize-equals",
        ]
    )
    assert rc_inplace == umbrella_cli.EXIT_SUCCESS
    inplace_text = unformatted.read_text(encoding="utf-8")
    assert "  Draw = W3DScriptedModelDraw ModuleTag_01\n" in inplace_text
    assert "    Damage = 25 // slash\n" in inplace_text
    assert inplace_text.endswith("End\n\n")
    stdout_inplace, _ = capsys.readouterr()
    assert "in-place" in stdout_inplace

    # Strict format on malformed file fails cleanly
    rc_fail = umbrella_cli.main(["ini", "format", str(malformed_ini_file), "--strict"])
    assert rc_fail == umbrella_cli.EXIT_ERROR
    _, stderr_fail = capsys.readouterr()
    assert "Command 'ini format' failed:" in stderr_fail


def test_ini_cli_inspect_clean_empty_and_malformed_files(
    sample_ini_file: Path,
    malformed_ini_file: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify `lotm ini inspect` output across clean, blockless, warning, and malformed files."""
    # Clean file with blocks and detected schema name
    rc_clean = umbrella_cli.main(["ini", "inspect", str(sample_ini_file), "--strict"])
    assert rc_clean == umbrella_cli.EXIT_SUCCESS
    stdout_clean, stderr_clean = capsys.readouterr()
    assert "Schemas:         Object" in stdout_clean
    assert "Defines:         1" in stdout_clean
    assert "Includes:        2" in stdout_clean
    assert "Block Breakdown:" in stdout_clean
    assert "Object: 1" in stdout_clean
    assert stderr_clean == ""

    # File without blocks (only defines/comments) reports Schemas: None
    only_defines = tmp_path / "macros.inc"
    only_defines.write_text("#define MACRO_A 10\n; just a comment\n", encoding="utf-8")
    rc_noblocks = umbrella_cli.main(["ini", "inspect", str(only_defines)])
    assert rc_noblocks == umbrella_cli.EXIT_SUCCESS
    stdout_noblocks, _ = capsys.readouterr()
    assert "Schemas:         None" in stdout_noblocks
    assert "Defines:         1" in stdout_noblocks
    assert "Block Breakdown:" not in stdout_noblocks

    # File with style warnings under --show-warnings and --warn-as-error
    warn_ini = tmp_path / "warn_inspect.ini"
    warn_ini.write_text(
        "Object GondorGuard\n    Draw W3DScriptedModelDraw ModuleTag_01\n    End\nEnd\n",
        encoding="utf-8",
    )
    rc_warn_show = umbrella_cli.main(
        ["ini", "inspect", str(warn_ini), "--show-warnings"]
    )
    assert rc_warn_show == umbrella_cli.EXIT_SUCCESS
    stdout_ws, stderr_ws = capsys.readouterr()
    assert "Schemas:         Object" in stdout_ws
    assert "Warnings (1):" in stderr_ws
    assert "missing '='" in stderr_ws

    rc_warn_err = umbrella_cli.main(
        ["ini", "inspect", str(warn_ini), "--warn-as-error"]
    )
    assert rc_warn_err == umbrella_cli.EXIT_ERROR
    _, stderr_we = capsys.readouterr()
    assert "Warnings (1):" in stderr_we
    assert (
        "Command 'ini inspect' failed: Inspect failed: 1 style warning(s)" in stderr_we
    )

    # Malformed file in non-strict mode prints errors to stderr
    rc_malformed = umbrella_cli.main(["ini", "inspect", str(malformed_ini_file)])
    assert rc_malformed == umbrella_cli.EXIT_SUCCESS
    _, stderr_malformed = capsys.readouterr()
    assert "Errors (2):" in stderr_malformed

    # Malformed file in strict mode returns EXIT_ERROR
    rc_strict_err = umbrella_cli.main(
        ["ini", "inspect", str(malformed_ini_file), "--strict"]
    )
    assert rc_strict_err == umbrella_cli.EXIT_ERROR
    _, stderr_strict = capsys.readouterr()
    assert "Command 'ini inspect' failed:" in stderr_strict
