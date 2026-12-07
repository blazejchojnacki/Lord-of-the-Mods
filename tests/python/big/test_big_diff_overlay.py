"""
@file tests/python/big/test_big_diff_overlay.py
@brief Integration tests for lotm.big diffing, delta patching, and BigOverlay load-order emulation.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from lotm import big
from tests.python.big.conftest import record_progress


def test_diff_streaming_io_and_bounds_failures(tmp_path: Path) -> None:
    """Verify streaming diff propagates native IO and Format errors safely to Python."""
    base_path = tmp_path / "base.big"
    target_path = tmp_path / "target.big"

    base_path.write_bytes(big.pack_to_memory({"data/same_size.ini": b"1234"}))
    target_path.write_bytes(big.pack_to_memory({"data/same_size.ini": b"5678"}))

    # Truncate the target file physically to trigger streaming bounds check failure
    with open(target_path, "ab") as f:
        f.truncate(target_path.stat().st_size - 2)

    with pytest.raises(big.BigFormatError, match="Extraction bounds exceeded"):
        big.diff(base_path, target_path)


def test_diff_archives_and_error_handling(tmp_path: Path) -> None:
    """Verify diff() categorizes archive changes accurately and validates input paths."""
    base_path = tmp_path / "base.big"
    target_path = tmp_path / "target.big"

    base_path.write_bytes(
        big.pack_to_memory(
            {
                "data/weapon.ini": b"Damage=50",
                "data/armor.ini": b"Armor=100",
                "readme.txt": b"v1.0",
            }
        )
    )
    target_path.write_bytes(
        big.pack_to_memory(
            {
                "data/weapon.ini": b"Damage=75",
                "data/armor.ini": b"Armor=100",
                "data/new_unit.ini": b"Cost=200",
            }
        )
    )

    result = big.diff(base_path, target_path)
    assert result.has_differences
    assert "added=1" in repr(result)
    assert [e.name for e in result.added] == ["data\\new_unit.ini"]
    assert [e.name for e in result.removed] == ["readme.txt"]
    assert [e.name for e in result.modified] == ["data\\weapon.ini"]
    assert [e.name for e in result.unchanged] == ["data\\armor.ini"]

    # Compare open BigArchive instances directly via high-level big.diff() and BigDiff.compare()
    with big.BigArchive(base_path) as b_arc, big.BigArchive(target_path) as t_arc:
        high_level_res = big.diff(b_arc, t_arc, filter_pattern="*armor.ini")
        assert not high_level_res.has_differences
        assert not b_arc.closed
        assert not t_arc.closed

        filtered_res = big.BigDiff.compare(b_arc, t_arc, filter_pattern="*armor.ini")
        assert not filtered_res.has_differences

    with pytest.raises(FileNotFoundError, match="Base archive not found"):
        big.diff(tmp_path / "missing_base.big", target_path)

    with pytest.raises(FileNotFoundError, match="Target archive not found"):
        big.diff(base_path, tmp_path / "missing_target.big")


def test_diff_amplification_limit(tmp_path: Path) -> None:
    """Verify diff and create_patch bounds check amplification ratios."""
    base_archive = tmp_path / "zipbomb_base.big"
    target_archive = tmp_path / "safe_target.big"

    target_archive.write_bytes(big.pack_to_memory({"readme.txt": b"Safe"}))

    file_count = 50
    entry_name = b"A.txt\x00"
    entry_record_size = 4 + 4 + len(entry_name)
    header_size = 16 + (file_count * entry_record_size)
    payload_size = 1024 * 1024
    total_size = header_size + payload_size

    with open(base_archive, "wb") as f:
        f.write(b"BIG4")
        f.write(struct.pack("<I", total_size))
        f.write(struct.pack(">I", file_count))
        f.write(struct.pack(">I", header_size))

        for _ in range(file_count):
            f.write(struct.pack(">I", header_size))
            f.write(struct.pack(">I", payload_size))
            f.write(entry_name)

        f.write(b"X" * payload_size)

    with pytest.raises(big.BigSecurityError, match="amplification"):
        big.diff(base_archive, target_archive)


def test_create_patch_and_create_patch_to_memory(tmp_path: Path) -> None:
    """Verify delta patch generation to disk and memory packs only added and modified files."""
    base_path = tmp_path / "base.big"
    target_path = tmp_path / "target.big"
    patch_path = tmp_path / "delta_patch.big"

    base_path.write_bytes(
        big.pack_to_memory(
            {
                "data/weapon.ini": b"Damage=50",
                "data/armor.ini": b"Armor=100",
            }
        )
    )
    target_path.write_bytes(
        big.pack_to_memory(
            {
                "data/weapon.ini": b"Damage=75",
                "data/armor.ini": b"Armor=100",
                "data/new_unit.ini": b"Cost=200",
            }
        )
    )

    patch_cb_names: list[str] = []
    big.create_patch(
        base_path,
        target_path,
        patch_path,
        progress_callback=record_progress(patch_cb_names),
    )
    assert patch_path.is_file()
    assert patch_cb_names == ["data\\new_unit.ini", "data\\weapon.ini"]

    mem_cb_names: list[str] = []
    mem_patch = big.create_patch_to_memory(
        base_path,
        target_path,
        progress_callback=record_progress(mem_cb_names, None),
    )
    assert patch_path.read_bytes() == mem_patch
    assert mem_cb_names == patch_cb_names

    # Cooperative cancellation in create_patch and create_patch_to_memory
    with pytest.raises(big.BigArchiveError, match="cancelled"):
        big.create_patch(
            base_path,
            target_path,
            tmp_path / "cancelled_patch.big",
            progress_callback=lambda _: False,
        )

    with pytest.raises(big.BigArchiveError, match="cancelled"):
        big.create_patch_to_memory(
            base_path, target_path, progress_callback=lambda _: False
        )

    with big.BigArchive(patch_path) as patch_arc:
        names = [e.name for e in patch_arc.get_entries()]
        assert names == ["data\\new_unit.ini", "data\\weapon.ini"]
        assert patch_arc.read_entry("data/weapon.ini") == b"Damage=75"

    # Exercise BigArchive overloads and progress callbacks via high-level and low-level APIs
    cb_mem: list[str] = []
    cb_disk: list[str] = []
    direct_patch_path = tmp_path / "direct_patch.big"
    hl_patch_path = tmp_path / "hl_patch.big"
    with big.BigArchive(base_path) as b_arc, big.BigArchive(target_path) as t_arc:
        hl_raw = big.create_patch_to_memory(b_arc, t_arc)
        assert hl_raw == mem_patch
        big.create_patch(b_arc, t_arc, hl_patch_path)
        assert hl_patch_path.read_bytes() == mem_patch
        assert not b_arc.closed
        assert not t_arc.closed

        raw = big.BigDiff.create_patch_to_memory(
            b_arc,
            t_arc,
            progress_callback=record_progress(cb_mem),
        )
        assert raw == mem_patch
        big.BigDiff.create_patch(
            b_arc,
            t_arc,
            direct_patch_path,
            progress_callback=record_progress(cb_disk),
        )

    assert cb_mem == ["data\\new_unit.ini", "data\\weapon.ini"]
    assert cb_disk == cb_mem

    # Error handling for overwriting input archives, missing parent dir, and missing input archives
    with pytest.raises(ValueError, match="cannot overwrite an input archive"):
        big.create_patch(base_path, target_path, base_path)

    with pytest.raises(FileNotFoundError, match="does not exist"):
        big.create_patch(
            base_path, target_path, tmp_path / "missing_parent" / "patch.big"
        )

    missing = tmp_path / "missing.big"
    with pytest.raises(FileNotFoundError, match="Base archive not found"):
        big.create_patch(missing, target_path, patch_path)

    with pytest.raises(FileNotFoundError, match="Target archive not found"):
        big.create_patch(base_path, missing, patch_path)

    with pytest.raises(FileNotFoundError, match="Base archive not found"):
        big.create_patch_to_memory(missing, target_path)

    with pytest.raises(FileNotFoundError, match="Target archive not found"):
        big.create_patch_to_memory(base_path, missing)


def test_load_overlay_from_directory_and_archive_sequence(tmp_path: Path) -> None:
    """Verify SAGE load-order emulation across directories and explicit archive sequences."""
    arc1 = tmp_path / "01_ini.big"
    arc2 = tmp_path / "02_patch.big"

    arc1.write_bytes(
        big.pack_to_memory(
            {
                "data/weapon.ini": b"Damage=50",
                "readme.txt": b"v1.0",
            }
        )
    )
    arc2.write_bytes(
        big.pack_to_memory(
            {
                "data/weapon.ini": b"Damage=99",
                "art/icon.dds": b"DDS_PAYLOAD",
            }
        )
    )

    # Load from directory (alphabetical order: 01_ini.big -> 02_patch.big)
    with big.load_overlay(tmp_path) as overlay_dir:
        assert len(overlay_dir.mounted_archives) == 2

        resolved = overlay_dir.resolve("data/weapon.ini")
        assert resolved.name == "data\\weapon.ini"
        assert resolved.size == 9
        assert resolved.offset > 0
        assert resolved.entry.name == "data\\weapon.ini"
        assert resolved.source_archive == arc2
        assert resolved.override_count == 1
        assert "overrides=1" in repr(resolved)
        assert overlay_dir.read_entry("data/weapon.ini") == b"Damage=99"

    # Load from explicit sequence in reverse order (02_patch.big -> 01_ini.big)
    with big.load_overlay([arc2, arc1]) as overlay_seq:
        assert overlay_seq.read_entry("data/weapon.ini") == b"Damage=50"
        assert overlay_seq.resolve("data/weapon.ini").source_archive == arc1

        # Verify value semantics and case-insensitive ordering on overlay
        entries = overlay_seq.get_entries()
        assert entries[0].name == "art\\icon.dds"
        assert entries[1].name == "data\\weapon.ini"

        entries_set = set(entries)
        assert len(entries_set) == 3
        assert entries[0] == entries[0]

    assert overlay_seq.closed

    # Error handling
    with pytest.raises(NotADirectoryError, match="does not exist"):
        big.load_overlay(tmp_path / "missing_dir")

    with pytest.raises(FileNotFoundError, match="Archive not found"):
        big.load_overlay([arc1, tmp_path / "missing_arc.big"])
