"""
@file tests/python/ini/test_ini_formatter.py
@brief Unit tests for lotm.ini.formatter (format_ini, IniFormatOptions, normalization toggles, encoding preservation, and atomic writes).

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from lotm import ini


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
