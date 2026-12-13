"""
@file tests/python/lua/test_lua_diagnostics.py
@brief Unit tests for lotm.lua.diagnostics (validate_lua, lint_lua, LuaLintOptions, inspect_lua, LuaInspectionReport).

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lotm import lua
from lotm.lua.diagnostics import _discover_lua_targets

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


def test_validate_lua_clean_and_dialect_incompatibilities() -> None:
    """Verify validate_lua detects lexical, structural, and Lua 4.0 dialect-incompatibility errors."""
    validate_clean = lua.validate_lua("local x = 1\nreturn x\n")
    assert validate_clean == []

    # INI comments ('//' and ';') are rejected/separated unless allow_ini_comments=True
    ini_cmt_diags = lua.validate_lua("// ini slash comment\nlocal x = 1\n")
    assert any(d.severity == "error" for d in ini_cmt_diags)
    assert (
        lua.validate_lua(
            "; ini comment\n// slash\nlocal x = 1\n",
            allow_ini_comments=True,
            dialect=lua.LuaDialect.Lua40,
        )
        == []
    )

    compat_cases: list[tuple[str, str]] = [
        ("local function helper() return 1 end\n", "compat-local-function"),
        ("local x = 0xFF\n", "compat-hex-literal"),
        ("local x = a // b\n", "compat-floor-division"),
        ("for k, v in pairs(t) do end\n", "compat-generic-for"),
        ("local n = #tbl\n", "compat-length-operator"),
        ("local m = a % b\n", "compat-modulo-operator"),
        ("--[[ block comment ]]\n", "compat-block-comment"),
        ("local s = [=[hello]=]\n", "compat-long-bracket"),
        ("function f(...) return ... end\n", "compat-vararg-expression"),
        ("goto done\n", "compat-goto"),
        ("if a != b then c() end\n", "compat-c-operator"),
    ]
    for source, expected_code in compat_cases:
        diags = lua.validate_lua(source)
        assert any(d.code == expected_code and d.severity == "error" for d in diags), (
            f"Expected {expected_code} for {source!r}, got {[d.code for d in diags]}"
        )

    diag = lua.validate_lua("local x = 0xFF\n")[0]
    assert isinstance(diag, lua.LuaDiagnostic)
    assert diag.line == 1
    assert diag.column > 0
    assert diag == lua.validate_lua("local x = 0xFF\n")[0]
    assert "compat-hex-literal" in repr(diag)

    too_deep = ("do\n" * (lua.MAX_LUA_DEPTH + 1)) + ("end\n" * (lua.MAX_LUA_DEPTH + 1))
    deep_diags = lua.validate_lua(too_deep)
    assert any(d.code == "depth-exceeded" for d in deep_diags)


def test_lint_lua_options_sage_api_scopes_and_unknown_globals() -> None:
    """Verify LuaLintOptions merging, SAGE API checks, scope/reachability lints, and unknown globals."""
    opts = lua.LuaLintOptions(
        allow_ini_comments=False,
        dialect="4.0",
        allowed_globals=["MyModGlobal"],
        check_unused_locals=True,
        check_shadowed_locals=True,
        check_unreachable_code=True,
        check_sage_api=True,
        check_unknown_globals=True,
    )
    assert opts.allowed_globals == ["MyModGlobal"]
    assert opts.dialect == lua.LuaDialect.Lua40
    opts.dialect = lua.LuaDialect.Lua40
    assert opts == lua.LuaLintOptions(
        allowed_globals=["MyModGlobal"], check_unknown_globals=True
    )
    assert "LuaLintOptions" in repr(opts)

    lint_src = (
        "; allowed with override\n"
        "function TestLint(unused_param)\n"
        "    local x = 1\n"
        "    local unused_var = 2\n"
        "    if x == 1 then\n"
        "        local x = 3\n"
        "        CurDrawableSetTransitionAnimState()\n"
        "        CurDrawableShowSubObject(123)\n"
        "        MyModGlobal(x)\n"
        "        UnknownEngineCall()\n"
        "    end\n"
        "    return 1\n"
        "    local dead = 9\n"
        "end\n"
    )
    diags = lua.lint_lua(lint_src, options=opts, allow_ini_comments=True)
    codes = {d.code for d in diags}
    assert {
        "unused-local",
        "shadowed-local",
        "sage-api-arity",
        "sage-api-arg-type",
        "unknown-global",
        "unreachable-code",
    } <= codes
    assert not any(
        d.code == "unknown-global" and "MyModGlobal" in d.message for d in diags
    )

    # Disabling individual lint categories suppresses their diagnostics cleanly
    suppressed = lua.lint_lua(
        lint_src,
        options=opts,
        allow_ini_comments=True,
        allowed_globals=["MyModGlobal", "UnknownEngineCall"],
        check_unused_locals=False,
        check_shadowed_locals=False,
        check_unreachable_code=False,
        check_sage_api=False,
        check_unknown_globals=True,
    )
    assert suppressed == []


def test_inspect_lua_reports_errors_warnings_and_discover_targets(
    tmp_path: Path,
) -> None:
    """Verify inspect_lua across disk, str, Buffer, strict/warn_as_error, and _discover_lua_targets."""
    sample_lua_file = tmp_path / "unit_script.lua"
    sample_lua_file.write_text(_SAMPLE_LUA, encoding="utf-8")
    malformed_lua_file = tmp_path / "malformed.lua"
    malformed_lua_file.write_text(_MALFORMED_LUA, encoding="utf-8")
    lua_mod_directory = tmp_path / "lua_workspace"
    sub = lua_mod_directory / "nested"
    sub.mkdir(parents=True)
    (lua_mod_directory / "top.lua").write_text(_SAMPLE_LUA, encoding="utf-8")
    (sub / "sub.lua").write_text("local x = 1\n", encoding="utf-8")
    (lua_mod_directory / "readme.txt").write_text("ignored", encoding="utf-8")
    (sub / "armor.ini").write_text("Armor A\nEnd\n", encoding="utf-8")
    report = lua.inspect_lua(sample_lua_file, strict=True)
    assert isinstance(report, lua.LuaInspectionReport)
    assert report.file_path == sample_lua_file
    assert report.source_encoding == "utf-8"
    assert report.dialect == "4.0"
    assert report.functions == ["OnIdleState"]
    assert report.call_count == 3
    assert report.sage_api_calls == {
        "CurDrawablePrevAnimationState": 1,
        "CurDrawableSetTransitionAnimState": 1,
        "CurDrawableShowSubObject": 1,
    }
    assert "CurDrawableShowSubObject" in report.globals
    assert report.errors == []
    assert report.warnings == []

    # Anonymous function and Buffer input
    buf_payload = (
        b"; INI comment\n"
        b"local cb = function() return 1 end\n"
        b"CurDrawableShowSubObject()\n"
    )
    buf_report = lua.inspect_lua(
        "anon.lua",
        file_content=memoryview(buf_payload),
        allow_ini_comments=True,
        dialect="bfme2",
    )
    assert buf_report.functions == ["<anonymous>"]
    assert buf_report.sage_api_calls == {"CurDrawableShowSubObject": 1}
    assert len(buf_report.warnings) >= 1
    assert any("sage-api-arity" in w for w in buf_report.warnings)

    with pytest.raises(lua.LuaParseError, match="Lint warning\\(s\\) treated as error"):
        lua.inspect_lua(
            "anon.lua",
            file_content=buf_payload,
            allow_ini_comments=True,
            warn_as_error=True,
        )

    malformed_report = lua.inspect_lua(malformed_lua_file, strict=False)
    assert len(malformed_report.errors) >= 1
    with pytest.raises(lua.LuaParseError):
        lua.inspect_lua(malformed_lua_file, strict=True)

    with pytest.raises(lua.LuaIoError):
        lua.inspect_lua(tmp_path / "missing.lua")

    too_deep = ("do\n" * (lua.MAX_LUA_DEPTH + 1)) + ("end\n" * (lua.MAX_LUA_DEPTH + 1))
    with pytest.raises(lua.LuaSecurityError):
        lua.inspect_lua("deep.lua", file_content=too_deep)

    # _discover_lua_targets across missing path, single file, recursive vs non-recursive
    with pytest.raises(lua.LuaIoError, match="Target path does not exist"):
        _discover_lua_targets(tmp_path / "does_not_exist")
    assert _discover_lua_targets(sample_lua_file) == [sample_lua_file]
    non_rec = _discover_lua_targets(lua_mod_directory, recursive=False)
    assert non_rec == [lua_mod_directory / "top.lua"]
    rec = _discover_lua_targets(lua_mod_directory, recursive=True)
    assert rec == sorted(
        [lua_mod_directory / "top.lua", lua_mod_directory / "nested" / "sub.lua"]
    )
