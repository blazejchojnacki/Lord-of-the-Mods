"""
@file tests/python/strings/test_strings_diagnostics.py
@brief Unit tests for lotm.strings.diagnostics (scan_str, inspect_str, and scan_str_for_errors).

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lotm import strings


def test_scan_str_across_files_and_directories(
    tmp_path: Path,
    sample_str_file: Path,
    malformed_str_file: Path,
    str_mod_directory: Path,
) -> None:
    """Verify scan_str and scan_str_for_errors across missing paths, files, and directory trees."""
    with pytest.raises(strings.StrIoError, match="Target path does not exist"):
        strings.scan_str(tmp_path / "missing_dir")

    assert strings.scan_str(sample_str_file, strict=True) == {sample_str_file: []}
    assert strings.scan_str_for_errors(sample_str_file) == []

    broken_scan = strings.scan_str(malformed_str_file, strict=False)
    assert len(broken_scan[malformed_str_file]) == 3
    assert len(strings.scan_str_for_errors(malformed_str_file)) == 3

    with pytest.raises(strings.StrParseError):
        strings.scan_str(malformed_str_file, strict=True)

    # Non-strict scan captures fatal StrError (unsupported extension) without aborting
    bad_ext = tmp_path / "notes.txt"
    bad_ext.write_text("plain text", encoding="utf-8")
    fatal_scan = strings.scan_str(bad_ext, strict=False)
    assert len(fatal_scan[bad_ext]) == 1
    assert "Fatal error while processing" in fatal_scan[bad_ext][0]

    # Recursive vs non-recursive directory scanning
    rec_scan = strings.scan_str(str_mod_directory, recursive=True, strict=True)
    assert len(rec_scan) == 2
    assert all(errs == [] for errs in rec_scan.values())

    non_rec_scan = strings.scan_str(str_mod_directory, recursive=False, strict=True)
    assert list(non_rec_scan.keys()) == [str_mod_directory / "lotr.str"]


def test_inspect_str_across_disk_and_buffers(
    sample_str_file: Path, malformed_str_file: Path
) -> None:
    """Verify inspect_str summary counts, categories, Buffer inputs, and error reporting."""
    report = strings.inspect_str(sample_str_file, strict=True)
    assert report.file_path == sample_str_file
    assert report.entry_count == 3
    assert report.total_top_level_items == 4
    assert report.category_counts == {"OBJECT": 1, "GUI": 1, "CUSTOM_MOD": 1}
    assert report.errors == []

    buf_report = strings.inspect_str(
        "inline.str",
        strict=True,
        file_content=b'; header\n\nOBJECT:Sword\n    "Sword"\nEnd\n',
    )
    assert buf_report.entry_count == 1
    assert buf_report.total_top_level_items == 2
    assert buf_report.category_counts == {"OBJECT": 1}

    broken_report = strings.inspect_str(malformed_str_file, strict=False)
    assert len(broken_report.errors) == 3

    with pytest.raises(strings.StrParseError):
        strings.inspect_str(malformed_str_file, strict=True)
