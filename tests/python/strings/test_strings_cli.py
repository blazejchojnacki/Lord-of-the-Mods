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


def test_strings_cli_check_syntax_warnings_and_format(
    str_mod_directory: Path,
    malformed_str_file: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify `lotm strings check` across clean, warnings, syntax-broken, unformatted, diff, report-output, and fatal inputs."""
    # Clean syntax check on directory
    rc_clean = umbrella_cli.main(["strings", "check", str(str_mod_directory)])
    assert rc_clean == umbrella_cli.EXIT_SUCCESS
    stdout, stderr = capsys.readouterr()
    assert "Checked 2 file(s): 2 clean, 0 with syntax errors." in stdout
    assert stderr == ""

    # Already-formatted file passes --format and --warnings checks cleanly
    extra_file = str_mod_directory / "sub" / "extra.str"
    rc_fmt_ok = umbrella_cli.main(
        ["strings", "check", str(extra_file), "--format", "--canonical", "--warnings"]
    )
    assert rc_fmt_ok == umbrella_cli.EXIT_SUCCESS
    stdout_fmt_ok, stderr_fmt_ok = capsys.readouterr()
    assert "1 clean, 0 with warnings, 0 would reformat." in stdout_fmt_ok
    assert stderr_fmt_ok == ""

    # Duplicate-key file fails --warnings cleanly without modifying disk
    dup_file = tmp_path / "duplicates.str"
    dup_file.write_text(
        'OBJECT:Hero\n    "Aragorn"\nEnd\n\nobject:hero\n    "Strider"\nEnd\n\n',
        encoding="utf-8",
    )
    rc_warn = umbrella_cli.main(["strings", "check", str(dup_file), "--warnings"])
    assert rc_warn == umbrella_cli.EXIT_ERROR
    stdout_warn, stderr_warn = capsys.readouterr()
    assert stdout_warn == ""
    assert "Checked 1 file(s): 0 clean, 1 with warnings." in stderr_warn
    assert "(1 warning(s)):" in stderr_warn
    assert "[warning] [duplicate-key]" in stderr_warn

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

    # Unsupported file triggers fatal StrError cleanly under both --syntax and --format
    bad_ext = tmp_path / "bad.txt"
    bad_ext.write_text("not a str", encoding="utf-8")
    rc_fatal_syn = umbrella_cli.main(["strings", "check", str(bad_ext)])
    assert rc_fatal_syn == umbrella_cli.EXIT_ERROR
    _, stderr_fatal_syn = capsys.readouterr()
    assert "Fatal error while processing" in stderr_fatal_syn

    rc_fatal = umbrella_cli.main(["strings", "check", str(bad_ext), "--format"])
    assert rc_fatal == umbrella_cli.EXIT_ERROR
    _, stderr_fatal = capsys.readouterr()
    assert "0 clean, 1 with syntax errors, 0 would reformat." in stderr_fatal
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
        ["strings", "fix", str(batch_dir), "--format", "-o", str(tmp_path / "out.str")]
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
        ["strings", "fix", str(malformed_str_file), "--format", "--strict"]
    )
    assert rc_strict == umbrella_cli.EXIT_ERROR
    _, stderr_strict = capsys.readouterr()
    assert "Command 'strings fix' failed:" in stderr_strict


def test_strings_cli_fix_help_by_default_lossless_and_to_utf8(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify `lotm strings fix` help-by-default, missing-target guard, --format lossless mode, and --to-utf8."""
    # Bare `lotm strings fix` prints help and returns EXIT_SUCCESS
    rc_bare = umbrella_cli.main(["strings", "fix"])
    assert rc_bare == umbrella_cli.EXIT_SUCCESS
    stdout_bare, stderr_bare = capsys.readouterr()
    assert "usage:" in stdout_bare
    assert "--format" in stdout_bare
    assert stderr_bare == ""

    # Target without action flags prints help, returns EXIT_SUCCESS, and does not modify disk
    untouched = tmp_path / "untouched.str"
    untouched_raw = 'OBJECT:Hero // keep\n  "Hero"\nEND\n'
    untouched.write_text(untouched_raw, encoding="utf-8")

    rc_no_action = umbrella_cli.main(["strings", "fix", str(untouched)])
    assert rc_no_action == umbrella_cli.EXIT_SUCCESS
    stdout_na, stderr_na = capsys.readouterr()
    assert "usage:" in stdout_na
    assert stderr_na == ""
    assert untouched.read_text(encoding="utf-8") == untouched_raw

    # Action flag without target fails cleanly via StrIoError
    rc_no_target = umbrella_cli.main(["strings", "fix", "--format"])
    assert rc_no_target == umbrella_cli.EXIT_ERROR
    _, stderr_nt = capsys.readouterr()
    assert "Target file or directory path is required." in stderr_nt

    # --format performs lossless formatting (fixes indentation while keeping END and //)
    rc_lossless = umbrella_cli.main(["strings", "fix", str(untouched), "--format"])
    assert rc_lossless == umbrella_cli.EXIT_SUCCESS
    stdout_ll, _ = capsys.readouterr()
    assert "Formatted 1 of 1 file(s)." in stdout_ll
    assert untouched.read_text(encoding="utf-8") == (
        'OBJECT:Hero // keep\n    "Hero"\nEND\n\n'
    )

    # --to-utf8 alone re-encodes legacy CP1252 without reformatting text
    cp1252_file = tmp_path / "legacy_cp1252.str"
    cp1252_file.write_bytes(b'OBJECT:Hero\n  "\x93\xc9omer \x97 King\x94"\nEND\n')

    rc_cp = umbrella_cli.main(
        ["strings", "fix", str(cp1252_file), "--to-utf8", "--diff"]
    )
    assert rc_cp == umbrella_cli.EXIT_SUCCESS
    stdout_cp, _ = capsys.readouterr()
    assert "Formatted 1 of 1 file(s)." in stdout_cp
    assert "--- " not in stdout_cp
    assert cp1252_file.read_text(encoding="utf-8") == (
        'OBJECT:Hero\n  "\u201c\xc9omer \u2014 King\u201d"\nEND\n'
    )

    # Second --to-utf8 run on already-UTF-8 file is a no-op
    rc_cp_idem = umbrella_cli.main(["strings", "fix", str(cp1252_file), "--to-utf8"])
    assert rc_cp_idem == umbrella_cli.EXIT_SUCCESS
    stdout_cp_idem, _ = capsys.readouterr()
    assert "Formatted 0 of 1 file(s)." in stdout_cp_idem

    # --to-utf8 alone re-encodes legacy UTF-16 without reformatting text
    utf16_file = tmp_path / "legacy_utf16.str"
    utf16_raw = 'GUI:Title\n  "Title"\nEND\n'
    utf16_file.write_bytes(utf16_raw.encode("utf-16"))

    rc_u16 = umbrella_cli.main(["strings", "fix", str(utf16_file), "--to-utf8"])
    assert rc_u16 == umbrella_cli.EXIT_SUCCESS
    stdout_u16, _ = capsys.readouterr()
    assert "Formatted 1 of 1 file(s)." in stdout_u16
    raw_u16 = utf16_file.read_bytes()
    assert not raw_u16.startswith(b"\xff\xfe")
    assert raw_u16.decode("utf-8") == utf16_raw

    # Combined --format --to-utf8 both formats and re-encodes CP1252 to UTF-8
    combo_cp = tmp_path / "combo_cp1252.str"
    combo_cp.write_bytes(b'OBJECT:Axe\n  "\x93Gimli\x94"\nEnd\n')
    rc_combo = umbrella_cli.main(
        ["strings", "fix", str(combo_cp), "--format", "--to-utf8"]
    )
    assert rc_combo == umbrella_cli.EXIT_SUCCESS
    capsys.readouterr()
    assert combo_cp.read_text(encoding="utf-8") == (
        'OBJECT:Axe\n    "\u201cGimli\u201d"\nEnd\n\n'
    )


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
