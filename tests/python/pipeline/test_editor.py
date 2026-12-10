"""
@file tests/python/pipeline/test_editor.py
@brief Core ArchiveEditor repacking, delta patching, overlay, and error-handling tests for lotm.pipeline.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

import pytest

from lotm import big, ini, pipeline, strings


def test_archive_editor_ast_caching_deduplication_and_full_repack(
    tmp_path: Path,
    sample_archive: Path,
    make_gondor_sword_mutator: Callable[
        [str, str], Callable[[ini.ConstructFile], None]
    ],
) -> None:
    """Verify ArchiveEditor caches ASTs case-insensitively and repacks full archives cleanly."""
    out_big = tmp_path / "repacked.big"

    with pipeline.ArchiveEditor(sample_archive) as editor:
        assert not editor.closed

        # Opening the same entry with different casing/slashes returns the same cached AST instance
        doc1 = editor.open_ini("data/ini/weapon.ini", strict=True)
        doc2 = editor.open_ini("DATA\\INI\\WEAPON.INI", strict=True)
        assert doc1 is doc2

        # Two sequential edits compose on the same cached AST
        editor.edit_ini(
            "data/ini/weapon.ini",
            make_gondor_sword_mutator("Damage", "120"),
        )
        editor.edit_ini(
            "DATA\\INI\\WEAPON.INI",
            make_gondor_sword_mutator("AttackRange", "25"),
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


def test_archive_editor_delta_patch_and_raw_override_precedence(
    tmp_path: Path,
    sample_archive: Path,
    make_gondor_sword_mutator: Callable[
        [str, str], Callable[[ini.ConstructFile], None]
    ],
) -> None:
    """Verify save_patch / to_patch_memory emit only modified/added entries and handle put_bytes -> open_ini."""
    patch_big = tmp_path / "delta_patch.big"

    with big.BigArchive(sample_archive) as open_arc:
        with pipeline.ArchiveEditor(open_arc) as editor:
            # Stage raw bytes first, then parse via open_ini to verify staged raw override pickup
            editor.put_bytes(
                "data/ini/staged_unit.ini", b"Object StagedHero\n    Side = Men\nEnd\n"
            )
            staged_doc = editor.open_ini("data/ini/staged_unit.ini", strict=True)
            hero = staged_doc.find_block("Object", "Staged*")
            assert hero is not None
            assert hero.delimiter == "Object"
            assert hero.args == ["StagedHero"]
            hero.set_value("Side", "Dunedain")

            # Also stage raw override for .str and open_str
            editor.put_bytes("lang/extra.str", b'OBJECT:Extra\n    "Extra"\nEnd\n')
            extra_str = editor.open_str("lang/extra.str", strict=True)
            assert len(extra_str.entries) == 1

            # Modify one existing file and replace an existing binary file with raw bytes
            editor.edit_ini(
                "data/ini/weapon.ini",
                make_gondor_sword_mutator("Damage", "85"),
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


def test_archive_editor_format_entries_and_overlay_source(
    tmp_path: Path,
    open_temp_archive: Callable[[str, bytes], big.BigArchive],
) -> None:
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
                "art/untouched.dds": b"UNTOUCHED_DDS",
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
            overlay_saved = tmp_path / "overlay_saved.big"
            editor.put_bytes("data/ini/added.ini", b"Weapon Added\nEnd\n")
            save_res = editor.save(overlay_saved)
            assert save_res.output_path == overlay_saved
            assert "data\\ini\\added.ini" in save_res.added_entries
            assert "data\\ini\\armor.ini" in save_res.removed_entries

            # Self-overwrite against ANY mounted overlay archive (even overridden/removed arc1) must be rejected
            with pytest.raises(ValueError, match="cannot overwrite an input archive"):
                editor.save(arc1)
            with pytest.raises(ValueError, match="cannot overwrite an input archive"):
                editor.save(arc2)
            with pytest.raises(ValueError, match="cannot overwrite an input archive"):
                editor.save_patch(arc1)

        assert not overlay.closed

    with open_temp_archive("overlay_out.big", merged_bytes) as out_arc:
        weapon_txt = out_arc.read_entry("data/ini/weapon.ini").decode("utf-8")
        assert "Damage = 50" in weapon_txt
        assert weapon_txt.endswith("End\n\n")
        assert not any(e.name.endswith("armor.ini") for e in out_arc.get_entries())

    with big.BigArchive(overlay_saved) as saved_arc:
        saved_names = [e.name for e in saved_arc.get_entries()]
        assert saved_names == [
            "art\\untouched.dds",
            "data\\ini\\added.ini",
            "data\\ini\\weapon.ini",
            "lang\\mod.str",
        ]
        assert saved_arc.read_entry("art/untouched.dds") == b"UNTOUCHED_DDS"
        assert b"Damage = 50" in saved_arc.read_entry("data/ini/weapon.ini")
        assert b'"Mod Sword"' in saved_arc.read_entry("lang/mod.str")


def test_archive_editor_stages_and_format_entries_include_added_entries(
    tmp_path: Path,
    sample_archive: Path,
) -> None:
    """Verify format_entries() and apply_stage() process newly staged additions."""
    out_patch = tmp_path / "added_formatted.big"

    def set_cost_100(doc: ini.ConstructFile) -> None:
        blk = doc.find_block("Weapon", "AddedBow")
        assert blk is not None
        blk.set_value("AttackRange", "400")

    fmt_opts = ini.IniFormatOptions(
        normalize_end_tokens=True,
        normalize_statement_equals=True,
    )

    with pipeline.ArchiveEditor(sample_archive) as editor:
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


def test_pipeline_error_handling_and_atomic_cleanup(
    tmp_path: Path,
    sample_archive: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify error handling for missing/closed archives, invalid paths, cancellation, and failed os.replace."""
    with pytest.raises(FileNotFoundError, match="Archive not found"):
        pipeline.ArchiveEditor(tmp_path / "does_not_exist.big")

    closed_arc = big.BigArchive(sample_archive)
    closed_arc.close()
    with pytest.raises(big.BigArchiveError, match="closed archive"):
        pipeline.ArchiveEditor(closed_arc)

    editor = pipeline.ArchiveEditor(sample_archive)
    with pytest.raises(ValueError, match="Entry path cannot be empty"):
        editor.put_bytes("", b"data")

    # Cooperative cancellation during packing
    editor.put_bytes("added.txt", b"hello")
    with pytest.raises(big.BigCancelledError, match="cancelled"):
        editor.to_patch_memory(progress_callback=lambda _: False)

    # Invalid save destinations (existing directory, missing parent dir, self-overwrite)
    existing_dir = tmp_path / "dir_target"
    existing_dir.mkdir()
    with pytest.raises(ValueError, match="cannot be a directory"):
        editor.save_patch(existing_dir)
    with pytest.raises(ValueError, match="cannot be a directory"):
        editor.save(existing_dir)

    with pytest.raises(FileNotFoundError, match="does not exist"):
        editor.save(tmp_path / "missing_parent" / "out.big")
    with pytest.raises(FileNotFoundError, match="does not exist"):
        editor.save_patch(tmp_path / "missing_parent" / "patch.big")

    with pytest.raises(ValueError, match="cannot overwrite an input archive"):
        editor.save(sample_archive)
    with pytest.raises(ValueError, match="cannot overwrite an input archive"):
        editor.save_patch(sample_archive)

    # Even when every base entry is removed/overridden (0 archive slices), self-overwrite is still blocked
    all_edited_arc = tmp_path / "all_edited.big"
    all_edited_arc.write_bytes(big.pack_to_memory({"only.txt": b"v1"}))
    with pipeline.ArchiveEditor(all_edited_arc) as all_ed:
        all_ed.put_bytes("only.txt", b"v2")
        with pytest.raises(ValueError, match="cannot overwrite an input archive"):
            all_ed.save(all_edited_arc)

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
    live_arc = big.BigArchive(sample_archive)
    with pipeline.ArchiveEditor(live_arc) as borrowed_editor:
        live_arc.close()
        with pytest.raises(
            big.BigArchiveError, match="Underlying archive or overlay has been closed"
        ):
            borrowed_editor.open_ini("data/ini/weapon.ini")
