"""
@file tests/python/pipeline/test_session_and_encoding.py
@brief Tests for ArchiveEditor interactive session controls, encoding preservation, and transform_archive().

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from collections.abc import Buffer, Callable
from pathlib import Path
from typing import Any

import pytest

from lotm import big, ini, pipeline, strings


def test_transform_archive_one_shot_and_custom_stage(
    tmp_path: Path,
    sample_archive: Path,
    make_gondor_sword_mutator: Callable[
        [str, str], Callable[[ini.ConstructFile], None]
    ],
    open_temp_archive: Callable[[str, bytes], big.BigArchive],
) -> None:
    """Verify transform_archive() with transforms, custom EntryStage, filter/format options, and save()."""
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
        sample_archive,
        transforms={
            "data/ini/weapon.ini": make_gondor_sword_mutator("Damage", "200"),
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
        sample_archive,
        transforms={
            "data/ini/weapon.ini": make_gondor_sword_mutator("Damage", "210"),
        },
        strict=True,
        patch_only=False,
    )
    assert full_mem_res.output_bytes is not None
    with open_temp_archive("full_mem.big", full_mem_res.output_bytes) as arc:
        assert len(arc.get_entries()) == 4
        assert b"Damage=210" in arc.read_entry("data/ini/weapon.ini")

    # In-memory transform with str_format_options alone
    str_only_res = pipeline.transform_archive(
        sample_archive,
        str_format_options=strings.StrFormatOptions(
            indent="  ", normalize_end_tokens=True
        ),
        strict=True,
        patch_only=True,
    )
    assert str_only_res.output_bytes is not None
    with open_temp_archive("str_only.big", str_only_res.output_bytes) as arc:
        str_txt = arc.read_entry("lang/lotr.str").decode("utf-8")
        assert '  "Gondor Sword"\nEnd\n\n' in str_txt

    # Disk patch with pluggable custom EntryStage + FormatConfigStage
    disk_res = pipeline.transform_archive(
        sample_archive,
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
        sample_archive,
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
        sample_archive,
        output_file=out_filtered,
        filter_pattern="*.ini",
        format_options=ini.IniFormatOptions(normalize_end_tokens=True),
        patch_only=True,
    )
    assert filtered_res.modified_entries == ["data\\ini\\weapon.ini"]


def test_archive_editor_interactive_session_controls_and_dirty_tracking(
    tmp_path: Path,
    sample_archive: Path,
) -> None:
    """Verify open_ini/open_str do not count as edits and test interactive session controls."""
    with pipeline.ArchiveEditor(sample_archive) as editor:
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
        wpn_blk = wpn_doc.find_block("Weapon", "*Sword")
        assert wpn_blk is not None
        dmg_node = wpn_blk[0]
        assert isinstance(dmg_node, ini.StatementNode)
        assert (dmg_node.key, dmg_node.value, dmg_node.has_equals) == (
            "Damage",
            "50",
            True,
        )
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
        assert editor.staged_entries == ["art\\textures\\sword.dds"]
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


def test_archive_editor_streaming_save_preserves_untouched_entries_and_progress(
    tmp_path: Path,
    sample_archive: Path,
) -> None:
    """Verify ArchiveEditor.save() streams untouched entries without full-archive RAM copy and supports cancellation."""
    out_big = tmp_path / "streamed_save.big"
    reported: list[str] = []

    with pipeline.ArchiveEditor(sample_archive) as editor:
        editor.put_bytes("data/ini/added.ini", b"Weapon NewWpn\nEnd\n")

        def record_entry(report: big.ProgressReport) -> bool:
            reported.append(report.entry_name)
            return True

        res = editor.save(out_big, progress_callback=record_entry)
        assert res.output_path == out_big
        assert res.added_entries == ["data\\ini\\added.ini"]
        assert res.modified_entries == []
        assert "art\\textures\\sword.dds" in reported

        with pytest.raises(big.BigCancelledError, match="cancelled"):
            editor.save(
                tmp_path / "cancelled_save.big",
                progress_callback=lambda _: False,
            )
        assert not (tmp_path / "cancelled_save.big").exists()

    with big.BigArchive(out_big) as repacked:
        assert (
            repacked.read_entry("art/textures/sword.dds") == b"DDS_RAW_BINARY_PAYLOAD"
        )
        assert repacked.read_entry("data/ini/added.ini") == b"Weapon NewWpn\nEnd\n"
