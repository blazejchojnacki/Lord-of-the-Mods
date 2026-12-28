"""
@file tests/python/ini/test_ini_ast.py
@brief Unit tests for lotm.ini C++ AST node bindings, reference semantics, and module-level helpers.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import gc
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

    custom_group = ini.DelimiterGroup(
        [["CustomRoot"], ["= Curve", "Single", "Two Words"]]
    )
    assert len(custom_group) == 2
    assert not custom_group.is_static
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

    # Structural equality against built-in G_ARMY_SUMMARY_DESCRIPTION (both Arity.Zero)
    custom_army = ini.DelimiterGroup([["ArmySummaryDescription"], ["UnitCategory"]])
    assert custom_army.to_list() == g_army.to_list()
    assert custom_army == g_army
    assert custom_army != ini.DelimiterGroup(
        [["ArmySummaryDescription <arg>"], ["UnitCategory"]]
    )
    assert single_idx != object_idx

    # Inline template placeholders compile into Arity on custom DelimiterGroup rules
    tpl_group = ini.DelimiterGroup(
        [
            ["CustomObj <name>"],
            [
                "CustomPair = <arg> <arg>",
                "CustomList = <*list>",
                "CustomFlags = <flags*>",
            ],
        ]
    )
    assert tpl_group[0] == ["CustomObj"]
    assert "CustomPair =" in tpl_group[1]
    assert "CustomList =" in tpl_group[1]
    assert "CustomFlags =" in tpl_group[1]
    tpl_doc = ini.ConstructFile(
        "tpl.ini",
        [tpl_group],
        0,
        True,
        (
            "CustomObj Hero\n"
            "    CustomPair = A B\n"
            "    End\n"
            "    CustomList = X Y Z\n"
            "    End\n"
            "    CustomFlags =\n"
            "    End\n"
            "End\n"
        ),
        0,
    )
    hero_tpl = tpl_doc.find_block("CustomObj", "Hero")
    assert hero_tpl is not None
    assert hero_tpl.expected_arity == ini.Arity.One
    pair_tpl = hero_tpl.find_block("CustomPair")
    list_tpl = hero_tpl.find_block("CustomList")
    flags_tpl = hero_tpl.find_block("CustomFlags")
    assert pair_tpl is not None and pair_tpl.expected_arity == ini.Arity.Two
    assert list_tpl is not None and list_tpl.expected_arity == ini.Arity.Any
    assert flags_tpl is not None and flags_tpl.expected_arity == ini.Arity.Any
    assert not any("arity mismatch" in w for w in tpl_doc.warnings)

    # Prevalidation rejects malformed delimiter specs and malformed template placeholders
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
        "Object <arg",
        "Object arg>",
        "Object <>",
        "Object <   >",
        "Object <a<b>>",
        "Object <arg> Extra",
        "Object <a> <b> <c>",
        "<arg>",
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
    assert c1.source_line == 0
    assert c1.source_end_line == 0
    assert "CommentNode" in repr(c1)

    s1 = ini.StatementNode("Damage = 50", "; inline")
    s2 = ini.StatementNode()
    s2.text = "Damage = 50"
    s2.comment = "; inline"
    assert s1 == s2
    assert s1.source_line == 0
    assert s1.key == "Damage"
    assert s1.value == "50"
    assert s1.has_equals is True
    assert "StatementNode" in repr(s1)

    # StatementNode parsed key/value/has_equals across separators, bare flags, empty text, and live mutation
    s_compact = ini.StatementNode("Damage=75")
    assert (s_compact.key, s_compact.value, s_compact.has_equals) == (
        "Damage",
        "75",
        True,
    )
    s_space = ini.StatementNode("Side Men")
    assert (s_space.key, s_space.value, s_space.has_equals) == ("Side", "Men", False)
    s_bare = ini.StatementNode("BareFlag")
    assert (s_bare.key, s_bare.value, s_bare.has_equals) == ("BareFlag", "", False)
    s_empty_val = ini.StatementNode("Key = ")
    assert (s_empty_val.key, s_empty_val.value, s_empty_val.has_equals) == (
        "Key",
        "",
        True,
    )
    s_blank = ini.StatementNode("   \t  ")
    assert (s_blank.key, s_blank.value, s_blank.has_equals) == ("", "", False)
    s_blank.text = "Updated = 123"
    assert (s_blank.key, s_blank.value, s_blank.has_equals) == (
        "Updated",
        "123",
        True,
    )
    for ro_attr in ("key", "value", "has_equals", "source_line"):
        with pytest.raises(AttributeError):
            setattr(s1, ro_attr, "x")

    inc1 = ini.IncludeNode('  "..\\shared\\macros.inc" ', "; inc cmt")
    inc2 = ini.IncludeNode()
    inc2.raw_path = '  "..\\shared\\macros.inc" '
    inc2.comment = "; inc cmt"
    assert inc1 == inc2
    assert inc1.clean_path == "../shared/macros.inc"
    assert inc1.source_line == 0
    assert "IncludeNode" in repr(inc1)

    def1 = _core.ini.DefineNode("#define DAMAGE 50", "; macro cmt")
    def2 = _core.ini.DefineNode()
    def2.text = "#define DAMAGE 50"
    def2.comment = "; macro cmt"
    assert def1 == def2
    assert def1.source_line == 0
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
    assert scr.source_line == 0
    assert scr.source_end_line == 0

    with pytest.raises(ini.IniSecurityError):
        scr.name = "A" * (ini.SAGE_MAX_BLOCK_NAME_LEN + 1)
    with pytest.raises(ini.IniSecurityError):
        scr.identifier = "B" * (ini.SAGE_MAX_IDENTIFIER_LEN + 1)

    for node, attr in (
        (c1, "source_line"),
        (c1, "source_end_line"),
        (inc1, "source_line"),
        (def1, "source_line"),
        (scr, "source_line"),
        (scr, "source_end_line"),
    ):
        with pytest.raises(AttributeError):
            setattr(node, attr, 42)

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
    """Verify ConstructLevel fields, removed legacy attributes, bounds validation, sequence protocol, and indexing."""
    block = ini.ConstructLevel(
        delimiter="Object",
        args=["GondorArcher", "ModTag_01"],
        property="",
        has_equals=False,
        comment="; lead",
        header_comment="; hdr",
        end_token="End",
        end_comment="; tail",
        expects_equals=False,
    )
    assert len(block) == 0
    assert block.property == ""
    assert block.delimiter == "Object"
    assert block.has_equals is False
    assert block.args == ["GondorArcher", "ModTag_01"]
    assert block.comment == "; lead"
    assert block.header_comment == "; hdr"
    assert block.end_token == "End"
    assert block.end_comment == "; tail"
    assert block.expects_equals is False
    assert block.expected_arity == ini.Arity.Any
    assert block.source_line == 0
    assert block.source_end_line == 0

    for removed_attr in (
        "_class",
        "name",
        "identifier",
        "canonical_class",
        "missing_equals",
        "remove_block",
    ):
        assert not hasattr(block, removed_attr)

    for ro_attr in ("expected_arity", "source_line", "source_end_line"):
        with pytest.raises(AttributeError):
            setattr(block, ro_attr, 1)

    block.property = "Size"
    block.has_equals = True
    block.expects_equals = True
    assert "property='Size'" in repr(block)
    block.property = ""
    block.has_equals = False
    block.expects_equals = False
    block.delimiter = "ChildObject"
    block.args = ["GondorRanger", "GondorArcher"]
    block.comment = "; updated lead"
    block.header_comment = "; updated hdr"
    block.end_token = "END"
    block.end_comment = "; updated tail"

    with pytest.raises(ini.IniSecurityError):
        block.property = "P" * (ini.SAGE_MAX_BLOCK_NAME_LEN + 1)
    with pytest.raises(ini.IniSecurityError):
        block.delimiter = "D" * (ini.SAGE_MAX_BLOCK_NAME_LEN + 1)
    with pytest.raises(ini.IniSecurityError):
        block.args = ["N" * (ini.SAGE_MAX_BLOCK_NAME_LEN + 1)]
    with pytest.raises(ini.IniSecurityError):
        block.args = ["A" * 250, "B" * 265]
    with pytest.raises(ini.IniSecurityError):
        ini.ConstructLevel(
            delimiter="FCurve",
            property="Size",
            args=["I" * (ini.SAGE_MAX_IDENTIFIER_LEN + 1)],
        )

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
    assert "delimiter='ChildObject'" in repr(block)
    assert "ChildObject GondorRanger GondorArcher" in block.print()

    block.items = [ini.StatementNode("Side = Men")]
    assert len(block) == 1
    expected_block = ini.ConstructLevel(
        delimiter="ChildObject",
        args=["GondorRanger", "GondorArcher"],
        comment="; updated lead",
        header_comment="; updated hdr",
        end_token="END",
        end_comment="; updated tail",
    )
    expected_block.items = [ini.StatementNode("Side = Men")]
    assert block == expected_block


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
    meta_parsed[0].args = ["MirkwoodBow"]
    assert "CustomWeapon MirkwoodBow" in meta_parsed.print()

    for root_node in meta_parsed:
        if isinstance(root_node, ini.ConstructLevel):
            root_node.args = ["LorienBow"]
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
        "            AddEmotion = OVERRIDE Terror_Base\n"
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
    with pytest.raises(ini.IniSecurityError, match="Security violation"):
        ini.validate_include(escape_inc, hero_ini, vroot)

    # Missing file on recognize_structure and load_file raises IniIoError
    missing_path = ini_mod_directory / "does_not_exist.ini"
    with pytest.raises(ini.IniIoError):
        ini.recognize_structure(missing_path)
    with pytest.raises(ini.IniIoError):
        ini.load_file(missing_path)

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
    hero_block.args = ["GondorEliteArcher"]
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
    assert hero_block.args == ["GondorEliteArcher"]
    assert health_stmt.text == "Health = 500"


def test_ast_query_mutation_and_set_value_validation(sample_ini_file: Path) -> None:
    """Verify find_block, find_all, get_value, set_value, remove_value, remove, and set_value validation."""
    doc = ini.parse_ini(sample_ini_file, strict=True)
    assert not hasattr(doc, "remove_block")

    obj = doc.find_block("Object", "GondorAragorn")
    assert obj is not None
    assert not hasattr(obj, "remove_block")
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
    with pytest.raises(ini.IniSecurityError, match="exceeds SAGE engine limit"):
        obj.set_value("K" * (ini.SAGE_MAX_BLOCK_NAME_LEN + 1), "10")
    with pytest.raises(ini.IniSecurityError, match="exceeds SAGE engine limit"):
        obj.set_value("ValidKey", "V" * (ini.SAGE_MAX_IDENTIFIER_LEN + 1))

    assert obj.remove_value("Side")
    assert obj.get_value("Side") is None
    draw_blk = obj.find_block("Draw", "W3DScriptedModelDraw", "ModuleTag_Draw")
    assert draw_blk is not None
    assert obj.remove(draw_blk) is True
    assert obj.find_block("Draw") is None
    assert doc.remove(obj) is True
    assert doc.find_block("Object") is None


def test_structured_value_blocks_ast_fields_and_queries(sample_ini_file: Path) -> None:
    """Verify ConstructLevel fields, queries, and custom rules for StructuredValue delimiters."""
    doc = ini.parse_ini(sample_ini_file, strict=True)
    assert doc.errors == []
    assert doc.warnings == []

    override_blk = doc.find_block(
        "OVERRIDE", "Terror_Base", property="AddEmotion", recursive=True
    )
    assert override_blk is not None
    assert override_blk.property == "AddEmotion"
    assert override_blk.delimiter == "OVERRIDE"
    assert override_blk.has_equals is True
    assert override_blk.expects_equals is True
    assert override_blk.expected_arity == ini.Arity.One
    assert override_blk.args == ["Terror_Base"]
    assert override_blk.get_value("Duration") == "5000"
    assert (
        doc.find_block(
            "= OVERRIDE", "Terror_Base", property="AddEmotion", recursive=True
        )
        == override_blk
    )

    curve_blk = doc.find_block("FCurve", property="Size", recursive=True)
    assert curve_blk is not None
    assert curve_blk.property == "Size"
    assert curve_blk.delimiter == "FCurve"
    assert curve_blk.has_equals is True
    assert curve_blk.expects_equals is True
    assert curve_blk.expected_arity == ini.Arity.Zero
    assert curve_blk.args == []
    assert curve_blk.get_value("ControlPoint") == "0.0 1.0"
    assert doc.find_block("= FCurve", property="Size", recursive=True) == curve_blk

    behavior = doc.find_block(
        "Behavior", "EmotionTrackerUpdate", "ModuleTag_Emotion", recursive=True
    )
    assert behavior is not None
    assert behavior.remove(override_blk) is True
    assert behavior.find_block("OVERRIDE", property="AddEmotion") is None

    # Custom StructuredValue delimiter supplied through explicit ConstructFile metadata
    custom_cf = ini.ConstructFile(
        name="custom_sv.inc",
        delimiters=[ini.DelimiterGroup([["CustomRoot"], ["= CustomCurve <arg>"]])],
        start_level=1,
        strict=True,
        file_content="Height = CustomCurve CurveTag\n    Point = 1\nEnd\n",
    )
    assert custom_cf.errors == []
    assert custom_cf.warnings == []
    assert len(custom_cf) == 1
    custom_blk = custom_cf[0]
    assert isinstance(custom_blk, ini.ConstructLevel)
    assert custom_blk.property == "Height"
    assert custom_blk.delimiter == "CustomCurve"
    assert custom_blk.has_equals is True
    assert custom_blk.expects_equals is True
    assert custom_blk.expected_arity == ini.Arity.One
    assert custom_blk.args == ["CurveTag"]


def test_delimiter_group_names() -> None:
    """Verify PascalCase names on built-in, parsed, and custom DelimiterGroups."""
    assert ini.DelimiterGroup().name == ""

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

    # Custom DelimiterGroup with optional name preserves structural equality
    named_custom = ini.DelimiterGroup(
        [["ArmySummaryDescription"], ["UnitCategory"]],
        name="CustomArmyProfile",
    )
    unnamed_custom = ini.DelimiterGroup([["ArmySummaryDescription"], ["UnitCategory"]])
    assert named_custom.name == "CustomArmyProfile"
    assert "name='CustomArmyProfile'" in repr(named_custom)
    assert named_custom == unnamed_custom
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


def test_ini_positional_mutations_and_clone() -> None:
    """Verify insert, pop, move, del, clear, and deep clone() on ConstructFile and ConstructLevel."""
    doc = ini.parse_ini(
        "mut.ini",
        strict=True,
        file_content=(
            "Weapon FirstSword\n"
            "    Damage = 10\n"
            "    AttackRange = 20\n"
            "End\n"
            "Weapon SecondSword\n"
            "    Damage = 30\n"
            "End\n"
        ),
    )

    first_ref = doc[0]
    assert isinstance(first_ref, ini.ConstructLevel)

    # insert() preserves live sibling references and clamps out-of-range indices
    doc.insert(0, ini.CommentNode("; top"))
    doc.insert(-50, ini.CommentNode("; clamped start"))
    doc.insert(500, ini.CommentNode("; clamped end"))
    assert len(doc) == 5
    first_ref.set_value("Damage", "15")
    assert doc.find_block("Weapon", "FirstSword") is not None
    assert doc.find_block("Weapon", "FirstSword") == first_ref

    # move() preserves live proxy identity across forward, backward, and negative moves
    doc.move(2, 0)
    assert isinstance(doc[0], ini.ConstructLevel)
    first_ref.args = ["MovedSword"]
    assert doc[0].args == ["MovedSword"]
    doc.move(-1, 1)
    assert doc[1] == ini.CommentNode("; clamped end")

    with pytest.raises(IndexError):
        doc.move(0, 99)

    popped_cmt = doc.pop(1)
    assert popped_cmt == ini.CommentNode("; clamped end")
    popped_last = doc.pop()
    assert isinstance(popped_last, ini.ConstructLevel)
    assert popped_last.args == ["SecondSword"]
    del doc[-1]
    assert len(doc) == 2

    with pytest.raises(IndexError):
        doc.pop(99)
    with pytest.raises(IndexError):
        del doc[99]

    # ConstructLevel positional mutations and clone()
    wpn = doc[0]
    assert isinstance(wpn, ini.ConstructLevel)
    dmg_stmt = wpn[0]
    assert isinstance(dmg_stmt, ini.StatementNode)
    wpn.insert(0, ini.CommentNode("; pre"))
    wpn.move(1, 0)
    dmg_stmt.text = "Damage = 99"
    assert wpn[0] == ini.StatementNode("Damage = 99")
    assert wpn.pop(-1) == ini.StatementNode("AttackRange = 20")
    del wpn[-1]
    assert len(wpn) == 1

    wpn_copy = wpn.clone()
    assert wpn_copy == wpn
    wpn_copy.set_value("Damage", "500")
    assert wpn.get_value("Damage") == "99"
    assert wpn_copy.get_value("Damage") == "500"

    doc_copy = doc.clone()
    assert doc_copy == doc
    assert doc_copy.source_encoding == doc.source_encoding
    doc_copy.clear()
    assert len(doc_copy) == 0
    assert len(doc) == 2


def test_delimiter_group_can_nest_and_allowed_children() -> None:
    """Verify DelimiterGroup.can_nest() and allowed_children() across optional levels, StructuredValue rules, and edge cases."""
    empty_group = ini.DelimiterGroup()
    assert not empty_group.can_nest("Object", "Draw")
    assert empty_group.allowed_children() == []
    assert empty_group.allowed_children("Object") == []

    _, g_object = _find_builtin_group("Object")

    # Optional level 1 (AddModule/ReplaceModule/InheritableModule) allows fallthrough from L0 to L2,
    # while forbidding stacking L1 inside L1.
    assert g_object.can_nest("Object", "ReplaceModule") is True
    assert g_object.can_nest("Object", "Draw") is True
    assert g_object.can_nest("object", "draw =") is True
    assert g_object.can_nest("ReplaceModule", "Draw =") is True
    assert g_object.can_nest("ReplaceModule", "AddModule") is False
    assert g_object.can_nest("Draw", "DefaultModelConditionState") is True
    assert g_object.can_nest("Behavior =", "= OVERRIDE") is True
    assert g_object.can_nest("Behavior", "= FCurve") is True
    assert g_object.can_nest("DefaultModelConditionState", "Animation =") is True
    assert g_object.can_nest("Animation", "Object") is False
    assert g_object.can_nest("Object", "DefaultModelConditionState") is False
    assert g_object.can_nest("", "Draw") is False
    assert g_object.can_nest("Object", "") is False

    # Explicit level= keyword disambiguates shadowed delimiters and handles negative/out-of-range indices
    assert g_object.can_nest("Object", "Draw", level=0) is True
    assert g_object.can_nest("Object", "Draw", level=1) is False
    assert g_object.can_nest("Object", "Draw", level=-1) is False
    assert g_object.can_nest("Object", "Draw", level=99) is False
    assert g_object.can_nest("UnitSpecificSounds", "Turret", level=2) is True
    assert g_object.can_nest("UnitSpecificSounds", "Turret", level=4) is False

    # allowed_children() returns raw schema strings matching group[i] / to_list()
    assert g_object.allowed_children() == g_object[0]
    assert g_object.allowed_children(level=0) == g_object[0]
    assert g_object.allowed_children(level=-1) == []
    assert g_object.allowed_children(level=99) == []

    level1_reachable = g_object.allowed_children(level=1)
    assert "ReplaceModule" in level1_reachable
    assert "Draw =" in level1_reachable

    obj_children = g_object.allowed_children("Object")
    assert "ReplaceModule" in obj_children
    assert "Draw =" in obj_children
    assert "Behavior =" in obj_children
    assert g_object.allowed_children("Object", level=0) == obj_children
    assert g_object.allowed_children("Object", level=2) == []

    wrapper_children = g_object.allowed_children("ReplaceModule")
    assert "Draw =" in wrapper_children
    assert "AddModule" not in wrapper_children

    behavior_children = g_object.allowed_children("Behavior")
    assert "= OVERRIDE" in behavior_children
    assert "= FCurve" in behavior_children

    assert g_object.allowed_children("UnitSpecificSounds", level=2) == g_object[3]
    assert g_object.allowed_children("UnitSpecificSounds", level=4) == []
    assert g_object.allowed_children("NonExistentDelimiter") == []
    assert g_object.allowed_children("") == []


def test_ast_source_lines_arity_and_equality() -> None:
    """Verify 1-based source_line/source_end_line on parsed nodes, unclosed blocks, expected_arity, and equality exclusion."""
    source = (
        "#define HERO_HP 1000\n"
        '#include "macros.inc"\n'
        "; comment line 3\n"
        "; comment line 4\n"
        "\n"
        "Object GondorHero\n"
        "    Side = Men\n"
        "    Draw = W3DScriptedModelDraw ModuleTag_Draw\n"
        "        DefaultModelConditionState\n"
        "            Model = Hero_SKN\n"
        "        End\n"
        "        AnimationState = MOVING ATTACKING\n"
        "            BeginScript\n"
        "                x = 1\n"
        "            EndScript\n"
        "        End\n"
        "    End\n"
        "End\n"
    )
    doc = ini.parse_ini("lines.ini", strict=True, file_content=source)

    def_node = doc[0]
    inc_node = doc[1]
    cmt_node = doc[2]
    obj_node = doc[3]
    assert isinstance(def_node, ini.DefineNode)
    assert isinstance(inc_node, ini.IncludeNode)
    assert isinstance(cmt_node, ini.CommentNode)
    assert isinstance(obj_node, ini.ConstructLevel)

    assert def_node.source_line == 1
    assert inc_node.source_line == 2
    assert cmt_node.source_line == 3
    assert cmt_node.source_end_line == 4
    assert obj_node.source_line == 6
    assert obj_node.source_end_line == 18
    assert obj_node.expected_arity == ini.Arity.One

    side_stmt = obj_node[0]
    assert isinstance(side_stmt, ini.StatementNode)
    assert side_stmt.source_line == 7

    draw_blk = obj_node.find_block("Draw")
    assert draw_blk is not None
    assert draw_blk.source_line == 8
    assert draw_blk.source_end_line == 17
    assert draw_blk.expected_arity == ini.Arity.Two

    default_state = draw_blk.find_block("DefaultModelConditionState")
    assert default_state is not None
    assert default_state.source_line == 9
    assert default_state.source_end_line == 11
    assert default_state.expected_arity == ini.Arity.Zero

    anim_state = draw_blk.find_block("AnimationState")
    assert anim_state is not None
    assert anim_state.source_line == 12
    assert anim_state.source_end_line == 16
    assert anim_state.expected_arity == ini.Arity.Any
    assert anim_state.args == ["MOVING", "ATTACKING"]

    script_node = anim_state[0]
    assert isinstance(script_node, ini.ScriptNode)
    assert script_node.source_line == 13
    assert script_node.source_end_line == 15

    # source_line and source_end_line are excluded from structural equality
    assert def_node == ini.DefineNode("#define HERO_HP 1000")
    assert inc_node == ini.IncludeNode('"macros.inc"')
    assert cmt_node == ini.CommentNode("; comment line 3\n; comment line 4")
    assert side_stmt == ini.StatementNode("Side = Men")
    assert script_node == ini.ScriptNode(content=["x = 1"])
    synth_default = ini.ConstructLevel(
        delimiter="DefaultModelConditionState",
        end_token="End",
    )
    synth_default.append(ini.StatementNode("Model = Hero_SKN"))
    assert default_state == synth_default

    # Unclosed ConstructLevel and unclosed ScriptNode record source_line > 0 and source_end_line == 0
    unclosed_block_doc = ini.parse_ini(
        "unclosed_blk.ini",
        strict=False,
        file_content="Object UnclosedHero\n    Side = Men\n",
    )
    assert len(unclosed_block_doc.errors) == 1
    unclosed_blk = unclosed_block_doc[0]
    assert isinstance(unclosed_blk, ini.ConstructLevel)
    assert unclosed_blk.source_line == 1
    assert unclosed_blk.source_end_line == 0

    unclosed_script_doc = ini.parse_ini(
        "unclosed_scr.ini",
        strict=False,
        file_content="BeginScript Unclosed\n    x = 1\n",
    )
    assert len(unclosed_script_doc.errors) == 1
    unclosed_scr = unclosed_script_doc[0]
    assert isinstance(unclosed_scr, ini.ScriptNode)
    assert unclosed_scr.source_line == 1
    assert unclosed_scr.source_end_line == 0


def test_find_block_and_find_all_unordered_glob_ambiguity_and_types() -> None:
    """Verify unordered subset glob matching, bipartite edge cases, property filtering, ambiguity, and type checks."""
    payload = (
        "Object GondorHero\n"
        "    Draw = W3DScriptedModelDraw ModuleTag_Draw1\n"
        "        AnimationState = MOVING ATTACKING DAMAGED\n"
        "            StateName = STATE_Combat\n"
        "        End\n"
        "        AnimationState = IDLE\n"
        "            StateName = STATE_Idle\n"
        "        End\n"
        "    End\n"
        "    Behavior = EmotionTrackerUpdate ModuleTag_Emo\n"
        "        AddEmotion = OVERRIDE Terror_Base\n"
        "            Duration = 1000\n"
        "        End\n"
        "        CustomEmotion = OVERRIDE Fear_Base\n"
        "            Duration = 2000\n"
        "        End\n"
        "    End\n"
        "End\n"
        "Object MordorOrc\n"
        "    Side = Mordor\n"
        "End\n"
    )
    doc = ini.parse_ini("queries.ini", strict=True, file_content=payload)

    # Unordered subset + glob wildcards (*, ?), case-insensitive
    combat_state = doc.find_block("AnimationState", "DAMAGED", "MOVING", recursive=True)
    assert combat_state is not None
    assert combat_state.get_value("StateName") == "STATE_Combat"

    glob_state = doc.find_block("anim*state", "att*", "mov???", recursive=True)
    assert glob_state == combat_state

    # Bipartite matching: two distinct patterns cannot match the same single argument
    assert doc.find_block("AnimationState", "ID*", "*LE", recursive=True) is None
    assert doc.find_block("Object", "Gondor*", "*Hero") is None

    # Property exact and glob matching for StructuredValue blocks
    all_overrides = doc.find_all("OVERRIDE", recursive=True)
    assert len(all_overrides) == 2
    add_override = doc.find_block("OVERRIDE", property="Add*", recursive=True)
    assert add_override is not None
    assert add_override.property == "AddEmotion"
    custom_override = doc.find_block(
        "= OVERRIDE", "fear_*", property="CustomEmotion", recursive=True
    )
    assert custom_override is not None
    assert custom_override.get_value("Duration") == "2000"

    # Empty delimiter pattern returns None / []
    assert doc.find_block("") is None
    assert doc.find_all("   ") == []

    # Multiple matches raise IniAmbiguousMatchError on both ConstructFile and ConstructLevel
    with pytest.raises(ini.IniAmbiguousMatchError, match="matched 2 blocks"):
        doc.find_block("Object")
    with pytest.raises(ini.IniAmbiguousMatchError, match="matched 2 blocks"):
        doc.find_block("OVERRIDE", recursive=True)

    hero = doc.find_block("Object", "GondorHero")
    assert hero is not None
    with pytest.raises(ini.IniAmbiguousMatchError, match="matched 2 blocks"):
        hero.find_block("AnimationState", recursive=True)

    # Non-str argument patterns raise TypeError
    bad_arg: Any = 123
    with pytest.raises(TypeError, match="must be str"):
        doc.find_block("Object", bad_arg)
    with pytest.raises(TypeError, match="must be str"):
        doc.find_all("Object", bad_arg)
    with pytest.raises(TypeError, match="must be str"):
        hero.find_block("Draw", bad_arg)


def test_remove_by_identity_all_node_types_and_validation() -> None:
    """Verify pointer-identity remove(target) and batch remove(targets) across all 6 AST node types."""
    payload = (
        "#define MACRO_A 1\n"
        '#include "macros.inc"\n'
        "; top comment\n"
        "\n"
        "BeginScript TopScr\n"
        "    x = 1\n"
        "EndScript\n"
        "Object HeroA\n"
        "    Side = Men\n"
        "    Side = Men\n"
        "    ; inner comment\n"
        "\n"
        '    #include "inner.inc"\n'
        "    #define INNER_DEF 2\n"
        "    Draw = W3DScriptedModelDraw ModTag_1\n"
        "        DefaultModelConditionState\n"
        "            Model = Hero_SKN\n"
        "        End\n"
        "    End\n"
        "    BeginScript InnerScr\n"
        "        y = 2\n"
        "    EndScript\n"
        "End\n"
    )
    doc = ini.parse_ini("remove_test.ini", strict=True, file_content=payload)

    top_def = doc[0]
    top_inc = doc[1]
    top_cmt = doc[2]
    top_scr = doc[3]
    hero = doc[4]
    assert isinstance(top_def, ini.DefineNode)
    assert isinstance(top_inc, ini.IncludeNode)
    assert isinstance(top_cmt, ini.CommentNode)
    assert isinstance(top_scr, ini.ScriptNode)
    assert isinstance(hero, ini.ConstructLevel)

    # Detached equal node is NOT removed (pointer identity, not value equality)
    assert hero.remove(ini.StatementNode("Side = Men")) is False
    assert doc.remove(ini.DefineNode("#define MACRO_A 1")) is False

    # Removing one of two structurally identical statements leaves the sibling intact
    first_side = hero[0]
    second_side = hero[1]
    assert isinstance(first_side, ini.StatementNode)
    assert isinstance(second_side, ini.StatementNode)
    assert first_side == second_side
    assert hero.remove(first_side) is True
    assert hero.remove(first_side) is False
    assert hero.get_all_values("Side") == ["Men"]

    # Recursive removal across subtree via ConstructFile.remove()
    nested_state = doc.find_block("DefaultModelConditionState", recursive=True)
    assert nested_state is not None
    model_stmt = nested_state[0]
    assert isinstance(model_stmt, ini.StatementNode)
    assert doc.remove(model_stmt) is True
    assert len(nested_state) == 0

    # All 6 node types removable on ConstructLevel
    inner_cmt = hero[1]
    inner_inc = hero[2]
    inner_def = hero[3]
    inner_draw = hero[4]
    inner_scr = hero[5]
    assert isinstance(inner_cmt, ini.CommentNode)
    assert isinstance(inner_inc, ini.IncludeNode)
    assert isinstance(inner_def, ini.DefineNode)
    assert isinstance(inner_draw, ini.ConstructLevel)
    assert isinstance(inner_scr, ini.ScriptNode)
    assert hero.remove(inner_cmt) is True
    assert hero.remove(inner_inc) is True
    assert hero.remove(inner_def) is True
    assert hero.remove(inner_draw) is True
    assert hero.remove(inner_scr) is True
    assert len(hero) == 1  # only second_side remains

    # Batch sequence remove(): deduplicates repeated references, ignores foreign nodes, supports empty sequence
    assert doc.remove([]) == 0
    foreign_node = ini.CommentNode("; foreign")
    removed_count = doc.remove(
        [top_def, top_def, top_inc, top_cmt, top_scr, foreign_node]
    )
    assert removed_count == 4
    assert len(doc) == 1
    assert doc[0] == hero

    # Removing ConstructLevel from ConstructFile
    assert doc.remove(hero) is True
    assert len(doc) == 0

    # Validation: str, bytes, bytearray, and non-AST objects raise TypeError
    bad_str: Any = "Object"
    bad_bytes: Any = b"Object"
    bad_bytearray: Any = bytearray(b"Object")
    bad_int: Any = 42
    bad_seq: Any = [ini.CommentNode("; ok"), 99]
    with pytest.raises(TypeError, match="not str/bytes/bytearray"):
        doc.remove(bad_str)
    with pytest.raises(TypeError, match="not str/bytes/bytearray"):
        doc.remove(bad_bytes)
    with pytest.raises(TypeError, match="not str/bytes/bytearray"):
        doc.remove(bad_bytearray)
    with pytest.raises(TypeError, match="not str/bytes/bytearray"):
        doc.remove(bytearray())  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        doc.remove(bad_int)
    with pytest.raises(TypeError, match="Expected an INI AST node"):
        doc.remove(bad_seq)


def test_move_to_cross_container_identity_gc_and_errors() -> None:
    """Verify move_to() across containers, index clamping, live proxy identity, GC survival, and cycle/foreign rejection."""
    src_doc = ini.parse_ini(
        "src.ini",
        strict=True,
        file_content=(
            "Object HeroA\n"
            "    Side = Men\n"
            "    Draw = W3DScriptedModelDraw TagA\n"
            "        DefaultModelConditionState\n"
            "            Model = HeroA_SKN\n"
            "        End\n"
            "    End\n"
            "End\n"
            "Object HeroB\n"
            "    Side = Elves\n"
            "End\n"
        ),
    )
    dst_doc = ini.parse_ini(
        "dst.ini",
        strict=True,
        file_content="Object TargetHero\n    Side = Dwarves\nEnd\n",
    )

    hero_a = src_doc.find_block("Object", "HeroA")
    hero_b = src_doc.find_block("Object", "HeroB")
    target_hero = dst_doc.find_block("Object", "TargetHero")
    assert hero_a is not None
    assert hero_b is not None
    assert target_hero is not None

    # Same-container move_to with negative / clamped indices and no-op same position
    src_doc.move_to(hero_b, src_doc, 0)
    assert src_doc[0] == hero_b
    src_doc.move_to(hero_b, src_doc, 0)  # no-op
    assert src_doc[0] == hero_b
    src_doc.move_to(hero_b, src_doc, 999)  # clamps to end
    assert src_doc[1] == hero_b
    src_doc.move_to(hero_b, src_doc, -999)  # clamps to start
    assert src_doc[0] == hero_b

    # Move deeply nested ConstructLevel from src_doc into dst_doc's ConstructLevel
    draw_a = src_doc.find_block("Draw", "TagA", recursive=True)
    assert draw_a is not None
    src_doc.move_to(draw_a, target_hero, index=0)
    assert hero_a.find_block("Draw") is None
    assert target_hero[0] == draw_a

    # Live Python proxy identity preserved after cross-container move
    draw_a.args = ["W3DScriptedModelDraw", "TagRenamed"]
    assert target_hero.find_block("Draw", "TagRenamed") is not None

    # Move ConstructLevel from ConstructLevel to ConstructFile (appending when index=None)
    target_hero.move_to(draw_a, dst_doc)
    assert len(target_hero) == 1
    assert len(dst_doc) == 2
    assert dst_doc[1] == draw_a

    # Move StatementNode between ConstructLevels
    side_stmt = hero_a[0]
    assert isinstance(side_stmt, ini.StatementNode)
    hero_a.move_to(side_stmt, hero_b, index=0)
    assert len(hero_a) == 0
    assert hero_b[0] == side_stmt
    side_stmt.text = "Side = Dunedain"
    assert hero_b.get_all_values("Side")[0] == "Dunedain"

    # Cycle rejection: moving a ConstructLevel into itself or into a descendant raises ValueError
    nested_state = draw_a.find_block("DefaultModelConditionState")
    assert nested_state is not None
    with pytest.raises(ValueError, match="into itself or one of its descendants"):
        dst_doc.move_to(draw_a, draw_a)
    with pytest.raises(ValueError, match="into itself or one of its descendants"):
        dst_doc.move_to(draw_a, nested_state)

    # Foreign node rejection raises ValueError; non-AST node or bad destination raises TypeError
    with pytest.raises(ValueError, match="does not belong"):
        src_doc.move_to(target_hero, dst_doc)
    bad_node: Any = "not_a_node"
    with pytest.raises(TypeError, match="Expected an INI AST node"):
        src_doc.move_to(bad_node, dst_doc)
    bad_dst: Any = "not_a_container"
    with pytest.raises(
        TypeError, match="destination must be a ConstructFile or ConstructLevel"
    ):
        src_doc.move_to(hero_b, bad_dst)
    bad_remove_doc: Any = src_doc
    with pytest.raises(TypeError, match="not str/bytes/bytearray/ConstructFile"):
        src_doc.remove(bad_remove_doc)

    # Leading '=' StructuredValue query must not match ConstructClass rules, and 9+ token queries return False/empty
    g_obj = ini.DelimiterGroup.from_builtin(1)
    assert g_obj.can_nest("= Object", "Draw") is False
    assert g_obj.can_nest("T1 T2 T3 T4 T5 T6 T7 T8 T9", "Draw") is False
    assert g_obj.allowed_children("T1 T2 T3 T4 T5 T6 T7 T8 T9") == []

    # GC survival: moved proxy and pre-existing descendant proxy keep destination alive after GC
    ephemeral_src = ini.parse_ini(
        "gc_src.ini",
        strict=True,
        file_content=(
            "Object TempHero\n"
            "    Draw = W3DScriptedModelDraw TagGC\n"
            "        DefaultModelConditionState\n"
            "            Model = Temp_SKN\n"
            "        End\n"
            "    End\n"
            "End\n"
        ),
    )
    ephemeral_dst = ini.ConstructFile()
    moved_hero = ephemeral_src.find_block("Object", "TempHero")
    descendant_draw = ephemeral_src.find_block("Draw", "TagGC", recursive=True)
    assert moved_hero is not None
    assert descendant_draw is not None
    ephemeral_src.move_to(moved_hero, ephemeral_dst)
    del moved_hero
    del ephemeral_src
    del ephemeral_dst
    gc.collect()

    assert descendant_draw.delimiter == "Draw"
    assert descendant_draw.args == ["W3DScriptedModelDraw", "TagGC"]
    descendant_draw.set_value("OkToChangeModelColor", "Yes")
    assert descendant_draw.get_value("OkToChangeModelColor") == "Yes"
