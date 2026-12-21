"""
@file tests/python/pipeline/test_openers.py
@brief Exhaustive tests for pipeline _from_big zero-copy AST openers.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lotm import big, ini, lua, pipeline, strings
from lotm.pipeline import open_ini_from_big, open_lua_from_big, open_str_from_big


def _create_base_and_mod_archives(tmp_path: Path) -> tuple[Path, Path]:
    """Create base and override BIG4 archives containing INI, INC, STR, and Lua entries."""
    base_path = tmp_path / "01_base.big"
    mod_path = tmp_path / "02_mod.big"

    base_payloads: dict[str, bytes] = {
        "data/ini/weapon.ini": (
            b"; \x93\xc9omer\x94\r\nWeapon GondorSword\r\n    Damage = 50\r\nEnd\r\n"
        ),
        "data/ini/includes/armor.inc": (
            b"ArmorSet\n    Conditions = NONE\n    Armor = DEFAULT 25%\nEnd\n"
        ),
        "data/ini/malformed.ini": b"Weapon Broken\n    Damage = 10\n",
        "lang/lotr.str": (
            b'// \x93\xc9omer\x94\r\nOBJECT:GondorSword\r\n    "Base Sword"\r\nEnd\r\n'
        ),
        "lang/malformed.str": b'OBJECT:Broken\n    "Unclosed\n',
        "data/scripts/unit.lua": (
            b"-- \x93\xc9omer\x94\r\n"
            b"function OnInit(self)\r\n"
            b"    local x = 1\r\n"
            b"    return x\r\n"
            b"end\r\n"
        ),
        "data/scripts/ini_comment.lua": (
            b"// SAGE INI-style comment\nfunction OnClick()\n    return 1\nend\n"
        ),
        "data/scripts/malformed.lua": b"function Broken(\n",
    }

    mod_payloads: dict[str, bytes] = {
        "DATA\\INI\\WEAPON.INI": (b"Weapon GondorSword\n    Damage = 99\nEnd\n"),
        "LANG\\LOTR.STR": (b'OBJECT:GondorSword\n    "Modded Sword"\nEnd\n'),
        "DATA\\SCRIPTS\\UNIT.LUA": (b"function OnModInit(self)\n    return 99\nend\n"),
    }

    base_path.write_bytes(big.pack_to_memory(base_payloads))
    mod_path.write_bytes(big.pack_to_memory(mod_payloads))
    return base_path, mod_path


def test_openers_reexported_in_pipeline_all() -> None:
    """Verify the _from_big helpers are exported in lotm.pipeline.__all__."""
    assert "open_ini_from_big" in pipeline.__all__
    assert "open_str_from_big" in pipeline.__all__
    assert "open_lua_from_big" in pipeline.__all__
    assert pipeline.open_ini_from_big is open_ini_from_big
    assert pipeline.open_str_from_big is open_str_from_big
    assert pipeline.open_lua_from_big is open_lua_from_big


def test_open_ini_from_big_sources_metadata_and_overlay(tmp_path: Path) -> None:
    """Verify open_ini_from_big across Path, str, BigArchive, BigOverlay, .inc, and metadata preservation."""
    base_path, mod_path = _create_base_and_mod_archives(tmp_path)

    # Open from Path and str with case-insensitive / forward-slash lookup
    for source in (base_path, str(base_path)):
        doc = open_ini_from_big(source, "DATA/INI/WEAPON.INI")
        assert isinstance(doc, ini.ConstructFile)
        assert doc.name == "data\\ini\\weapon.ini"
        assert doc.source_encoding == "cp1252"
        assert doc.source_line_ending == "\r\n"
        wpn = doc.find_block("Weapon", "GondorSword")
        assert wpn is not None
        assert wpn.get_value("Damage") == "50"

    # Open .inc from open BigArchive
    with big.BigArchive(base_path) as arc:
        inc_doc = open_ini_from_big(arc, "DATA\\INI/INCLUDES\\ARMOR.INC")
        assert inc_doc.name == "data\\ini\\includes\\armor.inc"
        assert inc_doc.source_line_ending == "\n"
        armor = inc_doc.find_block("ArmorSet")
        assert armor is not None
        assert armor.get_value("Armor") == "DEFAULT 25%"

    # Open from BigOverlay returns winning layer
    with big.BigOverlay.from_archives([base_path, mod_path]) as overlay:
        win_doc = open_ini_from_big(overlay, "data/ini/weapon.ini")
        assert win_doc.name == "DATA\\INI\\WEAPON.INI"
        assert win_doc.source_line_ending == "\n"
        wpn = win_doc.find_block("Weapon", "GondorSword")
        assert wpn is not None
        assert wpn.get_value("Damage") == "99"


def test_open_str_from_big_sources_metadata_and_overlay(tmp_path: Path) -> None:
    """Verify open_str_from_big across Path, str, BigArchive, BigOverlay, and metadata preservation."""
    base_path, mod_path = _create_base_and_mod_archives(tmp_path)

    for source in (base_path, str(base_path)):
        doc = open_str_from_big(source, "LANG/LOTR.STR")
        assert isinstance(doc, strings.StrDocument)
        assert doc.name == "lang\\lotr.str"
        assert doc.source_encoding == "cp1252"
        assert doc.source_line_ending == "\r\n"
        assert doc.get_text("OBJECT:GondorSword") == "Base Sword"

    with big.BigArchive(base_path) as arc:
        doc = open_str_from_big(arc, "lang\\lotr.str")
        assert doc.name == "lang\\lotr.str"
        assert doc.get_text("OBJECT:GondorSword") == "Base Sword"

    with big.BigOverlay.from_archives([base_path, mod_path]) as overlay:
        win_doc = open_str_from_big(overlay, "lang/lotr.str")
        assert win_doc.name == "LANG\\LOTR.STR"
        assert win_doc.source_line_ending == "\n"
        assert win_doc.get_text("OBJECT:GondorSword") == "Modded Sword"


def test_open_lua_from_big_sources_options_and_overlay(tmp_path: Path) -> None:
    """Verify open_lua_from_big across Path, str, BigArchive, BigOverlay, allow_ini_comments, and dialect."""
    base_path, mod_path = _create_base_and_mod_archives(tmp_path)

    for source in (base_path, str(base_path)):
        doc = open_lua_from_big(source, "DATA/SCRIPTS/UNIT.LUA")
        assert isinstance(doc, lua.LuaDocument)
        assert doc.name == "data\\scripts\\unit.lua"
        assert doc.source_encoding == "cp1252"
        assert doc.source_line_ending == "\r\n"
        assert [fn.name for fn in doc.functions] == ["OnInit"]

    with big.BigArchive(base_path) as arc:
        # allow_ini_comments forwarding
        ini_comment_doc = open_lua_from_big(
            arc,
            "data/scripts/ini_comment.lua",
            strict=True,
            allow_ini_comments=True,
            dialect=lua.LuaDialect.Lua40,
        )
        assert ini_comment_doc.allow_ini_comments is True
        assert ini_comment_doc.dialect == lua.LuaDialect.Lua40
        assert [fn.name for fn in ini_comment_doc.functions] == ["OnClick"]

        with pytest.raises(lua.LuaParseError):
            open_lua_from_big(
                arc,
                "data/scripts/ini_comment.lua",
                strict=True,
                allow_ini_comments=False,
            )

        # dialect="5.4" is forwarded to parse_lua (unknown dialect raises LuaParseError/ValueError)
        with pytest.raises(lua.LuaParseError, match="5.4"):
            open_lua_from_big(arc, "data/scripts/unit.lua", dialect="5.4")

    with big.BigOverlay.from_archives([base_path, mod_path]) as overlay:
        win_doc = open_lua_from_big(overlay, "data/scripts/unit.lua")
        assert win_doc.name == "DATA\\SCRIPTS\\UNIT.LUA"
        assert win_doc.source_line_ending == "\n"
        assert [fn.name for fn in win_doc.functions] == ["OnModInit"]


def test_openers_strict_mode_raises_parse_errors(tmp_path: Path) -> None:
    """Verify strict=True raises IniParseError, StrParseError, and LuaParseError on malformed entries."""
    base_path, _ = _create_base_and_mod_archives(tmp_path)

    with big.BigArchive(base_path) as arc:
        with pytest.raises(ini.IniParseError):
            open_ini_from_big(arc, "data/ini/malformed.ini", strict=True)
        lenient_ini = open_ini_from_big(arc, "data/ini/malformed.ini", strict=False)
        assert lenient_ini.errors

        with pytest.raises(strings.StrParseError):
            open_str_from_big(arc, "lang/malformed.str", strict=True)
        lenient_str = open_str_from_big(arc, "lang/malformed.str", strict=False)
        assert lenient_str.errors

        with pytest.raises(lua.LuaParseError):
            open_lua_from_big(arc, "data/scripts/malformed.lua", strict=True)
        lenient_lua = open_lua_from_big(arc, "data/scripts/malformed.lua", strict=False)
        assert lenient_lua.has_errors


def test_openers_max_bytes_enforcement_and_upfront_validation(tmp_path: Path) -> None:
    """Verify max_bytes ceiling enforcement (including 0) and upfront ValueError validation."""
    base_path, _ = _create_base_and_mod_archives(tmp_path)
    missing_path = tmp_path / "never_opened.big"

    with big.BigArchive(base_path) as arc:
        ini_size = arc.resolve("data/ini/weapon.ini").size
        str_size = arc.resolve("lang/lotr.str").size
        lua_size = arc.resolve("data/scripts/unit.lua").size

        # Exact size succeeds
        assert open_ini_from_big(
            arc, "data/ini/weapon.ini", max_bytes=ini_size
        ).name == ("data\\ini\\weapon.ini")
        assert open_str_from_big(arc, "lang/lotr.str", max_bytes=str_size).name == (
            "lang\\lotr.str"
        )
        assert open_lua_from_big(
            arc, "data/scripts/unit.lua", max_bytes=lua_size
        ).name == ("data\\scripts\\unit.lua")

        # Ceiling smaller than payload (and max_bytes=0 on non-empty entry) raises SecurityError
        for limit in (ini_size - 1, 0):
            with pytest.raises(ini.IniSecurityError):
                open_ini_from_big(arc, "data/ini/weapon.ini", max_bytes=limit)
        for limit in (str_size - 1, 0):
            with pytest.raises(strings.StrSecurityError):
                open_str_from_big(arc, "lang/lotr.str", max_bytes=limit)
        for limit in (lua_size - 1, 0):
            with pytest.raises(lua.LuaSecurityError):
                open_lua_from_big(arc, "data/scripts/unit.lua", max_bytes=limit)

    # Upfront ValueError before opening missing archive when max_bytes is out of bounds
    with pytest.raises(ValueError, match="max_bytes"):
        open_ini_from_big(missing_path, "data/ini/weapon.ini", max_bytes=-1)
    with pytest.raises(ValueError, match="max_bytes"):
        open_ini_from_big(
            missing_path, "data/ini/weapon.ini", max_bytes=ini.MAX_INI_FILE_SIZE + 1
        )

    with pytest.raises(ValueError, match="max_bytes"):
        open_str_from_big(missing_path, "lang/lotr.str", max_bytes=-1)
    with pytest.raises(ValueError, match="max_bytes"):
        open_str_from_big(
            missing_path, "lang/lotr.str", max_bytes=strings.MAX_STR_FILE_SIZE + 1
        )

    with pytest.raises(ValueError, match="max_bytes"):
        open_lua_from_big(missing_path, "data/scripts/unit.lua", max_bytes=-1)
    with pytest.raises(ValueError, match="max_bytes"):
        open_lua_from_big(
            missing_path,
            "data/scripts/unit.lua",
            max_bytes=lua.MAX_LUA_SCRIPT_SIZE + 1,
        )


def test_openers_missing_archive_missing_entry_and_closed_handles(
    tmp_path: Path,
) -> None:
    """Verify FileNotFoundError, BigEntryNotFoundError, and BigArchiveError propagation."""
    base_path, mod_path = _create_base_and_mod_archives(tmp_path)
    missing_path = tmp_path / "does_not_exist.big"

    # Missing archive path and directory-as-archive raise FileNotFoundError
    for bad_path in (missing_path, tmp_path):
        with pytest.raises(FileNotFoundError, match="Archive not found"):
            open_ini_from_big(bad_path, "data/ini/weapon.ini")
        with pytest.raises(FileNotFoundError, match="Archive not found"):
            open_str_from_big(bad_path, "lang/lotr.str")
        with pytest.raises(FileNotFoundError, match="Archive not found"):
            open_lua_from_big(bad_path, "data/scripts/unit.lua")

    # Missing entry raises BigEntryNotFoundError
    with pytest.raises(big.BigEntryNotFoundError):
        open_ini_from_big(base_path, "data/ini/missing.ini")
    with pytest.raises(big.BigEntryNotFoundError):
        open_str_from_big(base_path, "lang/missing.str")
    with pytest.raises(big.BigEntryNotFoundError):
        open_lua_from_big(base_path, "data/scripts/missing.lua")

    # Closed BigArchive raises BigArchiveError
    arc = big.BigArchive(base_path)
    arc.close()
    with pytest.raises(big.BigArchiveError, match="closed"):
        open_ini_from_big(arc, "data/ini/weapon.ini")
    with pytest.raises(big.BigArchiveError, match="closed"):
        open_str_from_big(arc, "lang/lotr.str")
    with pytest.raises(big.BigArchiveError, match="closed"):
        open_lua_from_big(arc, "data/scripts/unit.lua")

    # Closed BigOverlay raises BigArchiveError
    overlay = big.BigOverlay.from_archives([base_path, mod_path])
    overlay.close()
    with pytest.raises(big.BigArchiveError, match="closed"):
        open_ini_from_big(overlay, "data/ini/weapon.ini")
    with pytest.raises(big.BigArchiveError, match="closed"):
        open_str_from_big(overlay, "lang/lotr.str")
    with pytest.raises(big.BigArchiveError, match="closed"):
        open_lua_from_big(overlay, "data/scripts/unit.lua")
