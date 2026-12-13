"""
@file tests/python/lua/test_lua_formatter.py
@brief Unit tests for lotm.lua.formatter (format_lua, format_lua_text, check_lua_format, minify_lua, LuaFormatOptions, warnings, and atomic writes).

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
import warnings
from pathlib import Path

import pytest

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

_MESSY_LUA = (
    "; INI-style comment\n"
    "function   OnDamage(self,amount)\n"
    'if amount>0 then CurDrawablePlaySound("Hit") end\n'
    "\n\n\n"
    "local x=amount+1\n"
    "return x\n"
    "end\n"
)

_MALFORMED_LUA = (
    "if a == 1\n    local function helper()\n        return 0xFF\n    end\n"
)


def test_lua_format_options_and_format_lua_text() -> None:
    """Verify LuaFormatOptions properties, canonical(), dialect setter, equality, repr, and format_lua_text."""
    default_opts = lua.LuaFormatOptions()
    assert default_opts.indent == lua.LEVEL_INDENT
    assert default_opts.expand_single_line_blocks is True
    assert default_opts.normalize_operator_spacing is True
    assert default_opts.normalize_comments is False
    assert default_opts.coalesce_blank_lines is False
    assert default_opts.allow_ini_comments is False
    assert default_opts.dialect == lua.LuaDialect.Lua40
    assert default_opts == lua.LuaFormatOptions()
    assert "LuaFormatOptions" in repr(default_opts)

    default_opts.dialect = "bfme2"
    assert default_opts.dialect == lua.LuaDialect.Lua40
    with pytest.raises(lua.LuaParseError):
        default_opts.dialect = "5.3"

    canon = lua.LuaFormatOptions.canonical(
        indent="  ", allow_ini_comments=True, dialect="4.0"
    )
    assert canon != default_opts
    assert canon.indent == "  "
    assert canon.expand_single_line_blocks is True
    assert canon.normalize_operator_spacing is True
    assert canon.normalize_comments is True
    assert canon.coalesce_blank_lines is True
    assert canon.allow_ini_comments is True

    res_ok = lua.format_lua_text("if x==1 then y() end")
    assert isinstance(res_ok, lua.LuaFormatResult)
    assert res_ok.had_errors is False
    assert res_ok.diagnostics == []
    assert res_ok.formatted_text == "if x == 1 then\n    y()\nend\n"
    assert res_ok == lua.format_lua_text("if x==1 then y() end")
    assert "LuaFormatResult" in repr(res_ok)

    res_indented = lua.format_lua_text(
        "local a=1\n", options=canon, base_indent_level=2
    )
    assert res_indented.formatted_text == "    local a = 1\n"

    res_err = lua.format_lua_text("if x == 1\n    y()\n")
    assert res_err.had_errors is True
    assert len(res_err.diagnostics) >= 1
    assert res_err.formatted_text == "if x == 1\n    y()\n"
    assert res_err != res_ok


def test_format_lua_option_merging_and_toggles() -> None:
    """Verify format_lua option merging across base LuaFormatOptions and explicit keyword overrides."""
    base_opts = lua.LuaFormatOptions(
        indent="  ",
        expand_single_line_blocks=False,
        normalize_operator_spacing=False,
        normalize_comments=False,
        coalesce_blank_lines=False,
        allow_ini_comments=True,
    )

    preserved = lua.format_lua("messy.lua", file_content=_MESSY_LUA, options=base_opts)
    assert 'if amount>0 then CurDrawablePlaySound("Hit") end\n' in preserved
    assert "\n\n\n" in preserved

    overridden = lua.format_lua(
        "messy.lua",
        file_content=_MESSY_LUA,
        options=base_opts,
        indent="    ",
        expand_single_line_blocks=True,
        normalize_operator_spacing=True,
        normalize_comments=True,
        coalesce_blank_lines=True,
        allow_ini_comments=True,
        dialect=lua.LuaDialect.Lua40,
        base_indent_level=1,
    )
    assert "    ; INI-style comment\n" in overridden
    assert "    function OnDamage(self, amount)\n" in overridden
    assert "        if amount > 0 then\n" in overridden
    assert '            CurDrawablePlaySound("Hit")\n' in overridden
    assert "        local x = amount + 1\n" in overridden
    assert "\n\n\n" not in overridden


def test_format_lua_warnings_strict_and_atomic_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify LuaScriptWarning emission, warning-as-error propagation, strict mode, encoding, and atomic cleanup."""
    sample_lua_file = tmp_path / "unit_script.lua"
    sample_lua_file.write_text(_SAMPLE_LUA, encoding="utf-8")
    malformed_lua_file = tmp_path / "malformed.lua"
    malformed_lua_file.write_text(_MALFORMED_LUA, encoding="utf-8")
    with pytest.warns(lua.LuaScriptWarning, match=r"\[compat-local-function\]"):
        fallback = lua.format_lua(malformed_lua_file, strict=False)
    assert "local function helper()" in fallback

    warn_out = tmp_path / "warn_out.lua"
    with warnings.catch_warnings():
        warnings.simplefilter("error", lua.LuaScriptWarning)
        with pytest.raises(lua.LuaScriptWarning):
            lua.format_lua(malformed_lua_file, output_path=warn_out, strict=False)
    assert not warn_out.exists()

    with pytest.raises(lua.LuaParseError):
        lua.format_lua(malformed_lua_file, strict=True)

    # Encoding preservation (CP1252 and UTF-16LE) and UTF-8 fallback warning
    cp1252_src = tmp_path / "cp1252.lua"
    cp1252_src.write_bytes(b"-- \x93\xc9omer \x97 Blade\x94\nlocal x=1\n")
    cp1252_out = tmp_path / "out" / "cp1252_out.lua"
    lua.format_lua(cp1252_src, output_path=cp1252_out, normalize_operator_spacing=True)
    assert b"\x93\xc9omer \x97 Blade\x94" in cp1252_out.read_bytes()
    assert lua.parse_lua(cp1252_out, strict=True).source_encoding == "cp1252"

    utf16_out = tmp_path / "out" / "utf16_out.lua"
    lua.format_lua(
        "le.lua",
        output_path=utf16_out,
        file_content="local x=1\n".encode("utf-16"),
    )
    assert utf16_out.read_bytes().startswith(b"\xff\xfe")

    fallback_out = tmp_path / "out" / "fallback_utf8.lua"
    with pytest.warns(UserWarning, match="falling back to 'utf-8'"):
        lua.format_lua(
            "pl.lua",
            output_path=fallback_out,
            file_content="-- Łódź\nlocal x = 1\n",
            encoding="cp1252",
        )
    assert "Łódź" in fallback_out.read_text(encoding="utf-8")

    # Atomic temp-file cleanup when os.replace fails
    fail_dest = tmp_path / "out" / "atomic_fail.lua"
    created_tmp: list[Path] = []

    def _mock_replace_fail(src: os.PathLike[str], dst: os.PathLike[str]) -> None:
        src_path = Path(src)
        assert src_path.is_file()
        created_tmp.append(src_path)
        raise OSError("Simulated atomic rename failure")

    with monkeypatch.context() as m:
        m.setattr(os, "replace", _mock_replace_fail)
        with pytest.raises(OSError, match="Simulated atomic rename failure"):
            lua.format_lua(sample_lua_file, output_path=fail_dest, strict=True)

    assert len(created_tmp) == 1
    assert not created_tmp[0].exists()
    assert not fail_dest.exists()
    assert list((tmp_path / "out").glob("*.lotm_tmp")) == []


def test_check_lua_format_clean_dirty_disk_str_and_buffer(tmp_path: Path) -> None:
    """Verify check_lua_format across disk, str (BOM/CRLF), Buffer payloads, and strict errors."""
    clean_src = "local x = 1\n"
    assert lua.check_lua_format("clean.lua", file_content=clean_src) == (True, "")

    bom_crlf = "\ufefflocal x = 1\r\n"
    assert lua.check_lua_format("bom.lua", file_content=bom_crlf) == (True, "")

    buf_payload = b"if a==1 then b() end\n"
    ok_buf, diff_buf = lua.check_lua_format(
        "buf.lua", file_content=memoryview(buf_payload)
    )
    assert ok_buf is False
    assert "--- buf.lua (original)" in diff_buf
    assert "+++ buf.lua (formatted)" in diff_buf
    assert "-if a==1 then b() end" in diff_buf
    assert "+if a == 1 then" in diff_buf

    disk_file = tmp_path / "disk.lua"
    disk_file.write_text("local x = 1\n", encoding="utf-8")
    assert lua.check_lua_format(disk_file) == (True, "")

    disk_file.write_text("local x=1\n", encoding="utf-8")
    ok_disk, diff_disk = lua.check_lua_format(disk_file)
    assert ok_disk is False
    assert "+local x = 1" in diff_disk

    with pytest.raises(lua.LuaParseError):
        lua.check_lua_format("bad.lua", file_content="if a == 1\n", strict=True)


def test_minify_lua_behavior_and_error_paths() -> None:
    """Verify minify_lua strips comments/whitespace, honours allow_ini_comments, and rejects invalid/deep scripts."""
    src = "-- Lua comment\nlocal a = 1\nlocal b = a + 2\nreturn b\n"
    assert lua.minify_lua(src) == "local a=1 local b=a+2 return b"

    ambig_src = "f()\n(g)()\n"
    assert lua.minify_lua(ambig_src, allow_ini_comments=False) == "f();(g)()"

    ini_src = "; INI comment\n// Slash comment\nf()\n(g)()\n"
    minified_ini = lua.minify_lua(
        ini_src, allow_ini_comments=True, dialect=lua.LuaDialect.Lua40
    )
    assert ";" not in minified_ini
    assert minified_ini == "f()\n(g)()"

    with pytest.raises(lua.LuaParseError):
        lua.minify_lua("if a == 1\n")

    too_deep = ("do\n" * (lua.MAX_LUA_DEPTH + 1)) + ("end\n" * (lua.MAX_LUA_DEPTH + 1))
    with pytest.raises(lua.LuaSecurityError, match="nesting depth"):
        lua.minify_lua(too_deep)
