"""
@file tests/python/ini/test_ini_parser.py
@brief Unit tests for lotm.ini.parser (parse_ini, parse_str, recognize_structure, Buffer protocol, and legacy encodings).

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lotm import ini


def test_parse_ini_and_parse_str_from_disk_and_strings(
    sample_ini_file: Path,
    sample_inc_file: Path,
    sample_str_file: Path,
    malformed_ini_file: Path,
) -> None:
    """Verify parse_ini and parse_str on disk files, .inc files, and in-memory strings."""
    ini_doc = ini.parse_ini(sample_ini_file, strict=True)
    reconstructed = ini_doc.print()
    reparsed = ini.parse_ini(sample_ini_file, strict=True, file_content=reconstructed)
    assert reparsed.print() == reconstructed

    inc_doc = ini.parse_ini(sample_inc_file, strict=True)
    assert inc_doc.start_level == 2
    assert len(inc_doc) == 1

    str_doc = ini.parse_str(sample_str_file, strict=True)
    assert len(str_doc.entries) == 3
    assert not str_doc.errors

    inline_str_doc = ini.parse_str(
        "inline.str",
        strict=True,
        file_content='OBJECT:GondorArcher\n    "Gondor Archer"\nEnd\n',
    )
    assert len(inline_str_doc) == 1

    lenient_doc = ini.parse_ini(malformed_ini_file, strict=False)
    assert len(lenient_doc.errors) == 2

    with pytest.raises(ini.IniParseError):
        ini.parse_ini(malformed_ini_file, strict=True)


def test_buffer_protocol_ingestion() -> None:
    """Verify recognize_structure, parse_ini, and parse_str correctly process zero-copy Buffer objects."""
    ini_content = b"Object GondorFighter\n  Side = Men\nEnd\n"

    # Test recognize_structure with str, bytes, and memoryview
    delims_str, lvl_str = ini.recognize_structure(
        "dummy.ini", "Object GondorFighter\nEnd\n"
    )
    delims_bytes, lvl_bytes = ini.recognize_structure("dummy.ini", ini_content)
    delims_mv, lvl_mv = ini.recognize_structure("dummy.ini", memoryview(ini_content))
    assert lvl_str == lvl_bytes == lvl_mv == 0
    assert delims_str is not None
    assert delims_str == delims_bytes == delims_mv
    assert delims_str == ini.DelimiterGroup.from_builtin(4)

    # Test bytes, bytearray, memoryview, and empty b"" ingestion for parse_ini (ConstructFile)
    doc_bytes = ini.parse_ini("dummy.ini", file_content=ini_content)
    assert len(doc_bytes) == 1
    assert "Side = Men" in doc_bytes.print()

    doc_ba = ini.parse_ini("dummy.ini", file_content=bytearray(ini_content))
    assert len(doc_ba) == 1

    doc_mv = ini.parse_ini("dummy.ini", file_content=memoryview(ini_content))
    assert len(doc_mv) == 1

    doc_empty_buf = ini.parse_ini("empty_virtual.ini", strict=True, file_content=b"")
    assert len(doc_empty_buf) == 0

    # Test bytes and memoryview ingestion for parse_str (StrParser)
    str_content = b'OBJECT:Unit\n  "Soldier"\nEnd\n'
    str_bytes = ini.parse_str("dummy.str", file_content=str_content)
    assert len(str_bytes.entries) == 1
    assert "OBJECT:Unit" in str_bytes.print()

    str_mv = ini.parse_str("dummy.str", file_content=memoryview(str_content))
    assert len(str_mv.entries) == 1


def test_utf8_bom_and_cp1252_encoding_fallback(tmp_path: Path) -> None:
    """Verify UTF-8 BOM stripping and Windows-1252 fallback across disk and Buffer APIs."""
    # UTF-8 with BOM on disk
    bom_ini_path = tmp_path / "bom_unit.ini"
    bom_ini_path.write_bytes(b"\xef\xbb\xbfObject GondorArcher\n    Side = Men\nEnd\n")
    bom_doc = ini.parse_ini(bom_ini_path, strict=True)
    assert len(bom_doc) == 1
    assert isinstance(bom_doc[0], ini.ConstructLevel)
    assert bom_doc[0]._class == "Object"

    # Windows-1252 encoded .ini and .str payloads (smart quotes 0x93/0x94, Euro 0x80, é 0xE9)
    # Passed correctly as raw byte strings
    cp1252_ini_bytes = (
        b"Object Rohirrim ; \x93\xc9omer's Guard \x80\x94\n    Side = Men\nEnd\n"
    )
    cp1252_ini_path = tmp_path / "cp1252_unit.ini"
    cp1252_ini_path.write_bytes(cp1252_ini_bytes)

    disk_ini_doc = ini.parse_ini(cp1252_ini_path, strict=True)
    assert len(disk_ini_doc) == 1
    assert "“Éomer's Guard €”" in disk_ini_doc.print()

    buf_ini_doc = ini.parse_ini(
        "memory_cp1252.ini", strict=True, file_content=cp1252_ini_bytes
    )
    assert "“Éomer's Guard €”" in buf_ini_doc.print()

    cp1252_str_bytes = b'OBJECT:Rohirrim\n    "Cavalier d\'\xc9lite \x80"\nEnd\n'
    str_doc = ini.parse_str("lotr.str", strict=True, file_content=cp1252_str_bytes)
    assert len(str_doc.entries) == 1
    assert "Cavalier d'Élite €" in str_doc.print()


def test_structured_value_delimiters_parsing_and_recognition() -> None:
    """Verify recognize_structure and parse_ini for G4 optional wrappers and StructuredValue rules."""
    g4 = ini.DelimiterGroup.from_builtin(4)

    # .inc files starting with optional wrappers or module blocks map to logical start_level 1
    for wrapper_sample in (
        "AddModule\nEnd\n",
        "ReplaceModule ModTag\nEnd\n",
        "InheritableModule\nEnd\n",
        "Draw = W3DScriptedModelDraw ModTag\nEnd\n",
    ):
        delims, start_lvl = ini.recognize_structure("wrapper.inc", wrapper_sample)
        assert delims == g4
        assert start_lvl == 1

    # .inc files starting with G4 StructuredValue blocks map to logical start_level 2
    for sample in (
        "AddEmotion = OVERRIDE\nEnd\n",
        "CustomEmotion = OVERRIDE ExtraTag\nEnd\n",
        "Size = FCurve TopCurve\nEnd\n",
        "Angle FCurve\nEnd\n",
    ):
        delims, start_lvl = ini.recognize_structure("snippet.inc", sample)
        assert delims == g4
        assert start_lvl == 2

    # .ini files only inspect level 0, so inner StructuredValue lines do not trigger recognition
    ini_delims, ini_lvl = ini.recognize_structure("only.ini", "Size = FCurve\nEnd\n")
    assert ini_delims is None
    assert ini_lvl == 0

    # Parse arbitrary keys with and without '=' inside a G4 Object/Behavior hierarchy
    payload = (
        "Object GondorHero\n"
        "    Behavior = EmotionTrackerUpdate ModuleTag_Emotion\n"
        "        AddEmotion = OVERRIDE\n"
        "            Duration = 5000\n"
        "        End\n"
        "        CustomEmotion OVERRIDE Tag1\n"
        "            Duration = 1000\n"
        "        End\n"
        "        Size = FCurve TopCurve\n"
        "            ControlPoint = 0 1\n"
        "        End\n"
        "        Color FCurve\n"
        "            InPadding = 1\n"
        "        End\n"
        "    End\n"
        "End\n"
    )
    doc = ini.parse_ini("structured.ini", strict=True, file_content=payload)
    assert doc.errors == []
    assert len(doc.warnings) == 2

    reconstructed = doc.print()
    assert reconstructed == payload + "\n"
    reparsed = ini.parse_ini("structured.ini", strict=True, file_content=reconstructed)
    assert reparsed.print() == reconstructed
