"""
@file tests/python/strings/test_strings_parser.py
@brief Unit tests for lotm.strings.parser (parse_str, Buffer protocol, flexible categories, encodings, and errors).

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lotm import strings


def test_parse_str_disk_strings_and_custom_categories(sample_str_file: Path) -> None:
    """Verify parse_str on disk files, in-memory strings, and arbitrary custom categories."""
    doc = strings.parse_str(sample_str_file, strict=True)
    assert len(doc.entries) == 4
    assert not doc.errors
    assert doc.get_text("OBJECT:GondorAragorn") == "Aragorn, Son of Arathorn"
    assert doc.get_text("CUSTOM_MOD:BannerTitle") == "Banner of Gondor"

    reconstructed = doc.print()
    reparsed = strings.parse_str(
        sample_str_file, strict=True, file_content=reconstructed
    )
    assert reparsed.print() == reconstructed

    # Direct native StrParser.parse_file call
    native_doc = strings.StrParser.parse_file(sample_str_file, strict=True)
    assert native_doc == doc


def test_parse_str_buffer_protocol_and_legacy_encodings(tmp_path: Path) -> None:
    """Verify zero-copy Buffer ingestion, UTF-8 BOM stripping, and Windows-1252 fallback."""
    str_bytes = b'OBJECT:Unit\n    "Soldier"\nEnd\n'

    doc_bytes = strings.parse_str("dummy.str", strict=True, file_content=str_bytes)
    doc_ba = strings.parse_str(
        "dummy.str", strict=True, file_content=bytearray(str_bytes)
    )
    doc_mv = strings.parse_str(
        "dummy.str", strict=True, file_content=memoryview(str_bytes)
    )
    assert doc_bytes == doc_ba == doc_mv
    assert doc_bytes.get_text("OBJECT:Unit") == "Soldier"

    # Empty buffer
    empty_doc = strings.parse_str("empty.str", strict=True, file_content=b"")
    assert len(empty_doc) == 0

    # UTF-8 BOM + Windows-1252 smart quotes, é, and Euro sign from disk and memory
    cp1252_payload = (
        b'\xef\xbb\xbfOBJECT:Rohirrim\n    "\x93Cavalier d\'\xc9lite \x80\x94"\nEnd\n'
    )
    cp1252_path = tmp_path / "cp1252.str"
    cp1252_path.write_bytes(cp1252_payload)

    disk_doc = strings.parse_str(cp1252_path, strict=True)
    mem_doc = strings.parse_str("mem.str", strict=True, file_content=cp1252_payload)
    assert disk_doc.get_text("OBJECT:Rohirrim") == "“Cavalier d'Élite €”"
    assert mem_doc.get_text("OBJECT:Rohirrim") == "“Cavalier d'Élite €”"


def test_parse_str_error_classes_and_lenient_recovery(
    tmp_path: Path, malformed_str_file: Path
) -> None:
    """Verify StrParseError, StrIoError, StrSecurityError, and lenient error recording."""
    with pytest.raises(strings.StrParseError, match="Invalid .str file"):
        strings.parse_str("not_a_str.ini", file_content="Weapon A\nEnd\n")

    with pytest.raises(strings.StrIoError, match="Localization file not found"):
        strings.parse_str(tmp_path / "missing.str")

    with pytest.raises(strings.StrParseError, match="missing identifier after ':'"):
        strings.parse_str(
            "empty_id.str", strict=True, file_content='OBJECT:\n    "X"\nEnd\n'
        )

    with pytest.raises(
        strings.StrParseError, match="Unexpected statement outside entry"
    ):
        strings.parse_str(
            "bare.str", strict=True, file_content='GUI\n    "Bare"\nEnd\n'
        )

    with pytest.raises(strings.StrSecurityError, match="exceeds SAGE engine limit"):
        strings.parse_str(
            "bounds.str",
            strict=True,
            file_content=f"OBJECT:{'X' * (strings.SAGE_MAX_IDENTIFIER_LEN + 1)}\nEnd\n",
        )

    # Lenient mode collects all errors without raising
    lenient = strings.parse_str(malformed_str_file, strict=False)
    assert len(lenient.errors) == 3

    with pytest.raises(strings.StrParseError):
        strings.parse_str(malformed_str_file, strict=True)


def test_parse_str_source_encoding_detection(tmp_path: Path) -> None:
    """Verify source_encoding detection across UTF-8, UTF-8-SIG, CP1252, UTF-16LE, and UTF-16BE."""
    plain = strings.parse_str(
        "utf8.str", strict=True, file_content='OBJECT:A\n    "A"\nEnd\n'
    )
    assert plain.source_encoding == "utf-8"

    utf8_sig_bytes = b'\xef\xbb\xbfOBJECT:A\n    "H\xc3\xa9ro"\nEnd\n'
    assert (
        strings.parse_str(
            "sig.str", strict=True, file_content=utf8_sig_bytes
        ).source_encoding
        == "utf-8-sig"
    )

    cp1252_bytes = b'OBJECT:A\n    "\x93H\xe9ro\x94"\nEnd\n'
    assert (
        strings.parse_str(
            "cp.str", strict=True, file_content=cp1252_bytes
        ).source_encoding
        == "cp1252"
    )

    utf16le_bytes = 'OBJECT:A\n    "Aragorn — King"\nEnd\n'.encode("utf-16")
    le_path = tmp_path / "le.str"
    le_path.write_bytes(utf16le_bytes)
    le_doc = strings.parse_str(le_path, strict=True)
    assert le_doc.source_encoding == "utf-16-le"
    assert le_doc.get_text("OBJECT:A") == "Aragorn — King"

    utf16be_bytes = b"\xfe\xff" + 'OBJECT:B\n    "Éowyn €"\nEnd\n'.encode("utf-16-be")
    be_doc = strings.parse_str("be.str", strict=True, file_content=utf16be_bytes)
    assert be_doc.source_encoding == "utf-16-be"
    assert be_doc.get_text("OBJECT:B") == "Éowyn €"
