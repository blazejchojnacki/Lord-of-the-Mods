"""
@file tests/python/test_roundtrip_and_parity.py
@brief Cross-layer encoding/line-ending roundtrip matrix and mirrored API parity contract tests.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import codecs
from pathlib import Path

import pytest

import lotm
import lotm.cli as umbrella_cli
from lotm import big, ini, lua, pipeline, strings

_CODECS: tuple[str, ...] = ("utf-8", "utf-8-sig", "cp1252", "utf-16-le", "utf-16-be")
_LINE_ENDINGS: tuple[str, ...] = ("\r\n", "\n")
_BOM_PREFIXES: dict[str, bytes] = {
    "utf-8": b"",
    "utf-8-sig": codecs.BOM_UTF8,
    "cp1252": b"",
    "utf-16-le": codecs.BOM_UTF16_LE,
    "utf-16-be": codecs.BOM_UTF16_BE,
}


def _encode_fixture(text: str, encoding: str) -> bytes:
    """Encode a text fixture with the exact BOM semantics expected by lotm codecs."""
    if encoding == "utf-16-le":
        return codecs.BOM_UTF16_LE + text.encode("utf-16-le")
    if encoding == "utf-16-be":
        return codecs.BOM_UTF16_BE + text.encode("utf-16-be")
    return text.encode(encoding)


def _assert_encoding_and_line_ending(
    payload: bytes,
    encoding: str,
    line_ending: str,
) -> str:
    """Assert payload starts with the expected BOM, decodes cleanly, and uses the expected line ending."""
    bom = _BOM_PREFIXES[encoding]
    if bom:
        assert payload.startswith(bom), f"Expected BOM for {encoding}"
        decoded = payload[len(bom) :].decode(encoding)
    else:
        assert not payload.startswith(codecs.BOM_UTF8), (
            f"Unexpected UTF-8 BOM for {encoding}"
        )
        assert not payload.startswith(codecs.BOM_UTF16_LE), (
            f"Unexpected UTF-16LE BOM for {encoding}"
        )
        assert not payload.startswith(codecs.BOM_UTF16_BE), (
            f"Unexpected UTF-16BE BOM for {encoding}"
        )
        decoded = payload.decode(encoding)

    if line_ending == "\r\n":
        assert "\r\n" in decoded
        assert "\n" not in decoded.replace("\r\n", "")
    else:
        assert "\r\n" not in decoded
        assert "\n" in decoded
    return decoded


@pytest.mark.parametrize("encoding", _CODECS)
@pytest.mark.parametrize("line_ending", _LINE_ENDINGS)
@pytest.mark.parametrize("trailing_newline", [True, False])
def test_cross_layer_to_bytes_exact_roundtrip_matrix(
    encoding: str,
    line_ending: str,
    trailing_newline: bool,
) -> None:
    """Verify exact lossless roundtrip and BOM suppression across all 5 codecs, line endings, and EOF newlines."""
    suffix = line_ending if trailing_newline else ""
    expected_bom = encoding in ("utf-8-sig", "utf-16-le", "utf-16-be")

    ini_text = (
        "Weapon Sword ; \u201cHero\u201d\n    Damage = 40\nEnd".replace(
            "\n", line_ending
        )
        + suffix
    )
    str_text = (
        'OBJECT:Hero\n    "\u00c9owyn \u201cHero\u201d"\nEnd'.replace("\n", line_ending)
        + suffix
    )
    lua_text = (
        "-- \u00c9owyn \u201cHero\u201d\nlocal x = 1\nlocal y = 2".replace(
            "\n", line_ending
        )
        + suffix
    )

    cases: list[
        tuple[ini.ConstructFile | strings.StrDocument | lua.LuaDocument, bytes, str]
    ] = [
        (
            ini.parse_ini(
                "weapon.ini",
                strict=True,
                file_content=_encode_fixture(ini_text, encoding),
            ),
            _encode_fixture(ini_text, encoding),
            ini_text,
        ),
        (
            strings.parse_str(
                "hero.str",
                strict=True,
                file_content=_encode_fixture(str_text, encoding),
            ),
            _encode_fixture(str_text, encoding),
            str_text,
        ),
        (
            lua.parse_lua(
                "script.lua",
                strict=True,
                file_content=_encode_fixture(lua_text, encoding),
            ),
            _encode_fixture(lua_text, encoding),
            lua_text,
        ),
    ]

    for doc, raw_bytes, text in cases:
        assert doc.source_encoding == encoding
        assert doc.source_line_ending == line_ending
        assert doc.has_bom is expected_bom
        assert doc.has_trailing_newline is trailing_newline

        res = doc.to_bytes()
        assert res.encoding == encoding
        assert res.fell_back_to_utf8 is False
        assert res.warning is None
        assert res.data == raw_bytes

        utf8_res = doc.to_bytes(encoding="utf-8")
        assert utf8_res.encoding == "utf-8"
        assert not utf8_res.data.startswith(codecs.BOM_UTF8)
        assert utf8_res.data == text.encode("utf-8")


@pytest.mark.parametrize("encoding", _CODECS)
@pytest.mark.parametrize("line_ending", _LINE_ENDINGS)
def test_cross_layer_formatters_pipeline_and_cli_matrix(
    tmp_path: Path,
    encoding: str,
    line_ending: str,
) -> None:
    """Verify formatters, ArchiveEditor, pipeline stages, and CLI fix preserve codec, BOM, and line endings."""
    ini_text = "Weapon Sword ; \u201cHero\u201d\nDamage=40\nEND\n".replace(
        "\n", line_ending
    )
    str_text = 'OBJECT:Hero\n"\u00c9owyn \u201cHero\u201d"\nEND\n'.replace(
        "\n", line_ending
    )
    lua_text = "-- \u00c9owyn \u201cHero\u201d\nif x==1 then y() end\n".replace(
        "\n", line_ending
    )

    raw_ini = _encode_fixture(ini_text, encoding)
    raw_str = _encode_fixture(str_text, encoding)
    raw_lua = _encode_fixture(lua_text, encoding)

    ini_in = tmp_path / "weapon.ini"
    str_in = tmp_path / "hero.str"
    lua_in = tmp_path / "script.lua"
    ini_in.write_bytes(raw_ini)
    str_in.write_bytes(raw_str)
    lua_in.write_bytes(raw_lua)

    # High-level formatters
    ini_out = tmp_path / "weapon_fmt.ini"
    str_out = tmp_path / "hero_fmt.str"
    lua_out = tmp_path / "script_fmt.lua"
    ini.format_ini(
        ini_in,
        output_path=ini_out,
        normalize_end_tokens=True,
        normalize_statement_equals=True,
    )
    strings.format_str(str_in, output_path=str_out, normalize_end_tokens=True)
    lua.format_lua(lua_in, output_path=lua_out)

    _assert_encoding_and_line_ending(ini_out.read_bytes(), encoding, line_ending)
    _assert_encoding_and_line_ending(str_out.read_bytes(), encoding, line_ending)
    _assert_encoding_and_line_ending(lua_out.read_bytes(), encoding, line_ending)

    # ArchiveEditor preview_entry_bytes
    arc_path = tmp_path / "bundle.big"
    arc_path.write_bytes(
        big.pack_to_memory(
            {
                "data/ini/weapon.ini": raw_ini,
                "lang/hero.str": raw_str,
                "data/scripts/script.lua": raw_lua,
            }
        )
    )
    with pipeline.ArchiveEditor(arc_path) as editor:
        editor.set_format_options(
            "data/ini/weapon.ini",
            ini.IniFormatOptions(
                normalize_end_tokens=True, normalize_statement_equals=True
            ),
        )
        editor.set_format_options(
            "lang/hero.str",
            strings.StrFormatOptions(normalize_end_tokens=True),
        )
        editor.set_format_options(
            "data/scripts/script.lua",
            lua.LuaFormatOptions(),
        )
        _assert_encoding_and_line_ending(
            editor.preview_entry_bytes("data/ini/weapon.ini"), encoding, line_ending
        )
        _assert_encoding_and_line_ending(
            editor.preview_entry_bytes("lang/hero.str"), encoding, line_ending
        )
        _assert_encoding_and_line_ending(
            editor.preview_entry_bytes("data/scripts/script.lua"), encoding, line_ending
        )

    # Pipeline EntryStages
    ini_stage = pipeline.IniAstStage(
        mutator=lambda d: d.find_block("Weapon", "Sword").set_value("Damage", "99"),  # type: ignore[union-attr]
        format_options=ini.IniFormatOptions(normalize_end_tokens=True),
    )
    str_stage = pipeline.StrAstStage(
        mutator=lambda d: d.set_text("OBJECT:Hero", "Knight"),
        format_options=strings.StrFormatOptions(normalize_end_tokens=True),
    )
    cfg_stage = pipeline.FormatConfigStage(
        options=ini.IniFormatOptions(normalize_end_tokens=True),
        str_options=strings.StrFormatOptions(normalize_end_tokens=True),
    )
    lua_ast_stage = pipeline.LuaAstStage(
        mutator=lambda d: d.reparse(strict=True),
        format_options=lua.LuaFormatOptions(),
    )
    lua_fmt_stage = pipeline.LuaFormatStage(options=lua.LuaFormatOptions())

    _assert_encoding_and_line_ending(
        ini_stage.apply("data/ini/weapon.ini", raw_ini, strict=True),
        encoding,
        line_ending,
    )
    _assert_encoding_and_line_ending(
        str_stage.apply("lang/hero.str", raw_str, strict=True),
        encoding,
        line_ending,
    )
    _assert_encoding_and_line_ending(
        cfg_stage.apply("data/ini/weapon.ini", raw_ini, strict=True),
        encoding,
        line_ending,
    )
    _assert_encoding_and_line_ending(
        cfg_stage.apply("lang/hero.str", raw_str, strict=True),
        encoding,
        line_ending,
    )
    _assert_encoding_and_line_ending(
        lua_ast_stage.apply("data/scripts/script.lua", raw_lua, strict=True),
        encoding,
        line_ending,
    )
    _assert_encoding_and_line_ending(
        lua_fmt_stage.apply("data/scripts/script.lua", raw_lua, strict=True),
        encoding,
        line_ending,
    )

    # CLI fix --format (preserves original encoding, BOM, and line endings)
    ini_cli_fmt = tmp_path / "cli_fmt.ini"
    str_cli_fmt = tmp_path / "cli_fmt.str"
    lua_cli_fmt = tmp_path / "cli_fmt.lua"
    ini_cli_fmt.write_bytes(raw_ini)
    str_cli_fmt.write_bytes(raw_str)
    lua_cli_fmt.write_bytes(raw_lua)

    assert umbrella_cli.main(["ini", "fix", str(ini_cli_fmt), "--format"]) == 0
    assert umbrella_cli.main(["strings", "fix", str(str_cli_fmt), "--format"]) == 0
    assert umbrella_cli.main(["lua", "fix", str(lua_cli_fmt), "--format"]) == 0

    _assert_encoding_and_line_ending(ini_cli_fmt.read_bytes(), encoding, line_ending)
    _assert_encoding_and_line_ending(str_cli_fmt.read_bytes(), encoding, line_ending)
    _assert_encoding_and_line_ending(lua_cli_fmt.read_bytes(), encoding, line_ending)

    # CLI fix --to-utf8 (pure re-encode suppresses BOM and preserves original line endings verbatim)
    ini_cli_utf8 = tmp_path / "cli_utf8.ini"
    str_cli_utf8 = tmp_path / "cli_utf8.str"
    lua_cli_utf8 = tmp_path / "cli_utf8.lua"
    ini_cli_utf8.write_bytes(raw_ini)
    str_cli_utf8.write_bytes(raw_str)
    lua_cli_utf8.write_bytes(raw_lua)

    assert umbrella_cli.main(["ini", "fix", str(ini_cli_utf8), "--to-utf8"]) == 0
    assert umbrella_cli.main(["strings", "fix", str(str_cli_utf8), "--to-utf8"]) == 0
    assert umbrella_cli.main(["lua", "fix", str(lua_cli_utf8), "--to-utf8"]) == 0

    assert ini_cli_utf8.read_bytes() == ini_text.encode("utf-8")
    assert str_cli_utf8.read_bytes() == str_text.encode("utf-8")
    assert lua_cli_utf8.read_bytes() == lua_text.encode("utf-8")


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("", "1"),
        ("   ", "1"),
        ("Bad Key", "1"),
        ("Bad=Key", "1"),
        ("Bad:Key", "1"),
        ("Bad\nKey", "1"),
        ("k" * 257, "1"),
        ("Damage", "v" * 513),
        ("Damage", "a\nb"),
        ("Damage", "a\rb"),
    ],
)
def test_set_value_and_set_key_value_validation_parity(key: str, value: str) -> None:
    """Assert ConstructLevel.set_value() and StatementNode.set_key_value() reject identical invalid inputs."""
    lvl = ini.ConstructLevel(delimiter="Weapon", args=["Sword"], end_token="End")
    stmt = ini.StatementNode("Damage = 10")

    with pytest.raises(ValueError):
        lvl.set_value(key, value)
    with pytest.raises(ValueError):
        stmt.set_key_value(key, value)


def test_set_value_and_set_key_value_valid_boundary_parity() -> None:
    """Assert maximum valid SAGE bounds and empty values succeed identically on both APIs."""
    for key, value in (("k" * 256, "v" * 512), ("Damage", ""), ("Damage", "120")):
        lvl = ini.ConstructLevel(delimiter="Weapon", args=["Sword"], end_token="End")
        stmt = ini.StatementNode("Damage = 10")
        lvl.set_value(key, value)
        stmt.set_key_value(key, value)
        assert stmt.key == key
        assert stmt.value == value
        assert lvl.get_value(key) == value


def test_unclosed_construct_level_and_str_entry_parity() -> None:
    """Assert leniently parsed unclosed INI and STR blocks leave end_token empty and never fabricate End."""
    ini_doc = ini.parse_ini(
        "unclosed.ini",
        strict=False,
        file_content="Object Hero\n    Side = Men\n",
    )
    str_doc = strings.parse_str(
        "unclosed.str",
        strict=False,
        file_content='OBJECT:Hero\n    "Aragorn"\n',
    )

    assert ini_doc.errors
    assert str_doc.errors

    ini_block = ini_doc.items[0]
    str_entry = str_doc.entries[0]
    assert isinstance(ini_block, ini.ConstructLevel)
    assert isinstance(str_entry, strings.StrEntry)

    assert ini_block.end_token == ""
    assert str_entry.end_token == ""
    assert ini_block.source_end_line == 0
    assert str_entry.source_end_line == 0
    assert "End" not in ini_doc.print()
    assert "End" not in str_doc.print()


def test_document_encoding_and_to_bytes_surface_parity() -> None:
    """Assert ConstructFile, StrDocument, and LuaDocument share identical encoding metadata and strict defaults."""
    ini_doc = ini.parse_ini(
        "pl.ini", strict=True, file_content=b"Weapon Sword\r\nEnd\r\n"
    )
    ini_doc.append(ini.CommentNode("; \u0141\u00f3d\u017a"))
    # Re-parse a CP1252 source so strict_encoding=True rejects unencodable Polish chars
    ini_cp = ini.parse_ini(
        "pl.ini", strict=True, file_content=b"Weapon Sword ; \x93Hero\x94\r\nEnd\r\n"
    )
    ini_cp.append(ini.CommentNode("; \u0141\u00f3d\u017a"))

    str_cp = strings.parse_str(
        "pl.str", strict=True, file_content=b'OBJECT:Hero\r\n"\x93Hero\x94"\r\nEnd\r\n'
    )
    str_cp.set_text("OBJECT:Hero", "\u0141\u00f3d\u017a")

    lua_cp = lua.parse_lua(
        "pl.lua", strict=True, file_content=b"-- \x93Hero\x94\r\nlocal x = 1\r\n"
    )
    lua_cp.set_source("-- \u0141\u00f3d\u017a\r\nlocal x = 1\r\n", strict=True)

    for doc in (ini_doc, ini_cp, str_cp, lua_cp):
        for attr in (
            "source_encoding",
            "source_line_ending",
            "has_bom",
            "has_trailing_newline",
            "to_bytes",
        ):
            assert hasattr(doc, attr)

    for doc in (ini_cp, str_cp, lua_cp):
        with pytest.raises(lotm.EncodingError, match="cp1252"):
            doc.to_bytes()
        fallback = doc.to_bytes(strict_encoding=False)
        assert fallback.fell_back_to_utf8 is True
        assert fallback.encoding == "utf-8"
        assert fallback.warning is not None
        assert fallback.warning
