"""
@file tests/python/workspace/test_diagnostics.py
@brief Unit and integration tests for lotm.workspace.diagnostics.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from pathlib import Path

from lotm import big, ini, workspace
from lotm.workspace.diagnostic_types import _sage_read_order_key
from lotm.workspace.diagnostics import _extract_single_identifier
from lotm.workspace.index import _normalize_block_class


def test_construct_role_classification_and_schema_completeness() -> None:
    """Verify operational role classification covers all built-in L0 classes disjointly."""
    assert workspace.classify_construct_role("Weapon") == "referenceable"
    assert workspace.classify_construct_role("fxlist =") == "referenceable"
    assert workspace.classify_construct_role("Object") == "external_entrypoint"
    assert workspace.classify_construct_role("childobject") == "external_entrypoint"
    assert workspace.classify_construct_role("GameData") == "engine_root"
    assert workspace.classify_construct_role("UnknownCustomBlock") == "engine_root"
    assert workspace.OBJECT_TEMPLATE_CLASSES == {
        "Object",
        "ChildObject",
        "ObjectReskin",
    }

    ref_lower = {c.lower() for c in workspace.REFERENCEABLE_CONSTRUCT_CLASSES}
    ext_lower = {c.lower() for c in workspace.EXTERNAL_ENTRYPOINT_CLASSES}
    root_lower = {c.lower() for c in workspace.ENGINE_ROOT_CLASSES}

    assert ref_lower.isdisjoint(ext_lower)
    assert ref_lower.isdisjoint(root_lower)
    assert ext_lower.isdisjoint(root_lower)

    all_classified = ref_lower | ext_lower | root_lower
    for idx in range(ini.DelimiterGroup.builtin_count()):
        group = ini.DelimiterGroup.from_builtin(idx)
        for rule in group[0]:
            norm = _normalize_block_class(rule)
            assert norm.lower() in all_classified


def test_clean_workspace_has_zero_diagnostics(tmp_path: Path) -> None:
    """Verify a self-consistent workspace reports zero errors and zero issues."""
    ws_root = tmp_path / "clean_ws"
    ini_root = ws_root / "data" / "ini"
    (ini_root / "includes").mkdir(parents=True)
    (ini_root / "object").mkdir(parents=True)
    (ws_root / "lang").mkdir(parents=True)

    (ini_root / "includes" / "used.inc").write_text(
        "ArmorSet\n    Conditions = NONE\nEnd\n",
        encoding="utf-8",
    )
    (ini_root / "fxlist.ini").write_text("FXList FX_Slash\nEnd\n", encoding="utf-8")
    (ini_root / "weapon.ini").write_text(
        "Weapon GondorSword\n    Damage = 50\n    FireFX = FX_Slash\nEnd\n",
        encoding="utf-8",
    )
    (ini_root / "gamedata.ini").write_text(
        "GameData\n    MaxUnits = 100\nEnd\n",
        encoding="utf-8",
    )
    (ini_root / "object" / "hero.ini").write_text(
        '#include "includes\\used.inc"\n'
        "Object GondorHero\n"
        "    DisplayName = OBJECT:GondorHero\n"
        "    WeaponSet\n"
        "        Weapon = PRIMARY GondorSword\n"
        "    End\n"
        "End\n",
        encoding="utf-8",
    )
    (ws_root / "lang" / "lotr.str").write_text(
        'OBJECT:GondorHero\n    "Hero"\nEnd\n',
        encoding="utf-8",
    )

    report = workspace.analyze_workspace(ws_root)
    assert report.has_errors is False
    assert report.has_issues is False
    assert report.total_issues == 0
    assert report.orphan_constructs == ()
    assert report.orphan_includes == ()
    assert report.orphan_str_definitions == ()
    assert report.duplicate_constructs == ()


def test_duplicate_construct_sage_incremental_patching(tmp_path: Path) -> None:
    """Verify SAGE incremental merge-on-redeclaration semantics and default/ ordering."""
    ws_root = tmp_path / "patch_ws"
    ini_root = ws_root / "data" / "ini"
    (ini_root / "default").mkdir(parents=True)
    (ini_root / "includes").mkdir(parents=True)

    (ini_root / "default" / "object.ini").write_text(
        "Object DefaultUnit\n    Side = Neutral\n    VisionRange = 100\nEnd\n",
        encoding="utf-8",
    )
    (ini_root / "a.ini").write_text(
        "; Top-level comment\n"
        "GameData\n"
        "    MaxUnits = 50\n"
        "End\n"
        "Object Something\n"
        "    Side = inert\n"
        "    Property1 = yes\n"
        "    = orphan_base_stmt\n"
        "    ; inner base comment\n"
        "End\n"
        "Object DefaultUnit\n"
        "    Side = Men\n"
        "    BuildCost = 300\n"
        "End\n"
        "Object SharedTemplate\n"
        "    Side = Men\n"
        "End\n"
        "Object GondorSword\n"
        "    Side = Men\n"
        "End\n"
        "Weapon GondorSword\n"
        "    Damage = 50\n"
        "End\n",
        encoding="utf-8",
    )
    (ini_root / "z.ini").write_text(
        "Object Something\n"
        "    Side = good\n"
        "    Property2 = 42\n"
        "    = orphan_patch_stmt\n"
        "    ; inner patch comment\n"
        "    ReplaceModule ModuleTag_Body\n"
        "        Body = ActiveBody ModuleTag_NewBody\n"
        "            MaxHealth = 500\n"
        "        End\n"
        "    End\n"
        "End\n"
        "ChildObject DerivedSomething Something\n"
        "    BuildCost = 100\n"
        "End\n"
        "ChildObject DerivedSomething Something\n"
        "    BuildCost = 200\n"
        "End\n"
        "ChildObject SharedTemplate DefaultUnit\n"
        "    Side = Elves\n"
        "End\n"
        "Object Something\n"
        "    Side = evil\n"
        "End\n",
        encoding="utf-8",
    )
    (ini_root / "includes" / "snippet.inc").write_text(
        "Draw = W3DScriptedModelDraw ModuleTag_01\n    ExtraPublicBone = BONE01\nEnd\n",
        encoding="utf-8",
    )

    report = workspace.analyze_workspace(ws_root)
    by_key = {(d.namespace, d.name): d for d in report.duplicate_constructs}

    assert set(by_key.keys()) == {
        ("Object", "DefaultUnit"),
        ("Object", "DerivedSomething"),
        ("Object", "SharedTemplate"),
        ("Object", "Something"),
    }

    # default/object.ini must precede a.ini in SAGE read order
    default_dup = by_key[("Object", "DefaultUnit")]
    assert [d.source_entry.path for d in default_dup.declarations] == [
        "data/ini/default/object.ini",
        "data/ini/a.ini",
    ]
    assert default_dup.same_file is False
    assert default_dup.cross_file is True
    assert default_dup.effective_properties == (
        ("Side", "Men"),
        ("VisionRange", "100"),
        ("BuildCost", "300"),
    )
    assert len(default_dup.overridden_properties) == 1
    ov = default_dup.overridden_properties[0]
    assert ov.key == "Side"
    assert ov.previous_value == "Neutral"
    assert ov.previous_source.path == "data/ini/default/object.ini"
    assert ov.new_value == "Men"
    assert ov.new_source.path == "data/ini/a.ini"
    assert len(default_dup.added_properties) == 1
    assert default_dup.added_properties[0].key == "BuildCost"
    assert default_dup.added_properties[0].value == "300"

    # Multi-file + same-file patching on Object Something preserves Property1 from a.ini
    something_dup = by_key[("Object", "Something")]
    assert something_dup.same_file is True
    assert something_dup.cross_file is True
    assert [d.source_entry.path for d in something_dup.declarations] == [
        "data/ini/a.ini",
        "data/ini/z.ini",
        "data/ini/z.ini",
    ]
    assert something_dup.effective_properties == (
        ("Side", "evil"),
        ("Property1", "yes"),
        ("Property2", "42"),
    )
    assert [
        (o.key, o.previous_value, o.new_value)
        for o in something_dup.overridden_properties
    ] == [
        ("Side", "inert", "good"),
        ("Side", "good", "evil"),
    ]
    assert [(a.key, a.value) for a in something_dup.added_properties] == [
        ("Property2", "42"),
    ]
    assert len(something_dup.patched_child_blocks) == 1
    assert something_dup.patched_child_blocks[0].label == "ReplaceModule ModuleTag_Body"
    assert something_dup.patched_child_blocks[0].source_entry.path == "data/ini/z.ini"

    # Same-file only duplicate on ChildObject DerivedSomething
    derived_dup = by_key[("Object", "DerivedSomething")]
    assert derived_dup.same_file is True
    assert derived_dup.cross_file is False
    assert derived_dup.effective_properties == (("BuildCost", "200"),)

    # Object and ChildObject share the Object template namespace
    shared_dup = by_key[("Object", "SharedTemplate")]
    assert [d.delimiter for d in shared_dup.declarations] == [
        "Object",
        "ChildObject",
    ]
    assert shared_dup.effective_properties == (("Side", "Elves"),)


def test_orphans_missing_references_and_duplicate_defines_str(tmp_path: Path) -> None:
    """Verify orphan, missing-reference, and last-wins duplicate #define/.str diagnostics."""
    ws_root = tmp_path / "diag_ws"
    ini_root = ws_root / "data" / "ini"
    (ini_root / "default").mkdir(parents=True)
    (ini_root / "includes").mkdir(parents=True)
    (ws_root / "lang").mkdir(parents=True)

    (ini_root / "default" / "defs.ini").write_text(
        "#define DUP_VAL 10\n#define FX_MACRO FX_Defined\n#define PARENT_MACRO ValidHero\n",
        encoding="utf-8",
    )
    (ini_root / "includes" / "used.inc").write_text(
        "#define WEP_REF MacroWeapon\n#define BARE_DEF\n#define\n",
        encoding="utf-8",
    )
    (ini_root / "includes" / "orphan.inc").write_text(
        "ArmorSet\n    Conditions = NONE\nEnd\n",
        encoding="utf-8",
    )
    (ini_root / "commandset.ini").write_text(
        "CommandSet ValidCommandSet\nEnd\n",
        encoding="utf-8",
    )
    (ini_root / "fxlist.ini").write_text(
        "FXList FX_Defined\nEnd\nFXList FX_Orphan\nEnd\n",
        encoding="utf-8",
    )
    (ini_root / "weapon.ini").write_text(
        "Weapon MacroWeapon\n"
        "    FireFX = FX_Missing\n"
        "End\n"
        "Weapon ScriptOnlyWeapon\n"
        "    FireFX = NONE\n"
        "End\n"
        "Weapon UnusedWeapon\n"
        "    FireFX = FX_MACRO\n"
        "    CustomFX = FX_CustomMissing\n"
        "End\n",
        encoding="utf-8",
    )
    (ini_root / "a.ini").write_text(
        '#include "includes\\used.inc"\n'
        '#include "includes\\missing.inc"\n'
        "#define DUP_VAL 20\n"
        "#define SAME_VAL 5\n"
        "#define SAME_VAL 5\n"
        "Object ValidHero\n"
        "    CommandSet = ValidCommandSet\n"
        "    DisplayName = OBJECT:UsedKey\n"
        "    Description = OBJECT:MissingKey\n"
        "    FireFX = PRIMARY FX_MultiToken\n"
        "    = bare_equals_stmt\n"
        "    BareProp\n"
        "    Draw = W3DScriptedModelDraw ModuleTag_Draw\n"
        "        AnimationState = IDLE\n"
        "            BeginScript\n"
        "                ; comment only line\n"
        '                Equip("ScriptOnlyWeapon")\n'
        '                Show("GUI:ScriptStr")\n'
        "            EndScript\n"
        "        End\n"
        "    End\n"
        "End\n"
        "ObjectReskin ValidReskin ValidHero\n"
        "End\n"
        "ChildObject MacroParentChild PARENT_MACRO\n"
        "End\n"
        "ChildObject BareChild\n"
        "End\n"
        "ChildObject BrokenChild MissingParent\n"
        "End\n",
        encoding="utf-8",
    )
    (ws_root / "lang" / "a.str").write_text(
        'OBJECT:UsedKey\n    "Used"\nEnd\n'
        'OBJECT:UnusedKey\n    "Unused"\nEnd\n'
        'GUI:ScriptStr\n    "Script String"\nEnd\n'
        'OBJECT:DupChanged\n    "Old"\nEnd\n'
        'OBJECT:DupSame\n    "Same"\nEnd\n'
        'OBJECT:DupSame\n    "Same"\nEnd\n',
        encoding="utf-8",
    )
    (ws_root / "lang" / "b.str").write_text(
        'OBJECT:DupChanged\n    "New"\nEnd\n',
        encoding="utf-8",
    )

    idx = workspace.index_workspace(ws_root)
    report = workspace.analyze_workspace(idx)
    assert report == workspace.analyze_workspace(ws_root)
    assert report.has_errors is True
    assert report.has_issues is True
    assert report.total_issues > 0

    # Unresolved and orphan .inc files
    assert [r.clean_path for r in report.unresolved_includes] == [
        "includes/missing.inc"
    ]
    assert [e.path for e in report.orphan_includes] == ["data/ini/includes/orphan.inc"]

    # Default orphan constructs flag referenceable classes only (not Object/ChildObject)
    assert {(d.delimiter, d.args[0]) for d in report.orphan_constructs} == {
        ("FXList", "FX_Orphan"),
        ("Weapon", "UnusedWeapon"),
    }

    # Opt-in orphan construct classes + exclusions + include_scripts=False
    custom_orphans = workspace.analyze_workspace(
        idx,
        orphan_construct_classes=("Object", "Weapon"),
        exclude_construct_classes=("UnusedNonExistent",),
        include_scripts=False,
    )
    assert {(d.delimiter, d.args[0]) for d in custom_orphans.orphan_constructs} == {
        ("Weapon", "ScriptOnlyWeapon"),
        ("Weapon", "UnusedWeapon"),
    }
    assert {d.key for d in custom_orphans.orphan_str_definitions} >= {
        "GUI:ScriptStr",
        "OBJECT:UnusedKey",
    }

    # Missing construct references (FireFX + ChildObject parent)
    assert {
        (m.expected_class, m.target_name, m.context, m.property_key)
        for m in report.missing_construct_references
    } == {
        ("FXList", "FX_Missing", "statement", "FireFX"),
        ("Object", "MissingParent", "block_header", None),
    }

    # Custom reference_properties table
    custom_ref_report = workspace.analyze_workspace(
        idx,
        reference_properties={"CustomFX": "FXList", "   ": "Weapon"},
    )
    assert {
        (m.expected_class, m.target_name, m.property_key)
        for m in custom_ref_report.missing_construct_references
    } == {
        ("FXList", "FX_CustomMissing", "CustomFX"),
        ("Object", "MissingParent", None),
    }

    # Missing & orphan .str references
    assert [r.key for r in report.missing_str_references] == ["OBJECT:MissingKey"]
    assert {d.key for d in report.orphan_str_definitions} == {
        "OBJECT:UnusedKey",
        "OBJECT:DupChanged",
        "OBJECT:DupSame",
    }

    # Duplicate #defines (default/ read order and value_changed flag)
    dup_defs = {d.name: d for d in report.duplicate_defines}
    assert set(dup_defs.keys()) == {"DUP_VAL", "SAME_VAL"}
    assert dup_defs["DUP_VAL"].effective_value == "20"
    assert dup_defs["DUP_VAL"].value_changed is True
    assert dup_defs["DUP_VAL"].cross_file is True
    assert dup_defs["DUP_VAL"].same_file is False
    assert [d.source_entry.path for d in dup_defs["DUP_VAL"].definitions] == [
        "data/ini/default/defs.ini",
        "data/ini/a.ini",
    ]
    assert dup_defs["SAME_VAL"].effective_value == "5"
    assert dup_defs["SAME_VAL"].value_changed is False
    assert dup_defs["SAME_VAL"].same_file is True
    assert dup_defs["SAME_VAL"].cross_file is False

    # Duplicate .str keys (last-wins text and text_changed flag)
    dup_strs = {d.key: d for d in report.duplicate_str_definitions}
    assert set(dup_strs.keys()) == {"OBJECT:DupChanged", "OBJECT:DupSame"}
    assert dup_strs["OBJECT:DupChanged"].effective_text == "New"
    assert dup_strs["OBJECT:DupChanged"].text_changed is True
    assert dup_strs["OBJECT:DupChanged"].cross_file is True
    assert dup_strs["OBJECT:DupChanged"].same_file is False
    assert dup_strs["OBJECT:DupSame"].effective_text == "Same"
    assert dup_strs["OBJECT:DupSame"].text_changed is False
    assert dup_strs["OBJECT:DupSame"].same_file is True
    assert dup_strs["OBJECT:DupSame"].cross_file is False


def test_overlay_shadowing_diagnostics(tmp_path: Path) -> None:
    """Verify analyze_workspace reports BigOverlay shadowed entries accurately."""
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

    report = workspace.analyze_workspace([base_big, mod_big])
    assert report.has_errors is False
    assert report.has_issues is True
    assert report.total_issues == 2
    assert {
        (s.entry.key, s.winning_archive, s.override_count)
        for s in report.shadowed_entries
    } == {
        ("data/ini/weapon.ini", mod_big, 1),
        ("lang/lotr.str", mod_big, 1),
    }


def test_diagnostics_internal_helpers() -> None:
    """Verify edge cases of internal identifier extraction and read-order helpers."""
    assert _extract_single_identifier("") is None
    assert _extract_single_identifier("123Bad") is None
    assert _extract_single_identifier("Two Words") is None
    assert _extract_single_identifier("Bad-Dash") is None
    assert _extract_single_identifier("  Valid_Ident1  ") == "Valid_Ident1"
    assert _sage_read_order_key("default/base.ini") == (0, "default/base.ini")
    assert _sage_read_order_key("data/ini/default/base.ini") == (
        0,
        "data/ini/default/base.ini",
    )
    assert _sage_read_order_key("data/ini/a.ini") == (1, "data/ini/a.ini")


def test_analyze_workspace_filter_pattern_scopes_orphans_and_shadows(
    tmp_path: Path,
) -> None:
    """Verify filter_pattern scopes orphan_includes and shadowed_entries without breaking #include resolution."""
    ws_root = tmp_path / "scoped_ws"
    ini_root = ws_root / "data" / "ini"
    (ini_root / "includes").mkdir(parents=True)
    (ini_root / "object").mkdir(parents=True)

    (ini_root / "includes" / "used.inc").write_text(
        "ArmorSet\n    Conditions = NONE\nEnd\n",
        encoding="utf-8",
    )
    (ini_root / "includes" / "outside_orphan.inc").write_text(
        "ArmorSet\n    Conditions = NONE\nEnd\n",
        encoding="utf-8",
    )
    (ini_root / "object" / "inside_orphan.inc").write_text(
        "ArmorSet\n    Conditions = NONE\nEnd\n",
        encoding="utf-8",
    )
    (ini_root / "object" / "hero.ini").write_text(
        '#include "includes\\used.inc"\nObject ScopedHero\n    Side = Men\nEnd\n',
        encoding="utf-8",
    )

    idx = workspace.index_workspace(ws_root, filter_pattern="data/ini/object/*")
    assert len(idx.entries) == 4
    assert [e.path for e in idx.scoped_entries] == [
        "data/ini/object/hero.ini",
        "data/ini/object/inside_orphan.inc",
    ]

    report = workspace.analyze_workspace(idx)
    assert report.unresolved_includes == ()
    assert report.orphan_includes == ()

    forced_orphans = workspace.analyze_workspace(idx, report_orphans=True)
    assert [e.path for e in forced_orphans.orphan_includes] == [
        "data/ini/object/inside_orphan.inc"
    ]

    base_big = tmp_path / "01_base.big"
    mod_big = tmp_path / "02_mod.big"
    base_big.write_bytes(
        big.pack_to_memory(
            {
                "data/ini/weapon.ini": b"Weapon Sword\n    Damage = 10\nEnd\n",
                "lang/lotr.str": b'OBJECT:Sword\n    "Base Sword"\nEnd\n',
            }
        )
    )
    mod_big.write_bytes(
        big.pack_to_memory(
            {
                "data/ini/weapon.ini": b"Weapon Sword\n    Damage = 50\nEnd\n",
                "lang/lotr.str": b'OBJECT:Sword\n    "Mod Sword"\nEnd\n',
            }
        )
    )

    ov_report = workspace.analyze_workspace(
        [base_big, mod_big],
        filter_pattern="data/ini/*",
    )
    assert [s.entry.key for s in ov_report.shadowed_entries] == ["data/ini/weapon.ini"]
