"""
@file tests/python/ini/test_ini_parser.py
@brief Unit tests for lotm.ini.parser (parse_ini, recognize_structure, Buffer protocol, and legacy encodings).

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lotm import ini


def _find_builtin_group(l0_keyword: str) -> ini.DelimiterGroup:
    """Locate a built-in DelimiterGroup dynamically by an L0 delimiter keyword."""
    for idx in range(ini.DelimiterGroup.builtin_count()):
        grp = ini.DelimiterGroup.from_builtin(idx)
        if len(grp) > 0 and l0_keyword in grp[0]:
            return grp
    raise AssertionError(
        f"No built-in DelimiterGroup contains L0 keyword {l0_keyword!r}."
    )


def test_parse_ini_from_disk_and_strings(
    sample_ini_file: Path,
    sample_inc_file: Path,
    malformed_ini_file: Path,
) -> None:
    """Verify parse_ini on disk files, .inc files, in-memory strings, and .str rejection."""
    ini_doc = ini.parse_ini(sample_ini_file, strict=True)
    reconstructed = ini_doc.print()
    reparsed = ini.parse_ini(sample_ini_file, strict=True, file_content=reconstructed)
    assert reparsed.print() == reconstructed

    inc_doc = ini.parse_ini(sample_inc_file, strict=True)
    assert inc_doc.start_level == 2
    assert len(inc_doc) == 1

    lenient_doc = ini.parse_ini(malformed_ini_file, strict=False)
    assert len(lenient_doc.errors) == 2

    with pytest.raises(ini.IniParseError):
        ini.parse_ini(malformed_ini_file, strict=True)

    with pytest.raises(ini.IniParseError, match="invalid"):
        ini.parse_ini("lotr.str", file_content='OBJECT:Unit\n    "Soldier"\nEnd\n')


def test_buffer_protocol_ingestion() -> None:
    """Verify recognize_structure and parse_ini correctly process zero-copy Buffer objects."""
    g_object = _find_builtin_group("Object")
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
    assert delims_str == g_object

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


def test_utf8_bom_and_cp1252_encoding_fallback(tmp_path: Path) -> None:
    """Verify UTF-8 BOM stripping and Windows-1252 fallback across disk and Buffer APIs."""
    # UTF-8 with BOM on disk
    bom_ini_path = tmp_path / "bom_unit.ini"
    bom_ini_path.write_bytes(b"\xef\xbb\xbfObject GondorArcher\n    Side = Men\nEnd\n")
    bom_doc = ini.parse_ini(bom_ini_path, strict=True)
    assert len(bom_doc) == 1
    assert isinstance(bom_doc[0], ini.ConstructLevel)
    assert bom_doc[0].delimiter == "Object"
    assert bom_doc[0].args == ["GondorArcher"]
    assert bom_doc[0].property == ""
    assert not bom_doc[0].has_equals

    # Windows-1252 encoded .ini payloads (smart quotes 0x93/0x94, Euro 0x80, é 0xE9)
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


def test_structured_value_delimiters_parsing_and_recognition() -> None:
    """Verify recognize_structure and parse_ini for G_OBJECT optional wrappers, split FX groups, and StructuredValue rules."""
    g_single = _find_builtin_group("Armor")
    g_object = _find_builtin_group("Object")
    g_fx_list = _find_builtin_group("FXList")
    g_fx_ps = _find_builtin_group("FXParticleSystem")
    g_skirmish = _find_builtin_group("SkirmishAIData")

    # Split and reorganized built-in groups recognize cleanly at level 0 / level 1
    crate_delims, crate_lvl = ini.recognize_structure(
        "crate.ini", "CrateData HealCrate\nEnd\n"
    )
    assert crate_delims == g_single
    assert crate_lvl == 0

    fx_list_delims, fx_list_lvl = ini.recognize_structure(
        "fxlist.ini", "FXList FX_Test\nEnd\n"
    )
    assert fx_list_delims == g_fx_list
    assert fx_list_lvl == 0

    fx_ps_delims, fx_ps_lvl = ini.recognize_structure(
        "fxps.ini", "FXParticleSystem SmokeFX\nEnd\n"
    )
    assert fx_ps_delims == g_fx_ps
    assert fx_ps_lvl == 0

    alpha_delims, alpha_lvl = ini.recognize_structure(
        "fx_snippet.inc", "Alpha = Default\nEnd\n"
    )
    assert alpha_delims == g_fx_ps
    assert alpha_lvl == 1

    for ai_sample in (
        "SkirmishAIData\nEnd\n",
        "AIDozerAssignment Dozer1\nEnd\n",
        "AIBase MenBase\nEnd\n",
        "ArmyDefinition GondorArmy\nEnd\n",
    ):
        ai_delims, ai_lvl = ini.recognize_structure("skirmishaidata.ini", ai_sample)
        assert ai_delims == g_skirmish
        assert ai_lvl == 0

    # .inc files starting with optional wrappers or module blocks map to logical start_level 1
    for wrapper_sample in (
        "AddModule\nEnd\n",
        "ReplaceModule ModTag\nEnd\n",
        "InheritableModule\nEnd\n",
        "Draw = W3DScriptedModelDraw ModTag\nEnd\n",
    ):
        delims, start_lvl = ini.recognize_structure("wrapper.inc", wrapper_sample)
        assert delims == g_object
        assert start_lvl == 1

    # .inc files starting with G_OBJECT StructuredValue blocks map to logical start_level 2
    for sample in (
        "AddEmotion = OVERRIDE\nEnd\n",
        "CustomEmotion = OVERRIDE ExtraTag\nEnd\n",
        "Size = FCurve TopCurve\nEnd\n",
        "Color FCurve\nEnd\n",
    ):
        delims, start_lvl = ini.recognize_structure("snippet.inc", sample)
        assert delims == g_object
        assert start_lvl == 2

    # .ini files only inspect level 0, so inner StructuredValue lines do not trigger recognition
    ini_delims, ini_lvl = ini.recognize_structure("only.ini", "Size = FCurve\nEnd\n")
    assert ini_delims is None
    assert ini_lvl == 0

    # Parse arbitrary keys with and without '=' inside a G_OBJECT Object/Behavior hierarchy
    payload = (
        "Object GondorHero\n"
        "    Behavior = EmotionTrackerUpdate ModuleTag_Emotion\n"
        "        AddEmotion = OVERRIDE Tag0\n"
        "            Duration = 5000\n"
        "        End\n"
        "        CustomEmotion OVERRIDE Tag1\n"
        "            Duration = 1000\n"
        "        End\n"
        "        Size = FCurve\n"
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


def test_parse_ini_source_encoding_detection(tmp_path: Path) -> None:
    """Verify ConstructFile.source_encoding across UTF-8, UTF-8-SIG, CP1252, UTF-16LE, and UTF-16BE."""
    assert (
        ini.parse_ini(
            "a.ini", strict=True, file_content="Weapon A\nEnd\n"
        ).source_encoding
        == "utf-8"
    )
    assert (
        ini.parse_ini(
            "sig.ini", strict=True, file_content=b"\xef\xbb\xbfWeapon A\nEnd\n"
        ).source_encoding
        == "utf-8-sig"
    )
    assert (
        ini.parse_ini(
            "cp.ini", strict=True, file_content=b"Weapon A ; \x93\xc9omer\x94\nEnd\n"
        ).source_encoding
        == "cp1252"
    )

    le_path = tmp_path / "le.ini"
    le_path.write_bytes("Weapon Sword\n    Damage = 40\nEnd\n".encode("utf-16"))
    le_doc = ini.parse_ini(le_path, strict=True)
    assert le_doc.source_encoding == "utf-16-le"
    sword = le_doc.find_block("Weapon", "Sword")
    assert sword is not None
    assert sword.get_value("Damage") == "40"

    be_bytes = b"\xfe\xff" + "Weapon Bow\n    Damage = 30\nEnd\n".encode("utf-16-be")
    be_doc = ini.parse_ini("be.ini", strict=True, file_content=be_bytes)
    assert be_doc.source_encoding == "utf-16-be"
    bow = be_doc.find_block("Weapon", "Bow")
    assert bow is not None
    assert bow.get_value("Damage") == "30"


def test_parse_ini_io_security_and_arity_warnings(tmp_path: Path) -> None:
    """Verify IniIoError on missing files, IniSecurityError on depth/size limits, and arity/equals warnings."""
    missing = tmp_path / "does_not_exist.ini"
    with pytest.raises(ini.IniIoError):
        ini.parse_ini(missing)
    with pytest.raises(ini.IniIoError):
        ini.ConstructFile(missing)
    with pytest.raises(ini.IniIoError):
        ini.recognize_structure(missing)

    # Exceeding MAX_INI_DEPTH with nested blocks raises IniSecurityError
    deep_levels = [[f"Lvl{i}"] for i in range(ini.MAX_INI_DEPTH + 2)]
    deep_group = ini.DelimiterGroup(deep_levels)
    deep_lines = [f"Lvl{i}" for i in range(ini.MAX_INI_DEPTH + 1)] + [
        "End" for _ in range(ini.MAX_INI_DEPTH + 1)
    ]
    with pytest.raises(ini.IniSecurityError, match="Maximum INI depth"):
        ini.ConstructFile(
            name="too_deep.ini",
            delimiters=[deep_group],
            start_level=0,
            strict=True,
            file_content="\n".join(deep_lines) + "\n",
        )

    # Reaching MAX_INI_DEPTH then opening BeginScript also raises IniSecurityError
    script_deep_lines = (
        [f"Lvl{i}" for i in range(ini.MAX_INI_DEPTH)]
        + ["BeginScript", "EndScript"]
        + ["End" for _ in range(ini.MAX_INI_DEPTH)]
    )
    with pytest.raises(ini.IniSecurityError, match="Maximum INI depth"):
        ini.ConstructFile(
            name="script_too_deep.ini",
            delimiters=[deep_group],
            start_level=0,
            strict=True,
            file_content="\n".join(script_deep_lines) + "\n",
        )

    # Exceeding MAX_INI_FILE_SIZE raises IniSecurityError on both parse_ini and recognize_structure
    oversized_buf = b" " * (ini.MAX_INI_FILE_SIZE + 1)
    with pytest.raises(ini.IniSecurityError):
        ini.parse_ini("oversized.ini", file_content=oversized_buf)
    with pytest.raises(ini.IniSecurityError):
        ini.recognize_structure("oversized.ini", oversized_buf)

    # Arity mismatch warnings and unexpected '=' warnings
    warn_payload = (
        "Object = BadEqualsHero\n"
        "    Draw =\n"
        "    End\n"
        "    Draw = W3DScriptedModelDraw\n"
        "        DefaultModelConditionState UnexpectedArg\n"
        "        End\n"
        "        AnimationState = MOVING ATTACKING DAMAGED\n"
        "        End\n"
        "    End\n"
        "End\n"
    )
    warn_doc = ini.parse_ini("arity_warns.ini", strict=True, file_content=warn_payload)
    assert warn_doc.errors == []
    assert any(
        "unexpected '=' after delimiter 'Object'" in w for w in warn_doc.warnings
    )
    assert any("unexpected '=' after delimiter 'Draw'" in w for w in warn_doc.warnings)
    assert any(
        "arity mismatch for delimiter 'Draw' (expected 2, got 0)" in w
        for w in warn_doc.warnings
    )
    assert any(
        "arity mismatch for delimiter 'Draw' (expected 2, got 1)" in w
        for w in warn_doc.warnings
    )
    assert any(
        "arity mismatch for delimiter 'DefaultModelConditionState' (expected 0, got 1)"
        in w
        for w in warn_doc.warnings
    )
    assert not any("AnimationState" in w for w in warn_doc.warnings)

    # Verify Zero-arity mismatch explicitly on GameData (Arity.Zero) and One-arity mismatch on Armor (Arity.One)
    arity_doc = ini.parse_ini(
        "single_arity.ini",
        strict=True,
        file_content="GameData ExtraArg\nEnd\nArmor\nEnd\n",
    )
    assert any(
        "arity mismatch for delimiter 'GameData' (expected 0, got 1)" in w
        for w in arity_doc.warnings
    )
    assert any(
        "arity mismatch for delimiter 'Armor' (expected 1, got 0)" in w
        for w in arity_doc.warnings
    )
