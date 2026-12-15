"""
@file tests/python/lua/test_lua_cli.py
@brief Tests for the command-line interface subcommands (check, fix, inspect) of lotm.lua.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from pathlib import Path

import pytest

import lotm.cli as umbrella_cli
from lotm import lua

_SAMPLE_LUA = (
    "-- Sample SAGE unit script\n"
    "function OnIdleState(self)\n"
    "    local prev = CurDrawablePrevAnimationState()\n"
    '    if prev == "MOVING" then\n'
    '        CurDrawableSetTransitionAnimState("TRANS_Idle")\n'
    "    end\n"
    '    CurDrawableShowSubObject("SWORD")\n'
    "    return prev\n"
    "end\n"
)

_MALFORMED_LUA = (
    "if a == 1\n    local function helper()\n        return 0xFF\n    end\n"
)


def test_lua_cli_check_syntax_lint_format_diff_fatal_and_output(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify `lotm lua check` across clean files, --syntax, --lint, --format, --diff, style flags, fatal errors, --no-recursive, and -o."""
    sample_lua_file = tmp_path / "unit_script.lua"
    sample_lua_file.write_text(_SAMPLE_LUA, encoding="utf-8")
    malformed_lua_file = tmp_path / "malformed.lua"
    malformed_lua_file.write_text(_MALFORMED_LUA, encoding="utf-8")
    rc_clean = umbrella_cli.main(["lua", "check", str(sample_lua_file)])
    assert rc_clean == umbrella_cli.EXIT_SUCCESS
    stdout_clean, stderr_clean = capsys.readouterr()
    assert "Checked 1 file(s): 1 clean, 0 with syntax/compat errors." in stdout_clean
    assert stderr_clean == ""

    rc_malformed = umbrella_cli.main(
        ["lua", "check", str(malformed_lua_file), "--syntax"]
    )
    assert rc_malformed == umbrella_cli.EXIT_ERROR
    _, stderr_mal = capsys.readouterr()
    assert "1 with syntax/compat errors" in stderr_mal
    assert "[compat-local-function]" in stderr_mal

    # Fatal LuaError during syntax check vs format-only check (unsupported extension)
    bad_ext = tmp_path / "notes.txt"
    bad_ext.write_text("local x = 1\n", encoding="utf-8")
    rc_fatal_syn = umbrella_cli.main(["lua", "check", str(bad_ext)])
    assert rc_fatal_syn == umbrella_cli.EXIT_ERROR
    _, stderr_fs = capsys.readouterr()
    assert "Fatal error while processing" in stderr_fs

    rc_fatal_fmt = umbrella_cli.main(["lua", "check", str(bad_ext), "--format"])
    assert rc_fatal_fmt == umbrella_cli.EXIT_ERROR
    _, stderr_ff = capsys.readouterr()
    assert "Fatal error while processing" in stderr_ff

    # Missing target fails cleanly via LuaIoError
    rc_missing = umbrella_cli.main(["lua", "check", str(tmp_path / "missing_dir")])
    assert rc_missing == umbrella_cli.EXIT_ERROR
    _, stderr_miss = capsys.readouterr()
    assert "Command 'lua check' failed: Target path does not exist:" in stderr_miss

    # --no-recursive skips nested broken file
    rec_dir = tmp_path / "rec_check"
    nested = rec_dir / "sub"
    nested.mkdir(parents=True)
    (rec_dir / "ok.lua").write_text("local x = 1\n", encoding="utf-8")
    (nested / "broken.lua").write_text("local x = 0xFF\n", encoding="utf-8")

    rc_nr = umbrella_cli.main(["lua", "check", str(rec_dir), "--no-recursive"])
    assert rc_nr == umbrella_cli.EXIT_SUCCESS
    stdout_nr, _ = capsys.readouterr()
    assert "Checked 1 file(s): 1 clean" in stdout_nr

    rc_rec = umbrella_cli.main(["lua", "check", str(rec_dir)])
    assert rc_rec == umbrella_cli.EXIT_ERROR
    _, stderr_rec = capsys.readouterr()
    assert "Checked 2 file(s): 1 clean, 1 with syntax/compat errors." in stderr_rec

    # --lint reports both SAGE API warnings and dialect errors, respecting --allow-ini-comments and --lua-version
    lint_file = tmp_path / "lint.lua"
    lint_file.write_text(
        "; INI comment\n"
        "function Test(unused_p)\n"
        "    CurDrawableSetTransitionAnimState()\n"
        "end\n",
        encoding="utf-8",
    )
    rc_lint = umbrella_cli.main(
        [
            "lua",
            "check",
            str(lint_file),
            "--lint",
            "--allow-ini-comments",
            "--lua-version",
            "4.0",
        ]
    )
    assert rc_lint == umbrella_cli.EXIT_ERROR
    _, stderr_lint = capsys.readouterr()
    assert "1 with lint warnings" in stderr_lint
    assert "[warning] [sage-api-arity]" in stderr_lint
    assert "[warning] [unused-local]" in stderr_lint

    # Style flags individually imply --format and emit unified diffs with --diff
    style_cases: list[tuple[str, str, list[str]]] = [
        ("canon.lua", "if a==1 then b() end\n", ["--canonical"]),
        ("no_expand.lua", "if a==1 then b() end\n", ["--no-expand-blocks"]),
        (
            "no_op.lua",
            "if a==1 then b() end\n",
            ["--no-operator-spacing"],
        ),
        (
            "norm_cmt.lua",
            "--tight comment\nlocal x = 1\n",
            ["--normalize-comments"],
        ),
        (
            "coalesce.lua",
            "local a = 1\n\n\nlocal b = 2\n",
            ["--coalesce-blank-lines"],
        ),
    ]
    for filename, raw_text, flags in style_cases:
        sample = tmp_path / filename
        sample.write_text(raw_text, encoding="utf-8")
        rc_style = umbrella_cli.main(["lua", "check", str(sample), *flags, "--diff"])
        assert rc_style == umbrella_cli.EXIT_ERROR
        _, stderr_style = capsys.readouterr()
        assert "1 would reformat" in stderr_style
        assert "--- " in stderr_style
        assert sample.read_text(encoding="utf-8") == raw_text

    # Combined --syntax --lint --format --diff writing atomically to -o
    combo_dir = tmp_path / "combo"
    combo_dir.mkdir()
    (combo_dir / "clean.lua").write_text("return 1\n", encoding="utf-8")
    (combo_dir / "err.lua").write_text("local x = 0x1\n", encoding="utf-8")
    (combo_dir / "reformat.lua").write_text(
        "if a==1 then CurDrawableShowSubObject() end\n",
        encoding="utf-8",
    )
    report_path = tmp_path / "reports" / "lua_check.txt"
    rc_combo = umbrella_cli.main(
        [
            "lua",
            "check",
            str(combo_dir),
            "--syntax",
            "--lint",
            "--format",
            "--diff",
            "-o",
            str(report_path),
        ]
    )
    assert rc_combo == umbrella_cli.EXIT_ERROR
    assert report_path.is_file()
    report_text = report_path.read_text(encoding="utf-8")
    assert (
        "Checked 3 file(s): 1 clean, 1 with syntax/compat errors, 2 with lint warnings, 1 would reformat."
        in report_text
    )
    assert "[compat-hex-literal]" in report_text
    assert "[warning] [sage-api-arity]" in report_text
    assert "--- " in report_text
    stdout_combo, stderr_combo = capsys.readouterr()
    assert "Check report written to" in stdout_combo
    assert stderr_combo == ""


def test_lua_cli_fix_help_validation_format_minify_to_utf8_and_output(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify `lotm lua fix` help-by-default, conflict/target/-o guards, --format, --minify, --to-utf8, --dry-run, --diff, and --strict."""
    malformed_lua_file = tmp_path / "malformed.lua"
    malformed_lua_file.write_text(_MALFORMED_LUA, encoding="utf-8")
    # Bare `lotm lua fix` and `lotm lua fix <target>` without flags print help and leave disk untouched
    rc_bare = umbrella_cli.main(["lua", "fix"])
    assert rc_bare == umbrella_cli.EXIT_SUCCESS
    stdout_bare, _ = capsys.readouterr()
    assert "usage:" in stdout_bare

    untouched = tmp_path / "untouched.lua"
    untouched.write_text("local x=1\n", encoding="utf-8")
    rc_no_flags = umbrella_cli.main(["lua", "fix", str(untouched)])
    assert rc_no_flags == umbrella_cli.EXIT_SUCCESS
    stdout_nf, _ = capsys.readouterr()
    assert "usage:" in stdout_nf
    assert untouched.read_text(encoding="utf-8") == "local x=1\n"

    # Error guards: --minify + --format conflict, missing target, -o on directory
    rc_conflict = umbrella_cli.main(
        ["lua", "fix", str(untouched), "--minify", "--format"]
    )
    assert rc_conflict == umbrella_cli.EXIT_ERROR
    _, stderr_cf = capsys.readouterr()
    assert "Cannot combine --minify with formatting flags." in stderr_cf

    rc_no_target = umbrella_cli.main(["lua", "fix", "--format"])
    assert rc_no_target == umbrella_cli.EXIT_ERROR
    _, stderr_nt = capsys.readouterr()
    assert "Target file or directory path is required." in stderr_nt

    dir_out = tmp_path / "dir_out"
    dir_out.mkdir()
    (dir_out / "a.lua").write_text("local x = 1\n", encoding="utf-8")
    rc_dir_o = umbrella_cli.main(
        ["lua", "fix", str(dir_out), "--format", "-o", str(tmp_path / "out.lua")]
    )
    assert rc_dir_o == umbrella_cli.EXIT_ERROR
    _, stderr_do = capsys.readouterr()
    assert "--output can only be used when fixing a single .lua file." in stderr_do

    # --dry-run + --diff with style flags previews without mutating, then applies atomically to -o
    style_file = tmp_path / "style.lua"
    style_raw = ";header\n\n\nlocal x=1\nif x==1 then y() end\n"
    style_file.write_text(style_raw, encoding="utf-8")

    rc_dry = umbrella_cli.main(
        [
            "lua",
            "fix",
            str(style_file),
            "--canonical",
            "--allow-ini-comments",
            "--lua-version",
            "4.0",
            "--dry-run",
            "--diff",
        ]
    )
    assert rc_dry == umbrella_cli.EXIT_SUCCESS
    stdout_dry, _ = capsys.readouterr()
    assert "[dry-run] Checked 1 file(s): 1 would be modified." in stdout_dry
    assert "--- " in stdout_dry
    assert style_file.read_text(encoding="utf-8") == style_raw

    out_single = tmp_path / "single" / "formatted.lua"
    rc_out = umbrella_cli.main(
        [
            "lua",
            "fix",
            str(style_file),
            "--format",
            "--allow-ini-comments",
            "--no-expand-blocks",
            "--no-operator-spacing",
            "--normalize-comments",
            "--coalesce-blank-lines",
            "-o",
            str(out_single),
        ]
    )
    assert rc_out == umbrella_cli.EXIT_SUCCESS
    assert out_single.is_file()
    out_text = out_single.read_text(encoding="utf-8")
    assert "; header\n" in out_text
    assert "\n\n\n" not in out_text
    assert "if x==1 then y() end\n" in out_text

    # -o on an already-clean single file still writes destination
    clean_in = tmp_path / "clean_in.lua"
    clean_in.write_text("local x = 1\n", encoding="utf-8")
    clean_out = tmp_path / "single" / "clean_out.lua"
    rc_clean_out = umbrella_cli.main(
        ["lua", "fix", str(clean_in), "--format", "-o", str(clean_out)]
    )
    assert rc_clean_out == umbrella_cli.EXIT_SUCCESS
    assert clean_out.read_text(encoding="utf-8") == "local x = 1\n"
    capsys.readouterr()

    # --minify compacts valid script and --strict aborts on malformed script
    min_file = tmp_path / "min.lua"
    min_file.write_text("-- comment\nlocal a = 1\nlocal b = 2\n", encoding="utf-8")
    rc_min = umbrella_cli.main(["lua", "fix", str(min_file), "--minify"])
    assert rc_min == umbrella_cli.EXIT_SUCCESS
    assert min_file.read_text(encoding="utf-8") == "local a=1 local b=2"
    capsys.readouterr()

    rc_strict_fail = umbrella_cli.main(
        ["lua", "fix", str(malformed_lua_file), "--format", "--strict"]
    )
    assert rc_strict_fail == umbrella_cli.EXIT_ERROR
    _, stderr_sf = capsys.readouterr()
    assert "Command 'lua fix' failed:" in stderr_sf

    # --to-utf8 re-encodes legacy CP1252 without altering unformatted text, and is idempotent
    cp_file = tmp_path / "legacy.lua"
    cp_file.write_bytes(b"-- \x93\xc9omer\x94\nlocal x=1\n")
    rc_utf8 = umbrella_cli.main(["lua", "fix", str(cp_file), "--to-utf8"])
    assert rc_utf8 == umbrella_cli.EXIT_SUCCESS
    stdout_u8, _ = capsys.readouterr()
    assert "Fixed 1 of 1 file(s) (0 already clean)." in stdout_u8
    assert cp_file.read_text(encoding="utf-8") == "-- \u201c\xc9omer\u201d\nlocal x=1\n"
    assert lua.parse_lua(cp_file, strict=True).source_encoding == "utf-8"

    rc_utf8_idem = umbrella_cli.main(["lua", "fix", str(cp_file), "--to-utf8"])
    assert rc_utf8_idem == umbrella_cli.EXIT_SUCCESS
    stdout_idem, _ = capsys.readouterr()
    assert "Fixed 0 of 1 file(s) (1 already clean)." in stdout_idem


def test_lua_cli_inspect_clean_warnings_errors_and_strict(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify `lotm lua inspect` output across clean, functionless, warning, and malformed scripts."""
    sample_lua_file = tmp_path / "unit_script.lua"
    sample_lua_file.write_text(_SAMPLE_LUA, encoding="utf-8")
    malformed_lua_file = tmp_path / "malformed.lua"
    malformed_lua_file.write_text(_MALFORMED_LUA, encoding="utf-8")
    rc_clean = umbrella_cli.main(["lua", "inspect", str(sample_lua_file), "--strict"])
    assert rc_clean == umbrella_cli.EXIT_SUCCESS
    stdout_clean, stderr_clean = capsys.readouterr()
    assert "Encoding: utf-8" in stdout_clean
    assert "Lua Dialect: 4.0" in stdout_clean
    assert "Functions (1): OnIdleState" in stdout_clean
    assert "Call Sites: 3" in stdout_clean
    assert "SAGE API Calls:" in stdout_clean
    assert "CurDrawableShowSubObject: 1" in stdout_clean
    assert stderr_clean == ""

    # Script with no functions and no SAGE calls prints 'Functions (0): none'
    plain_file = tmp_path / "plain.lua"
    plain_file.write_text(
        "; comment\nlocal x = 1\nCurDrawableShowSubObject()\n", encoding="utf-8"
    )
    rc_plain = umbrella_cli.main(
        [
            "lua",
            "inspect",
            str(plain_file),
            "--show-warnings",
            "--allow-ini-comments",
            "--lua-version",
            "bfme2",
        ]
    )
    assert rc_plain == umbrella_cli.EXIT_SUCCESS
    stdout_p, stderr_p = capsys.readouterr()
    assert "Functions (0): none" in stdout_p
    assert "Warnings (" in stderr_p
    assert "sage-api-arity" in stderr_p

    rc_warn_err = umbrella_cli.main(
        [
            "lua",
            "inspect",
            str(plain_file),
            "--warn-as-error",
            "--allow-ini-comments",
        ]
    )
    assert rc_warn_err == umbrella_cli.EXIT_ERROR
    stdout_we, stderr_we = capsys.readouterr()
    assert "Functions (0): none" in stdout_we
    assert "Warnings (2):" in stderr_we
    assert "Command 'lua inspect' failed: Inspect failed: 2 warning(s)" in stderr_we

    rc_mal_non_strict = umbrella_cli.main(["lua", "inspect", str(malformed_lua_file)])
    assert rc_mal_non_strict == umbrella_cli.EXIT_SUCCESS
    _, stderr_mal = capsys.readouterr()
    assert "Errors (" in stderr_mal

    rc_mal_strict = umbrella_cli.main(
        ["lua", "inspect", str(malformed_lua_file), "--strict"]
    )
    assert rc_mal_strict == umbrella_cli.EXIT_ERROR
    _, stderr_ms = capsys.readouterr()
    assert "Command 'lua inspect' failed:" in stderr_ms
