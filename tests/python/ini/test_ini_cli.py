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
from lotm import ini


def test_ini_cli_check_clean_syntax_fatal_and_no_recursive(
    ini_mod_directory: Path,
    malformed_ini_file: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify `lotm ini check` across clean dirs, syntax errors, fatal IniError, missing target, and --no-recursive."""
    # Clean directory syntax check succeeds on stdout
    rc_clean = umbrella_cli.main(["ini", "check", str(ini_mod_directory)])
    assert rc_clean == umbrella_cli.EXIT_SUCCESS
    stdout, stderr = capsys.readouterr()
    assert "Checked 2 file(s): 2 clean, 0 with syntax errors." in stdout
    assert stderr == ""

    # Syntax errors fail with EXIT_ERROR and emit structured codes to stderr
    rc_syntax = umbrella_cli.main(["ini", "check", str(malformed_ini_file)])
    assert rc_syntax == umbrella_cli.EXIT_ERROR
    stdout_syn, stderr_syn = capsys.readouterr()
    assert stdout_syn == ""
    assert "1 with syntax errors" in stderr_syn
    assert "[stray-end]" in stderr_syn
    assert "[unclosed-block]" in stderr_syn

    # Fatal IniError during syntax check (unsupported extension)
    bad_ext = tmp_path / "notes.txt"
    bad_ext.write_text("plain text", encoding="utf-8")
    rc_fatal_syn = umbrella_cli.main(["ini", "check", str(bad_ext)])
    assert rc_fatal_syn == umbrella_cli.EXIT_ERROR
    _, stderr_fatal_syn = capsys.readouterr()
    assert "Fatal error while processing" in stderr_fatal_syn

    # Fatal IniError during --format-only check (unsupported extension)
    rc_fatal_fmt = umbrella_cli.main(["ini", "check", str(bad_ext), "--format"])
    assert rc_fatal_fmt == umbrella_cli.EXIT_ERROR
    _, stderr_fatal_fmt = capsys.readouterr()
    assert "Fatal error while processing" in stderr_fatal_fmt

    # Missing target fails cleanly with IniIoError on stderr
    rc_missing = umbrella_cli.main(["ini", "check", str(tmp_path / "does_not_exist")])
    assert rc_missing == umbrella_cli.EXIT_ERROR
    _, stderr_missing = capsys.readouterr()
    assert "Command 'ini check' failed: Target path does not exist:" in stderr_missing

    # --no-recursive checks only top-level files and skips broken nested files
    tree = tmp_path / "tree_check"
    nested = tree / "nested"
    nested.mkdir(parents=True)
    (tree / "clean_top.ini").write_text("Armor TopArmor\nEnd\n\n", encoding="utf-8")
    (nested / "broken_deep.ini").write_text("Armor UnclosedDeep\n", encoding="utf-8")

    rc_nonrec = umbrella_cli.main(["ini", "check", str(tree), "--no-recursive"])
    assert rc_nonrec == umbrella_cli.EXIT_SUCCESS
    stdout_nr, stderr_nr = capsys.readouterr()
    assert "Checked 1 file(s): 1 clean, 0 with syntax errors." in stdout_nr
    assert stderr_nr == ""

    rc_rec = umbrella_cli.main(["ini", "check", str(tree)])
    assert rc_rec == umbrella_cli.EXIT_ERROR
    _, stderr_rec = capsys.readouterr()
    assert "Checked 2 file(s): 1 clean, 1 with syntax errors." in stderr_rec


def test_ini_cli_check_format_diff_arity_warnings_style_flags_and_output(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify `lotm ini check` with --format, --diff, --arity, --warnings, style flags, and -o report output."""
    check_dir = tmp_path / "check_suite"
    check_dir.mkdir()

    clean_file = check_dir / "clean.ini"
    clean_file.write_text(
        "Armor CleanArmor\n    Armor = DEFAULT 10%\nEnd\n\n", encoding="utf-8"
    )

    missing_eq_file = check_dir / "missing_eq.ini"
    missing_eq_file.write_text(
        "Object GondorGuard\n    Draw W3DScriptedModelDraw ModuleTag_01\n    End\nEnd\n\n",
        encoding="utf-8",
    )

    arity_file = check_dir / "arity.ini"
    arity_file.write_text("Object MoriaDebrisPileA (Rocks)\nEnd\n\n", encoding="utf-8")

    # --arity reports only arity-mismatch (ignoring missing-equals)
    rc_arity_clean = umbrella_cli.main(
        ["ini", "check", str(missing_eq_file), "--arity"]
    )
    assert rc_arity_clean == umbrella_cli.EXIT_SUCCESS
    stdout_ac, stderr_ac = capsys.readouterr()
    assert "1 clean, 0 with warnings." in stdout_ac
    assert stderr_ac == ""

    rc_arity_hit = umbrella_cli.main(["ini", "check", str(arity_file), "--arity"])
    assert rc_arity_hit == umbrella_cli.EXIT_ERROR
    _, stderr_ah = capsys.readouterr()
    assert "1 with warnings" in stderr_ah
    assert "[arity-mismatch]" in stderr_ah

    # --warnings reports both missing-equals and arity-mismatch
    rc_warns = umbrella_cli.main(["ini", "check", str(check_dir), "--warnings"])
    assert rc_warns == umbrella_cli.EXIT_ERROR
    _, stderr_warns = capsys.readouterr()
    assert "Checked 3 file(s): 1 clean, 2 with warnings." in stderr_warns
    assert "[missing-equals]" in stderr_warns
    assert "[arity-mismatch]" in stderr_warns

    # Clean file passes --format --canonical
    rc_fmt_ok = umbrella_cli.main(
        ["ini", "check", str(clean_file), "--format", "--canonical"]
    )
    assert rc_fmt_ok == umbrella_cli.EXIT_SUCCESS
    stdout_fok, stderr_fok = capsys.readouterr()
    assert "1 clean, 0 would reformat." in stdout_fok
    assert stderr_fok == ""

    # Style flags individually trigger --format checks without modifying disk
    style_cases: list[tuple[str, str, str]] = [
        (
            "enforce_eq.ini",
            "Object Hero\n    Draw W3DScriptedModelDraw M1\n    End\nEnd\n\n",
            "--enforce-equals",
        ),
        (
            "norm_ends.ini",
            "Armor A\n    Armor = DEFAULT 10%\nEND\n\n",
            "--normalize-ends",
        ),
        (
            "norm_hdr.ini",
            "Armor   A\n    Armor = DEFAULT 10%\nEnd\n\n",
            "--normalize-headers",
        ),
        (
            "norm_eq.ini",
            "Armor A\n    Armor=DEFAULT 10%\nEnd\n\n",
            "--normalize-equals",
        ),
        (
            "norm_cmt.ini",
            "Armor A\n    // comment\nEnd\n\n",
            "--normalize-comments",
        ),
        (
            "coalesce.ini",
            "Armor A\n\n\n    Armor = DEFAULT 10%\nEnd\n\n",
            "--coalesce-blank-lines",
        ),
    ]
    for filename, raw_text, flag in style_cases:
        sample = tmp_path / filename
        sample.write_text(raw_text, encoding="utf-8")
        rc_style = umbrella_cli.main(["ini", "check", str(sample), flag, "--diff"])
        assert rc_style == umbrella_cli.EXIT_ERROR
        _, stderr_style = capsys.readouterr()
        assert "1 would reformat" in stderr_style
        assert "--- " in stderr_style
        assert sample.read_text(encoding="utf-8") == raw_text

    # Combined --syntax --warnings --format --diff with -o atomic report file
    combo_dir = tmp_path / "combo"
    combo_dir.mkdir()
    (combo_dir / "ok.ini").write_text("Armor Ok\nEnd\n\n", encoding="utf-8")
    combo_bad = combo_dir / "bad.ini"
    combo_bad.write_text(
        "Object Hero\n  Draw W3DScriptedModelDraw M1\n  End\n",
        encoding="utf-8",
    )
    report_out = tmp_path / "reports" / "ini_check.txt"
    rc_combo = umbrella_cli.main(
        [
            "ini",
            "check",
            str(combo_dir),
            "--syntax",
            "--warnings",
            "--format",
            "--diff",
            "-o",
            str(report_out),
        ]
    )
    assert rc_combo == umbrella_cli.EXIT_ERROR
    assert report_out.is_file()
    report_text = report_out.read_text(encoding="utf-8")
    assert (
        "Checked 2 file(s): 1 clean, 1 with syntax errors, 1 with warnings, 1 would reformat."
        in report_text
    )
    assert "(1 error(s), 1 warning(s), needs formatting):" in report_text
    assert "[unclosed-block]" in report_text
    assert "[missing-equals]" in report_text
    assert "--- " in report_text
    stdout_combo, stderr_combo = capsys.readouterr()
    assert "Check report written to" in stdout_combo
    assert stderr_combo == ""


def test_ini_cli_fix_help_by_default_missing_target_and_output_guards(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify `lotm ini fix` help-by-default, missing target guard, and single-file -o contract."""
    # Bare `lotm ini fix` prints help to stdout and returns 0
    rc_bare = umbrella_cli.main(["ini", "fix"])
    assert rc_bare == umbrella_cli.EXIT_SUCCESS
    stdout_bare, stderr_bare = capsys.readouterr()
    assert "usage:" in stdout_bare
    assert "--format" in stdout_bare
    assert stderr_bare == ""

    # `lotm ini fix <target>` with no action flags prints help, returns 0, and leaves disk untouched
    untouched = tmp_path / "untouched.ini"
    untouched_raw = "Armor A\nArmor=DEFAULT 10%\nEND\n"
    untouched.write_text(untouched_raw, encoding="utf-8")

    rc_no_flags = umbrella_cli.main(["ini", "fix", str(untouched)])
    assert rc_no_flags == umbrella_cli.EXIT_SUCCESS
    stdout_nf, stderr_nf = capsys.readouterr()
    assert "usage:" in stdout_nf
    assert stderr_nf == ""
    assert untouched.read_text(encoding="utf-8") == untouched_raw

    # Action flag without target fails cleanly via IniIoError
    rc_no_target = umbrella_cli.main(["ini", "fix", "--format"])
    assert rc_no_target == umbrella_cli.EXIT_ERROR
    _, stderr_nt = capsys.readouterr()
    assert "Target file or directory path is required." in stderr_nt

    # -o on directory fails cleanly
    batch_dir = tmp_path / "dir_out_err"
    batch_dir.mkdir()
    (batch_dir / "a.ini").write_text("Armor A\nEnd\n", encoding="utf-8")
    rc_dir_out = umbrella_cli.main(
        ["ini", "fix", str(batch_dir), "--format", "-o", str(tmp_path / "out.ini")]
    )
    assert rc_dir_out == umbrella_cli.EXIT_ERROR
    _, stderr_do = capsys.readouterr()
    assert (
        "--output can only be used when fixing a single .ini or .inc file." in stderr_do
    )

    # -o on single file succeeds and writes atomically
    dest_file = tmp_path / "single_out" / "fixed.ini"
    rc_single = umbrella_cli.main(
        [
            "ini",
            "fix",
            str(untouched),
            "--canonical",
            "-o",
            str(dest_file),
        ]
    )
    assert rc_single == umbrella_cli.EXIT_SUCCESS
    assert dest_file.is_file()
    assert dest_file.read_text(encoding="utf-8") == (
        "Armor A\n    Armor = DEFAULT 10%\nEnd\n\n"
    )
    stdout_single, _ = capsys.readouterr()
    assert "Fixed '" in stdout_single
    assert "->" in stdout_single


def test_ini_cli_fix_format_repair_unsafe_tidy_strict_dry_run_and_idempotency(
    tmp_path: Path,
    malformed_ini_file: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify `lotm ini fix` across --format, style flags, --repair, --unsafe-fixes, --tidy, --strict, --dry-run, --diff, and --no-recursive."""
    # --repair alone fixes malformed files and leaves clean unformatted files untouched
    repair_dir = tmp_path / "repair_only"
    repair_dir.mkdir()
    unformatted_valid = repair_dir / "unformatted_valid.ini"
    unformatted_raw = "Armor A\nArmor=DEFAULT 10%\nEND\n"
    unformatted_valid.write_text(unformatted_raw, encoding="utf-8")

    broken_file = repair_dir / "broken.ini"
    broken_file.write_text(
        "Object MoriaDebrisPileA (Rocks)\n    Draw W3DScriptedModelDraw M1\n    End\n",
        encoding="utf-8",
    )

    rc_repair = umbrella_cli.main(["ini", "fix", str(repair_dir), "--repair"])
    assert rc_repair == umbrella_cli.EXIT_SUCCESS
    stdout_rep, _ = capsys.readouterr()
    assert "Fixed 1 of 2 file(s)." in stdout_rep
    assert unformatted_valid.read_text(encoding="utf-8") == unformatted_raw
    repaired_text = broken_file.read_text(encoding="utf-8")
    assert "Object MoriaDebrisPileA (Rocks)\n" in repaired_text
    assert "    Draw = W3DScriptedModelDraw M1\n" in repaired_text
    assert repaired_text.endswith("End\n\n")

    # --tidy applies canonical formatting + safe repairs, but does NOT apply unsafe fixes
    tidy_file = tmp_path / "tidy.ini"
    tidy_file.write_text(
        "Object   MoriaDebrisPileA   (Rocks) // hdr\n"
        "  Draw W3DScriptedModelDraw M1\n"
        "    Damage=50\n"
        "  END\n",
        encoding="utf-8",
    )
    rc_tidy = umbrella_cli.main(["ini", "fix", str(tidy_file), "--tidy"])
    assert rc_tidy == umbrella_cli.EXIT_SUCCESS
    capsys.readouterr()
    tidy_out = tidy_file.read_text(encoding="utf-8")
    assert "Object MoriaDebrisPileA (Rocks) ; hdr\n" in tidy_out
    assert "    Draw = W3DScriptedModelDraw M1\n" in tidy_out
    assert "        Damage = 50\n" in tidy_out
    assert tidy_out.endswith("End\n\n")

    # --unsafe-fixes moves excess header tokens into inline comment
    rc_unsafe = umbrella_cli.main(["ini", "fix", str(tidy_file), "--unsafe-fixes"])
    assert rc_unsafe == umbrella_cli.EXIT_SUCCESS
    capsys.readouterr()
    unsafe_out = tidy_file.read_text(encoding="utf-8")
    assert "Object MoriaDebrisPileA ; (Rocks) ; hdr\n" in unsafe_out

    # --dry-run + --diff previews changes without mutating disk, then real run + idempotent second run
    style_file = tmp_path / "style_fix.ini"
    style_raw = (
        "Object   GondorSoldier // hdr\n"
        "  Draw W3DScriptedModelDraw M1\n"
        "\n\n"
        "    Damage=25\n"
        "  End\n"
        "END\n"
    )
    style_file.write_text(style_raw, encoding="utf-8")

    style_flags = [
        "--enforce-equals",
        "--normalize-ends",
        "--normalize-headers",
        "--normalize-equals",
        "--normalize-comments",
        "--coalesce-blank-lines",
    ]
    rc_dry = umbrella_cli.main(
        ["ini", "fix", str(style_file), *style_flags, "--dry-run", "--diff"]
    )
    assert rc_dry == umbrella_cli.EXIT_SUCCESS
    stdout_dry, _ = capsys.readouterr()
    assert "Would fix 1 of 1 file(s) (dry-run)." in stdout_dry
    assert "--- " in stdout_dry
    assert style_file.read_text(encoding="utf-8") == style_raw

    rc_apply = umbrella_cli.main(["ini", "fix", str(style_file), *style_flags])
    assert rc_apply == umbrella_cli.EXIT_SUCCESS
    stdout_app, _ = capsys.readouterr()
    assert "Fixed 1 of 1 file(s)." in stdout_app
    applied_text = style_file.read_text(encoding="utf-8")
    assert "Object GondorSoldier ; hdr\n" in applied_text
    assert "    Draw = W3DScriptedModelDraw M1\n" in applied_text
    assert "        Damage = 25\n" in applied_text
    assert "\n\n\n" not in applied_text
    assert applied_text.endswith("End\n\n")

    rc_idem = umbrella_cli.main(["ini", "fix", str(style_file), *style_flags])
    assert rc_idem == umbrella_cli.EXIT_SUCCESS
    stdout_idem, _ = capsys.readouterr()
    assert "Fixed 0 of 1 file(s)." in stdout_idem

    # --no-recursive only fixes top-level file
    rec_dir = tmp_path / "rec_fix"
    rec_sub = rec_dir / "sub"
    rec_sub.mkdir(parents=True)
    top_file = rec_dir / "top.ini"
    deep_file = rec_sub / "deep.ini"
    top_file.write_text("Armor A\nArmor = DEFAULT 10%\nEnd\n", encoding="utf-8")
    deep_raw = "Armor B\nArmor = DEFAULT 20%\nEnd\n"
    deep_file.write_text(deep_raw, encoding="utf-8")

    rc_nr = umbrella_cli.main(
        ["ini", "fix", str(rec_dir), "--format", "--no-recursive"]
    )
    assert rc_nr == umbrella_cli.EXIT_SUCCESS
    stdout_nr, _ = capsys.readouterr()
    assert "Fixed 1 of 1 file(s)." in stdout_nr
    assert deep_file.read_text(encoding="utf-8") == deep_raw

    # --strict aborts on malformed file without --repair, but succeeds when --repair is passed
    rc_strict_fail = umbrella_cli.main(
        ["ini", "fix", str(malformed_ini_file), "--format", "--strict"]
    )
    assert rc_strict_fail == umbrella_cli.EXIT_ERROR
    _, stderr_sf = capsys.readouterr()
    assert "Command 'ini fix' failed:" in stderr_sf

    strict_repair_copy = tmp_path / "strict_repair.ini"
    strict_repair_copy.write_text(
        malformed_ini_file.read_text(encoding="utf-8"), encoding="utf-8"
    )
    rc_strict_repair = umbrella_cli.main(
        ["ini", "fix", str(strict_repair_copy), "--repair", "--strict"]
    )
    assert rc_strict_repair == umbrella_cli.EXIT_SUCCESS
    stdout_sr, _ = capsys.readouterr()
    assert "Fixed 1 of 1 file(s)." in stdout_sr
    assert ini.validate_ini(strict_repair_copy) == []


def test_ini_cli_fix_to_utf8_alone_and_with_format(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify `lotm ini fix --to-utf8` re-encodes legacy CP1252/UTF-16 without reformatting, and combines with --format."""
    # CP1252 file re-encoded with --to-utf8 alone preserves exact unformatted text
    cp1252_file = tmp_path / "legacy_cp1252.ini"
    cp1252_file.write_bytes(
        b"Weapon Sword ; \x93\xc9omer \x97 Blade\x94\nDamage=40\nEND\n"
    )

    rc_cp = umbrella_cli.main(["ini", "fix", str(cp1252_file), "--to-utf8", "--diff"])
    assert rc_cp == umbrella_cli.EXIT_SUCCESS
    stdout_cp, _ = capsys.readouterr()
    assert "Fixed 1 of 1 file(s)." in stdout_cp
    assert "--- " not in stdout_cp
    assert cp1252_file.read_text(encoding="utf-8") == (
        "Weapon Sword ; \u201c\xc9omer \u2014 Blade\u201d\nDamage=40\nEND\n"
    )
    assert ini.parse_ini(cp1252_file, strict=True).source_encoding == "utf-8"

    # Second --to-utf8 run on already-UTF-8 file is a no-op
    rc_cp_idem = umbrella_cli.main(["ini", "fix", str(cp1252_file), "--to-utf8"])
    assert rc_cp_idem == umbrella_cli.EXIT_SUCCESS
    stdout_cp_idem, _ = capsys.readouterr()
    assert "Fixed 0 of 1 file(s)." in stdout_cp_idem

    # UTF-16 file re-encoded with --to-utf8 alone preserves exact unformatted text
    utf16_file = tmp_path / "legacy_utf16.ini"
    utf16_raw = "Weapon Bow\nDamage=25\nEND\n"
    utf16_file.write_bytes(utf16_raw.encode("utf-16"))

    rc_u16 = umbrella_cli.main(["ini", "fix", str(utf16_file), "--to-utf8"])
    assert rc_u16 == umbrella_cli.EXIT_SUCCESS
    stdout_u16, _ = capsys.readouterr()
    assert "Fixed 1 of 1 file(s)." in stdout_u16
    raw_bytes = utf16_file.read_bytes()
    assert not raw_bytes.startswith(b"\xff\xfe")
    assert raw_bytes.decode("utf-8") == utf16_raw

    # Combined --format --to-utf8 both formats and re-encodes CP1252 to UTF-8
    combo_cp = tmp_path / "combo_cp1252.ini"
    combo_cp.write_bytes(b"Weapon Axe ; \x93Gimli\x94\nDamage=80\nEnd\n")
    rc_combo = umbrella_cli.main(["ini", "fix", str(combo_cp), "--format", "--to-utf8"])
    assert rc_combo == umbrella_cli.EXIT_SUCCESS
    capsys.readouterr()
    assert combo_cp.read_text(encoding="utf-8") == (
        "Weapon Axe ; \u201cGimli\u201d\n    Damage=80\nEnd\n\n"
    )
    assert ini.parse_ini(combo_cp, strict=True).source_encoding == "utf-8"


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


def test_ini_cli_check_and_fix_embedded_lua_scripts(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify `lotm ini check` and `lotm ini fix` embedded BeginScript validation, --skip-scripts, --lua-version, --format-scripts, --canonical, and --tidy."""
    bad_script_ini = tmp_path / "bad_script.ini"
    bad_script_ini.write_text(
        "Object GondorSoldier\n"
        "    BeginScript InitTag\n"
        "        local x = 0xFF\n"
        "    EndScript\n"
        "End\n\n",
        encoding="utf-8",
    )

    # Default `lotm ini check` validates embedded BeginScript Lua bodies
    rc_bad = umbrella_cli.main(
        ["ini", "check", str(bad_script_ini), "--lua-version", "4.0"]
    )
    assert rc_bad == umbrella_cli.EXIT_ERROR
    _, stderr_bad = capsys.readouterr()
    assert "[lua-compat-hex-literal]" in stderr_bad

    # --skip-scripts skips embedded Lua validation
    rc_skip = umbrella_cli.main(["ini", "check", str(bad_script_ini), "--skip-scripts"])
    assert rc_skip == umbrella_cli.EXIT_SUCCESS
    stdout_skip, stderr_skip = capsys.readouterr()
    assert "1 clean, 0 with syntax errors." in stdout_skip
    assert stderr_skip == ""

    # `lotm ini check --format-scripts` and `--canonical` detect unformatted BeginScript bodies
    messy_script_ini = tmp_path / "messy_script.ini"
    messy_raw = (
        "Object   GondorSoldier\n"
        "    BeginScript InitTag\n"
        "        if x==1 then y() end\n"
        "    EndScript\n"
        "END\n"
    )
    messy_script_ini.write_text(messy_raw, encoding="utf-8")

    rc_fmt_script_chk = umbrella_cli.main(
        [
            "ini",
            "check",
            str(messy_script_ini),
            "--format-scripts",
            "--lua-version",
            "bfme2",
            "--diff",
        ]
    )
    assert rc_fmt_script_chk == umbrella_cli.EXIT_ERROR
    _, stderr_fsc = capsys.readouterr()
    assert "1 would reformat" in stderr_fsc
    assert "+        if x == 1 then" in stderr_fsc

    rc_canon_chk = umbrella_cli.main(
        ["ini", "check", str(messy_script_ini), "--canonical"]
    )
    assert rc_canon_chk == umbrella_cli.EXIT_ERROR
    _, stderr_cc = capsys.readouterr()
    assert "1 would reformat" in stderr_cc

    # `lotm ini fix --format-scripts` forwards comment/blank-line normalization while preserving INI equals and End tokens
    fmt_target = tmp_path / "fix_fmt_script.ini"
    fmt_target.write_text(
        "Object GondorSoldier\n"
        "    Damage=50\n"
        "    BeginScript InitTag\n"
        "        ;tight comment\n"
        "\n\n\n"
        "        if x==1 then y() end\n"
        "    EndScript\n"
        "END\n",
        encoding="utf-8",
    )
    rc_fix_fs = umbrella_cli.main(
        [
            "ini",
            "fix",
            str(fmt_target),
            "--format-scripts",
            "--normalize-comments",
            "--coalesce-blank-lines",
            "--lua-version",
            "4.0",
        ]
    )
    assert rc_fix_fs == umbrella_cli.EXIT_SUCCESS
    capsys.readouterr()
    fmt_out = fmt_target.read_text(encoding="utf-8")
    assert "    Damage=50\n" in fmt_out
    assert "        ; tight comment\n" in fmt_out
    assert "\n\n\n" not in fmt_out
    assert "        if x == 1 then\n" in fmt_out
    assert "            y()\n" in fmt_out
    assert "END\n" in fmt_out

    # `lotm ini fix --tidy --lua-version 4.0` repairs unclosed blocks AND formats embedded Lua canonically
    tidy_target = tmp_path / "tidy_script.ini"
    tidy_target.write_text(
        "Object   GondorSoldier\n"
        "    BeginScript InitTag\n"
        "        ;tight comment\n"
        "        if x==1 then y() end\n"
        "    EndScript\n",
        encoding="utf-8",
    )
    rc_tidy = umbrella_cli.main(
        ["ini", "fix", str(tidy_target), "--tidy", "--lua-version", "4.0"]
    )
    assert rc_tidy == umbrella_cli.EXIT_SUCCESS
    capsys.readouterr()
    tidy_out = tidy_target.read_text(encoding="utf-8")
    assert "Object GondorSoldier\n" in tidy_out
    assert "        ; tight comment\n" in tidy_out
    assert "        if x == 1 then\n" in tidy_out
    assert tidy_out.endswith("End\n\n")
