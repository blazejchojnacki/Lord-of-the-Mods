"""
@file tests/python/strings/test_strings_cli.py
@brief Tests for the action-first CLI subcommands (`check`, `fix`, `inspect`) of lotm.strings.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from pathlib import Path

import pytest

import lotm.cli as umbrella_cli


def test_strings_cli_check_syntax_and_format(
    str_mod_directory: Path,
    malformed_str_file: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify `lotm strings check` across clean, syntax-broken, unformatted, diff, report-output, and fatal inputs."""
    # Clean syntax check on directory
    rc_clean = umbrella_cli.main(["strings", "check", str(str_mod_directory)])
    assert rc_clean == umbrella_cli.EXIT_SUCCESS
    stdout, stderr = capsys.readouterr()
    assert "Checked 2 file(s): 2 clean, 0 with syntax errors." in stdout
    assert stderr == ""

    # Already-formatted file passes --format check cleanly
    extra_file = str_mod_directory / "sub" / "extra.str"
    rc_fmt_ok = umbrella_cli.main(
        ["strings", "check", str(extra_file), "--format", "--canonical"]
    )
    assert rc_fmt_ok == umbrella_cli.EXIT_SUCCESS
    stdout_fmt_ok, stderr_fmt_ok = capsys.readouterr()
    assert "1 clean, 0 would reformat." in stdout_fmt_ok
    assert stderr_fmt_ok == ""

    # Unformatted file fails --format / --diff without mutating disk
    messy_file = tmp_path / "messy.str"
    messy_raw = 'OBJECT:Sword // hdr\n  "Sword"\nend\n'
    messy_file.write_text(messy_raw, encoding="utf-8")

    rc_diff = umbrella_cli.main(
        ["strings", "check", str(messy_file), "--canonical", "--diff"]
    )
    assert rc_diff == umbrella_cli.EXIT_ERROR
    stdout_diff, stderr_diff = capsys.readouterr()
    assert stdout_diff == ""
    assert "1 would reformat" in stderr_diff
    assert "(needs formatting):" in stderr_diff
    assert "--- " in stderr_diff
    assert messy_file.read_text(encoding="utf-8") == messy_raw

    # Both --syntax and --format on malformed file with -o report file
    report_out = tmp_path / "reports" / "str_check.txt"
    rc_both = umbrella_cli.main(
        [
            "strings",
            "check",
            str(malformed_str_file),
            "--syntax",
            "--format",
            "-o",
            str(report_out),
        ]
    )
    assert rc_both == umbrella_cli.EXIT_ERROR
    assert report_out.is_file()
    report_text = report_out.read_text(encoding="utf-8")
    assert "3 error(s), needs formatting" in report_text
    stdout_out, _ = capsys.readouterr()
    assert "Check report written to" in stdout_out

    # Format check on unsupported file catches StrError cleanly as a fatal finding
    bad_ext = tmp_path / "bad.txt"
    bad_ext.write_text("not a str", encoding="utf-8")
    rc_fatal = umbrella_cli.main(["strings", "check", str(bad_ext), "--format"])
    assert rc_fatal == umbrella_cli.EXIT_ERROR
    _, stderr_fatal = capsys.readouterr()
    assert "Fatal error while processing" in stderr_fatal


def test_strings_cli_fix_dry_run_output_and_batch(
    tmp_path: Path,
    malformed_str_file: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify `lotm strings fix` with --dry-run, --diff, -o, recursive batch, and error guards."""
    batch_dir = tmp_path / "batch_str"
    nested = batch_dir / "nested"
    nested.mkdir(parents=True)

    unformatted = batch_dir / "messy.str"
    unformatted_raw = 'OBJECT:Hero // hdr\n  "Hero" // txt\nEND\n'
    unformatted.write_text(unformatted_raw, encoding="utf-8")

    already_clean = nested / "clean.str"
    already_clean.write_text('GUI:Ok\n    "Ok"\nEnd\n\n', encoding="utf-8")

    # --dry-run + --diff previews changes without mutating disk
    rc_dry = umbrella_cli.main(
        ["strings", "fix", str(batch_dir), "--canonical", "--dry-run", "--diff"]
    )
    assert rc_dry == umbrella_cli.EXIT_SUCCESS
    stdout_dry, _ = capsys.readouterr()
    assert "Would format 1 of 2 file(s) (dry-run)." in stdout_dry
    assert "--- " in stdout_dry
    assert unformatted.read_text(encoding="utf-8") == unformatted_raw

    # -o on directory fails cleanly
    rc_bad_out = umbrella_cli.main(
        ["strings", "fix", str(batch_dir), "-o", str(tmp_path / "out.str")]
    )
    assert rc_bad_out == umbrella_cli.EXIT_ERROR
    _, stderr_bad_out = capsys.readouterr()
    assert "--output can only be used when fixing a single .str file." in stderr_bad_out

    # Single-file -o writes formatted copy to destination
    dest_file = tmp_path / "formatted" / "hero.str"
    rc_out = umbrella_cli.main(
        [
            "strings",
            "fix",
            str(unformatted),
            "-o",
            str(dest_file),
            "--strict",
            "--canonical",
        ]
    )
    assert rc_out == umbrella_cli.EXIT_SUCCESS
    assert dest_file.read_text(encoding="utf-8") == (
        'OBJECT:Hero ; hdr\n    "Hero" ; txt\nEnd\n\n'
    )
    stdout_out, _ = capsys.readouterr()
    assert "->" in stdout_out

    # In-place recursive batch fix updates only changed files
    rc_batch = umbrella_cli.main(["strings", "fix", str(batch_dir), "--canonical"])
    assert rc_batch == umbrella_cli.EXIT_SUCCESS
    stdout_batch, _ = capsys.readouterr()
    assert "Formatted 1 of 2 file(s)." in stdout_batch
    assert unformatted.read_text(encoding="utf-8") == (
        'OBJECT:Hero ; hdr\n    "Hero" ; txt\nEnd\n\n'
    )

    # Second run is idempotent (0 of 2 changed)
    rc_idem = umbrella_cli.main(["strings", "fix", str(batch_dir), "--canonical"])
    assert rc_idem == umbrella_cli.EXIT_SUCCESS
    stdout_idem, _ = capsys.readouterr()
    assert "Formatted 0 of 2 file(s)." in stdout_idem

    # --strict fails on malformed input
    rc_strict = umbrella_cli.main(
        ["strings", "fix", str(malformed_str_file), "--strict"]
    )
    assert rc_strict == umbrella_cli.EXIT_ERROR
    _, stderr_strict = capsys.readouterr()
    assert "Command 'strings fix' failed:" in stderr_strict


def test_strings_cli_inspect_clean_empty_and_malformed(
    sample_str_file: Path,
    malformed_str_file: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify `lotm strings inspect` across valid, comment-only, and malformed files."""
    rc_clean = umbrella_cli.main(
        ["strings", "inspect", str(sample_str_file), "--strict"]
    )
    assert rc_clean == umbrella_cli.EXIT_SUCCESS
    stdout, stderr = capsys.readouterr()
    assert "Entries:         3" in stdout
    assert "Category Breakdown:" in stdout
    assert "OBJECT: 1" in stdout
    assert "CUSTOM_MOD: 1" in stdout
    assert stderr == ""

    comment_only = tmp_path / "comments.str"
    comment_only.write_text("; only a comment\n", encoding="utf-8")
    rc_empty = umbrella_cli.main(["strings", "inspect", str(comment_only)])
    assert rc_empty == umbrella_cli.EXIT_SUCCESS
    stdout_empty, _ = capsys.readouterr()
    assert "Entries:         0" in stdout_empty
    assert "Category Breakdown:" not in stdout_empty

    rc_lenient = umbrella_cli.main(["strings", "inspect", str(malformed_str_file)])
    assert rc_lenient == umbrella_cli.EXIT_SUCCESS
    _, stderr_lenient = capsys.readouterr()
    assert "Errors (3):" in stderr_lenient

    rc_strict = umbrella_cli.main(
        ["strings", "inspect", str(malformed_str_file), "--strict"]
    )
    assert rc_strict == umbrella_cli.EXIT_ERROR
    _, stderr_strict = capsys.readouterr()
    assert "Command 'strings inspect' failed:" in stderr_strict
