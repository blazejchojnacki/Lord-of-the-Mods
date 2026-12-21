"""
@file tests/python/big/test_big_offset_and_extract.py
@brief Tests for offset-based bounded reads and atomic single-entry extraction on BigArchive and BigOverlay.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import warnings
from pathlib import Path

import pytest

from lotm import big


def _count_lotm_tmp(directory: Path) -> int:
    """Return the number of leftover .lotm_tmp staging files in directory."""
    return sum(1 for item in directory.iterdir() if item.suffix == ".lotm_tmp")


def _make_patterned_payload(size: int, seed: int = 0) -> bytes:
    """Build a deterministic non-uniform byte payload of the requested size."""
    block = bytes((seed + i) % 251 for i in range(251))
    repeats, remainder = divmod(size, len(block))
    return block * repeats + block[:remainder]


def test_archive_offset_bounded_reads_and_pagination(tmp_path: Path) -> None:
    """Verify offset-based reads, clamping, pagination, warnings, and errors on BigArchive."""
    payload = b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
    archive_path = tmp_path / "offset_archive.big"
    archive_path.write_bytes(
        big.pack_to_memory({"data/chunked.bin": payload, "data/empty.bin": b""})
    )

    with big.BigArchive(archive_path) as arc:
        entry = arc.resolve("DATA/CHUNKED.BIN")

        # offset=0 full and bounded reads on both str and BigEntry overloads
        assert arc.read_entry("data/chunked.bin", offset=0) == payload
        assert arc.read_entry(entry, offset=0) == payload
        assert arc.read_entry("data/chunked.bin", 10, offset=0) == payload[:10]
        assert arc.read_entry(entry, 10, offset=0) == payload[:10]
        assert arc.read_entry("data/chunked.bin", 8, offset=10) == payload[10:18]
        assert arc.read_entry(entry, 8, offset=10) == payload[10:18]

        # offset + max_bytes > entry.size clamps cleanly to remaining bytes
        assert (
            arc.read_entry("data/chunked.bin", 500, offset=len(payload) - 5)
            == (payload[-5:])
        )
        assert arc.read_entry(entry, 500, offset=len(payload) - 5) == payload[-5:]

        # Pagination loop across str and BigEntry overloads without triggering UserWarning at EOF
        for target in ("data/chunked.bin", entry):
            chunks: list[bytes] = []
            offset = 0
            chunk_size = 7
            while offset < entry.size:
                chunk = arc.read_entry(target, chunk_size, offset=offset)
                assert 0 < len(chunk) <= chunk_size
                chunks.append(chunk)
                offset += len(chunk)

            assert offset == entry.size
            assert b"".join(chunks) == payload

            with warnings.catch_warnings():
                warnings.simplefilter("error", UserWarning)
                assert arc.read_entry(target, chunk_size, offset=offset) == b""
                assert arc.read_entry(target, offset=offset) == b""

        # max_bytes=0 still emits UserWarning at offset=0 and offset > 0
        with pytest.warns(UserWarning, match="max_bytes=0"):
            assert arc.read_entry("data/chunked.bin", 0, offset=0) == b""
        with pytest.warns(UserWarning, match="max_bytes=0"):
            assert arc.read_entry("data/chunked.bin", 0, offset=10) == b""
        with pytest.warns(UserWarning, match="max_bytes=0"):
            assert arc.read_entry(entry, 0, offset=10) == b""

        # Invalid offsets raise ValueError
        with pytest.raises(ValueError, match="non-negative"):
            arc.read_entry("data/chunked.bin", 4, offset=-1)
        with pytest.raises(ValueError, match="non-negative"):
            arc.read_entry(entry, 4, offset=-1)
        with pytest.raises(ValueError, match="exceeds entry size"):
            arc.read_entry("data/chunked.bin", 4, offset=len(payload) + 1)
        with pytest.raises(ValueError, match="exceeds entry size"):
            arc.read_entry(entry, offset=len(payload) + 1)
        with pytest.raises(ValueError, match="exceeds entry size"):
            arc.read_entry("data/empty.bin", 1, offset=1)

        # Truncated payload raises BigFormatError
        orig_size = archive_path.stat().st_size
        with archive_path.open("r+b") as fh:
            fh.truncate(orig_size - 10)
        with pytest.raises(big.BigFormatError, match="bounds exceeded"):
            arc.read_entry("data/chunked.bin", 4, offset=2)

    # Closed archive raises BigArchiveError
    with pytest.raises(big.BigArchiveError, match="closed"):
        arc.read_entry("data/chunked.bin", 4, offset=0)
    with pytest.raises(big.BigArchiveError, match="closed"):
        arc.read_entry(entry, 4, offset=0)


def test_overlay_offset_bounded_reads_and_pagination(tmp_path: Path) -> None:
    """Verify offset-based reads, pagination, warnings, and error handling on BigOverlay."""
    base_payload = b"base_layer_bytes_overridden"
    winning_payload = b"0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"

    arc1 = tmp_path / "01_base.big"
    arc2 = tmp_path / "02_win.big"
    arc1.write_bytes(
        big.pack_to_memory({"data/chunked.bin": base_payload, "data/empty.bin": b""})
    )
    arc2.write_bytes(big.pack_to_memory({"DATA\\CHUNKED.BIN": winning_payload}))

    with big.BigOverlay.from_archives([arc1, arc2]) as overlay:
        resolved = overlay.resolve("data/chunked.bin")
        assert resolved.size == len(winning_payload)

        assert overlay.read_entry("data/chunked.bin", offset=0) == winning_payload
        assert (
            overlay.read_entry("data/chunked.bin", 12, offset=0)
            == (winning_payload[:12])
        )
        assert (
            overlay.read_entry("data/chunked.bin", 999, offset=len(winning_payload) - 6)
            == winning_payload[-6:]
        )

        # Pagination loop with EOF check without warning
        chunks: list[bytes] = []
        offset = 0
        chunk_size = 11
        while offset < resolved.size:
            chunk = overlay.read_entry("data/chunked.bin", chunk_size, offset=offset)
            assert 0 < len(chunk) <= chunk_size
            chunks.append(chunk)
            offset += len(chunk)

        assert b"".join(chunks) == winning_payload
        with warnings.catch_warnings():
            warnings.simplefilter("error", UserWarning)
            assert (
                overlay.read_entry("data/chunked.bin", chunk_size, offset=offset) == b""
            )
            assert overlay.read_entry("data/chunked.bin", offset=offset) == b""

        with pytest.warns(UserWarning, match="max_bytes=0"):
            assert overlay.read_entry("data/chunked.bin", 0, offset=0) == b""
        with pytest.warns(UserWarning, match="max_bytes=0"):
            assert overlay.read_entry("data/chunked.bin", 0, offset=5) == b""

        with pytest.raises(ValueError, match="non-negative"):
            overlay.read_entry("data/chunked.bin", 4, offset=-1)
        with pytest.raises(ValueError, match="exceeds entry size"):
            overlay.read_entry("data/chunked.bin", 4, offset=len(winning_payload) + 1)
        with pytest.raises(ValueError, match="exceeds entry size"):
            overlay.read_entry("data/empty.bin", 1, offset=1)

        orig_size = arc2.stat().st_size
        with arc2.open("r+b") as fh:
            fh.truncate(orig_size - 8)
        with pytest.raises(big.BigFormatError, match="bounds exceeded"):
            overlay.read_entry("data/chunked.bin", 4, offset=2)

    with pytest.raises(big.BigArchiveError, match="closed"):
        overlay.read_entry("data/chunked.bin", 4, offset=0)


@pytest.mark.parametrize("atomic", [True, False])
def test_archive_extract_entry_to_file_happy_paths_and_overwrite(
    tmp_path: Path, atomic: bool
) -> None:
    """Verify BigArchive.extract_entry_to_file for normal, multi-chunk, 0-byte, and overwrite cases."""
    large_payload = _make_patterned_payload(2 * 1024 * 1024 + 98304, seed=7)
    archive_path = tmp_path / "extract_single.big"
    archive_path.write_bytes(
        big.pack_to_memory(
            {
                "data/small.ini": b"Damage=42",
                "data/large.bin": large_payload,
                "data/empty.txt": b"",
            }
        )
    )
    out_dir = tmp_path / f"out_{atomic}"
    out_dir.mkdir()

    with big.BigArchive(archive_path) as arc:
        large_entry = arc.resolve("data/large.bin")

        # Normal extraction by str overload
        small_dest = out_dir / "small.ini"
        assert (
            arc.extract_entry_to_file("DATA/SMALL.INI", small_dest, atomic=atomic) == 9
        )
        assert small_dest.read_bytes() == b"Damage=42"

        # Overwrite existing file
        small_dest.write_bytes(b"PREVIOUS_LONGER_PAYLOAD")
        assert (
            arc.extract_entry_to_file("data/small.ini", small_dest, atomic=atomic) == 9
        )
        assert small_dest.read_bytes() == b"Damage=42"

        # Multi-chunk (>1 MiB) extraction via BigEntry overload
        large_dest = out_dir / "large.bin"
        assert arc.extract_entry_to_file(large_entry, large_dest, atomic=atomic) == len(
            large_payload
        )
        assert large_dest.read_bytes() == large_payload

        # Zero-byte entry
        empty_dest = out_dir / "empty.txt"
        assert (
            arc.extract_entry_to_file("data/empty.txt", empty_dest, atomic=atomic) == 0
        )
        assert empty_dest.is_file()
        assert empty_dest.read_bytes() == b""

    assert _count_lotm_tmp(out_dir) == 0


def test_archive_extract_entry_to_file_telemetry_and_cancellation(
    tmp_path: Path,
) -> None:
    """Verify progress callback telemetry and cancellation semantics on BigArchive.extract_entry_to_file."""
    large_payload = _make_patterned_payload(2 * 1024 * 1024 + 65536, seed=19)
    archive_path = tmp_path / "telemetry.big"
    archive_path.write_bytes(
        big.pack_to_memory({"data/large.bin": large_payload, "data/empty.txt": b""})
    )
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    with big.BigArchive(archive_path) as arc:
        large_entry = arc.resolve("data/large.bin")
        reports: list[big.ProgressReport] = []

        def on_progress(report: big.ProgressReport) -> None:
            reports.append(report)

        dest = out_dir / "large.bin"
        written = arc.extract_entry_to_file(
            "data/large.bin", dest, progress_callback=on_progress, atomic=True
        )
        assert written == len(large_payload)
        assert len(reports) >= 3
        prev = 0
        for r in reports:
            assert r.entry_name == large_entry.name
            assert r.file_size == len(large_payload)
            assert r.total_archive_size == len(large_payload)
            assert r.bytes_transferred == r.total_bytes_transferred
            assert r.bytes_transferred > prev
            prev = r.bytes_transferred
        assert reports[-1].bytes_transferred == len(large_payload)

        # 0-byte entry callback invocation
        empty_reports: list[big.ProgressReport] = []

        def on_empty(report: big.ProgressReport) -> bool:
            empty_reports.append(report)
            return True

        assert (
            arc.extract_entry_to_file(
                "data/empty.txt",
                out_dir / "empty.txt",
                progress_callback=on_empty,
                atomic=True,
            )
            == 0
        )
        assert len(empty_reports) == 1
        assert empty_reports[0].bytes_transferred == 0
        assert empty_reports[0].file_size == 0
        assert empty_reports[0].total_bytes_transferred == 0
        assert empty_reports[0].total_archive_size == 0

        # Atomic cancellation on multi-chunk preserves pre-existing destination and leaves no .lotm_tmp
        atomic_target = out_dir / "keep_atomic.bin"
        atomic_target.write_bytes(b"KEEP_EXISTING")
        chunk_hits = 0

        def cancel_on_second(report: big.ProgressReport) -> bool:
            nonlocal chunk_hits
            chunk_hits += 1
            return chunk_hits < 2

        with pytest.raises(big.BigCancelledError, match="cancelled"):
            arc.extract_entry_to_file(
                large_entry,
                atomic_target,
                progress_callback=cancel_on_second,
                atomic=True,
            )
        assert atomic_target.read_bytes() == b"KEEP_EXISTING"
        assert _count_lotm_tmp(out_dir) == 0

        # Atomic cancellation on 0-byte preserves pre-existing destination
        atomic_empty = out_dir / "keep_empty.txt"
        atomic_empty.write_bytes(b"KEEP_EMPTY")
        with pytest.raises(big.BigCancelledError, match="cancelled"):
            arc.extract_entry_to_file(
                "data/empty.txt",
                atomic_empty,
                progress_callback=lambda _: False,
                atomic=True,
            )
        assert atomic_empty.read_bytes() == b"KEEP_EMPTY"
        assert _count_lotm_tmp(out_dir) == 0

        # Non-atomic cancellation removes partial files on multi-chunk and 0-byte entries
        direct_target = out_dir / "direct_cancel.bin"
        with pytest.raises(big.BigCancelledError, match="cancelled"):
            arc.extract_entry_to_file(
                large_entry,
                direct_target,
                progress_callback=lambda _: False,
                atomic=False,
            )
        assert not direct_target.exists()

        direct_empty = out_dir / "direct_empty_cancel.txt"
        with pytest.raises(big.BigCancelledError, match="cancelled"):
            arc.extract_entry_to_file(
                "data/empty.txt",
                direct_empty,
                progress_callback=lambda _: False,
                atomic=False,
            )
        assert not direct_empty.exists()


def test_archive_extract_entry_to_file_errors(tmp_path: Path) -> None:
    """Verify validation, self-overwrite, symlink, truncation, and closed errors on BigArchive."""
    archive_path = tmp_path / "errors.big"
    archive_path.write_bytes(
        big.pack_to_memory(
            {"data/small.ini": b"Damage=42", "data/pad.bin": b"X" * 2048}
        )
    )
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    archive_bytes_before = archive_path.read_bytes()

    with big.BigArchive(archive_path) as arc:
        small_entry = arc.resolve("data/small.ini")

        with pytest.raises(big.BigEntryNotFoundError):
            arc.extract_entry_to_file("data/missing.ini", out_dir / "out.ini")

        # Empty path, trailing slash, '.', '..'
        for bad_dest in ("", f"{out_dir}/", str(out_dir / "."), str(out_dir / "..")):
            with pytest.raises(ValueError):
                arc.extract_entry_to_file("data/small.ini", bad_dest)

        # Existing directory destination
        existing_dir = out_dir / "subdir"
        existing_dir.mkdir()
        with pytest.raises(ValueError, match="directory"):
            arc.extract_entry_to_file("data/small.ini", existing_dir)

        # Missing parent directory and regular file as parent
        with pytest.raises(ValueError, match="does not exist"):
            arc.extract_entry_to_file(
                "data/small.ini", out_dir / "missing_parent" / "out.ini"
            )
        file_as_parent = out_dir / "not_a_dir"
        file_as_parent.write_bytes(b"file")
        with pytest.raises(ValueError, match="not a directory"):
            arc.extract_entry_to_file("data/small.ini", file_as_parent / "out.ini")

        # Self-overwrite protection preserves open archive bytes
        with pytest.raises(ValueError, match="cannot overwrite an open source archive"):
            arc.extract_entry_to_file("data/small.ini", archive_path, atomic=True)
        with pytest.raises(ValueError, match="cannot overwrite an open source archive"):
            arc.extract_entry_to_file(small_entry, archive_path, atomic=False)
        assert archive_path.read_bytes() == archive_bytes_before

        # Symlink destination rejection (skip gracefully if privileges forbid symlinks)
        real_target = out_dir / "real.txt"
        real_target.write_bytes(b"REAL")
        symlink_dest = out_dir / "link.txt"
        try:
            symlink_dest.symlink_to(real_target)
        except OSError:
            symlink_created = False
        else:
            symlink_created = True
        if symlink_created:
            with pytest.raises(big.BigSecurityError, match="symlink"):
                arc.extract_entry_to_file("data/small.ini", symlink_dest)
            assert real_target.read_bytes() == b"REAL"

        # Truncated archive payload raises BigFormatError
        with archive_path.open("r+b") as fh:
            fh.truncate(len(archive_bytes_before) - 512)
        with pytest.raises(big.BigFormatError, match="bounds exceeded"):
            arc.extract_entry_to_file("data/pad.bin", out_dir / "trunc.bin")

    # Closed archive raises BigArchiveError for both overloads
    with pytest.raises(big.BigArchiveError, match="closed"):
        arc.extract_entry_to_file("data/small.ini", out_dir / "closed.ini")
    with pytest.raises(big.BigArchiveError, match="closed"):
        arc.extract_entry_to_file(small_entry, out_dir / "closed2.ini")


def test_overlay_extract_entry_to_file_full_coverage(tmp_path: Path) -> None:
    """Verify BigOverlay.extract_entry_to_file winning layer, telemetry, cancellation, and errors."""
    base_large = _make_patterned_payload(1500000, seed=3)
    win_large = _make_patterned_payload(2 * 1024 * 1024 + 40960, seed=11)

    arc1 = tmp_path / "01_base.big"
    arc2 = tmp_path / "02_mod.big"
    arc1.write_bytes(
        big.pack_to_memory(
            {
                "data/weapon.ini": b"Damage=10_BASE",
                "data/large.bin": base_large,
                "data/empty.txt": b"",
            }
        )
    )
    arc2.write_bytes(
        big.pack_to_memory(
            {
                "DATA\\WEAPON.INI": b"Damage=99_WIN",
                "data/large.bin": win_large,
            }
        )
    )
    arc1_bytes = arc1.read_bytes()
    arc2_bytes = arc2.read_bytes()

    out_dir = tmp_path / "overlay_out"
    out_dir.mkdir()

    with big.BigOverlay.from_archives([arc1, arc2]) as overlay:
        for atomic in (True, False):
            sub = out_dir / f"mode_{atomic}"
            sub.mkdir()

            ini_dest = sub / "weapon.ini"
            assert (
                overlay.extract_entry_to_file(
                    "data/weapon.ini", ini_dest, atomic=atomic
                )
                == 13
            )
            assert ini_dest.read_bytes() == b"Damage=99_WIN"

            ini_dest.write_bytes(b"STALE")
            assert (
                overlay.extract_entry_to_file(
                    "DATA/WEAPON.INI", ini_dest, atomic=atomic
                )
                == 13
            )
            assert ini_dest.read_bytes() == b"Damage=99_WIN"

            large_dest = sub / "large.bin"
            assert overlay.extract_entry_to_file(
                "data/large.bin", large_dest, atomic=atomic
            ) == len(win_large)
            assert large_dest.read_bytes() == win_large

            empty_dest = sub / "empty.txt"
            assert (
                overlay.extract_entry_to_file(
                    "data/empty.txt", empty_dest, atomic=atomic
                )
                == 0
            )
            assert empty_dest.read_bytes() == b""
            assert _count_lotm_tmp(sub) == 0

        # Telemetry & cancellation
        reports: list[big.ProgressReport] = []

        def on_overlay_progress(report: big.ProgressReport) -> bool:
            reports.append(report)
            return True

        assert overlay.extract_entry_to_file(
            "data/large.bin",
            out_dir / "tele.bin",
            progress_callback=on_overlay_progress,
            atomic=True,
        ) == len(win_large)
        assert len(reports) >= 3
        assert reports[-1].bytes_transferred == len(win_large)

        keep_target = out_dir / "keep.bin"
        keep_target.write_bytes(b"KEEP_ME")
        with pytest.raises(big.BigCancelledError, match="cancelled"):
            overlay.extract_entry_to_file(
                "data/large.bin",
                keep_target,
                progress_callback=lambda _: False,
                atomic=True,
            )
        assert keep_target.read_bytes() == b"KEEP_ME"
        assert _count_lotm_tmp(out_dir) == 0

        direct_cancel = out_dir / "direct_cancel.bin"
        with pytest.raises(big.BigCancelledError, match="cancelled"):
            overlay.extract_entry_to_file(
                "data/large.bin",
                direct_cancel,
                progress_callback=lambda _: False,
                atomic=False,
            )
        assert not direct_cancel.exists()

        # Missing entry
        with pytest.raises(big.BigEntryNotFoundError):
            overlay.extract_entry_to_file("data/missing.ini", out_dir / "missing.ini")

        # Self-overwrite against winning AND non-winning mounted archive must fail
        with pytest.raises(ValueError, match="cannot overwrite an open source archive"):
            overlay.extract_entry_to_file("data/weapon.ini", arc2, atomic=True)
        with pytest.raises(ValueError, match="cannot overwrite an open source archive"):
            overlay.extract_entry_to_file("data/weapon.ini", arc1, atomic=True)
        assert arc1.read_bytes() == arc1_bytes
        assert arc2.read_bytes() == arc2_bytes

        # Truncated winning archive raises BigFormatError
        with arc2.open("r+b") as fh:
            fh.truncate(len(arc2_bytes) - 512)
        with pytest.raises(big.BigFormatError, match="bounds exceeded"):
            overlay.extract_entry_to_file("data/large.bin", out_dir / "trunc.bin")

    with pytest.raises(big.BigArchiveError, match="closed"):
        overlay.extract_entry_to_file("data/weapon.ini", out_dir / "closed.ini")
