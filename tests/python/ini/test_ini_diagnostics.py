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

from lotm import ini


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
