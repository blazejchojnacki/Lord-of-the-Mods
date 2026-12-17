"""
@file tests/python/test_encoding_to_bytes.py
@brief End-to-end Python tests for encoding metadata, preserve_trailing_newline, and to_bytes() across INI, STR, Lua, and Pipeline.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from pathlib import Path

import pytest

import lotm
from lotm import _core, big, ini, lua, pipeline, strings


def test_core_encode_text_and_result_contract() -> None:
    """Verify shared EncodeResult, EncodingError, native codecs, BOM suppression, and line endings."""
    assert lotm.EncodeResult is _core.EncodeResult
    assert lotm.EncodingError is _core.EncodingError
    assert issubclass(lotm.EncodingError, ValueError)

    res_lf = _core.encode_text("a\r\nb\n", encoding="utf-8", line_ending="\n")
    assert res_lf.data == b"a\nb\n"
    assert res_lf.encoding == "utf-8"
    assert res_lf.fell_back_to_utf8 is False
    assert res_lf.warning is None
    assert res_lf == _core.encode_text("a\nb\n", encoding="UTF_8", line_ending="\n")
    assert "EncodeResult" in repr(res_lf)

    res_verbatim = _core.encode_text("a\r\nb\n", encoding="utf-8")
    assert res_verbatim.data == b"a\r\nb\n"

    res_sig = _core.encode_text("hi\n", encoding="utf-8-sig", line_ending="\r\n")
    assert res_sig.data == b"\xef\xbb\xbfhi\r\n"
    assert res_sig.encoding == "utf-8-sig"

    res_u16le = _core.encode_text("É\n", encoding="utf-16-le", line_ending="\n")
    assert res_u16le.data == b"\xff\xfe" + "É\n".encode("utf-16-le")

    res_u16be = _core.encode_text("É\n", encoding="utf-16-be", line_ending="\n")
    assert res_u16be.data == b"\xfe\xff" + "É\n".encode("utf-16-be")

    with pytest.raises(lotm.EncodingError, match="cp1252"):
        _core.encode_text("Łódź", encoding="cp1252", strict_encoding=True)

    fallback = _core.encode_text(
        "Łódź", encoding="cp1252", strict_encoding=False, context="demo.ini"
    )
    assert fallback.fell_back_to_utf8 is True
    assert fallback.encoding == "utf-8"
    assert fallback.data == "Łódź".encode()
    assert fallback.warning is not None
    assert "demo.ini" in fallback.warning
    assert "falling back to 'utf-8'" in fallback.warning

    with pytest.raises(lotm.EncodingError, match="Unsupported encoding"):
        _core.encode_text("abc", encoding="latin-1", strict_encoding=False)

    with pytest.raises(ValueError, match="Invalid line_ending"):
        _core.encode_text("abc", line_ending="\r")  # type: ignore[arg-type]


def test_ini_encoding_metadata_preserve_trailing_newline_and_to_bytes() -> None:
    """Verify ConstructFile source_line_ending, has_bom, preserve_trailing_newline, and to_bytes()."""
    raw = b"\xef\xbb\xbfWeapon Sword\r\n    Damage = 40\r\nEnd"
    doc = ini.parse_ini("weapon.ini", strict=True, file_content=raw)
    assert doc.source_encoding == "utf-8-sig"
    assert doc.source_line_ending == "\r\n"
    assert doc.has_bom is True

    cloned = doc.clone()
    assert cloned.source_line_ending == "\r\n"
    assert cloned.has_bom is True

    # Default print() retains legacy End\n\n
    assert doc.print().endswith("End\n\n")

    opts = ini.IniFormatOptions(preserve_trailing_newline=True)
    assert "preserve_trailing_newline=True" in repr(opts)
    assert doc.print(opts) == "Weapon Sword\n    Damage = 40\nEnd"

    # format_ini forwards options.preserve_trailing_newline cleanly
    assert (
        ini.format_ini("weapon.ini", file_content=raw, options=opts)
        == "Weapon Sword\n    Damage = 40\nEnd"
    )

    # to_bytes() preserves BOM, CRLF, and trailing-newline state
    res = doc.to_bytes()
    assert res.encoding == "utf-8-sig"
    assert res.data == raw

    # Explicit utf-8 suppresses BOM; line_ending override switches to LF
    res_utf8 = doc.to_bytes(encoding="utf-8", line_ending="\n")
    assert res_utf8.encoding == "utf-8"
    assert res_utf8.data == b"Weapon Sword\n    Damage = 40\nEnd"

    # preserve_trailing_newline=False restores legacy End\n\n
    res_legacy = doc.to_bytes(
        encoding="utf-8", line_ending="\n", preserve_trailing_newline=False
    )
    assert res_legacy.data == b"Weapon Sword\n    Damage = 40\nEnd\n\n"

    # Strict CP1252 failure vs non-strict UTF-8 fallback
    doc_pl = ini.parse_ini(
        "pl.ini",
        strict=True,
        file_content=b"Weapon Sword ; \x93Hero\x94\r\n    Damage = 10\r\nEnd\r\n",
    )
    assert doc_pl.source_encoding == "cp1252"
    assert doc_pl.source_line_ending == "\r\n"
    assert doc_pl.has_bom is False
    block = doc_pl.find_block("Weapon", "Sword")
    assert block is not None
    block.set_value("DisplayName", "Łódź")

    with pytest.raises(ini.EncodingError):
        doc_pl.to_bytes()

    fb = doc_pl.to_bytes(strict_encoding=False)
    assert fb.fell_back_to_utf8 is True
    assert fb.encoding == "utf-8"
    assert fb.warning is not None
    assert "Łódź".encode() in fb.data
    assert b"\r\n" in fb.data

    # format_scripts=True emits LuaScriptWarning from to_bytes() after GIL reacquisition
    broken_script_ini = (
        "Object Hero\n"
        "    Draw = W3DScriptedModelDraw ModuleTag_01\n"
        "        BeginScript\n"
        "            local n = #tbl\n"
        "        EndScript\n"
        "    End\n"
        "End\n"
    )
    doc_script = ini.parse_ini("hero.ini", strict=False, file_content=broken_script_ini)
    with pytest.warns(ini.LuaScriptWarning, match="compat-length-operator"):
        script_res = doc_script.to_bytes(ini.IniFormatOptions(format_scripts=True))
    assert b"local n = #tbl" in script_res.data


def test_strings_encoding_metadata_preserve_trailing_newline_and_to_bytes() -> None:
    """Verify StrDocument source_line_ending, has_bom, preserve_trailing_newline, and to_bytes()."""
    raw = b'\xef\xbb\xbfOBJECT:Unit\r\n    "Soldier"\r\nEnd\r\n'
    doc = strings.parse_str("lotr.str", strict=True, file_content=raw)
    assert doc.source_encoding == "utf-8-sig"
    assert doc.source_line_ending == "\r\n"
    assert doc.has_bom is True

    # Default print() keeps legacy End\n\n
    assert doc.print().endswith("End\n\n")

    opts = strings.StrFormatOptions(preserve_trailing_newline=True)
    assert "preserve_trailing_newline=True" in repr(opts)
    assert doc.print(opts) == 'OBJECT:Unit\n    "Soldier"\nEnd\n'
    assert (
        strings.format_str("lotr.str", file_content=raw, options=opts)
        == 'OBJECT:Unit\n    "Soldier"\nEnd\n'
    )

    # to_bytes() preserves BOM, CRLF, and single trailing newline (no End\r\n\r\n drift)
    res = doc.to_bytes()
    assert res.encoding == "utf-8-sig"
    assert res.data == raw

    # Explicit utf-8 suppresses BOM
    res_no_bom = doc.to_bytes(encoding="utf-8", line_ending="\n")
    assert res_no_bom.data == b'OBJECT:Unit\n    "Soldier"\nEnd\n'

    # CP1252 strict error vs fallback
    doc_cp = strings.parse_str(
        "cp.str",
        strict=True,
        file_content=b'OBJECT:Hero\n    "\x93Aragorn\x94"\nEnd\n',
    )
    assert doc_cp.source_encoding == "cp1252"
    assert doc_cp.source_line_ending == "\n"
    assert doc_cp.has_bom is False
    doc_cp.set_text("OBJECT:Hero", "Kraków Łódź")

    with pytest.raises(strings.EncodingError):
        doc_cp.to_bytes()

    fb = doc_cp.to_bytes(strict_encoding=False)
    assert fb.fell_back_to_utf8 is True
    assert fb.encoding == "utf-8"
    assert fb.warning is not None
    assert "Kraków Łódź".encode() in fb.data


def test_lua_encoding_metadata_and_to_bytes() -> None:
    """Verify LuaDocument source_line_ending, has_bom, and to_bytes() across raw and formatted modes."""
    raw = b"\xef\xbb\xbfif x==1 then\r\n    y()\r\nend"
    doc = lua.parse_lua("script.lua", strict=True, file_content=raw)
    assert doc.source_encoding == "utf-8-sig"
    assert doc.source_line_ending == "\r\n"
    assert doc.has_bom is True

    # Verbatim to_bytes() preserves BOM, CRLF, and absent trailing newline
    res_raw = doc.to_bytes()
    assert res_raw.encoding == "utf-8-sig"
    assert res_raw.data == raw

    # Formatted to_bytes() preserves absent trailing newline by default
    res_fmt = doc.to_bytes(lua.LuaFormatOptions())
    assert res_fmt.data == b"\xef\xbb\xbfif x == 1 then\r\n    y()\r\nend"

    # Explicit utf-8 suppresses BOM and preserve_trailing_newline=False keeps formatter newline
    res_utf8 = doc.to_bytes(
        lua.LuaFormatOptions(),
        encoding="utf-8",
        line_ending="\n",
        preserve_trailing_newline=False,
    )
    assert res_utf8.data == b"if x == 1 then\n    y()\nend\n"

    # CP1252 strict error vs fallback
    doc_cp = lua.parse_lua(
        "cp.lua",
        strict=True,
        file_content=b'local msg = "\x93Hello\x94"\n',
    )
    assert doc_cp.source_encoding == "cp1252"
    doc_cp.set_source('local msg = "Łódź"\n', strict=True)
    with pytest.raises(lua.EncodingError):
        doc_cp.to_bytes()

    fb = doc_cp.to_bytes(strict_encoding=False)
    assert fb.fell_back_to_utf8 is True
    assert fb.encoding == "utf-8"
    assert fb.warning is not None
    assert "Łódź".encode() in fb.data


def test_pipeline_crlf_preservation_codec_validation_and_option_projection(
    tmp_path: Path,
) -> None:
    """Verify ArchiveEditor preserves Lua CRLF, validates codecs upfront, and FormatConfigStage forwards preserve_trailing_newline."""
    arc_path = tmp_path / "mods.big"
    arc_path.write_bytes(
        big.pack_to_memory(
            {
                "data/scripts/test.lua": b"local a = 1\r\nlocal b = 2\r\n",
                "lang/lotr.str": b'OBJECT:Unit\n    "Soldier"\nEnd\n',
            }
        )
    )

    with pipeline.ArchiveEditor(arc_path) as editor:
        lua_doc = editor.open_lua("data/scripts/test.lua", strict=True)
        lua_doc.set_source("local a = 1\r\nlocal b = 3\r\n", strict=True)
        assert editor.is_staged("data/scripts/test.lua")
        assert (
            editor.preview_entry_bytes("data/scripts/test.lua")
            == b"local a = 1\r\nlocal b = 3\r\n"
        )

        # Unsupported codec fails upfront before mutating session state
        with pytest.raises(lotm.EncodingError, match="Unsupported encoding"):
            editor.set_encoding("lang/lotr.str", "latin-1")
        assert not editor.is_staged("lang/lotr.str")

        stage = pipeline.FormatConfigStage(
            options=ini.IniFormatOptions(preserve_trailing_newline=True)
        )
        out_str = stage.apply(
            "lang/lotr.str", b'OBJECT:Unit\n    "Soldier"\nEnd\n', strict=True
        )
        assert out_str == b'OBJECT:Unit\n    "Soldier"\nEnd\n'
