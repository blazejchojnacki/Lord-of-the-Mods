"""
@file tests/python/workspace/test_index_and_tracer.py
@brief Unit and integration tests for WorkspaceIndex and construct/STR usage tracers.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lotm import big, strings, workspace
from lotm.workspace.tracer import (
    _extract_construct_tokens,
    _split_statement_key_value,
)


def _create_rich_workspace(root: Path) -> Path:
    """Create a multi-file SAGE workspace covering constructs, macros, and STR keys."""
    ini_root = root / "data" / "ini"
    (ini_root / "object").mkdir(parents=True)
    (ini_root / "includes").mkdir(parents=True)
    (root / "lang").mkdir(parents=True)

    (ini_root / "weapon.ini").write_text(
        "Weapon GondorSword\n"
        "    Damage = 50\n"
        "    FireFX = FX_Slash\n"
        "End\n"
        "Weapon GondorBow\n"
        "    Damage = 35\n"
        "End\n",
        encoding="utf-8",
    )
    (ini_root / "fxlist.ini").write_text(
        "FXList FX_Slash\n"
        "    DynamicDecal\n"
        "        DecalName = Slash01\n"
        "    End\n"
        "End\n"
        "FXList FX_Unused\n"
        "End\n",
        encoding="utf-8",
    )
    (ini_root / "gamedata.ini").write_text(
        "GameData\n    MaxUnits = 100\nEnd\n",
        encoding="utf-8",
    )
    (ini_root / "includes" / "shared_weapon.inc").write_text(
        "WeaponSet\n    Weapon = PRIMARY GondorSword\nEnd\n",
        encoding="utf-8",
    )
    (ini_root / "object" / "gondor.ini").write_text(
        "#define HERO_WEAPON GondorSword\n"
        "#define HERO_TOOLTIP TOOLTIP:AragornDesc\n"
        "Object GondorSoldier\n"
        "    DisplayName = OBJECT:GondorSoldier\n"
        "    WeaponSet\n"
        "        Weapon = PRIMARY GondorSword\n"
        "    End\n"
        "End\n"
        "ChildObject GondorAragorn GondorSoldier\n"
        "    DisplayName = OBJECT:GondorAragorn\n"
        "    Description = TOOLTIP:AragornDesc.\n"
        "    Webpage = URL://bfme.example.com\n"
        "    EmptyCatRef = OBJECT:\n"
        '    Quoted = "GondorSword \\"escaped\\" text"\n'
        "    BareProp\n"
        "    SpaceProp GondorSword\n"
        '    EscNoEq "A\\"B" GondorSword\n'
        "    Draw = W3DScriptedModelDraw ModuleTag_Draw\n"
        "        AnimationState = MOVING\n"
        "            BeginScript\n"
        "                ; GondorSword OBJECT:GondorAragorn ignored in comment\n"
        "                -- Lua comment only line\n"
        '                CurDrawableShowSubObject("GondorSword")\n'
        '                Notify("GUI:HeroBanner")\n'
        "            EndScript\n"
        "        End\n"
        "    End\n"
        "End\n"
        "Object GondorSword\n"
        "    DisplayName = OBJECT:GondorSword\n"
        "End\n",
        encoding="utf-8",
    )
    (root / "lang" / "lotr.str").write_text(
        'OBJECT:GondorSoldier\n    "Gondor Soldier"\nEnd\n'
        'OBJECT:GondorAragorn\n    "Aragorn"\nEnd\n'
        'TOOLTIP:AragornDesc\n    "Ranger of the North"\nEnd\n'
        'GUI:HeroBanner\n    "Hero Ready"\nEnd\n'
        'GUI:MenuTitle\n    "Main Menu"\nEnd\n'
        "CREDITS:EmptyEntry\n    ; comment only\nEnd\n",
        encoding="utf-8",
    )
    return root


def test_workspace_index_constructs_and_str_definitions(tmp_path: Path) -> None:
    """Verify WorkspaceIndex queries across constructs, nested blocks, and STR keys."""
    ws_root = _create_rich_workspace(tmp_path / "rich_ws")
    idx = workspace.index_workspace(ws_root)

    with workspace.WorkspaceSource(ws_root) as open_ws:
        idx_from_open = workspace.WorkspaceIndex.from_source(open_ws)
    assert len(idx_from_open.constructs) == len(idx.constructs)

    assert len(idx.entries) == 6
    assert idx.parse_errors == ()
    assert len(idx.ini_documents) == 5
    assert len(idx.str_documents) == 1
    assert len(idx.str_definitions) == 6
    assert idx.preprocessor.find_define_definitions("HERO_WEAPON") != []
    assert "object" in idx.known_str_categories
    assert idx.get_entry("data\\ini\\weapon.ini") is not None
    assert idx.get_entry("missing.ini") is None

    # Construct definitions by name: top-level vs nested, class filter, case sensitivity
    sword_defs = idx.find_construct_definitions("GondorSword")
    assert {(d.delimiter, d.source_entry.path) for d in sword_defs} == {
        ("Weapon", "data/ini/weapon.ini"),
        ("Object", "data/ini/object/gondor.ini"),
    }
    weapon_only = idx.find_construct_definitions("gondorsword", block_class="Weapon")
    assert len(weapon_only) == 1
    assert weapon_only[0].delimiter == "Weapon"
    assert idx.find_construct_definitions("gondorsword", case_sensitive=True) == []
    assert idx.find_construct_definitions("   ") == []

    # Nested block definitions excluded when top_level_only=True, included when False
    assert idx.find_construct_definitions("W3DScriptedModelDraw") == []
    nested_draws = idx.find_construct_definitions(
        "W3DScriptedModelDraw",
        block_class="Draw =",
        top_level_only=False,
    )
    assert len(nested_draws) == 1
    assert nested_draws[0].is_top_level is False
    assert nested_draws[0].args == ("W3DScriptedModelDraw", "ModuleTag_Draw")

    # Construct definitions by class
    assert len(idx.find_constructs_by_class("Weapon")) == 2
    assert len(idx.find_constructs_by_class("Draw =")) == 0
    assert len(idx.find_constructs_by_class("Draw =", top_level_only=False)) == 1
    assert idx.find_constructs_by_class("   ") == []

    # STR definitions: combined key, split args, category query, case sensitivity
    aragorn_str = idx.find_str_definitions("object:gondoraragorn")
    assert len(aragorn_str) == 1
    assert aragorn_str[0].text == "Aragorn"
    assert idx.find_str_definitions("object:gondoraragorn", case_sensitive=True) == []
    assert (
        idx.find_str_definitions("OBJECT:GondorAragorn", case_sensitive=True)
        == aragorn_str
    )

    split_str = idx.find_str_definitions("OBJECT", "GondorAragorn")
    assert split_str == aragorn_str
    assert (
        idx.find_str_definitions("OBJECT", "gondoraragorn", case_sensitive=True) == []
    )
    assert (
        idx.find_str_definitions("OBJECT", "GondorAragorn", case_sensitive=True)
        == aragorn_str
    )
    assert idx.find_str_definitions("", "GondorAragorn") == []
    assert idx.find_str_definitions("   ") == []
    assert idx.find_str_definitions(":NoCategory") == []
    assert idx.find_str_definitions("GUI", "") == []
    assert idx.find_str_definitions("GUI:") == []

    all_gui = idx.find_str_definitions("gui")
    assert {d.key for d in all_gui} == {"GUI:HeroBanner", "GUI:MenuTitle"}
    assert idx.find_str_definitions("gui", case_sensitive=True) == []
    assert len(idx.find_str_definitions("GUI", case_sensitive=True)) == 2

    empty_credits = idx.find_str_definitions("CREDITS:EmptyEntry")
    assert len(empty_credits) == 1
    assert empty_credits[0].text is None


def test_trace_construct_usage_across_contexts(tmp_path: Path) -> None:
    """Verify trace_construct_usage across statements, headers, defines, and scripts."""
    ws_root = _create_rich_workspace(tmp_path / "trace_ws")
    idx = workspace.index_workspace(ws_root)

    # Trace GondorSword (Weapon) using prebuilt index and direct source path
    sword_trace = workspace.trace_construct_usage(
        idx, "GondorSword", block_class="Weapon"
    )
    assert sword_trace == workspace.trace_construct_usage(
        ws_root, "GondorSword", block_class="Weapon"
    )
    assert len(sword_trace.definitions) == 1
    assert sword_trace.definitions[0].delimiter == "Weapon"

    ref_tuples = {
        (r.source_entry.path, r.context, r.property_key, r.enclosing_construct)
        for r in sword_trace.references
    }
    assert ref_tuples == {
        (
            "data/ini/includes/shared_weapon.inc",
            "statement",
            "Weapon",
            "WeaponSet",
        ),
        (
            "data/ini/object/gondor.ini",
            "define_value",
            None,
            None,
        ),
        (
            "data/ini/object/gondor.ini",
            "statement",
            "Weapon",
            "Object GondorSoldier",
        ),
        (
            "data/ini/object/gondor.ini",
            "statement",
            "SpaceProp",
            "ChildObject GondorAragorn GondorSoldier",
        ),
        (
            "data/ini/object/gondor.ini",
            "statement",
            "EscNoEq",
            "ChildObject GondorAragorn GondorSoldier",
        ),
        (
            "data/ini/object/gondor.ini",
            "script",
            None,
            "ChildObject GondorAragorn GondorSoldier",
        ),
    }

    # include_scripts=False and case_sensitive=True filters
    no_scripts = workspace.trace_construct_usage(
        idx, "GondorSword", include_scripts=False
    )
    assert all(r.context != "script" for r in no_scripts.references)

    wrong_case = workspace.trace_construct_usage(
        idx, "gondorsword", case_sensitive=True
    )
    assert wrong_case.definitions == ()
    assert wrong_case.references == ()

    # Inheritance reference on ChildObject header without self-matching Object header
    soldier_trace = workspace.trace_construct_usage(idx, "GondorSoldier")
    assert len(soldier_trace.definitions) == 1
    assert len(soldier_trace.references) == 1
    assert soldier_trace.references[0].context == "block_header"
    assert soldier_trace.references[0].text == "ChildObject GondorAragorn GondorSoldier"

    # Nested block header reference
    draw_trace = workspace.trace_construct_usage(idx, "W3DScriptedModelDraw")
    assert len(draw_trace.references) == 1
    assert draw_trace.references[0].context == "block_header"

    # Empty name returns empty trace result
    empty_trace = workspace.trace_construct_usage(idx, "   ")
    assert empty_trace.target == ""
    assert empty_trace.definitions == ()
    assert empty_trace.references == ()


def test_trace_str_usage_across_contexts(tmp_path: Path) -> None:
    """Verify trace_str_usage across statements, headers, defines, scripts, and URLs."""
    ws_root = _create_rich_workspace(tmp_path / "str_trace_ws")
    idx = workspace.index_workspace(ws_root)

    # Combined key vs split arguments on parsed workspace
    aragorn_trace = workspace.trace_str_usage(idx, "OBJECT:GondorAragorn")
    assert aragorn_trace == workspace.trace_str_usage(idx, "OBJECT", "GondorAragorn")
    assert len(aragorn_trace.definitions) == 1
    assert {(r.context, r.property_key) for r in aragorn_trace.references} == {
        ("statement", "DisplayName"),
    }

    # Mutated AST block header carrying a colon-delimited STR key is also traced
    gondor_doc = idx.ini_documents["data/ini/object/gondor.ini"]
    anim_blk = gondor_doc.find_block("AnimationState", "MOVING", recursive=True)
    assert anim_blk is not None
    anim_blk.args = [*anim_blk.args, "OBJECT:GondorAragorn"]
    aragorn_with_hdr = workspace.trace_str_usage(idx, "OBJECT:GondorAragorn")
    assert {(r.context, r.property_key) for r in aragorn_with_hdr.references} == {
        ("statement", "DisplayName"),
        ("block_header", None),
    }

    # Trailing punctuation stripped on statement + #define RHS reference
    tooltip_trace = workspace.trace_str_usage(idx, "TOOLTIP:AragornDesc")
    assert len(tooltip_trace.definitions) == 1
    assert {r.context for r in tooltip_trace.references} == {
        "define_value",
        "statement",
    }

    # Script reference and include_scripts=False
    gui_banner = workspace.trace_str_usage(idx, "GUI:HeroBanner")
    assert len(gui_banner.definitions) == 1
    assert len(gui_banner.references) == 1
    assert gui_banner.references[0].context == "script"

    gui_banner_no_scripts = workspace.trace_str_usage(
        idx, "GUI:HeroBanner", include_scripts=False
    )
    assert gui_banner_no_scripts.references == ()

    # Category-wide trace (no identifier)
    all_object_str = workspace.trace_str_usage(idx, "OBJECT")
    assert {d.key for d in all_object_str.definitions} == {
        "OBJECT:GondorSoldier",
        "OBJECT:GondorAragorn",
    }
    assert {r.key for r in all_object_str.references} == {
        "OBJECT:GondorSoldier",
        "OBJECT:GondorAragorn",
        "OBJECT:GondorSword",
    }

    # URL:// scheme is not mistaken for a URL:<ident> localization key
    url_trace = workspace.trace_str_usage(idx, "URL")
    assert url_trace.references == ()

    # Case sensitivity and empty inputs
    assert (
        workspace.trace_str_usage(
            idx, "object:gondoraragorn", case_sensitive=True
        ).references
        == ()
    )
    empty_str = workspace.trace_str_usage(idx, "   ")
    assert empty_str.key == ""
    assert empty_str.definitions == ()
    assert empty_str.references == ()
    assert workspace.trace_str_usage(idx, ":MissingCat").key == ""


def test_workspace_index_overlays_and_str_parse_errors(tmp_path: Path) -> None:
    """Verify WorkspaceIndex over BigOverlay archives and lenient/strict .str errors."""
    base_big = tmp_path / "01_base.big"
    mod_big = tmp_path / "02_mod.big"

    base_big.write_bytes(
        big.pack_to_memory(
            {
                "data/ini/weapon.ini": b"Weapon Sword\n    Damage = 20\nEnd\n",
                "data/ini/unit.ini": (
                    b"Object Hero\n"
                    b"    DisplayName = OBJECT:Hero\n"
                    b"    WeaponSet\n"
                    b"        Weapon = PRIMARY Sword\n"
                    b"    End\n"
                    b"End\n"
                ),
                "lang/lotr.str": b'OBJECT:Hero\n    "Base Hero"\nEnd\n',
            }
        )
    )
    mod_big.write_bytes(
        big.pack_to_memory(
            {
                "data/ini/weapon.ini": b"Weapon Sword\n    Damage = 99\nEnd\n",
                "lang/lotr.str": b'OBJECT:Hero\n    "Mod Hero"\nEnd\n',
            }
        )
    )

    idx = workspace.index_workspace([base_big, mod_big])
    sword_trace = workspace.trace_construct_usage(idx, "Sword", block_class="Weapon")
    assert len(sword_trace.definitions) == 1
    assert sword_trace.definitions[0].source_entry.source_archive == mod_big
    assert len(sword_trace.references) == 1

    hero_str = workspace.trace_str_usage(idx, "OBJECT:Hero")
    assert len(hero_str.definitions) == 1
    assert hero_str.definitions[0].text == "Mod Hero"
    assert hero_str.definitions[0].source_entry.override_count == 1
    assert len(hero_str.references) == 1

    # Lenient vs strict .str errors (orphan statement, bare category header, and SAGE identifier bounds violation)
    err_ws = tmp_path / "str_err_ws"
    (err_ws / "lang").mkdir(parents=True)
    (err_ws / "lang" / "orphan.str").write_text(
        'OrphanedLine\nOBJECT:Ok\n    "Ok"\nEnd\n',
        encoding="utf-8",
    )
    (err_ws / "lang" / "bare_header.str").write_text(
        'GUI\n    "Bare Header"\nEnd\n',
        encoding="utf-8",
    )
    overlong_ident = "I" * (strings.SAGE_MAX_IDENTIFIER_LEN + 5)
    (err_ws / "lang" / "fatal_bounds.str").write_text(
        f'OBJECT:{overlong_ident}\n    "TooLong"\nEnd\n',
        encoding="utf-8",
    )

    lenient = workspace.index_workspace(err_ws, strict=False)
    err_paths = {e.entry.path for e in lenient.parse_errors}
    assert err_paths == {
        "lang/orphan.str",
        "lang/bare_header.str",
        "lang/fatal_bounds.str",
    }

    with pytest.raises(strings.StrError):
        workspace.index_workspace(err_ws, strict=True)


def test_tracer_internal_helpers() -> None:
    """Verify edge cases of internal statement splitting and token extraction helpers."""
    assert _split_statement_key_value("   ") == (None, "")
    assert _extract_construct_tokens('OBJECT:Foo "quoted \\"x\\"" Bar') == ["Bar"]
