"""
@file tests/python/lua/test_lua_parser.py
@brief Unit and concurrency tests for lotm.lua.parser (parse_lua, parse_lua_script, LuaDocument, AST metadata).

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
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

_MALFORMED_LUA = (
    "if a == 1\n    local function helper()\n        return 0xFF\n    end\n"
)


def test_parse_lua_from_disk_str_and_buffer_inputs(tmp_path: Path) -> None:
    """Verify parse_lua across disk paths, str, bytes, bytearray, memoryview, and encodings."""
    sample_lua_file = tmp_path / "unit_script.lua"
    sample_lua_file.write_text(_SAMPLE_LUA, encoding="utf-8")
    doc_path = lua.parse_lua(sample_lua_file, strict=True)
    doc_str = lua.parse_lua(str(sample_lua_file), strict=True, file_content=_SAMPLE_LUA)
    raw_bytes = _SAMPLE_LUA.encode("utf-8")
    doc_bytes = lua.parse_lua("buf.lua", strict=True, file_content=raw_bytes)
    doc_ba = lua.parse_lua("buf.lua", strict=True, file_content=bytearray(raw_bytes))
    doc_mv = lua.parse_lua("buf.lua", strict=True, file_content=memoryview(raw_bytes))

    assert doc_path.source_encoding == "utf-8"
    assert doc_path.dialect == lua.LuaDialect.Lua40
    assert doc_path.allow_ini_comments is False
    assert not doc_path.has_errors
    assert doc_str.source == doc_bytes.source == doc_ba.source == doc_mv.source
    assert doc_bytes == doc_ba == doc_mv

    empty_doc = lua.parse_lua("empty.lua", strict=True, file_content=b"")
    assert empty_doc.source == ""
    assert empty_doc.functions == []

    cp1252_file = tmp_path / "cp1252.lua"
    cp1252_file.write_bytes(b"-- \x93\xc9omer\x94\nlocal x = 1\n")
    doc_cp = lua.parse_lua(cp1252_file, strict=True)
    assert doc_cp.source_encoding == "cp1252"
    assert "\u201c\xc9omer\u201d" in doc_cp.source

    utf16_file = tmp_path / "utf16.lua"
    utf16_file.write_bytes("local x = 1\n".encode("utf-16"))
    doc_u16 = lua.parse_lua(utf16_file, strict=True)
    assert doc_u16.source_encoding == "utf-16-le"
    assert doc_u16.source == "local x = 1\n"


def test_parse_lua_strict_ini_comments_dialects_and_errors(tmp_path: Path) -> None:
    """Verify strict vs non-strict parsing, allow_ini_comments, dialect inputs, and error classes."""
    malformed_lua_file = tmp_path / "malformed.lua"
    malformed_lua_file.write_text(_MALFORMED_LUA, encoding="utf-8")
    non_strict = lua.parse_lua(malformed_lua_file, strict=False)
    assert non_strict.has_errors
    assert len(non_strict.diagnostics) >= 1

    with pytest.raises(lua.LuaParseError):
        lua.parse_lua(malformed_lua_file, strict=True)

    ini_comment_src = "; SAGE header comment\n// C++ style comment\nlocal x = 1\n"
    doc_no_ini = lua.parse_lua(
        "c.lua", strict=False, file_content=ini_comment_src, allow_ini_comments=False
    )
    assert doc_no_ini.has_errors

    doc_with_ini = lua.parse_lua(
        "c.lua",
        strict=True,
        file_content=ini_comment_src,
        allow_ini_comments=True,
        dialect=lua.LuaDialect.Lua40,
    )
    assert doc_with_ini.allow_ini_comments is True
    assert not doc_with_ini.has_errors

    doc_alias = lua.parse_lua(
        "alias.lua", strict=True, file_content="local y = 2\n", dialect="bfme2"
    )
    assert doc_alias.dialect == lua.LuaDialect.Lua40

    with pytest.raises(lua.LuaParseError, match="Unsupported Lua version/dialect"):
        lua.parse_lua("x.lua", file_content="local a = 1", dialect="5.1")

    with pytest.raises(lua.LuaParseError, match="Invalid .lua file path"):
        lua.parse_lua(tmp_path / "bad.txt", file_content="local a = 1")

    with pytest.raises(lua.LuaIoError, match="not found"):
        lua.parse_lua(tmp_path / "missing.lua")

    too_deep = ("do\n" * (lua.MAX_LUA_DEPTH + 1)) + ("end\n" * (lua.MAX_LUA_DEPTH + 1))
    with pytest.raises(lua.LuaSecurityError, match="nesting depth"):
        lua.parse_lua("deep.lua", file_content=too_deep)


def test_parse_lua_script_and_metadata_extraction() -> None:
    """Verify parse_lua_script and extracted functions, locals, calls, string args, and globals."""
    snippet = (
        "; inline INI comment\n"
        "local g_used = 10\n"
        "function MyObj:Update(self, delta, ...)\n"
        "    local inner = delta + g_used\n"
        '    CurDrawableShowSubObject("AXE")\n'
        "    local cb = function() return inner end\n"
        "    return cb\n"
        "end\n"
        "GlobalFlag = 1\n"
    )
    doc = lua.parse_lua_script(snippet, source_name="BeginScript#1", strict=True)
    assert doc.name == "BeginScript#1"
    assert doc.allow_ini_comments is True
    assert not doc.has_errors

    assert len(doc.functions) == 2
    fn0 = doc.functions[0]
    assert isinstance(fn0, lua.LuaFunctionInfo)
    assert fn0.name == "MyObj:Update"
    assert fn0.params == ["self", "delta"]
    assert fn0.is_local is False
    assert fn0.is_vararg is True
    assert fn0.start_line == 3
    assert fn0.end_line == 8
    assert fn0 == doc.functions[0]
    assert fn0 != doc.functions[1]
    assert "MyObj:Update" in repr(fn0)

    anon_fn = doc.functions[1]
    assert anon_fn.name == ""

    assert len(doc.locals) >= 4
    loc0 = doc.locals[0]
    assert isinstance(loc0, lua.LuaLocalInfo)
    assert loc0.name == "g_used"
    assert loc0.line == 2
    assert loc0.column == 7
    assert loc0.scope_depth == 0
    assert loc0.is_param is False
    assert loc0 == doc.locals[0]
    assert loc0 != doc.locals[1]
    assert "g_used" in repr(loc0)
    assert any(loc.name == "delta" and loc.is_param for loc in doc.locals)

    assert len(doc.calls) == 1
    call = doc.calls[0]
    assert isinstance(call, lua.LuaCallSite)
    assert call.callee == "CurDrawableShowSubObject"
    assert call.arg_count == 1
    assert call.line == 5
    assert call.column == 5
    assert call.byte_offset >= 0
    assert call.byte_length > 0
    assert call == doc.calls[0]
    assert "CurDrawableShowSubObject" in repr(call)

    assert len(call.string_args) == 1
    sarg = call.string_args[0]
    assert isinstance(sarg, lua.LuaStringArg)
    assert sarg.arg_index == 0
    assert sarg.value == "AXE"
    assert sarg.line == 5
    assert sarg.column > 0
    assert sarg.byte_offset > 0
    assert sarg.byte_length == len('"AXE"')
    assert sarg == call.string_args[0]
    assert "AXE" in repr(sarg)

    assert "CurDrawableShowSubObject" in doc.globals
    assert "GlobalFlag" in doc.globals

    too_deep = ("(" * (lua.MAX_LUA_DEPTH + 1)) + "1" + (")" * (lua.MAX_LUA_DEPTH + 1))
    with pytest.raises(lua.LuaSecurityError, match="nesting depth"):
        lua.parse_lua_script(too_deep)


def test_lua_document_mutability_clone_reparse_and_print() -> None:
    """Verify LuaDocument source assignment, set_source, reparse, clone, print, and equality."""
    doc = lua.parse_lua_script("local a=1\n", source_name="orig")
    clone = doc.clone()
    assert clone == doc
    assert "LuaDocument" in repr(doc)

    doc.name = "renamed"
    assert clone.name == "orig"
    assert doc != clone

    doc.source = "function Foo()\n    return 1\nend\n"
    assert [f.name for f in doc.functions] == ["Foo"]
    assert clone.functions == []

    doc.set_source("if x==1 then y() end", strict=False)
    assert doc.print() == "if x==1 then y() end"
    formatted = doc.print(lua.LuaFormatOptions())
    assert formatted == "if x == 1 then\n    y()\nend\n"

    # Strong exception safety: strict set_source failure leaves previous document state intact
    prev_source = doc.source
    with pytest.raises(lua.LuaParseError):
        doc.set_source("if broken", strict=True)
    assert doc.source == prev_source

    doc.reparse(strict=True)
    assert not doc.has_errors


def test_lua_parser_gil_release_concurrency() -> None:
    """Verify concurrent Lua parsing across a ThreadPoolExecutor completes deterministically."""
    payloads = [
        f"function Fn_{idx}(x)\n    return x + {idx}\nend\n{_SAMPLE_LUA}"
        for idx in range(16)
    ]

    def _worker(item: tuple[int, str]) -> tuple[int, list[str]]:
        idx, text = item
        doc = lua.parse_lua(
            f"worker_{idx}.lua",
            strict=True,
            file_content=text,
            allow_ini_comments=False,
        )
        return idx, [fn.name for fn in doc.functions]

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_worker, enumerate(payloads)))

    assert results == [(idx, [f"Fn_{idx}", "OnIdleState"]) for idx in range(16)]
