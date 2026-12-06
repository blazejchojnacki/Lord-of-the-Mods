"""
@file tests/python/strings/test_strings_formatter.py
@brief Unit tests for lotm.strings.formatter (format_str, check_str_format, StrFormatOptions, and atomic writes).

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from lotm import strings


def test_str_format_options_and_ast_print() -> None:
    """Verify StrFormatOptions construction, properties, equality, repr, and AST .print(options=...)."""
    default_opts = strings.StrFormatOptions()
    assert default_opts.indent == strings.LEVEL_INDENT
    assert not default_opts.normalize_end_tokens
    assert not default_opts.normalize_header_spacing
    assert not default_opts.normalize_comments
    assert not default_opts.coalesce_blank_lines
    assert default_opts == strings.StrFormatOptions()
    assert "StrFormatOptions" in repr(default_opts)

    custom_opts = strings.StrFormatOptions(
        indent="  ",
        normalize_end_tokens=True,
        normalize_header_spacing=True,
        normalize_comments=True,
        coalesce_blank_lines=True,
    )
    assert custom_opts != default_opts
    assert custom_opts.indent == "  "

    doc = strings.parse_str(
        "direct.str",
        strict=True,
        file_content='OBJECT:GondorSoldier // hdr\n  "Soldier" // txt\nend\n',
    )
    rendered = doc.print(custom_opts)
    assert "OBJECT:GondorSoldier ; hdr\n" in rendered
    assert '  "Soldier" ; txt\n' in rendered
    assert rendered.endswith("End\n\n")

    entry = doc[0]
    assert isinstance(entry, strings.StrEntry)
    assert '  "Soldier" ; txt\n' in entry.print(custom_opts)


def test_format_str_in_memory_merging_and_check_str_format(tmp_path: Path) -> None:
    """Verify format_str option merging and check_str_format across str, Buffer, BOM, CP1252, and disk."""
    raw = 'OBJECT:Sword // hdr\n  "Sword" // txt\nEND\n'
    base_opts = strings.StrFormatOptions(indent="  ", normalize_end_tokens=True)

    formatted = strings.format_str(
        "lotr.str",
        file_content=raw,
        strict=True,
        options=base_opts,
        normalize_comments=True,
    )
    assert formatted == 'OBJECT:Sword ; hdr\n  "Sword" ; txt\nEnd\n\n'

    # check_str_format detects unformatted text and produces a unified diff
    is_clean, diff = strings.check_str_format(
        "lotr.str",
        file_content=raw,
        options=base_opts,
        normalize_comments=True,
    )
    assert not is_clean
    assert "--- lotr.str (original)" in diff
    assert "+++ lotr.str (formatted)" in diff

    # Already formatted string (with and without UTF-8 BOM / CRLF) returns (True, "")
    clean_ok, empty_diff = strings.check_str_format(
        "lotr.str",
        file_content="\ufeff" + formatted.replace("\n", "\r\n"),
        options=base_opts,
        normalize_comments=True,
    )
    assert clean_ok is True
    assert empty_diff == ""

    # Binary Buffer inputs (UTF-8 with BOM and Windows-1252 fallback)
    utf8_buf = b'\xef\xbb\xbfOBJECT:Unit\n    "Soldier"\nEnd\n\n'
    ok_utf8, diff_utf8 = strings.check_str_format("buf.str", file_content=utf8_buf)
    assert ok_utf8 is True
    assert diff_utf8 == ""

    cp1252_buf = b'OBJECT:Hero\n    "\x93H\xe9ro\x94"\nEnd\n\n'
    ok_cp1252, diff_cp1252 = strings.check_str_format(
        "cp1252.str", file_content=cp1252_buf
    )
    assert ok_cp1252 is True
    assert diff_cp1252 == ""

    # Disk-backed check_str_format
    disk_file = tmp_path / "disk.str"
    disk_file.write_bytes(cp1252_buf)
    ok_disk, diff_disk = strings.check_str_format(disk_file)
    assert ok_disk is True
    assert diff_disk == ""


def test_format_str_atomic_output_and_cleanup_on_failure(
    tmp_path: Path,
    sample_str_file: Path,
    malformed_str_file: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify format_str writes atomically via lotm._io and cleans up .lotm_tmp on failure."""
    out_dest = tmp_path / "formatted_out" / "lotr.str"
    strings.format_str(sample_str_file, output_path=out_dest, strict=True)
    assert out_dest.is_file()

    strict_fail_dest = tmp_path / "formatted_out" / "strict_fail.str"
    with pytest.raises(strings.StrParseError):
        strings.format_str(
            malformed_str_file, output_path=strict_fail_dest, strict=True
        )
    assert not strict_fail_dest.exists()

    fail_dest = tmp_path / "formatted_out" / "atomic_fail.str"
    created_tmp: list[Path] = []

    def _mock_replace_fail(src: os.PathLike[str], dst: os.PathLike[str]) -> None:
        src_path = Path(src)
        assert src_path.is_file()
        created_tmp.append(src_path)
        raise OSError("Simulated atomic rename failure")

    with monkeypatch.context() as m:
        m.setattr(os, "replace", _mock_replace_fail)
        with pytest.raises(OSError, match="Simulated atomic rename failure"):
            strings.format_str(sample_str_file, output_path=fail_dest, strict=True)

    assert len(created_tmp) == 1
    assert not created_tmp[0].exists()
    assert not fail_dest.exists()
    assert list((tmp_path / "formatted_out").glob("*.lotm_tmp")) == []


def test_format_str_canonical_and_encoding_preservation(tmp_path: Path) -> None:
    """Verify StrFormatOptions.canonical(), encoding round-trip preservation, UTF-16 diffs, and UTF-8 fallback warning."""
    canon = strings.StrFormatOptions.canonical()
    assert canon.indent == strings.LEVEL_INDENT
    assert canon.normalize_end_tokens
    assert canon.normalize_header_spacing
    assert canon.normalize_comments
    assert canon.coalesce_blank_lines

    canon_2sp = strings.StrFormatOptions.canonical(indent="  ")
    assert canon_2sp.indent == "  "
    assert canon_2sp != canon

    # Preserve CP1252, UTF-8-SIG, UTF-16LE, and UTF-16BE encodings when writing output_path
    cp1252_src = tmp_path / "cp1252.str"
    cp1252_src.write_bytes(b'OBJECT:Hero\n  "\x93Aragorn \x97 King\x94"\nEND\n')
    cp1252_out = tmp_path / "cp1252_out.str"
    strings.format_str(cp1252_src, output_path=cp1252_out, options=canon)
    raw_cp_out = cp1252_out.read_bytes()
    assert b"\x93Aragorn \x97 King\x94" in raw_cp_out
    assert strings.parse_str(cp1252_out, strict=True).source_encoding == "cp1252"

    utf8_sig_out = tmp_path / "utf8_sig_out.str"
    strings.format_str(
        "sig.str",
        output_path=utf8_sig_out,
        file_content=b'\xef\xbb\xbfOBJECT:Hero\n  "H\xc3\xa9ro"\nEND\n',
        options=canon,
    )
    assert utf8_sig_out.read_bytes().startswith(b"\xef\xbb\xbf")

    utf16le_bytes = 'OBJECT:Hero\n    "Hero"\nEnd\n\n'.encode("utf-16")
    ok_le, diff_le = strings.check_str_format("le.str", file_content=utf16le_bytes)
    assert ok_le is True
    assert diff_le == ""

    utf16le_out = tmp_path / "le_out.str"
    strings.format_str("le.str", output_path=utf16le_out, file_content=utf16le_bytes)
    assert utf16le_out.read_bytes().startswith(b"\xff\xfe")

    utf16be_bytes = b"\xfe\xff" + 'OBJECT:Hero\n    "Hero"\nEnd\n\n'.encode("utf-16-be")
    ok_be, diff_be = strings.check_str_format("be.str", file_content=utf16be_bytes)
    assert ok_be is True
    assert diff_be == ""

    utf16be_out = tmp_path / "be_out.str"
    strings.format_str("be.str", output_path=utf16be_out, file_content=utf16be_bytes)
    assert utf16be_out.read_bytes().startswith(b"\xfe\xff")

    # BOM + invalid UTF-8 (CP1252 fallback) in check_str_format
    bom_cp1252 = b'\xef\xbb\xbfOBJECT:Hero\n    "\x93H\xe9ro\x94"\nEnd\n\n'
    ok_bom_cp, diff_bom_cp = strings.check_str_format(
        "bom_cp.str", file_content=bom_cp1252
    )
    assert ok_bom_cp is True
    assert diff_bom_cp == ""

    # Explicit encoding override converts CP1252 input to UTF-8 on disk
    utf8_override_out = tmp_path / "override_utf8.str"
    strings.format_str(
        cp1252_src, output_path=utf8_override_out, encoding="utf-8", options=canon
    )
    assert "“Aragorn — King”".encode() in utf8_override_out.read_bytes()

    # Unencodable characters in explicit cp1252 emit UserWarning and fall back to UTF-8
    fallback_out = tmp_path / "fallback_utf8.str"
    with pytest.warns(UserWarning, match="falling back to 'utf-8'"):
        strings.format_str(
            "pl.str",
            output_path=fallback_out,
            file_content='OBJECT:City\n    "Kraków Łódź"\nEnd\n',
            encoding="cp1252",
        )
    assert "Kraków Łódź" in fallback_out.read_text(encoding="utf-8")
