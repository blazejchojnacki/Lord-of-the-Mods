"""
@file tests/python/pipeline/test_pipeline.py
@brief Integration and unit tests for the modular lotm.pipeline archive-to-AST bridge.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
from collections.abc import Buffer, Callable
from pathlib import Path
from typing import Any

import pytest

import lotm
from lotm import big, ini, pipeline, strings


def _build_sample_archive(path: Path) -> Path:
    """Create a sample BIG4 archive containing .ini, .inc, .str, and binary .dds entries."""
    payloads = {
        "data/ini/weapon.ini": (
            b"Weapon   GondorSword // header\n    Damage=50 // slash\nEND\n"
        ),
        "data/ini/includes/armor.inc": (
            b"ArmorSet\n    Conditions = NONE\n    Armor = DEFAULT 25%\nEnd\n"
        ),
        "lang/lotr.str": (b'OBJECT:GondorSword // hdr\n    "Gondor Sword"\nend\n'),
        "art/textures/sword.dds": b"DDS_RAW_BINARY_PAYLOAD",
    }
    path.write_bytes(big.pack_to_memory(payloads))
    return path


def _make_gondor_sword_mutator(
    key: str, value: str
) -> Callable[[ini.ConstructFile], None]:
    """Build a mutator updating `key` on the sample `Weapon GondorSword` block."""

    def _mutate(doc: ini.ConstructFile) -> None:
        wpn = doc.find_block("Weapon", "GondorSword")
        assert wpn is not None
        wpn.set_value(key, value)

    return _mutate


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
        "StrAstStage",
        "TransformResult",
        "transform_archive",
    }
    assert set(pipeline.__all__) == expected
    for name in expected:
        assert hasattr(pipeline, name), f"Missing pipeline export: {name}"


def test_entry_stages_matching_and_application() -> None:
    """Verify IniAstStage, StrAstStage, FormatConfigStage, and custom EntryStage protocol compliance."""

    def bump_damage(doc: ini.ConstructFile) -> None:
        wpn = doc.find_block("Weapon", "GondorSword")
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


def test_archive_editor_ast_caching_deduplication_and_full_repack(
    tmp_path: Path,
) -> None:
    """Verify ArchiveEditor caches ASTs case-insensitively and repacks full archives cleanly."""
    src_big = _build_sample_archive(tmp_path / "base.big")
    out_big = tmp_path / "repacked.big"

    with pipeline.ArchiveEditor(src_big) as editor:
        assert not editor.closed

        # Opening the same entry with different casing/slashes returns the same cached AST instance
        doc1 = editor.open_ini("data/ini/weapon.ini", strict=True)
        doc2 = editor.open_ini("DATA\\INI\\WEAPON.INI", strict=True)
        assert doc1 is doc2

        # Two sequential edits compose on the same cached AST
        editor.edit_ini(
            "data/ini/weapon.ini",
            _make_gondor_sword_mutator("Damage", "120"),
        )
        editor.edit_ini(
            "DATA\\INI\\WEAPON.INI",
            _make_gondor_sword_mutator("AttackRange", "25"),
            format_options=ini.IniFormatOptions(normalize_end_tokens=True),
        )

        # Edit .str localization AST
        str_doc1 = editor.open_str("lang/lotr.str", strict=True)
        str_doc2 = editor.open_str("LANG\\LOTR.STR", strict=True)
        assert str_doc1 is str_doc2
        editor.edit_str(
            "lang/lotr.str",
            lambda d: d.append(
                strings.StrEntry(
                    "GUI", "NewButton", items=[strings.StatementNode('"Click"')]
                )
            ),
            format_options=strings.StrFormatOptions(normalize_end_tokens=True),
        )

        # Add new raw file and delete existing .inc file
        editor.put_bytes("data/ini/new_spell.ini", b"SpecialPower SpellTest\nEnd\n")
        assert editor.remove("data/ini/includes/armor.inc") is True
        assert editor.remove("data/ini/includes/armor.inc") is False
        assert editor.remove("nonexistent/file.ini") is False

        result = editor.save(out_big)
        assert result.output_path == out_big
        assert result.output_bytes is None
        assert result.modified_entries == ["data\\ini\\weapon.ini", "lang\\lotr.str"]
        assert result.added_entries == ["data\\ini\\new_spell.ini"]
        assert result.removed_entries == ["data\\ini\\includes\\armor.inc"]

    assert editor.closed

    with big.BigArchive(out_big) as repacked:
        names = [e.name for e in repacked.get_entries()]
        assert "art\\textures\\sword.dds" in names
        assert "data\\ini\\weapon.ini" in names
        assert "data\\ini\\new_spell.ini" in names
        assert "lang\\lotr.str" in names
        assert "data\\ini\\includes\\armor.inc" not in names

        weapon_text = repacked.read_entry("data/ini/weapon.ini").decode("utf-8")
        assert "Damage=120" in weapon_text
        assert "AttackRange = 25" in weapon_text
        assert weapon_text.endswith("End\n\n")

        str_text = repacked.read_entry("lang/lotr.str").decode("utf-8")
        assert "GUI:NewButton" in str_text


def test_archive_editor_delta_patch_and_raw_override_precedence(tmp_path: Path) -> None:
    """Verify save_patch / to_patch_memory emit only modified/added entries and handle put_bytes -> open_ini."""
    src_big = _build_sample_archive(tmp_path / "base.big")
    patch_big = tmp_path / "delta_patch.big"

    with big.BigArchive(src_big) as open_arc:
        with pipeline.ArchiveEditor(open_arc) as editor:
            # Stage raw bytes first, then parse via open_ini to verify staged raw override pickup
            editor.put_bytes(
                "data/ini/staged_unit.ini", b"Object StagedHero\n    Side = Men\nEnd\n"
            )
            staged_doc = editor.open_ini("data/ini/staged_unit.ini", strict=True)
            hero = staged_doc.find_block("Object", "StagedHero")
            assert hero is not None
            hero.set_value("Side", "Dunedain")

            # Also stage raw override for .str and open_str
            editor.put_bytes("lang/extra.str", b'OBJECT:Extra\n    "Extra"\nEnd\n')
            extra_str = editor.open_str("lang/extra.str", strict=True)
            assert len(extra_str.entries) == 1

            # Modify one existing file and replace an existing binary file with raw bytes
            editor.edit_ini(
                "data/ini/weapon.ini",
                _make_gondor_sword_mutator("Damage", "85"),
            )
            editor.put_bytes("art/textures/sword.dds", b"UPDATED_DDS_BYTES")

            patch_res = editor.save_patch(patch_big)
            assert patch_res.modified_entries == [
                "art\\textures\\sword.dds",
                "data\\ini\\weapon.ini",
            ]
            assert patch_res.added_entries == [
                "data\\ini\\staged_unit.ini",
                "lang\\extra.str",
            ]

        # Borrowed BigArchive must remain open after ArchiveEditor exits
        assert not open_arc.closed

    with big.BigArchive(patch_big) as patch_arc:
        patch_names = [e.name for e in patch_arc.get_entries()]
        # Unmodified armor.inc and lotr.str must NOT be in the delta patch
        assert patch_names == [
            "art\\textures\\sword.dds",
            "data\\ini\\staged_unit.ini",
            "data\\ini\\weapon.ini",
            "lang\\extra.str",
        ]
        assert patch_arc.read_entry("art/textures/sword.dds") == b"UPDATED_DDS_BYTES"
        assert b"Side = Dunedain" in patch_arc.read_entry("data/ini/staged_unit.ini")
        assert b"Damage=85" in patch_arc.read_entry("data/ini/weapon.ini")


def test_archive_editor_format_entries_and_overlay_source(tmp_path: Path) -> None:
    """Verify ArchiveEditor with BigOverlay source, glob filtering, removed skips, and batch format_entries()."""
    arc1 = tmp_path / "01_base.big"
    arc2 = tmp_path / "02_mod.big"

    arc1.write_bytes(
        big.pack_to_memory(
            {
                "data/ini/weapon.ini": b"Weapon Sword\n    Damage=10\nEND\n",
                "data/ini/armor.ini": b"Armor Plate\n    Armor = DEFAULT 20%\nEND\n",
            }
        )
    )
    arc2.write_bytes(
        big.pack_to_memory(
            {
                "data/ini/weapon.ini": b"Weapon Sword\n    Damage=50\nEND\n",
                "lang/mod.str": b'OBJECT:Sword\n    "Mod Sword"\nend\n',
            }
        )
    )

    fmt_opts = ini.IniFormatOptions(
        normalize_end_tokens=True,
        normalize_statement_equals=True,
    )

    with big.load_overlay([arc1, arc2]) as overlay:
        with pipeline.ArchiveEditor(overlay) as editor:
            # Remove one entry and filter to *.ini so non-matching and removed entries are skipped
            assert editor.remove("data/ini/armor.ini") is True
            formatted = editor.format_entries("*.ini", options=fmt_opts)
            assert formatted == ["data\\ini\\weapon.ini"]

            # Applying a stage also skips removed entries
            applied = editor.apply_stage(
                pipeline.FormatConfigStage(options=fmt_opts),
                filter_pattern="*",
            )
            assert "data\\ini\\armor.ini" not in applied
            assert "data\\ini\\weapon.ini" in applied
            merged_bytes = editor.to_memory()

        assert not overlay.closed

    with tempfile_archive(tmp_path / "overlay_out.big", merged_bytes) as out_arc:
        weapon_txt = out_arc.read_entry("data/ini/weapon.ini").decode("utf-8")
        assert "Damage = 50" in weapon_txt
        assert weapon_txt.endswith("End\n\n")
        assert not any(e.name.endswith("armor.ini") for e in out_arc.get_entries())


def tempfile_archive(path: Path, data: bytes) -> big.BigArchive:
    """Write `data` to `path` and return an open BigArchive context manager."""
    path.write_bytes(data)
    return big.BigArchive(path)


def test_transform_archive_one_shot_and_custom_stage(tmp_path: Path) -> None:
    """Verify transform_archive() with transforms, custom EntryStage, filter/format options, and save()."""
    src_big = _build_sample_archive(tmp_path / "base.big")
    out_patch = tmp_path / "one_shot_patch.big"
    out_full = tmp_path / "full_transformed.big"
    out_filtered = tmp_path / "filtered_formatted.big"

    class BinaryMarkerStage:
        """Custom EntryStage appending a version marker to .dds payloads."""

        def matches(self, entry_name: str) -> bool:
            return entry_name.lower().endswith(".dds")

        def apply(
            self, entry_name: str, payload: Buffer, *, strict: bool = False
        ) -> bytes:
            return bytes(payload) + b"_V2"

    # In-memory transform with INI mutator + IniFormatOptions
    mem_res = pipeline.transform_archive(
        src_big,
        transforms={
            "data/ini/weapon.ini": _make_gondor_sword_mutator("Damage", "200"),
        },
        format_options=ini.IniFormatOptions(
            normalize_end_tokens=True, normalize_statement_equals=True
        ),
        strict=True,
        patch_only=True,
    )
    assert mem_res.output_bytes is not None
    assert mem_res.output_path is None
    assert mem_res.modified_entries == ["data\\ini\\weapon.ini"]

    # In-memory full archive transform (patch_only=False, output_file=None)
    full_mem_res = pipeline.transform_archive(
        src_big,
        transforms={
            "data/ini/weapon.ini": _make_gondor_sword_mutator("Damage", "210"),
        },
        strict=True,
        patch_only=False,
    )
    assert full_mem_res.output_bytes is not None
    with tempfile_archive(tmp_path / "full_mem.big", full_mem_res.output_bytes) as arc:
        assert len(arc.get_entries()) == 4
        assert b"Damage=210" in arc.read_entry("data/ini/weapon.ini")

    # In-memory transform with str_format_options alone
    str_only_res = pipeline.transform_archive(
        src_big,
        str_format_options=strings.StrFormatOptions(
            indent="  ", normalize_end_tokens=True
        ),
        strict=True,
        patch_only=True,
    )
    assert str_only_res.output_bytes is not None
    with tempfile_archive(tmp_path / "str_only.big", str_only_res.output_bytes) as arc:
        str_txt = arc.read_entry("lang/lotr.str").decode("utf-8")
        assert '  "Gondor Sword"\nEnd\n\n' in str_txt

    # Disk patch with pluggable custom EntryStage + FormatConfigStage
    disk_res = pipeline.transform_archive(
        src_big,
        output_file=out_patch,
        stages=[
            BinaryMarkerStage(),
            pipeline.FormatConfigStage(
                options=ini.IniFormatOptions(normalize_end_tokens=True)
            ),
        ],
        filter_pattern="*",
        patch_only=True,
    )
    assert disk_res.output_path == out_patch
    assert disk_res.output_bytes is None
    assert "art\\textures\\sword.dds" in disk_res.modified_entries

    with big.BigArchive(out_patch) as patch_arc:
        assert (
            patch_arc.read_entry("art/textures/sword.dds")
            == b"DDS_RAW_BINARY_PAYLOAD_V2"
        )
        assert patch_arc.read_entry("lang/lotr.str").decode("utf-8").endswith("End\n\n")

    # Full archive save (patch_only=False) with format_options across all config entries
    full_res = pipeline.transform_archive(
        src_big,
        output_file=out_full,
        format_options=ini.IniFormatOptions(normalize_end_tokens=True),
    )
    assert full_res.output_path == out_full
    assert full_res.output_bytes is None
    assert full_res.modified_entries == [
        "data\\ini\\includes\\armor.inc",
        "data\\ini\\weapon.ini",
        "lang\\lotr.str",
    ]
    with big.BigArchive(out_full) as full_arc:
        assert len(full_arc.get_entries()) == 4
        assert (
            full_arc.read_entry("data/ini/weapon.ini")
            .decode("utf-8")
            .endswith("End\n\n")
        )

    # filter_pattern alone formats matching entries
    filtered_res = pipeline.transform_archive(
        src_big,
        output_file=out_filtered,
        filter_pattern="*.ini",
        format_options=ini.IniFormatOptions(normalize_end_tokens=True),
        patch_only=True,
    )
    assert filtered_res.modified_entries == ["data\\ini\\weapon.ini"]


def test_pipeline_error_handling_and_atomic_cleanup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify error handling for missing/closed archives, invalid paths, cancellation, and failed os.replace."""
    with pytest.raises(FileNotFoundError, match="Archive not found"):
        pipeline.ArchiveEditor(tmp_path / "does_not_exist.big")

    src_big = _build_sample_archive(tmp_path / "base.big")

    closed_arc = big.BigArchive(src_big)
    closed_arc.close()
    with pytest.raises(big.BigArchiveError, match="closed archive"):
        pipeline.ArchiveEditor(closed_arc)

    editor = pipeline.ArchiveEditor(src_big)
    with pytest.raises(ValueError, match="Entry path cannot be empty"):
        editor.put_bytes("", b"data")

    # Cooperative cancellation during packing
    editor.put_bytes("added.txt", b"hello")
    with pytest.raises(big.BigArchiveError, match="cancelled"):
        editor.to_patch_memory(progress_callback=lambda _: False)

    # Invalid save destinations (existing directory, missing parent dir)
    existing_dir = tmp_path / "dir_target"
    existing_dir.mkdir()
    with pytest.raises(ValueError, match="cannot be a directory"):
        editor.save_patch(existing_dir)

    with pytest.raises(FileNotFoundError, match="does not exist"):
        editor.save(tmp_path / "missing_parent" / "out.big")

    # Atomic replace failure cleans up .lotm_tmp sibling file
    atomic_target = tmp_path / "atomic_target.big"

    def _fail_replace(src: os.PathLike[str], dst: os.PathLike[str]) -> None:
        raise OSError("Simulated atomic rename error")

    with monkeypatch.context() as m:
        m.setattr(os, "replace", _fail_replace)
        with pytest.raises(OSError, match="Simulated atomic rename error"):
            editor.save_patch(atomic_target)

    assert not atomic_target.exists()
    assert list(tmp_path.glob("*.lotm_tmp")) == []

    # Closed editor rejects context re-entry and operations
    editor.close()
    assert editor.closed
    with pytest.raises(big.BigArchiveError, match="closed ArchiveEditor"), editor:
        pass
    with pytest.raises(big.BigArchiveError, match="closed ArchiveEditor"):
        editor.open_ini("data/ini/weapon.ini")

    # Underlying archive closed mid-session raises BigArchiveError
    live_arc = big.BigArchive(src_big)
    with pipeline.ArchiveEditor(live_arc) as borrowed_editor:
        live_arc.close()
        with pytest.raises(
            big.BigArchiveError, match="Underlying archive or overlay has been closed"
        ):
            borrowed_editor.open_ini("data/ini/weapon.ini")


def test_pipeline_chained_stages_and_transforms_composition(tmp_path: Path) -> None:
    """Verify chained stages and transforms+stages compose edits without dropping earlier changes."""
    src_big = _build_sample_archive(tmp_path / "base.big")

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
        src_big,
        transforms={"data/ini/weapon.ini": set_damage_250},
        stages=[pipeline.FormatConfigStage(options=fmt_opts)],
        patch_only=True,
    )
    assert combined.output_bytes is not None
    with tempfile_archive(tmp_path / "combined.big", combined.output_bytes) as arc:
        weapon_txt = arc.read_entry("data/ini/weapon.ini").decode("utf-8")
        assert "Damage = 250 ; slash" in weapon_txt
        assert weapon_txt.endswith("End\n\n")

    # Chained EntryStages (IniAstStage -> IniAstStage -> FormatConfigStage and StrAstStage -> FormatConfigStage)
    chained = pipeline.transform_archive(
        src_big,
        stages=[
            pipeline.IniAstStage(mutator=set_damage_250, extensions=(".ini",)),
            pipeline.IniAstStage(mutator=add_attack_range, extensions=(".ini",)),
            pipeline.StrAstStage(mutator=rename_str),
            pipeline.FormatConfigStage(options=fmt_opts),
        ],
        patch_only=True,
    )
    assert chained.output_bytes is not None
    with tempfile_archive(tmp_path / "chained.big", chained.output_bytes) as arc:
        weapon_txt = arc.read_entry("data/ini/weapon.ini").decode("utf-8")
        assert "Damage = 250 ; slash" in weapon_txt
        assert "AttackRange = 30" in weapon_txt
        assert weapon_txt.endswith("End\n\n")

        str_txt = arc.read_entry("lang/lotr.str").decode("utf-8")
        assert '"Reforged Sword"' in str_txt
        assert "OBJECT:GondorSword ; hdr" in str_txt
        assert str_txt.endswith("End\n\n")

    # Direct ArchiveEditor composition over cached INI and STR ASTs (both with and without IniFormatOptions)
    with pipeline.ArchiveEditor(src_big) as editor:
        editor.edit_ini("data/ini/weapon.ini", set_damage_250)
        editor.edit_str("lang/lotr.str", rename_str)
        editor.apply_stage(pipeline.FormatConfigStage(options=fmt_opts))
        raw_no_opts = editor.to_patch_memory()

    with tempfile_archive(tmp_path / "cached_no_opts.big", raw_no_opts) as arc:
        assert "Damage = 250 ; slash" in arc.read_entry("data/ini/weapon.ini").decode(
            "utf-8"
        )
        assert '"Reforged Sword"' in arc.read_entry("lang/lotr.str").decode("utf-8")

    with pipeline.ArchiveEditor(src_big) as editor:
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

    with tempfile_archive(tmp_path / "cached_with_opts.big", raw_with_opts) as arc:
        weapon_txt = arc.read_entry("data/ini/weapon.ini").decode("utf-8")
        assert "Weapon GondorSword // header" in weapon_txt
        assert "Damage=250" in weapon_txt
        assert "AttackRange = 30" in weapon_txt

        str_txt = arc.read_entry("lang/lotr.str").decode("utf-8")
        assert "OBJECT:GondorSword ; hdr" in str_txt
        assert '"Reforged Sword"' in str_txt
        assert str_txt.endswith("End\n\n")


def test_archive_editor_stages_and_format_entries_include_added_entries(
    tmp_path: Path,
) -> None:
    """Verify format_entries() and apply_stage() process newly staged additions."""
    src_big = _build_sample_archive(tmp_path / "base.big")
    out_patch = tmp_path / "added_formatted.big"

    def set_cost_100(doc: ini.ConstructFile) -> None:
        blk = doc.find_block("Weapon", "AddedBow")
        assert blk is not None
        blk.set_value("AttackRange", "400")

    fmt_opts = ini.IniFormatOptions(
        normalize_end_tokens=True,
        normalize_statement_equals=True,
    )

    with pipeline.ArchiveEditor(src_big) as editor:
        editor.put_bytes(
            "data/ini/added_bow.ini",
            b"Weapon AddedBow\n    Damage=75\nEND\n",
        )
        editor.put_bytes(
            "lang/added.str",
            b'OBJECT:AddedBow\n    "Added Bow"\nend\n',
        )

        formatted = editor.format_entries("*/added*", strict=True, options=fmt_opts)
        assert set(formatted) == {"data\\ini\\added_bow.ini", "lang\\added.str"}

        applied = editor.apply_stage(
            pipeline.IniAstStage(mutator=set_cost_100, format_options=fmt_opts),
            filter_pattern="*added_bow.ini",
            strict=True,
        )
        assert applied == ["data\\ini\\added_bow.ini"]

        res = editor.save_patch(out_patch)
        assert res.modified_entries == []
        assert res.added_entries == ["data\\ini\\added_bow.ini", "lang\\added.str"]

    with big.BigArchive(out_patch) as patch_arc:
        bow_txt = patch_arc.read_entry("data/ini/added_bow.ini").decode("utf-8")
        assert "Damage = 75" in bow_txt
        assert "AttackRange = 400" in bow_txt
        assert bow_txt.endswith("End\n\n")

        str_txt = patch_arc.read_entry("lang/added.str").decode("utf-8")
        assert '"Added Bow"' in str_txt
        assert str_txt.endswith("End\n\n")


def test_archive_editor_interactive_session_controls_and_dirty_tracking(
    tmp_path: Path,
) -> None:
    """Verify open_ini/open_str do not count as edits, and test has_changes, staged_entries, discard, clear_staged, set_format_options, and preview_entry_bytes."""
    src_big = _build_sample_archive(tmp_path / "session.big")

    with pipeline.ArchiveEditor(src_big) as editor:
        assert not editor.has_changes
        assert editor.staged_entries == []
        assert not editor.is_staged("data/ini/weapon.ini")
        assert editor.discard("data/ini/weapon.ini") is False

        # Opening INI and STR ASTs must not mark them modified
        wpn_doc = editor.open_ini("data/ini/weapon.ini", strict=True)
        str_doc = editor.open_str("lang/lotr.str", strict=True)
        assert not editor.has_changes
        assert editor.staged_entries == []
        assert not editor.is_staged("data/ini/weapon.ini")
        assert not editor.is_staged("lang/lotr.str")

        # Previewing untouched opened entries and unopened entries returns original source bytes
        assert editor.preview_entry_bytes("data/ini/weapon.ini").startswith(
            b"Weapon   GondorSword"
        )
        assert editor.preview_entry_bytes("lang/lotr.str").endswith(b"end\n")
        assert (
            editor.preview_entry_bytes("art/textures/sword.dds")
            == b"DDS_RAW_BINARY_PAYLOAD"
        )

        # Saving a patch when entries were only opened emits zero modified entries
        empty_patch = editor.save_patch(tmp_path / "empty_patch.big")
        assert empty_patch.modified_entries == []
        assert empty_patch.added_entries == []

        # Mutating an opened STR AST marks it dirty; mutating it back clears dirty state
        str_doc.set_text("OBJECT:GondorSword", "Temporary Title")
        assert editor.has_changes
        assert editor.is_staged("lang/lotr.str")
        assert editor.staged_entries == ["lang\\lotr.str"]
        assert b"Temporary Title" in editor.preview_entry_bytes("lang/lotr.str")

        str_doc.set_text("OBJECT:GondorSword", "Gondor Sword")
        assert not editor.is_staged("lang/lotr.str")
        assert not editor.has_changes

        # Mutating an opened INI AST marks it dirty; discard() evicts cached AST and restores clean state
        wpn_blk = wpn_doc.find_block("Weapon", "GondorSword")
        assert wpn_blk is not None
        wpn_blk.set_value("Damage", "999")
        assert editor.has_changes
        assert editor.is_staged("data/ini/weapon.ini")
        assert b"Damage=999" in editor.preview_entry_bytes("data/ini/weapon.ini")
        assert editor.discard("data/ini/weapon.ini") is True
        assert not editor.is_staged("data/ini/weapon.ini")
        assert not editor.has_changes

        # Re-opening after discard yields a fresh AST with original values
        fresh_wpn_doc = editor.open_ini("data/ini/weapon.ini", strict=True)
        assert fresh_wpn_doc is not wpn_doc
        fresh_blk = fresh_wpn_doc.find_block("Weapon", "GondorSword")
        assert fresh_blk is not None
        assert fresh_blk.get_value("Damage") == "50"

        # set_format_options validates types/extensions and supports lazy opening + clearing with None
        editor.discard("data/ini/weapon.ini")
        editor.discard("lang/lotr.str")
        editor.set_format_options(
            "data/ini/weapon.ini", ini.IniFormatOptions.canonical()
        )
        editor.set_format_options("lang/lotr.str", strings.StrFormatOptions.canonical())
        assert editor.staged_entries == ["data\\ini\\weapon.ini", "lang\\lotr.str"]
        assert b"Damage = 50 ; slash" in editor.preview_entry_bytes(
            "data/ini/weapon.ini"
        )
        assert b"OBJECT:GondorSword ; hdr" in editor.preview_entry_bytes(
            "lang/lotr.str"
        )

        # Clearing format options with None returns untouched ASTs to clean state
        editor.set_format_options("data/ini/weapon.ini", None)
        editor.set_format_options("lang/lotr.str", None)
        assert not editor.has_changes

        wrong_str_opt: Any = ini.IniFormatOptions.canonical()
        wrong_ini_opt: Any = strings.StrFormatOptions.canonical()
        with pytest.raises(TypeError, match="StrFormatOptions"):
            editor.set_format_options("lang/lotr.str", wrong_str_opt)
        with pytest.raises(TypeError, match="IniFormatOptions"):
            editor.set_format_options("data/ini/weapon.ini", wrong_ini_opt)
        with pytest.raises(ValueError, match="only supported"):
            editor.set_format_options("art/textures/sword.dds", None)

        # put_bytes + remove + preview_entry_bytes + clear_staged
        editor.put_bytes("art/textures/sword.dds", b"RAW_PREVIEW")
        assert editor.has_changes
        assert editor.is_staged("art/textures/sword.dds")
        assert editor.preview_entry_bytes("art/textures/sword.dds") == b"RAW_PREVIEW"

        editor.clear_staged()
        assert editor.remove("data/ini/includes/armor.inc") is True
        assert editor.has_changes
        assert editor.is_staged("data/ini/includes/armor.inc")
        assert "data\\ini\\includes\\armor.inc" in editor.staged_entries
        with pytest.raises(big.BigArchiveError, match="marked for removal"):
            editor.preview_entry_bytes("data/ini/includes/armor.inc")

        editor.clear_staged()
        assert not editor.has_changes
        assert editor.staged_entries == []


def test_archive_editor_encoding_preservation_and_utf8_fallback_warning(
    tmp_path: Path,
) -> None:
    """Verify ArchiveEditor preserves CP1252, UTF-8-SIG, UTF-16LE, and UTF-16BE encodings and warns on UTF-8 fallback."""
    enc_big = tmp_path / "encodings.big"
    enc_big.write_bytes(
        big.pack_to_memory(
            {
                "lang/cp1252.str": b'OBJECT:Hero\n    "\x93Aragorn \x97 Strider\x94"\nEnd\n',
                "lang/utf16le.str": 'OBJECT:Elf\n    "Legolas"\nEnd\n'.encode("utf-16"),
                "lang/utf16be.str": b"\xfe\xff"
                + 'OBJECT:Dwarf\n    "Gimli"\nEnd\n'.encode("utf-16-be"),
                "data/ini/cp1252.ini": b"Weapon Sword ; \x93\xc9omer\x94\n    Damage = 40\nEnd\n",
                "art/icon.dds": b"DDS",
            }
        )
    )

    # Lazy set_encoding() on an unopened .str entry opens and marks it dirty
    with pipeline.ArchiveEditor(enc_big) as editor:
        editor.set_encoding("lang/cp1252.str", "utf-8")
        assert editor.has_changes
        assert editor.is_staged("lang/cp1252.str")
        assert "“Aragorn — Strider”".encode() in editor.preview_entry_bytes(
            "lang/cp1252.str"
        )

    out_patch = tmp_path / "encoded_patch.big"
    with pipeline.ArchiveEditor(enc_big) as editor:
        # Preserve CP1252 when editing with CP1252-compatible characters
        cp_str = editor.open_str("lang/cp1252.str", strict=True)
        assert cp_str.source_encoding == "cp1252"
        cp_str.set_text("OBJECT:Hero", "“Aragorn — King”")

        # Preserve UTF-16LE and UTF-16BE BOMs on edit and exercise quiet encoding dirty checks
        le_str = editor.open_str("lang/utf16le.str", strict=True)
        assert le_str.source_encoding == "utf-16-le"
        le_str.set_text("OBJECT:Elf", "Legolas Greenleaf")
        editor.set_format_options(
            "lang/utf16le.str", strings.StrFormatOptions.canonical()
        )
        assert editor.is_staged("lang/utf16le.str")

        be_str = editor.open_str("lang/utf16be.str", strict=True)
        assert be_str.source_encoding == "utf-16-be"
        be_str.set_text("OBJECT:Dwarf", "Gimli, Son of Glóin")
        editor.set_format_options(
            "lang/utf16be.str", strings.StrFormatOptions.canonical()
        )
        assert editor.is_staged("lang/utf16be.str")

        # Override encoding lazily on unopened INI entry and validate error on unsupported extension
        editor.set_encoding("data/ini/cp1252.ini", "utf-8-sig")
        assert editor.is_staged("data/ini/cp1252.ini")
        with pytest.raises(ValueError, match="only supported"):
            editor.set_encoding("art/icon.dds", "utf-8")

        editor.save_patch(out_patch)

    with big.BigArchive(out_patch) as patch_arc:
        cp_bytes = patch_arc.read_entry("lang/cp1252.str")
        assert b"\x93Aragorn \x97 King\x94" in cp_bytes
        assert (
            strings.parse_str("lang/cp1252.str", file_content=cp_bytes).source_encoding
            == "cp1252"
        )

        le_bytes = patch_arc.read_entry("lang/utf16le.str")
        assert le_bytes.startswith(b"\xff\xfe")
        assert (
            strings.parse_str("lang/utf16le.str", file_content=le_bytes).get_text(
                "OBJECT:Elf"
            )
            == "Legolas Greenleaf"
        )

        be_bytes = patch_arc.read_entry("lang/utf16be.str")
        assert be_bytes.startswith(b"\xfe\xff")
        assert (
            strings.parse_str("lang/utf16be.str", file_content=be_bytes).get_text(
                "OBJECT:Dwarf"
            )
            == "Gimli, Son of Glóin"
        )

        ini_sig_bytes = patch_arc.read_entry("data/ini/cp1252.ini")
        assert ini_sig_bytes.startswith(b"\xef\xbb\xbf")
        assert "“Éomer”".encode() in ini_sig_bytes

    # Inserting characters outside CP1252 emits UserWarning and falls back to UTF-8
    with pipeline.ArchiveEditor(enc_big) as editor:
        cp_str = editor.open_str("lang/cp1252.str", strict=True)
        cp_str.set_text("OBJECT:Hero", "Kraków Łódź")
        editor.set_encoding("lang/cp1252.str", "cp1252")
        editor.set_format_options(
            "lang/cp1252.str", strings.StrFormatOptions.canonical()
        )
        # Quiet dirty check must not raise or warn
        assert editor.is_staged("lang/cp1252.str")

        with pytest.warns(UserWarning, match="falling back to 'utf-8'"):
            preview = editor.preview_entry_bytes("lang/cp1252.str")
        assert "Kraków Łódź".encode() in preview

        # EntryStages also preserve source_encoding and warn on UTF-8 fallback
        stage = pipeline.StrAstStage(
            mutator=lambda d: d.set_text("OBJECT:Hero", "Kraków Łódź")
        )
        with pytest.warns(UserWarning, match="falling back to 'utf-8'"):
            staged_bytes = stage.apply(
                "lang/cp1252.str",
                b'OBJECT:Hero\n    "\x93Aragorn\x94"\nEnd\n',
                strict=True,
            )
        assert "Kraków Łódź".encode() in staged_bytes
