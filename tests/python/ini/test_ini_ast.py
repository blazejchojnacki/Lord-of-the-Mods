"""
@file tests/python/ini/test_ini_ast.py
@brief Unit tests for lotm.ini C++ AST node bindings, reference semantics, and module-level helpers.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from lotm import _core, ini


def _find_builtin_group(l0_keyword: str) -> tuple[int, ini.DelimiterGroup]:
    """Locate a built-in DelimiterGroup and its runtime index by an L0 delimiter keyword."""
    for idx in range(ini.DelimiterGroup.builtin_count()):
        grp = ini.DelimiterGroup.from_builtin(idx)
        if len(grp) > 0 and l0_keyword in grp[0]:
            return idx, grp
    raise AssertionError(
        f"No built-in DelimiterGroup contains L0 keyword {l0_keyword!r}."
    )


def test_delimiter_group_bindings_and_validation() -> None:
    """Verify DelimiterGroup factories, optional levels, properties, sequence protocol, equality, repr, and prevalidation."""
    empty_group = ini.DelimiterGroup()
    assert len(empty_group) == 0
    assert not empty_group.is_static
    assert not empty_group.is_str_schema
    assert empty_group.schema_index is None
    assert empty_group.optional_levels == []
    assert not empty_group.is_optional_level(0)
    assert empty_group.mandatory_depth_of(0) == 0
    assert empty_group.first_schema_index_for_depth(0) == 0
    assert empty_group.to_list() == []
    assert list(empty_group) == []
    assert empty_group == ini.DelimiterGroup([])
    assert "origin='empty'" in repr(empty_group)

    assert ini.DelimiterGroup.builtin_count() > 0

    single_idx, g_single = _find_builtin_group("Armor")
    object_idx, g_object = _find_builtin_group("Object")
    _, g_army = _find_builtin_group("ArmySummaryDescription")

    assert len(g_object) > 0
    assert g_object.is_static
    assert not g_object.is_str_schema
    assert g_object.schema_index == object_idx
    assert g_object.optional_levels == [1]
    assert not g_object.is_optional_level(0)
    assert g_object.is_optional_level(1)
    assert not g_object.is_optional_level(len(g_object))
    assert g_object.mandatory_depth_of(0) == 0
    assert g_object.mandatory_depth_of(1) == 1
    assert g_object.mandatory_depth_of(2) == 1
    assert g_object.first_schema_index_for_depth(0) == 0
    assert g_object.first_schema_index_for_depth(1) == 1
    assert g_object.first_schema_index_for_depth(-1) == len(g_object)

    l2_idx = g_object.first_schema_index_for_depth(2)
    assert g_object.mandatory_depth_of(l2_idx) == 2
    assert "Object" in g_object[0]
    assert "ReplaceModule" in g_object[1]
    assert "= FCurve" in g_object[l2_idx]
    assert "= OVERRIDE" in g_object[l2_idx]
    assert list(g_object) == g_object.to_list()
    assert g_object == ini.DelimiterGroup.from_builtin(object_idx)
    assert g_object != g_single
    assert "origin='builtin'" in repr(g_object)
    assert f"index={object_idx}" in repr(g_object)
    assert "optional=[1]" in repr(g_object)

    # Verify structural invariants across all built-in groups dynamically
    for idx in range(ini.DelimiterGroup.builtin_count()):
        grp = ini.DelimiterGroup.from_builtin(idx)
        assert len(grp) > 0
        assert grp.schema_index == idx
        assert not grp.is_optional_level(0)
        assert not grp.is_optional_level(len(grp) - 1)
        if not grp.optional_levels:
            for lvl in range(len(grp)):
                assert grp.mandatory_depth_of(lvl) == lvl
                assert grp.first_schema_index_for_depth(lvl) == lvl

    with pytest.raises(IndexError):
        _ = g_object[len(g_object) + 5]
    with pytest.raises(IndexError):
        _ = g_object[-(len(g_object) + 5)]
    with pytest.raises(IndexError):
        ini.DelimiterGroup.from_builtin(ini.DelimiterGroup.builtin_count())

    str_group = ini.DelimiterGroup.from_str_schema()
    assert len(str_group) == 1
    assert str_group.is_static
    assert str_group.is_str_schema
    assert str_group.schema_index is None
    assert str_group.optional_levels == []
    assert "OBJECT" in str_group[0]
    assert str_group == ini.DelimiterGroup.from_str_schema()
    assert str_group != g_object
    assert "origin='str'" in repr(str_group)

    custom_group = ini.DelimiterGroup(
        [["CustomRoot"], ["= Curve", "Single", "Two Words"]]
    )
    assert len(custom_group) == 2
    assert not custom_group.is_static
    assert not custom_group.is_str_schema
    assert custom_group.schema_index is None
    assert custom_group.optional_levels == []
    assert custom_group[0] == ["CustomRoot"]
    assert custom_group[1] == ["Two Words", "Single", "= Curve"]
    assert "origin='custom'" in repr(custom_group)

    # Custom DelimiterGroup with optional_levels
    opt_levels = [["Root"], ["WrapA", "WrapB"], ["Mod"], ["Leaf"]]
    custom_opt = ini.DelimiterGroup(opt_levels, optional_levels=[1])
    assert custom_opt.optional_levels == [1]
    assert custom_opt.is_optional_level(1)
    assert custom_opt.mandatory_depth_of(1) == 1
    assert custom_opt.mandatory_depth_of(2) == 1
    assert custom_opt.mandatory_depth_of(3) == 2
    assert custom_opt.first_schema_index_for_depth(1) == 1
    assert custom_opt.first_schema_index_for_depth(2) == 3
    assert "optional=[1]" in repr(custom_opt)
    assert custom_opt != ini.DelimiterGroup(opt_levels)

    # Structural equality against built-in G_ARMY_SUMMARY_DESCRIPTION
    custom_army = ini.DelimiterGroup([["ArmySummaryDescription"], ["UnitCategory"]])
    assert custom_army == g_army
    assert single_idx != object_idx

    # Prevalidation rejects malformed delimiter specs
    for bad_spec in (
        "",
        "   \t  ",
        "=",
        " : ",
        "Bad\nLine",
        "Bad\rLine",
        "Object ; comment",
        "Object // comment",
        "T1 T2 T3 T4 T5 T6 T7 T8 T9",
        "X" * (ini.SAGE_MAX_BLOCK_NAME_LEN + 1),
    ):
        with pytest.raises(ValueError):
            ini.DelimiterGroup([[bad_spec]])

    # Prevalidation rejects invalid optional_levels indices
    with pytest.raises(ValueError):
        ini.DelimiterGroup([], optional_levels=[0])
    with pytest.raises(ValueError):
        ini.DelimiterGroup([["L0"], ["L1"], ["L2"]], optional_levels=[0])
    with pytest.raises(ValueError):
        ini.DelimiterGroup([["L0"], ["L1"], ["L2"]], optional_levels=[2])
    with pytest.raises(ValueError):
        ini.DelimiterGroup([["L0"], ["L1"], ["L2"]], optional_levels=[5])


def test_ast_leaf_nodes_properties_equality_and_repr() -> None:
    """Verify CommentNode, StatementNode, IncludeNode, DefineNode, and ScriptNode bindings."""
    c1 = ini.CommentNode("; comment 1")
    c2 = ini.CommentNode()
    c2.text = "; comment 1"
    assert c1 == c2
    assert "CommentNode" in repr(c1)

    s1 = ini.StatementNode("Damage = 50", "; inline")
    s2 = ini.StatementNode()
    s2.text = "Damage = 50"
    s2.comment = "; inline"
    assert s1 == s2
    assert "StatementNode" in repr(s1)

    inc1 = ini.IncludeNode('  "..\\shared\\macros.inc" ', "; inc cmt")
    inc2 = ini.IncludeNode()
    inc2.raw_path = '  "..\\shared\\macros.inc" '
    inc2.comment = "; inc cmt"
    assert inc1 == inc2
    assert inc1.clean_path == "../shared/macros.inc"
    assert "IncludeNode" in repr(inc1)

    def1 = _core.ini.DefineNode("#define DAMAGE 50", "; macro cmt")
    def2 = _core.ini.DefineNode()
    def2.text = "#define DAMAGE 50"
    def2.comment = "; macro cmt"
    assert def1 == def2
    assert "DefineNode" in repr(def1)

    scr = ini.ScriptNode(
        name="BeginScript",
        identifier="OnInit",
        comment="; pre",
        header_comment="; hdr",
        end_token="EndScript",
        end_comment="; end",
        content=['CurDrawableShowSubObject("BOW")', "if x then end"],
    )
    scr.name = "BeginScript"
    scr.identifier = "OnInit"
    scr.comment = "; pre"
    scr.header_comment = "; hdr"
    scr.end_token = "EndScript"
    scr.end_comment = "; end"
    scr.content = ['CurDrawableShowSubObject("BOW")', "if x then end"]

    with pytest.raises(ini.IniParseError):
        scr.name = "A" * 257
    with pytest.raises(ini.IniParseError):
        scr.identifier = "B" * 513

    assert scr == ini.ScriptNode(
        "BeginScript",
        "OnInit",
        "; pre",
        "; hdr",
        "EndScript",
        "; end",
        ['CurDrawableShowSubObject("BOW")', "if x then end"],
    )
    assert "ScriptNode" in repr(scr)
    printed_scr = scr.print(level=1, file_type=".ini")
    assert "    BeginScript OnInit ; hdr\n" in printed_scr
    assert '        CurDrawableShowSubObject("BOW")\n' in printed_scr
    assert "    EndScript ; end\n" in printed_scr


def test_construct_level_container_operations_and_indexing() -> None:
    """Verify ConstructLevel sequence protocol, negative indexing, and bounds checks."""
    block = ini.ConstructLevel(
        _class="Object",
        name="GondorArcher",
        identifier="ModTag_01",
        comment="; lead",
        header_comment="; hdr",
        end_token="End",
        end_comment="; tail",
    )
    assert len(block) == 0
    assert block._class == "Object"
    assert block.name == "GondorArcher"
    assert block.identifier == "ModTag_01"
    assert block.comment == "; lead"
    assert block.header_comment == "; hdr"
    assert block.end_token == "End"
    assert block.end_comment == "; tail"

    block._class = "ChildObject"
    block.name = "GondorRanger"
    block.identifier = "GondorArcher"
    block.comment = "; updated lead"
    block.header_comment = "; updated hdr"
    block.end_token = "END"
    block.end_comment = "; updated tail"

    with pytest.raises(ini.IniParseError):
        block._class = "C" * 257
    with pytest.raises(ini.IniParseError):
        block.name = "N" * 257
    with pytest.raises(ini.IniParseError):
        block.identifier = "I" * 513

    block.append(ini.CommentNode("; inner cmt"))
    block.append(ini.StatementNode("Health = 200"))
    assert len(block) == 2

    # Positive and negative __getitem__ / __setitem__ and reference semantics
    assert isinstance(block[0], ini.CommentNode)
    block[0].text = "; mutated inner cmt"
    assert isinstance(block[0], ini.CommentNode)
    assert block[0].text == "; mutated inner cmt"

    assert isinstance(block[-1], ini.StatementNode)

    block[-1] = ini.StatementNode("Health = 250", "; buffed")
    assert isinstance(block[1], ini.StatementNode)
    assert block[1].text == "Health = 250"

    with pytest.raises(IndexError):
        _ = block[5]
    with pytest.raises(IndexError):
        _ = block[-5]
    with pytest.raises(IndexError):
        block[5] = ini.CommentNode("; out")

    iterated = list(block)
    assert len(iterated) == 2
    assert "ConstructLevel" in repr(block)
    assert "ChildObject GondorRanger GondorArcher" in block.print()

    block.items = [ini.StatementNode("Side = Men")]
    assert len(block) == 1
    expected_block = ini.ConstructLevel(
        _class="ChildObject",
        name="GondorRanger",
        identifier="GondorArcher",
        comment="; updated lead",
        header_comment="; updated hdr",
        end_token="END",
        end_comment="; updated tail",
    )
    expected_block.items = [ini.StatementNode("Side = Men")]
    assert block == expected_block


def test_str_entry_and_str_document_bindings(sample_str_file: Path) -> None:
    """Verify StrEntry, StrDocument, and StrParser bindings."""
    entry = ini.StrEntry(
        category="OBJECT",
        identifier="GondorSoldier",
        comment="; lead",
        header_comment="; hdr",
        end_token="End",
        end_comment="; end",
        items=[ini.CommentNode("; c"), ini.StatementNode('"Soldier"')],
    )
    entry.category = "OBJECT"
    entry.identifier = "GondorSoldier"
    entry.comment = "; lead"
    entry.header_comment = "; hdr"
    entry.end_token = "End"
    entry.end_comment = "; end"
    entry.items = [ini.CommentNode("; c"), ini.StatementNode('"Soldier"')]

    with pytest.raises(ini.IniParseError):
        entry.category = "C" * 257
    with pytest.raises(ini.IniParseError):
        entry.identifier = "I" * 513

    entry.append(ini.CommentNode("; appended child"))
    assert len(entry) == 3
    assert isinstance(entry[-1], ini.CommentNode)
    entry[-1] = ini.CommentNode("; replaced child")
    assert list(entry)[-1] == ini.CommentNode("; replaced child")

    with pytest.raises(IndexError):
        _ = entry[10]

    expected_entry = ini.StrEntry(
        category="OBJECT",
        identifier="GondorSoldier",
        comment="; lead",
        header_comment="; hdr",
        end_token="End",
        end_comment="; end",
        items=[
            ini.CommentNode("; c"),
            ini.StatementNode('"Soldier"'),
            ini.CommentNode("; replaced child"),
        ],
    )
    assert entry == expected_entry
    assert "StrEntry" in repr(entry)
    assert "OBJECT:GondorSoldier" in entry.print()

    doc = ini.StrDocument("custom.str", [entry], ["warn 1"])
    doc.name = "custom2.str"
    doc.entries = [entry]
    doc.errors = []
    doc.append(ini.CommentNode("; doc tail"))
    assert len(doc) == 2
    assert isinstance(doc[0], ini.StrEntry)
    doc[0].identifier = "GondorElite"
    assert isinstance(doc[0], ini.StrEntry)
    assert doc[0].identifier == "GondorElite"
    doc[-1] = ini.CommentNode("; doc tail 2")
    assert len(list(doc)) == 2
    modified_entry = ini.StrEntry(
        category="OBJECT",
        identifier="GondorElite",
        comment="; lead",
        header_comment="; hdr",
        end_token="End",
        end_comment="; end",
        items=[
            ini.CommentNode("; c"),
            ini.StatementNode('"Soldier"'),
            ini.CommentNode("; replaced child"),
        ],
    )
    expected_doc = ini.StrDocument(
        "custom2.str",
        [modified_entry, ini.CommentNode("; doc tail 2")],
        [],
    )
    assert doc == expected_doc

    with pytest.raises(IndexError):
        _ = doc[10]

    assert "StrDocument" in repr(doc)
    assert "OBJECT:GondorElite" in doc.print()

    parsed_doc = ini.StrParser.parse_file(sample_str_file, strict=True)
    assert len(parsed_doc.entries) == 3
    assert not parsed_doc.errors


def test_construct_file_overloads_and_sequence_protocol(sample_ini_file: Path) -> None:
    """Verify ConstructFile __init__ overloads, properties, and sequence methods."""
    # Default empty ConstructFile
    empty_cf = ini.ConstructFile()
    assert len(empty_cf) == 0
    assert empty_cf.name == ""
    assert empty_cf.delimiters == []
    assert empty_cf.active_group is None

    # Metadata constructor with empty name (does not auto-construct)
    weapon_group = ini.DelimiterGroup([["Weapon"]])
    meta_empty = ini.ConstructFile(
        name="",
        delimiters=[weapon_group],
        start_level=0,
        strict=False,
        file_content=None,
    )
    assert len(meta_empty) == 0
    assert meta_empty.delimiters == [weapon_group]

    # Metadata constructor with non-empty name and content (preserves metadata and auto-constructs)
    custom_group = ini.DelimiterGroup([["CustomRoot"], ["CustomWeapon"]])
    meta_parsed = ini.ConstructFile(
        name="inline.inc",
        delimiters=[custom_group],
        start_level=1,
        strict=True,
        file_content="CustomWeapon GondorBow\n    AttackRange = 300\nEnd\n",
    )
    assert len(meta_parsed) == 1
    assert meta_parsed.start_level == 1
    assert meta_parsed.active_group == 0
    assert "ConstructFile" in repr(meta_parsed)

    # Verify in-place reference semantics on ConstructFile indexing and iteration
    assert isinstance(meta_parsed[0], ini.ConstructLevel)
    meta_parsed[0].name = "MirkwoodBow"
    assert "CustomWeapon MirkwoodBow" in meta_parsed.print()

    for root_node in meta_parsed:
        if isinstance(root_node, ini.ConstructLevel):
            root_node.name = "LorienBow"
    assert "CustomWeapon LorienBow" in meta_parsed.print()

    # Property read/write accessors
    meta_parsed.name = "inline.ini"
    meta_parsed.delimiters = [weapon_group]
    meta_parsed.active_group = 0
    meta_parsed.start_level = 0
    meta_parsed.strict = False
    meta_parsed.file_content = "Weapon GondorBow\nEnd\n"
    meta_parsed.current_level = 0
    meta_parsed.errors = ["custom warning"]
    assert meta_parsed.errors == ["custom warning"]

    meta_parsed.construct()
    assert meta_parsed.errors == []
    assert meta_parsed.active_group == 0
    expected_cf = ini.ConstructFile(
        name="inline.ini",
        delimiters=[weapon_group],
        start_level=0,
        strict=False,
        file_content="Weapon GondorBow\nEnd\n",
    )
    assert meta_parsed == expected_cf

    # Indexing and iteration on ConstructFile
    meta_parsed.append(ini.CommentNode("; appended"))
    assert len(meta_parsed) == 2
    assert isinstance(meta_parsed[-1], ini.CommentNode)

    meta_parsed[-1] = ini.StatementNode(" standalone = 1 ")
    assert isinstance(meta_parsed[1], ini.StatementNode)

    with pytest.raises(IndexError):
        _ = meta_parsed[10]
    with pytest.raises(IndexError):
        _ = meta_parsed[-10]
    with pytest.raises(IndexError):
        meta_parsed[10] = ini.CommentNode("; oob")

    items_list = list(meta_parsed)
    assert len(items_list) == 2
    meta_parsed.items = items_list

    # Standard disk parsing via ConstructFile
    disk_cf = ini.ConstructFile(sample_ini_file, strict=True)
    reconstructed = disk_cf.print()
    reparsed = ini.ConstructFile(
        sample_ini_file, strict=True, file_content=reconstructed
    )
    assert reparsed.print() == reconstructed


def test_construct_file_multi_group_tracking_and_metadata_isolation() -> None:
    """Verify multi-group deduplication, split FX switching, delimiterless files, user-group isolation, and strict typing."""
    single_idx, g_single = _find_builtin_group("Armor")
    object_idx, _ = _find_builtin_group("Object")
    fx_ps_idx, _ = _find_builtin_group("FXParticleSystem")
    fx_list_idx, _ = _find_builtin_group("FXList")

    # Multi-group switching G_SINGLE_LEVEL -> G_OBJECT -> G_SINGLE_LEVEL deduplicates groups and tracks active_group
    multi_doc = ini.parse_ini(
        "multi.ini",
        strict=True,
        file_content=(
            "Armor FirstArmor\n"
            "    Armor = DEFAULT 50%\n"
            "End\n"
            "Object GondorHero\n"
            "    Side = Men\n"
            "End\n"
            "Armor SecondArmor\n"
            "    Armor = DEFAULT 25%\n"
            "End\n"
        ),
    )
    assert len(multi_doc.delimiters) == 2
    assert multi_doc.delimiters[0].is_static
    assert multi_doc.delimiters[0].schema_index == single_idx
    assert multi_doc.delimiters[1].is_static
    assert multi_doc.delimiters[1].schema_index == object_idx
    assert multi_doc.active_group == 0

    # Split FXParticleSystem and FXList groups switch cleanly in a mixed .ini file
    fx_doc = ini.parse_ini(
        "cinematic_fx.ini",
        strict=True,
        file_content=(
            "FXParticleSystem SmokeEmitter\n"
            "    Alpha = Default\n"
            "        Alpha1 = 1.0 1.0 0\n"
            "    End\n"
            "    Draw = Default\n"
            "    End\n"
            "End\n"
            "FXList FX_Explosion\n"
            "    DynamicDecal\n"
            "        DecalName = EXScorch01\n"
            "    End\n"
            "End\n"
        ),
    )
    assert fx_doc.errors == []
    assert len(fx_doc) == 2
    assert len(fx_doc.delimiters) == 2
    assert fx_doc.delimiters[0].schema_index == fx_ps_idx
    assert fx_doc.delimiters[1].schema_index == fx_list_idx
    assert fx_doc.find_block("Alpha", "Default", recursive=True) is not None
    assert fx_doc.find_block("DynamicDecal", recursive=True) is not None

    # Delimiterless valid file leaves delimiters empty and active_group None
    macro_doc = ini.parse_ini(
        "macros.inc",
        strict=True,
        file_content="#define HERO_DAMAGE 100\nStandaloneProp = 42\n",
    )
    assert macro_doc.delimiters == []
    assert macro_doc.active_group is None
    assert len(macro_doc) == 2

    # User-supplied DelimiterGroups switch among themselves without falling back to built-in groups
    group_a = ini.DelimiterGroup([["RootA"], ["InnerA"]])
    group_b = ini.DelimiterGroup([["RootB"], ["InnerB"]])
    isolated = ini.ConstructFile(
        name="isolated.inc",
        delimiters=[group_a, group_b],
        start_level=1,
        strict=True,
        file_content=(
            "InnerA One\n"
            "End\n"
            "InnerB Two\n"
            "End\n"
            "Draw = W3DScriptedModelDraw ShouldRemainStatement\n"
        ),
        active_group=0,
    )
    assert len(isolated.delimiters) == 2
    assert isolated.active_group == 1
    assert len(isolated) == 3
    assert isinstance(isolated[0], ini.ConstructLevel)
    assert isinstance(isolated[1], ini.ConstructLevel)
    assert isinstance(isolated[2], ini.StatementNode)

    # Out-of-range active_group raises IniParseError
    with pytest.raises(ini.IniParseError):
        ini.ConstructFile(
            name="bad_active.ini",
            delimiters=[g_single],
            start_level=0,
            strict=True,
            file_content="Armor A\nEnd\n",
            active_group=3,
        )

    # Strict typing: raw nested string lists are rejected instead of silently accepted
    raw_lists: Any = [[["Weapon"]]]
    with pytest.raises(TypeError):
        ini.ConstructFile(
            name="strict_type.ini",
            delimiters=raw_lists,
            start_level=0,
            strict=True,
            file_content="Weapon Sword\nEnd\n",
        )


def test_optional_module_wrappers_and_non_stackability() -> None:
    """Verify AddModule/ReplaceModule/InheritableModule optional wrapping, non-stackability, and custom optional groups."""
    wrapped_ini = (
        "Object GondorUnit\n"
        "    AddModule\n"
        "        Behavior = EmotionTrackerUpdate ModuleTag_Add\n"
        "            AddEmotion = OVERRIDE\n"
        "                Duration = 3000\n"
        "            End\n"
        "        End\n"
        "    End\n"
        "    ReplaceModule ModuleTag_OldBody\n"
        "        Body = ActiveBody ModuleTag_NewBody\n"
        "            MaxHealth = 2000\n"
        "        End\n"
        "    End\n"
        "    InheritableModule\n"
        "        Draw = W3DScriptedModelDraw ModuleTag_WrapDraw\n"
        "            DefaultModelConditionState\n"
        "                Model = GUUnit_SKN\n"
        "            End\n"
        "        End\n"
        "    End\n"
        "    Draw = W3DScriptedModelDraw ModuleTag_DirectDraw\n"
        "        DefaultModelConditionState\n"
        "            Model = GUDirect_SKN\n"
        "        End\n"
        "    End\n"
        "End\n"
    )
    doc = ini.parse_ini("wrappers.ini", strict=True, file_content=wrapped_ini)
    assert doc.errors == []
    assert doc.warnings == []
    assert doc.print() == wrapped_ini + "\n"

    # Duplicate "Behavior =" was removed from G_OBJECT_L3; nesting Behavior inside Behavior fails in strict mode
    nested_behavior = (
        "Object BadNestedBehavior\n"
        "    Behavior = OuterMod ModTag_01\n"
        "        Behavior = InnerMod ModTag_02\n"
        "        End\n"
        "    End\n"
        "End\n"
    )
    with pytest.raises(ini.IniParseError):
        ini.parse_ini("nested_behavior.ini", strict=True, file_content=nested_behavior)

    # Stacked module wrappers must not open a nested block
    stacked_ini = (
        "Object BadStack\n"
        "    ReplaceModule ModTag_01\n"
        "        AddModule\n"
        "            Body = ActiveBody ModTag_02\n"
        "            End\n"
        "        End\n"
        "    End\n"
        "End\n"
    )
    with pytest.raises(ini.IniParseError):
        ini.parse_ini("stacked.ini", strict=True, file_content=stacked_ini)

    lenient_stacked = ini.parse_ini(
        "stacked.ini", strict=False, file_content=stacked_ini
    )
    assert len(lenient_stacked.errors) == 1

    # Custom DelimiterGroup with optional_levels supports wrapped + unwrapped siblings and rejects stacking
    custom_opt_group = ini.DelimiterGroup(
        [["CustomRoot"], ["CustomWrap"], ["CustomMod"], ["CustomLeaf"]],
        optional_levels=[1],
    )
    custom_payload = (
        "CustomRoot Alpha\n"
        "    CustomWrap Tag1\n"
        "        CustomMod ModA\n"
        "            CustomLeaf LeafA\n"
        "                Val = 1\n"
        "            End\n"
        "        End\n"
        "    End\n"
        "    CustomMod ModB\n"
        "        CustomLeaf LeafB\n"
        "            Val = 2\n"
        "        End\n"
        "    End\n"
        "End\n"
    )
    custom_doc = ini.ConstructFile(
        name="custom_opt.ini",
        delimiters=[custom_opt_group],
        start_level=0,
        strict=True,
        file_content=custom_payload,
    )
    assert custom_doc.errors == []
    assert custom_doc.print() == custom_payload + "\n"

    custom_stacked = (
        "CustomRoot Alpha\n"
        "    CustomWrap Tag1\n"
        "        CustomWrap Tag2\n"
        "            CustomMod ModA\n"
        "            End\n"
        "        End\n"
        "    End\n"
        "End\n"
    )
    with pytest.raises(ini.IniParseError):
        ini.ConstructFile(
            name="custom_stacked.ini",
            delimiters=[custom_opt_group],
            start_level=0,
            strict=True,
            file_content=custom_stacked,
        )


def test_module_level_functions_and_security_guards(
    ini_mod_directory: Path,
    sample_ini_file: Path,
    malformed_ini_file: Path,
) -> None:
    """Verify recognize_structure, recognize_structure_buffer, validate_include, load_file, and scan_file_for_errors."""
    object_idx, g_object = _find_builtin_group("Object")

    delims, start_lvl = ini.recognize_structure(sample_ini_file)
    assert start_lvl == 0
    assert delims is not None
    assert delims.is_static
    assert len(delims) > 0

    buf_delims, buf_start = _core.ini.recognize_structure_buffer(
        "dummy.ini",
        b"Object GondorFighter\n  Side = Men\nEnd\n",
    )
    assert buf_start == 0
    assert buf_delims is not None
    assert buf_delims == g_object

    # validate_include inside virtual root vs missing relative file vs path traversal escape
    vroot = ini_mod_directory / "data" / "ini"
    hero_ini = vroot / "object" / "hero.ini"
    valid_inc = ini.IncludeNode('"includes\\armor.inc"')
    resolved = ini.validate_include(valid_inc, hero_ini, vroot)
    assert resolved.is_file()
    assert resolved.name == "armor.inc"

    missing_in_root_inc = ini.IncludeNode('"..\\includes\\nonexistent.inc"')
    with pytest.raises(ini.IniParseError, match="Include file not found"):
        ini.validate_include(missing_in_root_inc, hero_ini, vroot)

    escape_inc = ini.IncludeNode('"..\\..\\notes.txt"')
    with pytest.raises(ini.IniParseError, match="Security violation"):
        ini.validate_include(escape_inc, hero_ini, vroot)

    # load_file on .ini and .txt
    ini_text, loaded_delims = ini.load_file(sample_ini_file)
    assert "Object GondorAragorn" in ini_text
    assert len(loaded_delims) == 1
    assert isinstance(loaded_delims[0], ini.DelimiterGroup)
    assert loaded_delims[0].schema_index == object_idx

    txt_path = ini_mod_directory / "notes.txt"
    txt_text, txt_delims = ini.load_file(txt_path)
    assert txt_text == "Plain text documentation"
    assert txt_delims == []

    # scan_file_for_errors
    assert ini.scan_file_for_errors(sample_ini_file) == []
    errs = ini.scan_file_for_errors(malformed_ini_file)
    assert len(errs) == 2


def test_ast_reallocation_and_replacement_memory_safety() -> None:
    """Verify Python AST node references remain valid across .append() reallocations, __setitem__, and .items assignment."""
    doc = ini.parse_ini(
        "memory_safety.ini",
        strict=True,
        file_content="Object GondorArcher\n    Health = 100\nEnd\n",
    )

    hero_block = doc[0]
    assert isinstance(hero_block, ini.ConstructLevel)
    health_stmt = hero_block[0]
    assert isinstance(health_stmt, ini.StatementNode)

    # Force multiple C++ pointer-vector reallocations on both doc and hero_block
    for i in range(256):
        hero_block.append(ini.StatementNode(f"Stat_{i} = {i}"))
        doc.append(ini.CommentNode(f"; comment {i}"))

    # Mutating retained references after reallocations must succeed and reflect in parent AST
    health_stmt.text = "Health = 250"
    hero_block.name = "GondorEliteArcher"
    printed = doc.print()
    assert "Object GondorEliteArcher\n" in printed
    assert "    Health = 250\n" in printed

    # Mutating through .items list property mutates the C++ AST in-place
    first_from_items = hero_block.items[0]
    assert isinstance(first_from_items, ini.StatementNode)
    first_from_items.text = "Health = 500"
    assert "    Health = 500\n" in doc.print()

    # Overwriting index 0 with a different variant type or reassigning .items must not invalidate health_stmt
    hero_block[0] = ini.CommentNode("; replaced slot 0")
    assert health_stmt.text == "Health = 500"

    hero_block.items = [ini.StatementNode("Fresh = 1")]
    assert health_stmt.text == "Health = 500"

    # Re-parsing doc via construct() must not invalidate hero_block or health_stmt
    doc.file_content = "Weapon GondorSword\n    Damage = 40\nEnd\n"
    doc.construct()
    assert hero_block.name == "GondorEliteArcher"
    assert health_stmt.text == "Health = 500"


def test_ast_query_mutation_and_set_value_validation(sample_ini_file: Path) -> None:
    """Verify find_block, find_all, get_value, set_value, remove_value, remove_block, and set_value validation."""
    doc = ini.parse_ini(sample_ini_file, strict=True)

    obj = doc.find_block("Object", "GondorAragorn")
    assert obj is not None
    assert obj.get_value("Side") == "Men"
    assert obj.get_value("MissingKey", default="Fallback") == "Fallback"

    obj.set_value("Side", "Dunedain")
    assert obj.get_value("Side") == "Dunedain"
    assert obj.get_all_values("Side") == ["Dunedain"]

    draw_blocks = obj.find_all("Draw")
    assert len(draw_blocks) == 1
    nested_state = doc.find_block("DefaultModelConditionState", recursive=True)
    assert nested_state is not None
    assert nested_state.get_value("Model") == "GUAragorn_SKN"

    # Validation checks on set_value
    with pytest.raises(ValueError, match="cannot be empty"):
        obj.set_value("   ", "10")
    with pytest.raises(ValueError, match="invalid whitespace or separator"):
        obj.set_value("Bad Key", "10")
    with pytest.raises(ValueError, match="invalid whitespace or separator"):
        obj.set_value("Bad=Key", "10")
    with pytest.raises(ValueError, match="newline"):
        obj.set_value("ValidKey", "Line1\nLine2")
    with pytest.raises(ini.IniParseError, match="exceeds SAGE engine limit"):
        obj.set_value("K" * (ini.SAGE_MAX_BLOCK_NAME_LEN + 1), "10")
    with pytest.raises(ini.IniParseError, match="exceeds SAGE engine limit"):
        obj.set_value("ValidKey", "V" * (ini.SAGE_MAX_IDENTIFIER_LEN + 1))

    assert obj.remove_value("Side")
    assert obj.get_value("Side") is None
    assert obj.remove_block("Draw", "W3DScriptedModelDraw", "ModuleTag_Draw")
    assert obj.find_block("Draw") is None
    assert doc.remove_block("Object", "GondorAragorn")
    assert doc.find_block("Object") is None


def test_structured_value_blocks_ast_fields_and_queries(sample_ini_file: Path) -> None:
    """Verify ConstructLevel fields, queries, and custom rules for StructuredValue delimiters."""
    doc = ini.parse_ini(sample_ini_file, strict=True)
    assert doc.errors == []
    assert doc.warnings == []

    override_blk = doc.find_block("AddEmotion", "OVERRIDE", recursive=True)
    assert override_blk is not None
    assert override_blk._class == "AddEmotion ="
    assert override_blk.canonical_class == "AddEmotion ="
    assert override_blk.name == "OVERRIDE"
    assert override_blk.identifier == ""
    assert not override_blk.missing_equals
    assert override_blk.get_value("Duration") == "5000"
    assert doc.find_block("AddEmotion =", "OVERRIDE", recursive=True) == override_blk

    curve_blk = doc.find_block("Size", "FCurve", "TopCurve", recursive=True)
    assert curve_blk is not None
    assert curve_blk._class == "Size ="
    assert curve_blk.canonical_class == "Size ="
    assert curve_blk.name == "FCurve"
    assert curve_blk.identifier == "TopCurve"
    assert not curve_blk.missing_equals
    assert curve_blk.get_value("ControlPoint") == "0.0 1.0"
    assert doc.find_block("Size =", "FCurve", "TopCurve", recursive=True) == curve_blk

    behavior = doc.find_block(
        "Behavior", "EmotionTrackerUpdate", "ModuleTag_Emotion", recursive=True
    )
    assert behavior is not None
    assert behavior.remove_block("AddEmotion", "OVERRIDE")
    assert behavior.find_block("AddEmotion", "OVERRIDE") is None

    # Custom StructuredValue delimiter supplied through explicit ConstructFile metadata
    custom_cf = ini.ConstructFile(
        name="custom_sv.inc",
        delimiters=[ini.DelimiterGroup([["CustomRoot"], ["= CustomCurve"]])],
        start_level=1,
        strict=True,
        file_content="Height = CustomCurve CurveTag\n    Point = 1\nEnd\n",
    )
    assert custom_cf.errors == []
    assert custom_cf.warnings == []
    assert len(custom_cf) == 1
    custom_blk = custom_cf[0]
    assert isinstance(custom_blk, ini.ConstructLevel)
    assert custom_blk._class == "Height ="
    assert custom_blk.canonical_class == "Height ="
    assert custom_blk.name == "CustomCurve"
    assert custom_blk.identifier == "CurveTag"
    assert not custom_blk.missing_equals


def test_str_document_and_entry_query_mutation_api() -> None:
    """Verify fluent query/mutation methods on StrEntry and StrDocument with reference semantics and validation."""
    raw_str = (
        "; File comment\n"
        "\n"
        "OBJECT:GondorHero ; hdr\n"
        '    "First \\"Hero\\"\\nSubtitle" ; cmt1\n'
        "End\n"
        "OBJECT:GondorHero\n"
        '    "Second Hero" ; cmt2\n'
        "End\n"
        "OBJECT:GondorArcher\n"
        '    "Gondor Archer"\n'
        "End\n"
        "GUI:StartLabel\n"
        '    "Start Label"\n'
        "End\n"
        "GUI:EmptySlot\n"
        "    ; no text yet\n"
        "End\n"
    )
    doc = ini.parse_str("lotr.str", strict=True, file_content=raw_str)

    # find_entry returns an internal reference that mutates the document in-place
    first_hero = doc.find_entry("object:gondorhero")
    assert first_hero is not None
    assert first_hero.get_text() == 'First "Hero"\\nSubtitle'
    first_hero.set_text('Renamed "Hero"')
    assert '"Renamed \\"Hero\\"" ; cmt1' in doc.print()

    # find_entry with split arguments and missing keys
    archer = doc.find_entry("OBJECT", "GondorArcher")
    assert archer is not None
    assert archer.get_text() == "Gondor Archer"
    assert doc.find_entry("OBJECT:DoesNotExist") is None

    # Empty entry get_text respects default parameter
    empty_slot = doc.find_entry("GUI:EmptySlot")
    assert empty_slot is not None
    assert empty_slot.get_text() is None
    assert empty_slot.get_text(default="Fallback") == "Fallback"

    # find_all returns live internal references
    all_heroes = doc.find_all("OBJECT:GondorHero")
    assert len(all_heroes) == 2
    assert len(doc.find_all("OBJECT")) == 3
    all_heroes[1].set_text("Live Ref Updated")
    assert doc.get_text("OBJECT:GondorHero") == "Live Ref Updated"

    # get_text follows SAGE last-wins override precedence and default fallback
    assert doc.get_text("GUI:StartLabel") == "Start Label"
    assert doc.get_text("GUI") is None
    assert doc.get_text("GUI:EmptySlot", default="DefaultVal") == "DefaultVal"
    assert doc.get_text("OBJECT:Missing") is None
    assert (
        doc.get_text("OBJECT:Missing", default="MissingFallback") == "MissingFallback"
    )

    # set_text updates last duplicate in-place, fills empty entries, and creates new entries
    doc.set_text("OBJECT:GondorHero", 'King "Aragorn"')
    assert doc.get_text("OBJECT:GondorHero") == 'King "Aragorn"'
    assert '"King \\"Aragorn\\"" ; cmt2' in doc.print()

    doc.set_text("GUI:EmptySlot", "Filled Slot")
    assert doc.get_text("GUI:EmptySlot") == "Filled Slot"

    long_tooltip = "T" * 1024
    doc.set_text("TOOLTIP:LongHelp", long_tooltip)
    assert doc.get_text("TOOLTIP:LongHelp") == long_tooltip

    # Validation checks on StrEntry.set_text and StrDocument.set_text
    with pytest.raises(ValueError, match="newline"):
        first_hero.set_text("Line1\nLine2")
    with pytest.raises(ValueError, match="cannot be empty"):
        doc.set_text("   ", "Text")
    with pytest.raises(ValueError, match="CATEGORY:Identifier"):
        doc.set_text("GUI", "Text")
    with pytest.raises(ValueError, match="CATEGORY:Identifier"):
        doc.set_text("GUI:", "Text")
    with pytest.raises(ValueError, match="invalid whitespace or separator"):
        doc.set_text("Bad Cat:Id", "Text")
    with pytest.raises(ValueError, match="newline"):
        doc.set_text("OBJECT:Bad\nId", "Text")
    with pytest.raises(ValueError, match="newline"):
        doc.set_text("OBJECT:GoodId", "Line1\rLine2")
    with pytest.raises(ini.IniParseError, match="exceeds SAGE engine limit"):
        doc.set_text("C" * (ini.SAGE_MAX_BLOCK_NAME_LEN + 1) + ":Id", "Text")
    with pytest.raises(ini.IniParseError, match="exceeds SAGE engine limit"):
        doc.set_text("OBJECT:" + "I" * (ini.SAGE_MAX_IDENTIFIER_LEN + 1), "Text")

    # Strict and lenient parse_str rejection of bare headers or empty identifiers
    with pytest.raises(ini.IniParseError, match="missing ':'"):
        ini.parse_str("bare.str", strict=True, file_content='GUI\n    "Bare"\nEnd\n')
    with pytest.raises(ini.IniParseError, match="missing ':'"):
        ini.parse_str(
            "no_colon.str",
            strict=True,
            file_content='OBJECT MissingColon\n    "Text"\nEnd\n',
        )
    with pytest.raises(ini.IniParseError, match="missing identifier after ':'"):
        ini.parse_str(
            "empty_id.str", strict=True, file_content='OBJECT:\n    "Text"\nEnd\n'
        )
    lenient_bare = ini.parse_str(
        "bare.str", strict=False, file_content='GUI\n    "Bare"\nEnd\n'
    )
    assert len(lenient_bare.errors) == 1
    assert "missing ':'" in lenient_bare.errors[0]

    # remove_entry supports single and all_occurrences deletion
    assert doc.remove_entry("OBJECT:GondorHero") is True
    assert len(doc.find_all("OBJECT:GondorHero")) == 1
    assert doc.remove_entry("OBJECT", all_occurrences=True) is True
    assert doc.find_all("OBJECT") == []
    assert doc.remove_entry("OBJECT:Missing") is False


def test_delimiter_group_names() -> None:
    """Verify PascalCase names on built-in, STR, parsed, and custom DelimiterGroups."""
    assert ini.DelimiterGroup().name == ""
    assert ini.DelimiterGroup.from_str_schema().name == "StrSchema"
    assert "name='StrSchema'" in repr(ini.DelimiterGroup.from_str_schema())

    _, g_single = _find_builtin_group("Armor")
    _, g_object = _find_builtin_group("Object")
    _, g_fx_ps = _find_builtin_group("FXParticleSystem")
    _, g_fx_list = _find_builtin_group("FXList")
    _, g_army = _find_builtin_group("ArmySummaryDescription")

    assert g_single.name == "SingleLevel"
    assert g_object.name == "Object"
    assert g_fx_ps.name == "FXParticleSystem"
    assert g_fx_list.name == "FXList"
    assert g_army.name == "ArmySummaryDescription"
    assert "name='Object'" in repr(g_object)

    all_names = [
        ini.DelimiterGroup.from_builtin(idx).name
        for idx in range(ini.DelimiterGroup.builtin_count())
    ]
    assert all(bool(n) for n in all_names)
    assert len(set(all_names)) == len(all_names)

    # Parsed documents expose observed PascalCase schema names
    multi_doc = ini.parse_ini(
        "multi_names.ini",
        strict=True,
        file_content="Armor A\nEnd\nObject Hero\nEnd\n",
    )
    assert [grp.name for grp in multi_doc.delimiters] == ["SingleLevel", "Object"]

    str_doc = ini.parse_ini(
        "names.str",
        strict=True,
        file_content='OBJECT:Hero\n    "Hero"\nEnd\n',
    )
    assert [grp.name for grp in str_doc.delimiters] == ["StrSchema"]

    # Custom DelimiterGroup with optional name preserves structural equality and validates bounds
    named_custom = ini.DelimiterGroup(
        [["ArmySummaryDescription"], ["UnitCategory"]],
        name="CustomArmyProfile",
    )
    assert named_custom.name == "CustomArmyProfile"
    assert "name='CustomArmyProfile'" in repr(named_custom)
    assert named_custom == g_army

    empty_named = ini.DelimiterGroup([], name="EmptyProfile")
    assert len(empty_named) == 0
    assert empty_named.name == "EmptyProfile"

    with pytest.raises(ValueError, match="newline"):
        ini.DelimiterGroup([["Root"]], name="Bad\nName")
    with pytest.raises(ValueError, match="newline"):
        ini.DelimiterGroup([["Root"]], name="Bad\rName")
    with pytest.raises(ValueError, match="maximum allowed length"):
        ini.DelimiterGroup([["Root"]], name="N" * (ini.SAGE_MAX_BLOCK_NAME_LEN + 1))
