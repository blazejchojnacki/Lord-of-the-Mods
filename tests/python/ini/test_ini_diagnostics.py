"""
@file tests/python/ini/test_ini_diagnostics.py
@brief Unit tests for lotm.ini.diagnostics (scan_ini, inspect_ini, and IniInspectionReport).

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lotm import ini, lua
from lotm.ini.diagnostics import _discover_scan_targets


def test_scan_ini_across_files_and_directories(
    tmp_path: Path,
    sample_ini_file: Path,
    malformed_ini_file: Path,
    ini_mod_directory: Path,
) -> None:
    """Verify scan_ini across missing paths, single files, warnings, fatal parse errors, and directory trees."""
    with pytest.raises(ini.IniIoError, match="Target path does not exist") as exc_info:
        ini.scan_ini(tmp_path / "nonexistent_dir")
    assert isinstance(exc_info.value, ini.IniError)

    single_scan = ini.scan_ini(sample_ini_file, strict=True)
    assert single_scan == {sample_ini_file: []}

    broken_scan = ini.scan_ini(malformed_ini_file, strict=False)
    assert len(broken_scan[malformed_ini_file]) == 2

    with pytest.raises(ini.IniParseError):
        ini.scan_ini(malformed_ini_file, strict=True)

    # Non-strict scan captures fatal IniError subclasses (unsupported ext + security bounds) without aborting
    bad_ext = tmp_path / "notes.txt"
    bad_ext.write_text("plain text", encoding="utf-8")
    fatal_scan = ini.scan_ini(bad_ext, strict=False)
    assert len(fatal_scan[bad_ext]) == 1
    assert "Fatal error while processing" in fatal_scan[bad_ext][0]

    bounds_file = tmp_path / "overlong_bounds.ini"
    bounds_file.write_text(
        f"Object {'X' * (ini.SAGE_MAX_BLOCK_NAME_LEN + 5)}\nEnd\n",
        encoding="utf-8",
    )
    security_scan = ini.scan_ini(bounds_file, strict=False)
    assert len(security_scan[bounds_file]) == 1
    assert "Fatal error while processing" in security_scan[bounds_file][0]
    with pytest.raises(ini.IniSecurityError):
        ini.scan_ini(bounds_file, strict=True)

    # Warnings are omitted by default, included when include_warnings=True, and raise under warn_as_error=True
    warn_file = tmp_path / "missing_equals.ini"
    warn_file.write_text(
        "Object GondorGuard\n    Draw W3DScriptedModelDraw ModuleTag_01\n    End\nEnd\n",
        encoding="utf-8",
    )
    assert ini.scan_ini(warn_file) == {warn_file: []}

    with_warnings = ini.scan_ini(warn_file, include_warnings=True)
    assert len(with_warnings[warn_file]) == 1
    assert "missing '='" in with_warnings[warn_file][0]

    with pytest.raises(ini.IniParseError, match="treated as error"):
        ini.scan_ini(warn_file, warn_as_error=True)

    # scan_ini on directory discovers .ini and .inc only (ignoring .str and .txt)
    dir_scan = ini.scan_ini(ini_mod_directory, strict=True)
    assert len(dir_scan) == 2
    assert all(errs == [] for errs in dir_scan.values())


def test_inspect_ini_across_ini_and_buffers(
    tmp_path: Path,
    sample_ini_file: Path,
) -> None:
    """Verify inspect_ini report fields including schemas, missing-file IniIoError, and warnings across .ini and Buffer inputs."""
    with pytest.raises(ini.IniIoError):
        ini.inspect_ini(tmp_path / "missing_inspect.ini")

    ini_report = ini.inspect_ini(sample_ini_file, strict=True)
    assert ini_report.file_type == ".ini"
    assert ini_report.start_level == 0
    assert ini_report.define_count == 1
    assert ini_report.include_count == 2
    assert ini_report.block_counts == {"BeginScript": 1, "Object": 1}
    assert ini_report.errors == []
    assert ini_report.warnings == []
    assert ini_report.schemas == ["Object"]

    # inspect_ini on multi-schema binary Buffer
    buf_report = ini.inspect_ini(
        "mixed.ini",
        strict=True,
        file_content=(
            b"Armor HeroArmor\nEnd\nWeapon GondorSword\n    Damage = 40\nEnd\n"
        ),
    )
    assert buf_report.block_counts == {"Armor": 1, "Weapon": 1}
    assert buf_report.schemas == ["SingleLevel", "Weapon"]

    # inspect_ini on file with standalone statement (no recognized schema)
    no_block_report = ini.inspect_ini(
        "extensionless.ini",
        file_content="StandaloneStmt = 1\n",
    )
    assert no_block_report.block_counts == {}
    assert no_block_report.total_top_level_items == 1
    assert no_block_report.schemas == []

    # inspect_ini surfaces style warnings and raises under warn_as_error=True
    warn_content = (
        "Object GondorGuard\n    Draw W3DScriptedModelDraw ModuleTag_01\n    End\nEnd\n"
    )
    warn_report = ini.inspect_ini("warn.ini", strict=True, file_content=warn_content)
    assert warn_report.schemas == ["Object"]
    assert len(warn_report.warnings) == 1
    assert "missing '='" in warn_report.warnings[0]

    with pytest.raises(ini.IniParseError, match="treated as error"):
        ini.inspect_ini(
            "warn.ini", strict=True, warn_as_error=True, file_content=warn_content
        )


def test_ini_diagnostic_properties_equality_and_repr() -> None:
    """Verify IniDiagnostic properties, value equality, inequality, and repr output."""
    diags_a = ini.validate_ini("Armor.ini", file_content="Armor HeroArmor\n")
    diags_b = ini.validate_ini("Armor.ini", file_content="Armor HeroArmor\n")
    diags_other = ini.validate_ini(
        "Object.ini",
        file_content="Object MoriaDebrisPileA (Rocks)\nEnd\n",
    )

    assert len(diags_a) == 1
    diag = diags_a[0]
    assert isinstance(diag, ini.IniDiagnostic)
    assert "Unclosed 'Armor' block" in diag.message
    assert diag.severity == "error"
    assert diag.line == 1
    assert diag.column == 1
    assert diag.code == "unclosed-block"

    assert diag == diags_b[0]
    assert diag != diags_other[0]

    rendered_repr = repr(diag)
    assert "IniDiagnostic" in rendered_repr
    assert "unclosed-block" in rendered_repr


def test_validate_ini_and_construct_file_validate_all_diagnostic_kinds(
    tmp_path: Path,
    sample_ini_file: Path,
    malformed_ini_file: Path,
) -> None:
    """Verify validate_ini and ConstructFile.validate across disk, str, bytes, memoryview, and all diagnostic codes."""
    # Clean disk file produces no diagnostics
    assert ini.validate_ini(sample_ini_file) == []

    # Malformed disk file surfaces stray-end and unclosed-block in document order
    disk_diags = ini.validate_ini(malformed_ini_file)
    assert [(d.code, d.severity) for d in disk_diags] == [
        ("stray-end", "error"),
        ("unclosed-block", "error"),
    ]

    # Unsupported extension or missing file propagates IniParseError / IniIoError
    with pytest.raises(ini.IniIoError):
        ini.validate_ini(tmp_path / "does_not_exist.ini")
    bad_ext = tmp_path / "bad.txt"
    bad_ext.write_text("Armor A\nEnd\n", encoding="utf-8")
    with pytest.raises(ini.IniParseError):
        ini.validate_ini(bad_ext)

    # str, bytes, and memoryview inputs produce identical diagnostics
    payload = "Armor HeroArmor\n    Armor = DEFAULT 10%\n"
    str_diags = ini.validate_ini("armor.ini", file_content=payload)
    bytes_diags = ini.validate_ini("armor.ini", file_content=payload.encode("utf-8"))
    mv_diags = ini.validate_ini(
        "armor.ini", file_content=memoryview(payload.encode("utf-8"))
    )
    assert str_diags == bytes_diags == mv_diags
    assert len(str_diags) == 1
    assert str_diags[0].code == "unclosed-block"

    # Unclosed BeginScript block
    script_diags = ini.validate_ini(
        "script.ini",
        file_content="BeginScript TopScript\n    x = 1\n",
    )
    assert [(d.code, d.severity) for d in script_diags] == [("unclosed-block", "error")]
    assert "BeginScript" in script_diags[0].message

    # Missing '=', unexpected '=', and arity mismatch warnings
    warn_payload = (
        "Object = GondorSoldier\n"
        "    Draw W3DScriptedModelDraw ModuleTag_01\n"
        "    End\n"
        "End\n"
        "Object MoriaDebrisPileA (Rocks)\n"
        "End\n"
    )
    warn_doc = ini.parse_ini("warnings.ini", strict=False, file_content=warn_payload)
    warn_diags = warn_doc.validate()
    assert warn_diags == ini.validate_ini("warnings.ini", file_content=warn_payload)
    assert [(d.code, d.severity) for d in warn_diags] == [
        ("unexpected-equals", "warning"),
        ("missing-equals", "warning"),
        ("arity-mismatch", "warning"),
    ]

    # Invalid root and nested blocks detected via post-mutation ConstructFile.validate()
    mutated = ini.parse_ini(
        "nested.ini",
        strict=True,
        file_content="Object GondorSoldier\n    Side = Men\nEnd\n",
    )
    root_obj = mutated[0]
    assert isinstance(root_obj, ini.ConstructLevel)
    root_obj.append(ini.ConstructLevel("Armor", ["InvalidChild"], end_token="End"))
    mutated.append(ini.ConstructLevel("NotARootBlock", ["BadRoot"], end_token="End"))
    nesting_diags = mutated.validate()
    assert [(d.code, d.severity) for d in nesting_diags] == [
        ("invalid-nesting", "error"),
        ("invalid-nesting", "error"),
    ]


def test_discover_scan_targets_recursive_and_non_recursive(tmp_path: Path) -> None:
    """Verify _discover_scan_targets honors recursive=True vs recursive=False."""
    root = tmp_path / "scan_tree"
    nested = root / "sub"
    nested.mkdir(parents=True)

    top_ini = root / "top.ini"
    top_inc = root / "top.inc"
    nested_ini = nested / "deep.ini"
    nested_inc = nested / "deep.inc"
    top_ini.write_text("Armor A\nEnd\n", encoding="utf-8")
    top_inc.write_text("ArmorSet\nEnd\n", encoding="utf-8")
    nested_ini.write_text("Armor B\nEnd\n", encoding="utf-8")
    nested_inc.write_text("ArmorSet\nEnd\n", encoding="utf-8")
    (root / "ignore.txt").write_text("ignored", encoding="utf-8")
    (nested / "ignore.str").write_text('GUI:X\n    "X"\nEnd\n', encoding="utf-8")

    non_recursive = _discover_scan_targets(root, recursive=False)
    assert non_recursive == sorted([top_ini, top_inc])

    recursive = _discover_scan_targets(root, recursive=True)
    assert recursive == sorted([top_ini, top_inc, nested_ini, nested_inc])


def test_validate_ini_and_construct_file_validate_embedded_lua_scripts() -> None:
    """Verify validate_scripts=True default, validate_scripts=False opt-out, and lua_dialect in ConstructFile.validate and validate_ini."""
    ini_with_bad_lua = (
        "Object GondorHero\n"
        "    BeginScript InitTag\n"
        "        ; SAGE INI comment is allowed in BeginScript\n"
        "        local function helper()\n"
        "            return 0xFF\n"
        "        end\n"
        "    EndScript\n"
        "End\n"
    )
    doc = ini.parse_ini("hero.ini", strict=True, file_content=ini_with_bad_lua)

    # Default validate_scripts=True reports lua-* compatibility errors with file-relative line numbers
    default_diags = doc.validate()
    assert default_diags == ini.validate_ini("hero.ini", file_content=ini_with_bad_lua)
    lua_codes = [d.code for d in default_diags]
    assert "lua-compat-local-function" in lua_codes
    assert "lua-compat-hex-literal" in lua_codes
    assert all(d.severity == "error" for d in default_diags)
    assert all(d.line >= 4 for d in default_diags)

    # Custom lua_dialect accepts enum or alias string and rejects unsupported dialects
    alias_diags = ini.validate_ini(
        "hero.ini", file_content=ini_with_bad_lua, lua_dialect="bfme2"
    )
    assert alias_diags == doc.validate(lua_dialect=lua.LuaDialect.Lua40)

    with pytest.raises(lua.LuaParseError, match="Unsupported Lua version/dialect"):
        ini.validate_ini("hero.ini", file_content=ini_with_bad_lua, lua_dialect="5.3")
    with pytest.raises(lua.LuaParseError, match="Unsupported Lua version/dialect"):
        doc.validate(lua_dialect="5.3")

    # validate_scripts=False skips embedded BeginScript Lua validation
    assert doc.validate(validate_scripts=False) == []
    assert (
        ini.validate_ini(
            "hero.ini", file_content=ini_with_bad_lua, validate_scripts=False
        )
        == []
    )
