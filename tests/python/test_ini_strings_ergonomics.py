"""
@file tests/python/test_ini_strings_ergonomics.py
@brief Python tests for INI AST ergonomics, ChildDelimiterSpec, validate_move, STR diagnostics/lines, and max_bytes.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lotm import ini, lua, strings


def test_ini_leaf_clone_set_key_value_and_atomic_update() -> None:
    """Verify leaf .clone(), StatementNode.set_key_value(), and atomic ConstructLevel/ScriptNode.update()."""
    cmt = ini.CommentNode("; note")
    assert cmt.clone() == cmt

    stmt = ini.StatementNode("Damage   =   40", "; dmg")
    stmt_copy = stmt.clone()
    assert stmt_copy == stmt
    stmt.set_key_value("FireDamage", "60")
    assert stmt.text == "FireDamage   =   60"
    assert stmt_copy.text == "Damage   =   40"

    stmt.set_key_value("FireDamage", "70", has_equals=False)
    assert stmt.text == "FireDamage 70"
    with pytest.raises(ValueError):
        stmt.set_key_value("Bad=Key", "1")
    with pytest.raises(ValueError):
        stmt.set_key_value("Bad:Key", "1")
    with pytest.raises(ini.IniSecurityError):
        stmt.set_key_value("K" * (ini.SAGE_MAX_BLOCK_NAME_LEN + 1), "1")
    with pytest.raises(ini.IniSecurityError):
        stmt.set_key_value("GoodKey", "V" * (ini.SAGE_MAX_IDENTIFIER_LEN + 1))

    inc = ini.IncludeNode('"a.inc"')
    assert inc.clone() == inc
    defn = ini.DefineNode("#define X 1")
    assert defn.clone() == defn

    scr = ini.ScriptNode("BeginScript", "OnInit", content=["x = 1"])
    assert scr.clone() == scr
    scr.update(identifier="OnReady", content=["y = 2"])
    assert scr.identifier == "OnReady"
    assert scr.content == ["y = 2"]
    with pytest.raises(ini.IniSecurityError):
        scr.update(name="N" * (ini.SAGE_MAX_BLOCK_NAME_LEN + 1), identifier="Bad")
    assert scr.identifier == "OnReady"

    lvl = ini.ConstructLevel("Object", ["Hero"])
    lvl.update(
        delimiter="ChildObject",
        args=["Hero2", "Hero"],
        expected_arity=ini.Arity.Two,
    )
    assert lvl.delimiter == "ChildObject"
    assert lvl.args == ["Hero2", "Hero"]
    assert lvl.expected_arity == ini.Arity.Two
    with pytest.raises(ini.IniSecurityError):
        lvl.update(
            delimiter="D" * (ini.SAGE_MAX_BLOCK_NAME_LEN + 1),
            args=["ShouldNotApply"],
        )
    assert lvl.delimiter == "ChildObject"
    assert lvl.args == ["Hero2", "Hero"]


def test_ini_allowed_child_specs_and_validate_move() -> None:
    """Verify DelimiterGroup.allowed_child_specs() and ConstructFile.validate_move()."""
    group = ini.DelimiterGroup(
        [["Object"], ["AddModule", "ReplaceModule"], ["Draw =", "= OVERRIDE"]],
        optional_levels=[1],
        name="CustomObj",
    )
    specs = group.allowed_child_specs("Object")
    assert [s.delimiter for s in specs] == [
        "AddModule",
        "ReplaceModule",
        "Draw",
        "OVERRIDE",
    ]
    assert specs[0].is_optional_wrapper is True
    assert specs[2].raw_token == "Draw ="
    assert specs[2].expects_equals is True
    assert specs[2].is_structured_value is False
    assert specs[3].raw_token == "= OVERRIDE"
    assert specs[3].is_structured_value is True
    assert "ChildDelimiterSpec" in repr(specs[2])
    assert group.allowed_child_specs("Object", level=-1) == []

    doc = ini.parse_ini(
        "object.ini",
        strict=True,
        file_content=(
            "Object HeroA\n"
            "    AddModule\n"
            "        Draw = W3DScriptedModelDraw TagA\n"
            "        End\n"
            "    End\n"
            "End\n"
            "Object HeroB\n"
            "    ReplaceModule\n"
            "        Body = ActiveBody TagB\n"
            "        End\n"
            "    End\n"
            "End\n"
        ),
    )
    hero_a = doc.find_block("Object", "HeroA")
    hero_b = doc.find_block("Object", "HeroB")
    assert hero_a is not None and hero_b is not None
    add_mod = hero_a.find_block("AddModule")
    rep_mod = hero_b.find_block("ReplaceModule")
    assert add_mod is not None and rep_mod is not None
    draw = add_mod.find_block("Draw")
    assert draw is not None

    assert doc.validate_move(draw, hero_b) is None
    assert doc.validate_move(draw, rep_mod, 0) is None
    assert doc.validate_move(hero_a, doc) is None
    assert doc.validate_move(hero_a, None) is None

    cycle_err = doc.validate_move(hero_a, draw)
    assert cycle_err is not None and "descendants" in cycle_err

    stack_err = doc.validate_move(add_mod, rep_mod)
    assert stack_err is not None and "optional wrapper" in stack_err

    root_err = doc.validate_move(draw, doc)
    assert root_err is not None and "root level" in root_err

    # Invalidly nested target parent under active schema rejects moving a child block into it
    doc.append(ini.ConstructLevel("Weapon", ["Misplaced"], end_token="End"))
    misplaced = doc[-1]
    assert isinstance(misplaced, ini.ConstructLevel)
    invalid_parent_err = doc.validate_move(draw, misplaced)
    assert (
        invalid_parent_err is not None
        and "Target parent block is not valid" in invalid_parent_err
    )

    other_doc = ini.parse_ini("other.ini", file_content="")
    foreign_err = doc.validate_move(hero_a, other_doc)
    assert foreign_err is not None and "does not belong" in foreign_err

    with pytest.raises(TypeError):
        doc.validate_move("not-a-node", hero_b)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        doc.validate_move(hero_a, "not-a-parent")  # type: ignore[arg-type]


def test_strings_source_lines_validate_duplicates_and_atomic_update() -> None:
    """Verify StrEntry/CommentNode/StatementNode source lines, clone, update, find_duplicates, validate(), and unclosed roundtrip."""
    raw = (
        "; header comment\n"
        "\n"
        "OBJECT:Hero\n"
        '    "Aragorn"\n'
        "End\n"
        "object:hero\n"
        '    "Strider"\n'
        "End\n"
    )
    doc = strings.parse_str("lotr.str", strict=True, file_content=raw)
    assert len(doc.entries) == 3

    cmt_top = doc.entries[0]
    e0 = doc.entries[1]
    e1 = doc.entries[2]
    assert isinstance(cmt_top, strings.CommentNode)
    assert cmt_top.source_line == 1
    assert cmt_top.source_end_line == 1
    assert isinstance(e0, strings.StrEntry)
    assert isinstance(e1, strings.StrEntry)
    assert e0.source_line == 3
    assert e0.source_end_line == 5
    stmt = e0.items[0]
    assert isinstance(stmt, strings.StatementNode)
    assert stmt.source_line == 4
    assert stmt.source_end_line == 4
    assert stmt.clone() == stmt

    cmt = strings.CommentNode("; x")
    assert cmt.clone() == cmt

    dups = doc.find_duplicates()
    assert dups == {"object:hero": [1, 2]}

    diags = doc.validate()
    assert len(diags) == 1
    assert isinstance(diags[0], strings.StrDiagnostic)
    assert diags[0].severity == "warning"
    assert diags[0].code == "duplicate-key"
    assert diags[0].line == 6
    assert "StrDiagnostic" in repr(diags[0])

    # Leniently parsed unclosed .str entry leaves end_token empty without fabricating 'End'
    unclosed = strings.parse_str(
        "unclosed.str",
        strict=False,
        file_content='OBJECT:OpenEntry\n    "Text"\n',
    )
    assert len(unclosed.entries) == 1
    open_entry = unclosed.entries[0]
    assert isinstance(open_entry, strings.StrEntry)
    assert open_entry.end_token == ""
    assert open_entry.print() == 'OBJECT:OpenEntry\n    "Text"\n'

    # Atomic StrEntry.update()
    e0.update(category="GUI", identifier="HeroTitle")
    assert e0.category == "GUI"
    assert e0.identifier == "HeroTitle"
    with pytest.raises(strings.StrSecurityError):
        e0.update(
            category="C" * (strings.SAGE_MAX_BLOCK_NAME_LEN + 1), identifier="Bad"
        )
    assert e0.category == "GUI"
    assert e0.identifier == "HeroTitle"


def test_max_bytes_override_across_ini_str_and_lua(tmp_path: Path) -> None:
    """Verify optional max_bytes ceiling across parse_ini(), parse_str(), and parse_lua() for disk, string, and buffer."""
    ini_text = "Weapon Sword\n    Damage = 10\nEnd\n"
    ini_path = tmp_path / "sword.ini"
    ini_path.write_bytes(ini_text.encode("utf-8"))

    assert len(ini.parse_ini(ini_path, max_bytes=len(ini_text))) == 1
    assert (
        len(
            ini.parse_ini(
                "sword.ini", file_content=ini_text.encode(), max_bytes=len(ini_text)
            )
        )
        == 1
    )
    with pytest.raises(ini.IniSecurityError):
        ini.parse_ini(ini_path, max_bytes=5)
    with pytest.raises(ini.IniSecurityError):
        ini.parse_ini("sword.ini", file_content=ini_text.encode(), max_bytes=5)
    with pytest.raises(ValueError, match="max_bytes"):
        ini.parse_ini(ini_path, max_bytes=-1)
    with pytest.raises(ValueError, match="max_bytes"):
        ini.parse_ini(ini_path, max_bytes=ini.MAX_INI_FILE_SIZE + 1)

    str_text = 'OBJECT:Hero\n    "Aragorn"\nEnd\n'
    str_path = tmp_path / "lotr.str"
    str_path.write_bytes(str_text.encode("utf-8"))
    assert len(strings.parse_str(str_path, max_bytes=len(str_text))) == 1
    assert (
        len(
            strings.parse_str(
                "lotr.str", file_content=str_text.encode(), max_bytes=len(str_text)
            )
        )
        == 1
    )
    with pytest.raises(strings.StrSecurityError):
        strings.parse_str(str_path, max_bytes=5)
    with pytest.raises(strings.StrSecurityError):
        strings.parse_str("lotr.str", file_content=str_text.encode(), max_bytes=5)
    with pytest.raises(ValueError, match="max_bytes"):
        strings.parse_str(str_path, max_bytes=-1)

    lua_text = "local x = 1\n"
    lua_path = tmp_path / "script.lua"
    lua_path.write_bytes(lua_text.encode("utf-8"))
    assert lua.parse_lua(lua_path, max_bytes=len(lua_text)).source == lua_text
    assert (
        lua.parse_lua(
            "script.lua", file_content=lua_text.encode(), max_bytes=len(lua_text)
        ).source
        == lua_text
    )
    with pytest.raises(lua.LuaSecurityError):
        lua.parse_lua(lua_path, max_bytes=4)
    with pytest.raises(lua.LuaSecurityError):
        lua.parse_lua("script.lua", file_content=lua_text.encode(), max_bytes=4)
    with pytest.raises(ValueError, match="max_bytes"):
        lua.parse_lua(lua_path, max_bytes=-1)
