"""
@file tests/python/big/test_big_cli.py
@brief Tests for the command-line interface wrappers of the BIG archive tools.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from lotm import big
from lotm.big import cli


def test_cli_pack_successful_execution(
    standard_mod_directory: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify standard packing CLI command executes successfully and creates the archive."""
    out_big = tmp_path / "cli_test.big"
    argv = ["pack", str(standard_mod_directory), "-o", str(out_big)]

    assert cli.main(argv) == cli.EXIT_SUCCESS
    assert out_big.exists()
    assert out_big.stat().st_size > 0
    stdout, _ = capsys.readouterr()
    assert "Packed archive:" in stdout


def test_cli_pack_invalid_source_exits_with_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify packing an invalid directory exits non-zero and writes diagnostic output."""
    missing_dir = tmp_path / "void"
    argv = ["pack", str(missing_dir)]

    assert cli.main(argv) == cli.EXIT_ERROR
    _, stderr = capsys.readouterr()
    assert len(stderr.strip()) > 0
    assert "failed:" in stderr


def test_cli_unpack_successful_execution(
    standard_mod_directory: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify standard unpacking CLI command executes successfully and extracts files."""
    archive = tmp_path / "ready.big"
    extract_dir = tmp_path / "extracted"

    # Pre-pack an archive using the API to test the CLI unpacker
    big.pack(standard_mod_directory, archive)
    argv = ["unpack", str(archive), "-o", str(extract_dir)]

    assert cli.main(argv) == cli.EXIT_SUCCESS
    assert (extract_dir / "data" / "weapon.ini").exists()
    stdout, _ = capsys.readouterr()
    assert "Extracted 3 entries into:" in stdout


def test_cli_unpack_missing_archive_exits_with_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify unpacking a missing archive exits non-zero and writes diagnostic output."""
    missing_file = tmp_path / "void.big"
    argv = ["unpack", str(missing_file)]

    assert cli.main(argv) == cli.EXIT_ERROR
    _, stderr = capsys.readouterr()
    assert len(stderr.strip()) > 0
    assert "failed:" in stderr


def test_cli_unpack_with_filter_pattern(
    standard_mod_directory: Path, tmp_path: Path
) -> None:
    """Verify unpacking CLI command with -f/--filter extracts only matching files."""
    archive = tmp_path / "filtered.big"
    extract_dir = tmp_path / "extracted_filtered"

    big.pack(standard_mod_directory, archive)
    argv = ["unpack", str(archive), "-o", str(extract_dir), "-f", "art/*.dds"]

    assert cli.main(argv) == cli.EXIT_SUCCESS
    assert (extract_dir / "art" / "texture.dds").exists()
    assert not (extract_dir / "data" / "weapon.ini").exists()
    assert not (extract_dir / "readme.txt").exists()


def test_cli_diff_successful_and_verbose_execution(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify lotm-big diff CLI command executes cleanly with and without verbose and patch output."""
    base_arc = tmp_path / "base.big"
    target_arc = tmp_path / "target.big"
    patch_arc = tmp_path / "patch.big"

    base_arc.write_bytes(big.pack_to_memory({"a.txt": b"1", "b.txt": b"2"}))
    target_arc.write_bytes(big.pack_to_memory({"b.txt": b"333", "c.txt": b"4"}))

    # Non-verbose diff without patch output
    assert cli.main(["diff", str(base_arc), str(target_arc)]) == cli.EXIT_SUCCESS
    stdout_quiet, _ = capsys.readouterr()
    assert "Diff summary" in stdout_quiet

    # Verbose diff with patch output
    argv = ["diff", str(base_arc), str(target_arc), "-o", str(patch_arc), "-v"]
    assert cli.main(argv) == cli.EXIT_SUCCESS
    assert patch_arc.is_file()
    stdout_verbose, _ = capsys.readouterr()
    assert "+ c.txt" in stdout_verbose
    assert "- a.txt" in stdout_verbose
    assert "~ b.txt (1 B -> 3 B, +2 B)" in stdout_verbose
    assert "Generated delta patch:" in stdout_verbose


def test_cli_diff_missing_archive_exits_with_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify comparing a missing archive exits non-zero and writes diagnostic output."""
    missing_file = tmp_path / "void.big"
    argv = ["diff", str(missing_file), str(missing_file)]

    assert cli.main(argv) == cli.EXIT_ERROR
    _, stderr = capsys.readouterr()
    assert len(stderr.strip()) > 0
    assert "failed:" in stderr


def test_cli_overlay_successful_and_verbose_execution(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify lotm-big overlay CLI command executes cleanly for directory and file inputs."""
    arc1 = tmp_path / "01_base.big"
    arc2 = tmp_path / "02_patch.big"

    arc1.write_bytes(big.pack_to_memory({"a.ini": b"1"}))
    arc2.write_bytes(big.pack_to_memory({"a.ini": b"2", "b.ini": b"3"}))

    assert cli.main(["overlay", str(arc1), str(arc2)]) == cli.EXIT_SUCCESS
    stdout_quiet, _ = capsys.readouterr()
    assert "Resolved 2 effective entries across 2 archives" in stdout_quiet

    argv = ["overlay", str(tmp_path), "-f", "*.ini", "-v"]

    assert cli.main(argv) == cli.EXIT_SUCCESS
    stdout_verbose, _ = capsys.readouterr()
    assert "a.ini -> 02_patch.big (overrides=1)" in stdout_verbose


def test_cli_overlay_missing_source_exits_with_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify lotm-big overlay exits non-zero when given a non-existent archive path."""
    missing_file = tmp_path / "void.big"
    argv = ["overlay", str(missing_file)]

    assert cli.main(argv) == cli.EXIT_ERROR
    _, stderr = capsys.readouterr()
    assert len(stderr.strip()) > 0
    assert "failed:" in stderr


def test_cli_entry_invokes_sys_exit(
    standard_mod_directory: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify cli_entry() parses sys.argv and exits with the returned status code."""
    out_big = tmp_path / "entry.big"
    monkeypatch.setattr(
        sys,
        "argv",
        ["lotm-big", "pack", str(standard_mod_directory), "-o", str(out_big)],
    )

    with pytest.raises(SystemExit) as exc_info:
        cli.cli_entry()

    assert exc_info.value.code == cli.EXIT_SUCCESS
    assert out_big.is_file()


def test_cli_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify that lotm-big reports its version and exits with code 0."""
    with pytest.raises(SystemExit) as exc_info:
        cli.main(["--version"])

    assert exc_info.value.code == 0
    stdout, _ = capsys.readouterr()
    assert "lotm-big" in stdout


def test_cli_unpack_safe_mode_and_verbose_overwrites(
    standard_mod_directory: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify unpack --safe commits cleanly and -v prints file overwrite details."""
    archive = tmp_path / "safe_cli.big"
    extract_dir = tmp_path / "extracted_safe"
    (extract_dir / "data").mkdir(parents=True)
    (extract_dir / "data" / "weapon.ini").write_text("Old", encoding="utf-8")

    big.pack(standard_mod_directory, archive)
    argv = ["unpack", str(archive), "-o", str(extract_dir), "--safe", "-v"]

    assert cli.main(argv) == cli.EXIT_SUCCESS
    assert (extract_dir / "data" / "weapon.ini").read_text(
        encoding="utf-8"
    ) == "Damage=50"
    stdout, _ = capsys.readouterr()
    assert "Overwrite: data\\weapon.ini (3 B -> 9 B)" in stdout
    assert "Extracted 3 entries into:" in stdout


def test_cli_unpack_verbose_directory_conflict_reports_and_fails(
    standard_mod_directory: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify unpack -v reports directory collisions and exits with error when extraction fails."""
    archive = tmp_path / "conflict_cli.big"
    extract_dir = tmp_path / "extracted_conflict"
    (extract_dir / "readme.txt").mkdir(parents=True)

    big.pack(standard_mod_directory, archive)
    argv = ["unpack", str(archive), "-o", str(extract_dir), "--safe", "-v"]

    assert cli.main(argv) == cli.EXIT_ERROR
    stdout, stderr = capsys.readouterr()
    assert "Overwrite: readme.txt (directory conflict)" in stdout
    assert "Command 'unpack' failed:" in stderr
