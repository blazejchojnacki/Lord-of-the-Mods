"""
@file tests/python/lua/test_lua_refactor.py
@brief Unit tests for lotm.lua.refactor (rename_string_argument and rename_symbol).

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import pytest

from lotm import lua


def test_rename_string_argument_quotes_sequences_and_comment_safety() -> None:
    """Verify rename_string_argument handles single str and sequence targets, quote styles, and comment/call boundaries."""
    src = (
        '; CurDrawableShowSubObject("AXE") inside INI comment\n'
        "-- CurDrawableShowSubObject('AXE') inside Lua comment\n"
        'CurDrawableShowSubObject("AXE")\n'
        "CurDrawableHideSubObject('AXE')\n"
        "ObjectShowSubObjectPermanently(self, [[AXE]], 1)\n"
        'OtherHelper("AXE")\n'
        'local untouched = "AXE"\n'
    )

    single_updated = lua.rename_string_argument(
        src,
        "CurDrawableShowSubObject",
        "AXE",
        "SWORD",
        allow_ini_comments=True,
        dialect=lua.LuaDialect.Lua40,
    )
    assert 'CurDrawableShowSubObject("SWORD")' in single_updated
    assert "CurDrawableHideSubObject('AXE')" in single_updated
    assert 'OtherHelper("AXE")' in single_updated
    assert '; CurDrawableShowSubObject("AXE")' in single_updated
    assert "-- CurDrawableShowSubObject('AXE')" in single_updated

    seq_updated = lua.rename_string_argument(
        src,
        (
            "CurDrawableShowSubObject",
            "CurDrawableHideSubObject",
            "ObjectShowSubObjectPermanently",
        ),
        "AXE",
        "SHIELD",
        allow_ini_comments=True,
    )
    assert 'CurDrawableShowSubObject("SHIELD")' in seq_updated
    assert "CurDrawableHideSubObject('SHIELD')" in seq_updated
    assert "ObjectShowSubObjectPermanently(self, [[SHIELD]], 1)" in seq_updated
    assert 'OtherHelper("AXE")' in seq_updated
    assert 'local untouched = "AXE"' in seq_updated

    # No-op when old_value == new_value or source is empty
    assert (
        lua.rename_string_argument(src, "CurDrawableShowSubObject", "AXE", "AXE") == src
    )
    assert (
        lua.rename_string_argument("", ["CurDrawableShowSubObject"], "AXE", "SWORD")
        == ""
    )


def test_rename_symbol_scopes_fields_table_keys_comments_and_validation() -> None:
    """Verify rename_symbol renames standalone identifiers without touching fields, methods, table keys, or strings."""
    src = (
        "; Prev inside INI comment\n"
        "function UpdateState(Prev)\n"
        "    local tbl = { Prev = 1, other = Prev }\n"
        "    local x = tbl.Prev\n"
        "    local y = tbl:Prev()\n"
        '    local s = "Prev"\n'
        "    return Prev + x + y\n"
        "end\n"
    )
    renamed = lua.rename_symbol(
        src,
        "Prev",
        "PrevState",
        allow_ini_comments=True,
        dialect="4.0",
    )
    assert "; Prev inside INI comment" in renamed
    assert "function UpdateState(PrevState)" in renamed
    assert "local tbl = { Prev = 1, other = PrevState }" in renamed
    assert "local x = tbl.Prev" in renamed
    assert "local y = tbl:Prev()" in renamed
    assert 'local s = "Prev"' in renamed
    assert "return PrevState + x + y" in renamed

    assert lua.rename_symbol(src, "Prev", "Prev", allow_ini_comments=True) == src

    with pytest.raises(lua.LuaParseError, match="Invalid Lua source symbol identifier"):
        lua.rename_symbol(src, "if", "ValidName")
    with pytest.raises(lua.LuaParseError, match="Invalid Lua target symbol identifier"):
        lua.rename_symbol(src, "Prev", "123Invalid")
