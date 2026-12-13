"""
@file tests/python/ini/test_ini_formatter.py
@brief Unit tests for lotm.ini.formatter (format_ini, IniFormatOptions, normalization toggles, encoding preservation, and atomic writes).

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
import warnings
from collections.abc import Callable
from pathlib import Path

import pytest

from lotm import ini, lua


def test_format_ini_in_memory_string_and_buffer() -> None:
    """Verify format_ini without output_path across string and binary Buffer inputs."""
    formatted_str = ini.format_ini(
        "inline.ini",
        file_content="Armor A\nArmor = DEFAULT 10%\nEnd\n",
    )
    assert "    Armor = DEFAULT 10%\n" in formatted_str

    formatted_buf = ini.format_ini(
        "inline.ini",
        file_content=b"Armor A\nArmor = DEFAULT 10%\nEnd\n",
    )
    assert formatted_buf == formatted_str


def test_ini_format_options_object_canonical_and_ast_print_overloads() -> None:
    """Verify IniFormatOptions construction, canonical() preset, properties, equality, repr, and AST .print(options=...)."""
    default_opts = ini.IniFormatOptions()
    assert default_opts.indent == ini.LEVEL_INDENT
    assert not default_opts.enforce_equals
    assert not default_opts.normalize_end_tokens
    assert not default_opts.normalize_header_spacing
    assert not default_opts.normalize_statement_equals
    assert not default_opts.normalize_comments
    assert not default_opts.coalesce_blank_lines
    assert default_opts == ini.IniFormatOptions()
    assert "IniFormatOptions" in repr(default_opts)

    canon_default = ini.IniFormatOptions.canonical()
    assert canon_default.indent == ini.LEVEL_INDENT
    assert canon_default.enforce_equals
    assert canon_default.normalize_end_tokens
    assert canon_default.normalize_header_spacing
    assert canon_default.normalize_statement_equals
    assert canon_default.normalize_comments
    assert canon_default.coalesce_blank_lines

    custom_opts = ini.IniFormatOptions.canonical(indent="  ")
    assert custom_opts != default_opts
    assert custom_opts.indent == "  "
    assert custom_opts.enforce_equals

    doc = ini.parse_ini(
        "direct.ini",
        strict=True,
        file_content="Object   GondorSoldier // hdr\n  Draw W3DScriptedModelDraw ModuleTag_01\n    Damage=50 // dmg\n  End\n  beginscript Init\n    x = 1\n  endscript\nEND\n",
    )
    assert len(doc.warnings) == 1
    assert "missing '=' after delimiter 'Draw'" in doc.warnings[0]

    lossless_rendered = doc.print()
    assert "  Draw W3DScriptedModelDraw ModuleTag_01\n" in lossless_rendered

    rendered = doc.print(custom_opts)
    assert "Object GondorSoldier ; hdr\n" in rendered
    assert "  Draw = W3DScriptedModelDraw ModuleTag_01\n" in rendered
    assert "    Damage = 50 ; dmg\n" in rendered
    assert "  BeginScript Init\n" in rendered
    assert "    x = 1\n" in rendered
    assert "  EndScript\n" in rendered
    assert rendered.endswith("End\n\n")

    block = doc[0]
    assert isinstance(block, ini.ConstructLevel)
    assert "  Draw = W3DScriptedModelDraw ModuleTag_01\n" in block.print(
        options=custom_opts
    )

    script = block[1]
    assert isinstance(script, ini.ScriptNode)
    assert "  BeginScript Init\n" in script.print(level=1, options=custom_opts)


def test_format_ini_normalization_toggles_and_options_merging() -> None:
    """Verify enforce_equals, normalization toggles, and IniFormatOptions merging in format_ini."""
    messy_ini = (
        "Object   GondorFighter   ModTag_A // header\n"
        "    Draw W3DScriptedModelDraw ModuleTag_01\n"
        "        // comment 1\n"
        "\n"
        "        ; comment 2\n"
        "        Damage=75 // slash inline\n"
        "    End\n"
        "    beginscript   InitTag\n"
        "        x = 1\n"
        "\n"
        "\n"
        "        y = 2\n"
        "    endscript\n"
        "ENd\n"
    )
    normalized_ini = ini.format_ini(
        "messy.ini",
        file_content=messy_ini,
        strict=True,
        enforce_equals=True,
        normalize_end_tokens=True,
        normalize_header_spacing=True,
        normalize_statement_equals=True,
        normalize_comments=True,
        coalesce_blank_lines=True,
    )
    assert "Object GondorFighter ModTag_A ; header\n" in normalized_ini
    assert "    Draw = W3DScriptedModelDraw ModuleTag_01\n" in normalized_ini
    assert "        ; comment 1\n" in normalized_ini
    assert "        Damage = 75 ; slash inline\n" in normalized_ini
    assert "    BeginScript InitTag\n" in normalized_ini
    assert "    EndScript\n" in normalized_ini
    assert normalized_ini.endswith("End\n\n")
    assert "\n\n\n" not in normalized_ini

    # Verify OR-merging explicit IniFormatOptions with keyword overrides
    base_opts = ini.IniFormatOptions(indent="  ", normalize_end_tokens=True)
    merged = ini.format_ini(
        "merge.ini",
        file_content="Weapon Bow\nDamage=30\nEND\n",
        options=base_opts,
        enforce_equals=True,
        normalize_statement_equals=True,
    )
    assert "  Damage = 30\n" in merged
    assert merged.endswith("End\n\n")


def test_format_ini_structured_value_lossless_and_enforce_equals() -> None:
    """Verify lossless formatting and enforce_equals on '= OVERRIDE' and '= FCurve' blocks."""
    raw_ini = (
        "Object GondorHero\n"
        "    Behavior = EmotionTrackerUpdate ModuleTag_Emotion\n"
        "        AddEmotion OVERRIDE Tag0\n"
        "            Duration = 5000\n"
        "        End\n"
        "        CustomEmotion = OVERRIDE Tag1\n"
        "            Duration = 2000\n"
        "        End\n"
        "        Size FCurve\n"
        "            ControlPoint = 0 1\n"
        "        End\n"
        "        Color = FCurve\n"
        "            InPadding = 1\n"
        "        End\n"
        "    End\n"
        "End\n"
    )

    doc = ini.parse_ini("sv_format.ini", strict=True, file_content=raw_ini)
    assert doc.errors == []
    assert len(doc.warnings) == 2

    lossless = ini.format_ini("sv_format.ini", file_content=raw_ini, strict=True)
    assert "        AddEmotion OVERRIDE Tag0\n" in lossless
    assert "        CustomEmotion = OVERRIDE Tag1\n" in lossless
    assert "        Size FCurve\n" in lossless
    assert "        Color = FCurve\n" in lossless

    enforced = ini.format_ini(
        "sv_format.ini",
        file_content=raw_ini,
        strict=True,
        enforce_equals=True,
    )
    assert "        AddEmotion OVERRIDE Tag0\n" not in enforced
    assert "        AddEmotion = OVERRIDE Tag0\n" in enforced
    assert "        CustomEmotion = OVERRIDE Tag1\n" in enforced
    assert "        Size FCurve\n" not in enforced
    assert "        Size = FCurve\n" in enforced
    assert "        Color = FCurve\n" in enforced

    direct_enforced = doc.print(ini.IniFormatOptions(enforce_equals=True))
    assert direct_enforced == enforced


def test_format_ini_encoding_preservation_and_fallback(tmp_path: Path) -> None:
    """Verify format_ini preserves detected source_encoding and warns when falling back to UTF-8."""
    cp1252_src = tmp_path / "cp1252.ini"
    cp1252_src.write_bytes(
        b"Weapon Sword ; \x93\xc9omer \x97 Blade\x94\nDamage=40\nEND\n"
    )
    cp1252_out = tmp_path / "cp1252_out.ini"
    ini.format_ini(
        cp1252_src, output_path=cp1252_out, options=ini.IniFormatOptions.canonical()
    )
    assert b"\x93\xc9omer \x97 Blade\x94" in cp1252_out.read_bytes()
    assert ini.parse_ini(cp1252_out, strict=True).source_encoding == "cp1252"

    utf16_out = tmp_path / "utf16_out.ini"
    ini.format_ini(
        "le.ini",
        output_path=utf16_out,
        file_content="Weapon Bow\nDamage=25\nEND\n".encode("utf-16"),
        normalize_end_tokens=True,
    )
    assert utf16_out.read_bytes().startswith(b"\xff\xfe")

    fallback_out = tmp_path / "fallback.ini"
    with pytest.warns(UserWarning, match="falling back to 'utf-8'"):
        ini.format_ini(
            "pl.ini",
            output_path=fallback_out,
            file_content="Weapon Miecz ; Łódź\nEnd\n",
            encoding="cp1252",
        )
    assert "Łódź" in fallback_out.read_text(encoding="utf-8")


def test_format_ini_atomic_file_output_and_cleanup_on_failure(
    tmp_path: Path,
    sample_ini_file: Path,
    malformed_ini_file: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify format_ini writes atomically to disk and cleans up .lotm_tmp on failure."""
    out_formatted = tmp_path / "formatted_out" / "hero.ini"
    ini.format_ini(sample_ini_file, output_path=out_formatted, strict=True)
    assert out_formatted.is_file()

    with pytest.raises(ini.IniIoError):
        ini.format_ini(tmp_path / "missing_input.ini")

    strict_fail_dest = tmp_path / "formatted_out" / "strict_fail.ini"
    with pytest.raises(ini.IniParseError):
        ini.format_ini(malformed_ini_file, output_path=strict_fail_dest, strict=True)
    assert not strict_fail_dest.exists()

    fail_dest = tmp_path / "formatted_out" / "atomic_fail.ini"
    created_tmp: list[Path] = []

    def _mock_replace_fail(src: os.PathLike[str], dst: os.PathLike[str]) -> None:
        src_path = Path(src)
        assert src_path.is_file()
        created_tmp.append(src_path)
        raise OSError("Simulated atomic rename failure")

    with monkeypatch.context() as m:
        m.setattr(os, "replace", _mock_replace_fail)
        with pytest.raises(OSError, match="Simulated atomic rename failure"):
            ini.format_ini(sample_ini_file, output_path=fail_dest, strict=True)

    assert len(created_tmp) == 1
    assert not created_tmp[0].exists()
    assert not fail_dest.exists()

    leftovers = list((tmp_path / "formatted_out").glob("*.lotm_tmp"))
    assert leftovers == []


def test_check_ini_format_clean_dirty_disk_str_buffer_and_style_options(
    tmp_path: Path,
) -> None:
    """Verify check_ini_format across clean, dirty, disk, BOM/CRLF str, bytes buffer, and style options."""
    clean_text = "Armor A\n    Armor = DEFAULT 10%\nEnd\n\n"
    ok_clean, diff_clean = ini.check_ini_format("clean.ini", file_content=clean_text)
    assert ok_clean is True
    assert diff_clean == ""

    # BOM and CRLF/CR line endings normalize cleanly against formatted LF output
    bom_crlf = "\ufeffArmor A\r\n    Armor = DEFAULT 10%\r\nEnd\r\n\r\n"
    ok_bom, diff_bom = ini.check_ini_format("bom.ini", file_content=bom_crlf)
    assert ok_bom is True
    assert diff_bom == ""

    # Dirty string produces a unified diff with file headers
    dirty_text = "Armor A\nArmor=DEFAULT 10%\nEND\n"
    ok_dirty, diff_dirty = ini.check_ini_format(
        "dirty.ini",
        file_content=dirty_text,
        normalize_end_tokens=True,
        normalize_statement_equals=True,
    )
    assert ok_dirty is False
    assert "--- dirty.ini (original)" in diff_dirty
    assert "+++ dirty.ini (formatted)" in diff_dirty
    assert "-END" in diff_dirty
    assert "+End" in diff_dirty
    assert "+    Armor = DEFAULT 10%" in diff_dirty

    # Bytes / memoryview buffer inputs
    ok_buf_clean, diff_buf_clean = ini.check_ini_format(
        "buf.ini", file_content=clean_text.encode("utf-8")
    )
    assert (ok_buf_clean, diff_buf_clean) == (True, "")

    ok_buf_dirty, diff_buf_dirty = ini.check_ini_format(
        "buf.ini",
        file_content=memoryview(b"Armor A\n  Armor = DEFAULT 10%\nEND\n"),
        options=ini.IniFormatOptions.canonical(),
    )
    assert ok_buf_dirty is False
    assert "+End" in diff_buf_dirty

    # Disk files (clean and dirty)
    clean_disk = tmp_path / "disk_clean.ini"
    clean_disk.write_text(clean_text, encoding="utf-8")
    assert ini.check_ini_format(clean_disk) == (True, "")

    dirty_disk = tmp_path / "disk_dirty.ini"
    dirty_disk.write_text(
        "Object GondorGuard\n    Draw W3DScriptedModelDraw ModuleTag_01\n    End\nEnd\n\n",
        encoding="utf-8",
    )
    assert ini.check_ini_format(dirty_disk) == (True, "")
    ok_enforced, diff_enforced = ini.check_ini_format(dirty_disk, enforce_equals=True)
    assert ok_enforced is False
    assert "+    Draw = W3DScriptedModelDraw ModuleTag_01" in diff_enforced


def test_repair_ini_and_construct_file_repair_safe_unsafe_encoding_and_atomic_cleanup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify repair_ini and ConstructFile.repair across safe, unsafe, encoding, options, and atomic failure."""
    broken_payload = (
        "Object = MoriaDebrisPileA (Rocks)\n"
        "    Draw W3DScriptedModelDraw ModuleTag_01\n"
        "        Damage=50\n"
        "    End\n"
        "END\n"
        "End ; stray close\n"
        "BeginScript OrphanScript\n"
        "    x = 1\n"
    )

    # Direct ConstructFile.repair(unsafe=False) repairs structural/equals issues only
    safe_doc = ini.parse_ini("broken.ini", strict=False, file_content=broken_payload)
    safe_repairs = safe_doc.repair(unsafe=False)
    assert [r.code for r in safe_repairs] == [
        "unexpected-equals",
        "missing-equals",
        "stray-end",
        "unclosed-block",
    ]
    safe_rendered = safe_doc.print()
    assert "Object MoriaDebrisPileA (Rocks)\n" in safe_rendered
    assert "    Draw = W3DScriptedModelDraw ModuleTag_01\n" in safe_rendered
    assert "; [lotm] End ; stray close\n" in safe_rendered
    assert "EndScript\n" in safe_rendered

    # Direct ConstructFile.repair(unsafe=True) also moves excess header tokens into inline comment
    unsafe_doc = ini.parse_ini("broken.ini", strict=False, file_content=broken_payload)
    unsafe_repairs = unsafe_doc.repair(unsafe=True)
    assert [r.code for r in unsafe_repairs] == [
        "arity-mismatch",
        "unexpected-equals",
        "missing-equals",
        "stray-end",
        "unclosed-block",
    ]
    unsafe_rendered = unsafe_doc.print()
    assert "Object MoriaDebrisPileA ; (Rocks)\n" in unsafe_rendered

    # repair_ini in-memory with safe vs unsafe and options merging
    base_opts = ini.IniFormatOptions(indent="  ", normalize_end_tokens=True)
    repaired_safe, repairs_safe = ini.repair_ini(
        "broken.ini",
        file_content=broken_payload,
        unsafe=False,
        options=base_opts,
        normalize_statement_equals=True,
    )
    assert [r.code for r in repairs_safe] == [
        "unexpected-equals",
        "missing-equals",
        "stray-end",
        "unclosed-block",
    ]
    assert "Object MoriaDebrisPileA (Rocks)\n" in repaired_safe
    assert "    Damage = 50\n" in repaired_safe
    assert "End\n" in repaired_safe

    repaired_unsafe, repairs_unsafe = ini.repair_ini(
        "broken.ini",
        file_content=broken_payload,
        unsafe=True,
        options=ini.IniFormatOptions.canonical(),
    )
    assert any(r.code == "arity-mismatch" for r in repairs_unsafe)
    assert "Object MoriaDebrisPileA ; (Rocks)\n" in repaired_unsafe

    # Encoding preservation (CP1252) vs explicit UTF-8 encoding with atomic output_path
    cp1252_src = tmp_path / "cp1252_broken.ini"
    cp1252_src.write_bytes(b"Weapon Sword ; \x93\xc9omer \x97 Blade\x94\nDamage = 40\n")

    preserved_out = tmp_path / "repair_out" / "preserved.ini"
    _, preserved_repairs = ini.repair_ini(cp1252_src, output_path=preserved_out)
    assert [r.code for r in preserved_repairs] == ["unclosed-block"]
    assert b"\x93\xc9omer \x97 Blade\x94" in preserved_out.read_bytes()
    assert ini.parse_ini(preserved_out, strict=True).source_encoding == "cp1252"

    utf8_out = tmp_path / "repair_out" / "explicit_utf8.ini"
    ini.repair_ini(cp1252_src, output_path=utf8_out, encoding="utf-8")
    assert "\u201c\xc9omer \u2014 Blade\u201d" in utf8_out.read_text(encoding="utf-8")
    assert ini.parse_ini(utf8_out, strict=True).source_encoding == "utf-8"

    # Atomic temp-file cleanup when os.replace raises OSError
    fail_dest = tmp_path / "repair_out" / "repair_atomic_fail.ini"
    created_tmp: list[Path] = []

    def _mock_replace_fail(src: os.PathLike[str], dst: os.PathLike[str]) -> None:
        src_path = Path(src)
        assert src_path.is_file()
        created_tmp.append(src_path)
        raise OSError("Simulated repair atomic rename failure")

    with monkeypatch.context() as m:
        m.setattr(os, "replace", _mock_replace_fail)
        with pytest.raises(OSError, match="Simulated repair atomic rename failure"):
            ini.repair_ini(cp1252_src, output_path=fail_dest)

    assert len(created_tmp) == 1
    assert not created_tmp[0].exists()
    assert not fail_dest.exists()
    assert list((tmp_path / "repair_out").glob("*.lotm_tmp")) == []


def test_construct_file_repair_preserves_live_statement_proxy_stability() -> None:
    """Verify replacing stray End via repair() retires the old StatementNode safely for live Python proxies."""
    doc = ini.parse_ini(
        "stray_proxy.ini",
        file_content="Object UnitA\nEnd\nEnd ; root stray\n",
    )
    blk = doc[0]
    assert isinstance(blk, ini.ConstructLevel)
    blk.append(ini.StatementNode("END", "; nested stray"))

    root_stmt = doc[1]
    nested_stmt = blk[0]
    assert isinstance(root_stmt, ini.StatementNode)
    assert isinstance(nested_stmt, ini.StatementNode)

    repairs = doc.repair(unsafe=False)
    assert [r.code for r in repairs] == ["stray-end", "stray-end"]
    assert isinstance(doc[1], ini.CommentNode)
    assert isinstance(blk[0], ini.CommentNode)
    assert doc[1].text == "; [lotm] End ; root stray"
    assert blk[0].text == "; [lotm] END ; nested stray"

    # Live Python references obtained before repair() must remain safe and intact
    assert root_stmt.text == "End"
    assert root_stmt.comment == "; root stray"
    assert nested_stmt.text == "END"
    assert nested_stmt.comment == "; nested stray"


def test_ini_format_scripts_options_and_lua_script_warnings() -> None:
    """Verify IniFormatOptions.canonical().format_scripts, lua_options overrides, ScriptNode/ConstructLevel/ConstructFile.print warnings, and format/check/repair integration."""
    default_opts = ini.IniFormatOptions()
    assert default_opts.format_scripts is False
    assert default_opts.lua_options is None

    canon_opts = ini.IniFormatOptions.canonical()
    assert canon_opts.format_scripts is True
    assert canon_opts.lua_options is None

    custom_lua_opts = lua.LuaFormatOptions(
        indent="  ",
        expand_single_line_blocks=True,
        normalize_operator_spacing=True,
        normalize_comments=True,
        allow_ini_comments=True,
    )

    raw_ini = (
        "Object GondorGuard\n"
        "    BeginScript InitTag\n"
        "        ;tight comment\n"
        '        if x==1 then CurDrawableShowSubObject("AXE") end\n'
        "    EndScript\n"
        "End\n"
    )
    doc = ini.parse_ini("script_fmt.ini", strict=True, file_content=raw_ini)
    blk = doc[0]
    assert isinstance(blk, ini.ConstructLevel)
    script_node = blk[0]
    assert isinstance(script_node, ini.ScriptNode)

    opts_with_lua = ini.IniFormatOptions(
        format_scripts=True,
        lua_options=custom_lua_opts,
    )
    doc_printed = doc.print(opts_with_lua)
    assert "    ; tight comment\n" in doc_printed
    assert "    if x == 1 then\n" in doc_printed
    assert '      CurDrawableShowSubObject("AXE")\n' in doc_printed
    assert "    end\n" in doc_printed

    blk_printed = blk.print(options=opts_with_lua)
    assert '      CurDrawableShowSubObject("AXE")\n' in blk_printed

    script_printed = script_node.print(level=1, options=opts_with_lua)
    assert '      CurDrawableShowSubObject("AXE")\n' in script_printed

    # format_ini, check_ini_format, and repair_ini with format_scripts=True and lua_options=...
    formatted = ini.format_ini(
        "script_fmt.ini",
        file_content=raw_ini,
        format_scripts=True,
        lua_options=custom_lua_opts,
    )
    assert formatted == doc_printed

    ok_dirty, diff_dirty = ini.check_ini_format(
        "script_fmt.ini",
        file_content=raw_ini,
        format_scripts=True,
        lua_options=custom_lua_opts,
    )
    assert ok_dirty is False
    assert "+    if x == 1 then" in diff_dirty

    broken_with_script = (
        "Object GondorGuard\n"
        "    BeginScript InitTag\n"
        "        if x==1 then y() end\n"
        "    EndScript\n"
    )
    repaired_text, repairs = ini.repair_ini(
        "repair_script.ini",
        file_content=broken_with_script,
        format_scripts=True,
        lua_options=custom_lua_opts,
    )
    assert [r.code for r in repairs] == ["unclosed-block"]
    assert "    if x == 1 then\n" in repaired_text
    assert repaired_text.endswith("End\n\n")

    # Malformed BeginScript emits LuaScriptWarning on ScriptNode.print, ConstructLevel.print, and ConstructFile.print
    bad_script_ini = (
        "Object BrokenLuaUnit\n"
        "    BeginScript BadBody\n"
        "        local function inner()\n"
        "            return 1\n"
        "    EndScript\n"
        "End\n"
    )
    bad_doc = ini.parse_ini("bad_script.ini", strict=True, file_content=bad_script_ini)
    bad_blk = bad_doc[0]
    assert isinstance(bad_blk, ini.ConstructLevel)
    bad_script = bad_blk[0]
    assert isinstance(bad_script, ini.ScriptNode)

    printers: tuple[Callable[[], str], ...] = (
        lambda: bad_script.print(level=1, options=canon_opts),
        lambda: bad_blk.print(options=canon_opts),
        lambda: bad_doc.print(canon_opts),
    )
    for printer in printers:
        with pytest.warns(ini.LuaScriptWarning, match="BeginScript line"):
            rendered = printer()
        assert "local function inner()" in rendered

    with warnings.catch_warnings():
        warnings.simplefilter("error", ini.LuaScriptWarning)
        for printer in printers:
            with pytest.raises(ini.LuaScriptWarning):
                printer()
