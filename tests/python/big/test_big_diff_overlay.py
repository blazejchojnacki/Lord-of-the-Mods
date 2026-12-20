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
    assert patch_cb_names == [
        "data\\armor.ini",
        "data\\new_unit.ini",
        "data\\weapon.ini",
        "data\\new_unit.ini",
        "data\\weapon.ini",
    ]

    mem_cb_names: list[str] = []
    mem_patch = big.create_patch_to_memory(
        base_path,
        target_path,
        progress_callback=record_progress(mem_cb_names, None),
    )
    assert patch_path.read_bytes() == mem_patch
    assert mem_cb_names == patch_cb_names

    # Cooperative cancellation in create_patch and create_patch_to_memory
    with pytest.raises(big.BigCancelledError, match="cancelled"):
        big.create_patch(
            base_path,
            target_path,
            tmp_path / "cancelled_patch.big",
            progress_callback=lambda _: False,
        )

    with pytest.raises(big.BigCancelledError, match="cancelled"):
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

    assert cb_mem == [
        "data\\armor.ini",
        "data\\new_unit.ini",
        "data\\weapon.ini",
        "data\\new_unit.ini",
        "data\\weapon.ini",
    ]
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


def test_overlay_resolve_all_bounded_read_overwrites_and_extract_all(
    tmp_path: Path,
) -> None:
    """Verify Track 6 BigOverlay resolve_all, bounded read_entry, find_overwrites, and extract_all."""
    arc1 = tmp_path / "01_base.big"
    arc2 = tmp_path / "02_patch.big"
    arc3 = tmp_path / "03_mod.big"

    arc1.write_bytes(
        big.pack_to_memory(
            {
                "data/weapon.ini": b"Damage=10",
                "readme.txt": b"BaseReadme",
            }
        )
    )
    arc2.write_bytes(
        big.pack_to_memory(
            {
                "DATA/WEAPON.INI": b"Damage=20",
                "art/icon.dds": b"DDS_PATCH",
            }
        )
    )
    arc3.write_bytes(
        big.pack_to_memory({"data/weapon.ini": b"Damage=30_FINAL", "empty.bin": b""})
    )

    with big.load_overlay([arc1, arc2, arc3]) as overlay:
        # 0-byte stream_entry and memoryview release safety on BigOverlay
        empty_chunks: list[bytes] = []
        retained_mvs: list[memoryview] = []

        def collect_empty(mv: memoryview) -> bool:
            empty_chunks.append(mv.tobytes())
            retained_mvs.append(mv)
            return True

        overlay.stream_entry("empty.bin", collect_empty)
        assert empty_chunks == [b""]
        with pytest.raises(ValueError, match="released"):
            retained_mvs[0].tobytes()
        chain = overlay.resolve_all("DATA\\WEAPON.INI")
        assert len(chain) == 3
        assert [c.source_archive for c in chain] == [arc1, arc2, arc3]
        assert [c.override_count for c in chain] == [0, 1, 2]
        assert chain[-1] == overlay.resolve("data/weapon.ini")

        with pytest.raises(big.BigEntryNotFoundError) as exc_info:
            overlay.resolve_all("missing.ini")
        assert isinstance(exc_info.value, (big.BigArchiveError, KeyError))

        # Bounded read_entry on BigOverlay
        assert overlay.read_entry("data/weapon.ini", max_bytes=9) == b"Damage=30"
        assert (
            overlay.read_entry("data/weapon.ini", max_bytes=999) == b"Damage=30_FINAL"
        )
        with pytest.warns(UserWarning, match="max_bytes=0"):
            assert overlay.read_entry("data/weapon.ini", max_bytes=0) == b""
        with pytest.raises(ValueError, match="non-negative"):
            overlay.read_entry("data/weapon.ini", max_bytes=-2)

        # Overlay extraction (normal + safe_mode) and find_overwrites (top-level + method)
        out_dir = tmp_path / "overlay_extract"
        reported: list[str] = []
        overlay.extract_all(
            out_dir,
            progress_callback=record_progress(reported),
            safe_mode=True,
        )
        assert len(reported) == 4
        assert (out_dir / "data" / "weapon.ini").read_bytes() == b"Damage=30_FINAL"
        assert (out_dir / "art" / "icon.dds").read_bytes() == b"DDS_PATCH"
        assert (out_dir / "readme.txt").read_bytes() == b"BaseReadme"

        # Top-level lotm.big.find_overwrites accepts BigOverlay + sequence filter_pattern
        with pytest.warns(UserWarning, match="ghost.ini"):
            collisions = big.find_overwrites(
                overlay,
                out_dir,
                filter_pattern=["DATA/WEAPON.INI", "ghost.ini"],
            )
        assert [c.name for c in collisions] == ["data\\weapon.ini"]
        assert len(overlay.find_overwrites(out_dir)) == 4

        # Sequence filter on overlay.extract_all and cancellation rollback
        seq_dir = tmp_path / "overlay_seq"
        overlay.extract_all(seq_dir, filter_pattern=["README.TXT"], safe_mode=True)
        assert (seq_dir / "readme.txt").read_bytes() == b"BaseReadme"
        assert not (seq_dir / "data" / "weapon.ini").exists()

        with pytest.raises(big.BigCancelledError, match="cancelled"):
            overlay.extract_all(
                tmp_path / "overlay_cancel",
                progress_callback=lambda _: False,
                safe_mode=True,
            )
        assert not (tmp_path / "overlay_cancel").exists()

    with pytest.raises(big.BigArchiveError, match="closed overlay"):
        overlay.resolve_all("data/weapon.ini")


def test_diff_modified_entries_overlays_progress_and_sequence_filters(
    tmp_path: Path,
) -> None:
    """Verify BigDiffModifiedEntry, BigOverlay diff/patch, progress_callback, and Sequence[str] filters."""
    base_1 = tmp_path / "b1.big"
    base_2 = tmp_path / "b2.big"
    target_1 = tmp_path / "t1.big"
    target_2 = tmp_path / "t2.big"

    base_1.write_bytes(
        big.pack_to_memory(
            {
                "data/grow.ini": b"1234",
                "data/shrink.ini": b"1234567890",
                "data/same_len.ini": b"AAAA",
                "data/keep.ini": b"KEEP",
                "data/old.ini": b"OLD",
            }
        )
    )
    base_2.write_bytes(big.pack_to_memory({"data/grow.ini": b"12"}))

    target_1.write_bytes(
        big.pack_to_memory(
            {
                "data/grow.ini": b"12345678",
                "data/shrink.ini": b"123",
                "data/same_len.ini": b"BBBB",
                "data/keep.ini": b"KEEP",
            }
        )
    )
    target_2.write_bytes(big.pack_to_memory({"art/new.dds": b"NEW_DDS"}))

    with (
        big.load_overlay([base_1, base_2]) as base_ov,
        big.load_overlay([target_1, target_2]) as target_ov,
    ):
        compared: list[str] = []
        res = big.diff(
            base_ov,
            target_ov,
            progress_callback=record_progress(compared),
        )
        assert len(compared) == 6
        assert [e.name for e in res.added] == ["art\\new.dds"]
        assert [e.name for e in res.removed] == ["data\\old.ini"]
        assert [e.name for e in res.unchanged] == ["data\\keep.ini"]

        mods = {m.name: m for m in res.modified}
        assert mods["data\\grow.ini"].base_entry.size == 2
        assert mods["data\\grow.ini"].target_entry.size == 8
        assert mods["data\\grow.ini"].size == 8
        assert mods["data\\grow.ini"].offset > 0
        assert mods["data\\grow.ini"].size_delta == 6
        assert "+6" in repr(mods["data\\grow.ini"])

        assert mods["data\\shrink.ini"].size_delta == -7
        assert "-7" in repr(mods["data\\shrink.ini"])
        assert mods["data\\same_len.ini"].size_delta == 0

        # Value semantics on BigDiffModifiedEntry
        m_grow = mods["data\\grow.ini"]
        m_grow_copy = big.diff(
            base_ov, target_ov, filter_pattern=["data/grow.ini"]
        ).modified[0]
        m_shrink = mods["data\\shrink.ini"]
        assert m_grow == m_grow_copy
        assert m_grow != m_shrink
        assert (m_grow < m_shrink) or (m_shrink < m_grow)
        assert len({m_grow, m_shrink}) == 2

        # Cooperative cancellation on diff()
        with pytest.raises(big.BigCancelledError, match="cancelled"):
            big.diff(base_ov, target_ov, progress_callback=lambda _: False)

        # Sequence filter_pattern across diff, create_patch, and create_patch_to_memory
        with pytest.warns(UserWarning, match="nope.ini"):
            seq_diff = big.diff(
                base_ov,
                target_ov,
                filter_pattern=["DATA/GROW.INI", "ART/NEW.DDS", "nope.ini"],
            )
        assert [e.name for e in seq_diff.added] == ["art\\new.dds"]
        assert [m.name for m in seq_diff.modified] == ["data\\grow.ini"]
        assert seq_diff.removed == []

        patch_path = tmp_path / "ov_seq_patch.big"
        with pytest.warns(UserWarning, match="nope.ini"):
            big.create_patch(
                base_ov,
                target_ov,
                patch_path,
                filter_pattern=["data/grow.ini", "art/new.dds", "nope.ini"],
            )
        with pytest.warns(UserWarning, match="nope.ini"):
            patch_mem = big.create_patch_to_memory(
                base_ov,
                target_ov,
                filter_pattern=["data/grow.ini", "art/new.dds", "nope.ini"],
            )
        assert patch_path.read_bytes() == patch_mem
        with big.BigArchive(patch_path) as patch_arc:
            assert [e.name for e in patch_arc.get_entries()] == [
                "art\\new.dds",
                "data\\grow.ini",
            ]
            assert patch_arc.read_entry("art/new.dds") == b"NEW_DDS"

        # Empty sequence yields empty diff and empty patch cleanly
        empty_diff = big.diff(base_ov, target_ov, filter_pattern=[])
        assert not empty_diff.has_differences
        assert empty_diff.unchanged == []

        # Mixed BigArchive + BigOverlay comparison via BigDiff
        mixed = big.diff(base_1, target_ov, filter_pattern="art/*.dds")
        assert [e.name for e in mixed.added] == ["art\\new.dds"]
