"""
@file tests/python/pipeline/test_stages.py
@brief Unit and composition tests for lotm.pipeline public exports and EntryStage implementations.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import lotm
from lotm import big, ini, pipeline, strings


def test_pipeline_public_exports() -> None:
    """Verify top-level lotm.pipeline import and __all__ symbol exports."""
    assert hasattr(lotm, "pipeline")
    assert "pipeline" in lotm.__all__

    expected = {
        "ArchiveEditor",
        "ArchiveHandle",
        "ArchiveInput",
        "EntryStage",
        "FormatConfigStage",
        "IniAstStage",
        "LuaAstStage",
        "LuaFormatStage",
        "LuaValidateStage",
        "MapStage",
        "StrAstStage",
        "TransformResult",
        "open_ini_from_big",
        "open_lua_from_big",
        "open_map_from_big",
        "open_str_from_big",
        "transform_archive",
    }
    assert set(pipeline.__all__) == expected
    for name in expected:
        assert hasattr(pipeline, name), f"Missing pipeline export: {name}"


def test_entry_stages_matching_and_application() -> None:
    """Verify IniAstStage, StrAstStage, FormatConfigStage, and custom EntryStage protocol compliance."""

    def bump_damage(doc: ini.ConstructFile) -> None:
        wpn = doc.find_block("Weapon", "*Sword")
        assert wpn is not None
        wpn.set_value("Damage", "99")

    ini_stage = pipeline.IniAstStage(
        mutator=bump_damage,
        format_options=ini.IniFormatOptions(normalize_end_tokens=True),
    )
    assert isinstance(ini_stage, pipeline.EntryStage)
    assert ini_stage.matches("DATA\\INI\\WEAPON.INI")
    assert ini_stage.matches("data/ini/macros.inc")
    assert not ini_stage.matches("lang/lotr.str")

    out_ini = ini_stage.apply(
        "data/ini/weapon.ini",
        b"Weapon GondorSword\n    Damage = 50\nEND\n",
        strict=True,
    )
    assert b"Damage = 99" in out_ini
    assert out_ini.endswith(b"End\n\n")

    # Verify Track 5A AST remove() and move_to() mutations inside IniAstStage
    def reorganize_blocks(doc: ini.ConstructFile) -> None:
        first = doc.find_block("Weapon", "First*")
        second = doc.find_block("Weapon", "Second*")
        assert first is not None and second is not None
        dmg = first[0]
        assert isinstance(dmg, ini.StatementNode)
        first.move_to(dmg, second, index=0)
        assert doc.remove(first) is True

    reorg_stage = pipeline.IniAstStage(mutator=reorganize_blocks)
    reorg_out = reorg_stage.apply(
        "data/ini/weapons.ini",
        b"Weapon FirstSword\n    Damage = 10\nEnd\nWeapon SecondSword\n    AttackRange = 20\nEnd\n",
        strict=True,
    )
    assert b"FirstSword" not in reorg_out
    assert (
        b"Weapon SecondSword\n    Damage = 10\n    AttackRange = 20\nEnd\n" in reorg_out
    )

    def update_str_entry(doc: strings.StrDocument) -> None:
        first = doc[0]
        assert isinstance(first, strings.StrEntry)
        first[0] = strings.StatementNode('"Forged Gondor Sword"')

    str_stage = pipeline.StrAstStage(
        mutator=update_str_entry,
        format_options=strings.StrFormatOptions(normalize_end_tokens=True),
    )
    assert isinstance(str_stage, pipeline.EntryStage)
    assert str_stage.matches("LANG\\LOTR.STR")
    assert not str_stage.matches("data/ini/weapon.ini")

    out_str = str_stage.apply(
        "lang/lotr.str", b'OBJECT:GondorSword\n    "Old"\nend\n', strict=True
    )
    assert b'"Forged Gondor Sword"' in out_str
    assert out_str.endswith(b"End\n\n")

    fmt_stage = pipeline.FormatConfigStage(
        options=ini.IniFormatOptions(
            normalize_end_tokens=True,
            normalize_header_spacing=True,
            normalize_statement_equals=True,
            normalize_comments=True,
        )
    )
    assert isinstance(fmt_stage, pipeline.EntryStage)
    assert fmt_stage.matches("weapon.ini")
    assert fmt_stage.matches("macros.inc")
    assert fmt_stage.matches("lotr.str")
    assert not fmt_stage.matches("hero.dds")

    formatted_ini = fmt_stage.apply(
        "weapon.ini", b"Weapon   Sword // hdr\n  Damage=10 // cmt\nEND\n", strict=True
    )
    assert b"Weapon Sword ; hdr\n" in formatted_ini
    assert b"    Damage = 10 ; cmt\n" in formatted_ini
    assert formatted_ini.endswith(b"End\n\n")

    formatted_str = fmt_stage.apply(
        "lotr.str", b'OBJECT:Sword // hdr\n  "Sword"\nend\n', strict=True
    )
    assert b"OBJECT:Sword ; hdr\n" in formatted_str
    assert formatted_str.endswith(b"End\n\n")

    # Explicit str_options override and default-options fallback on FormatConfigStage
    explicit_str_stage = pipeline.FormatConfigStage(
        str_options=strings.StrFormatOptions(indent="  ", normalize_end_tokens=True)
    )
    explicit_out = explicit_str_stage.apply(
        "lotr.str", b'OBJECT:Sword\n"Sword"\nEND\n', strict=True
    )
    assert explicit_out == b'OBJECT:Sword\n  "Sword"\nEnd\n\n'

    default_fmt_stage = pipeline.FormatConfigStage()
    default_out = default_fmt_stage.apply(
        "lotr.str", b'OBJECT:Sword\n"Sword"\nend\n', strict=True
    )
    assert default_out == b'OBJECT:Sword\n    "Sword"\nend\n\n'


def test_pipeline_chained_stages_and_transforms_composition(
    sample_archive: Path,
    open_temp_archive: Callable[[str, bytes], big.BigArchive],
) -> None:
    """Verify chained stages and transforms+stages compose edits without dropping earlier changes."""

    def set_damage_250(doc: ini.ConstructFile) -> None:
        wpn = doc.find_block("Weapon", "GondorSword")
        assert wpn is not None
        wpn.set_value("Damage", "250")

    def add_attack_range(doc: ini.ConstructFile) -> None:
        wpn = doc.find_block("Weapon", "GondorSword")
        assert wpn is not None
        wpn.set_value("AttackRange", "30")

    def rename_str(doc: strings.StrDocument) -> None:
        first = doc[0]
        assert isinstance(first, strings.StrEntry)
        first[0] = strings.StatementNode('"Reforged Sword"')

    fmt_opts = ini.IniFormatOptions(
        normalize_end_tokens=True,
        normalize_statement_equals=True,
        normalize_comments=True,
    )

    # transforms + stages must preserve the transform edit before running FormatConfigStage
    combined = pipeline.transform_archive(
        sample_archive,
        transforms={"data/ini/weapon.ini": set_damage_250},
        stages=[pipeline.FormatConfigStage(options=fmt_opts)],
        patch_only=True,
    )
    assert combined.output_bytes is not None
    with open_temp_archive("combined.big", combined.output_bytes) as arc:
        weapon_txt = arc.read_entry("data/ini/weapon.ini").decode("utf-8")
        assert "Damage = 250 ; slash" in weapon_txt
        assert weapon_txt.endswith("End\n\n")

    # Chained EntryStages (IniAstStage -> IniAstStage -> FormatConfigStage and StrAstStage -> FormatConfigStage)
    chained = pipeline.transform_archive(
        sample_archive,
        stages=[
            pipeline.IniAstStage(mutator=set_damage_250, extensions=(".ini",)),
            pipeline.IniAstStage(mutator=add_attack_range, extensions=(".ini",)),
            pipeline.StrAstStage(mutator=rename_str),
            pipeline.FormatConfigStage(options=fmt_opts),
        ],
        patch_only=True,
    )
    assert chained.output_bytes is not None
    with open_temp_archive("chained.big", chained.output_bytes) as arc:
        weapon_txt = arc.read_entry("data/ini/weapon.ini").decode("utf-8")
        assert "Damage = 250 ; slash" in weapon_txt
        assert "AttackRange = 30" in weapon_txt
        assert weapon_txt.endswith("End\n\n")

        str_txt = arc.read_entry("lang/lotr.str").decode("utf-8")
        assert '"Reforged Sword"' in str_txt
        assert "OBJECT:GondorSword ; hdr" in str_txt
        assert str_txt.endswith("End\n\n")

    # Direct ArchiveEditor composition over cached INI and STR ASTs (both with and without IniFormatOptions)
    with pipeline.ArchiveEditor(sample_archive) as editor:
        editor.edit_ini("data/ini/weapon.ini", set_damage_250)
        editor.edit_str("lang/lotr.str", rename_str)
        editor.apply_stage(pipeline.FormatConfigStage(options=fmt_opts))
        raw_no_opts = editor.to_patch_memory()

    with open_temp_archive("cached_no_opts.big", raw_no_opts) as arc:
        assert "Damage = 250 ; slash" in arc.read_entry("data/ini/weapon.ini").decode(
            "utf-8"
        )
        assert '"Reforged Sword"' in arc.read_entry("lang/lotr.str").decode("utf-8")

    with pipeline.ArchiveEditor(sample_archive) as editor:
        editor.edit_ini(
            "data/ini/weapon.ini",
            set_damage_250,
            format_options=ini.IniFormatOptions(normalize_header_spacing=True),
        )
        editor.edit_str(
            "lang/lotr.str",
            rename_str,
            format_options=strings.StrFormatOptions(normalize_comments=True),
        )
        editor.apply_stage(
            pipeline.IniAstStage(mutator=add_attack_range), filter_pattern="*.ini"
        )
        editor.apply_stage(
            pipeline.FormatConfigStage(
                str_options=strings.StrFormatOptions(normalize_end_tokens=True)
            ),
            filter_pattern="*.str",
        )
        raw_with_opts = editor.to_patch_memory()

    with open_temp_archive("cached_with_opts.big", raw_with_opts) as arc:
        weapon_txt = arc.read_entry("data/ini/weapon.ini").decode("utf-8")
        assert "Weapon GondorSword // header" in weapon_txt
        assert "Damage=250" in weapon_txt
        assert "AttackRange = 30" in weapon_txt

        str_txt = arc.read_entry("lang/lotr.str").decode("utf-8")
        assert "OBJECT:GondorSword ; hdr" in str_txt
        assert '"Reforged Sword"' in str_txt
        assert str_txt.endswith("End\n\n")
