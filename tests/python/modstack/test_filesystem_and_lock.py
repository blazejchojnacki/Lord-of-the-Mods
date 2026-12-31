"""
@file tests/python/modstack/test_filesystem_and_lock.py
@brief Unit and integration tests for Win32/NTFS primitives, StoreLock, hash-on-copy, and BigArchive hardlink parity.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import ctypes
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from lotm.big import BigArchive, pack_to_memory
from lotm.hash import MAX_HASH_CHUNK_SIZE, xxh3_64_bytes
from lotm.modstack import (
    DriftError,
    FileLockError,
    ModStackCancelledError,
    ModStackError,
    StoreLockError,
)
from lotm.modstack import filesystem as modstack_fs
from lotm.modstack.filesystem import (
    ERROR_ACCESS_DENIED,
    ERROR_LOCK_VIOLATION,
    ERROR_NOT_SAME_DEVICE,
    ERROR_SHARING_VIOLATION,
    StoreLock,
    _read_lock_holder,
    assert_no_reparse_points,
    create_hardlink,
    detect_running_processes_in_roots,
    ensure_parent_dirs_safe,
    get_file_attributes,
    get_file_identity,
    hash_file_checked,
    is_readonly,
    is_reparse_point,
    make_sibling_temp_path,
    move_file_with_hash,
    prune_empty_dirs,
    purge_orphan_temp_files,
    replace_file_atomic,
    set_readonly,
    stream_copy_with_hash,
    unlink_file,
    volume_supports_hardlinks,
)
from lotm.modstack.paths import canonicalize_directory, to_extended_path

# Windows specific. Change for POSIX
_KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)
_KERNEL32.CreateFileW.argtypes = [
    ctypes.c_wchar_p,
    ctypes.c_uint32,
    ctypes.c_uint32,
    ctypes.c_void_p,
    ctypes.c_uint32,
    ctypes.c_uint32,
    ctypes.c_void_p,
]
_KERNEL32.CreateFileW.restype = ctypes.c_void_p
_KERNEL32.CloseHandle.argtypes = [ctypes.c_void_p]
_KERNEL32.CloseHandle.restype = ctypes.c_int
_KERNEL32.LockFile.argtypes = [
    ctypes.c_void_p,
    ctypes.c_uint32,
    ctypes.c_uint32,
    ctypes.c_uint32,
    ctypes.c_uint32,
]
_KERNEL32.LockFile.restype = ctypes.c_int
_KERNEL32.UnlockFile.argtypes = [
    ctypes.c_void_p,
    ctypes.c_uint32,
    ctypes.c_uint32,
    ctypes.c_uint32,
    ctypes.c_uint32,
]
_KERNEL32.UnlockFile.restype = ctypes.c_int
_KERNEL32.SetFileAttributesW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32]
_KERNEL32.SetFileAttributesW.restype = ctypes.c_int

_GENERIC_READ = 0x80000000
_FILE_SHARE_READ = 0x00000001
_FILE_SHARE_WRITE = 0x00000002
_OPEN_EXISTING = 3
_FILE_ATTRIBUTE_READONLY = 0x00000001
_FILE_ATTRIBUTE_NORMAL = 0x00000080
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value


def _create_junction(link_path: Path, target_dir: Path) -> None:
    """Create an NTFS directory junction without requiring administrator privileges."""
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link_path), str(target_dir)],
        check=True,
        capture_output=True,
        text=True,
    )


def _open_exclusive_handle(path: Path) -> int:
    """Open an exclusive Win32 read handle (dwShareMode=0) to trigger ERROR_SHARING_VIOLATION."""
    handle = _KERNEL32.CreateFileW(
        to_extended_path(path),
        _GENERIC_READ,
        0,
        None,
        _OPEN_EXISTING,
        _FILE_ATTRIBUTE_NORMAL,
        None,
    )
    assert handle != _INVALID_HANDLE_VALUE
    return int(handle)


def test_hash_file_checked_and_attributes_and_readonly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify hash_file_checked error mapping and Win32 attribute / read-only masking."""
    sample = tmp_path / "sample.bin"
    sample.write_bytes(b"hello world")

    assert hash_file_checked(sample) == xxh3_64_bytes(b"hello world")
    with pytest.raises(ModStackCancelledError):
        hash_file_checked(sample, is_cancelled=lambda: True)
    with pytest.raises(FileNotFoundError):
        hash_file_checked(tmp_path / "missing.bin")

    handle = _open_exclusive_handle(sample)
    try:
        with pytest.raises(FileLockError) as exc_info:
            hash_file_checked(sample)
        assert exc_info.value.windows_error_code == ERROR_SHARING_VIOLATION
    finally:
        _KERNEL32.CloseHandle(handle)

    assert get_file_attributes(tmp_path / "absent.bin") is None
    with pytest.raises(OSError):
        get_file_attributes(f"\\\\?\\{tmp_path.resolve()}\\bad<name")

    assert is_reparse_point(sample) is False
    assert is_readonly(sample) is False
    assert set_readonly(sample, True) is False
    assert is_readonly(sample) is True
    assert set_readonly(sample, True) is True  # idempotent branch
    assert set_readonly(sample, False) is True
    assert is_readonly(sample) is False

    # Pure FILE_ATTRIBUTE_READONLY (0x1) clears cleanly to FILE_ATTRIBUTE_NORMAL
    assert (
        _KERNEL32.SetFileAttributesW(to_extended_path(sample), _FILE_ATTRIBUTE_READONLY)
        != 0
    )
    assert set_readonly(sample, False) is True
    assert is_readonly(sample) is False

    with pytest.raises(FileNotFoundError):
        set_readonly(tmp_path / "absent.bin", True)

    monkeypatch.setattr(modstack_fs._KERNEL32, "SetFileAttributesW", lambda _p, _a: 0)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: ERROR_ACCESS_DENIED)
    with pytest.raises(OSError):
        set_readonly(sample, True)

    ident = get_file_identity(sample)
    assert ident[0] == len(b"hello world")


def test_reparse_point_and_parent_dir_guards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify intermediate and leaf reparse-point rejection and safe parent directory creation."""
    boundary = tmp_path / "root"
    outside = tmp_path / "outside"
    boundary.mkdir()
    outside.mkdir()

    # Escaping boundary rejected
    with pytest.raises(ModStackError, match="escapes boundary"):
        assert_no_reparse_points(boundary, outside / "a.ini")

    # Boundary itself ok when regular dir, rejected when junction
    assert_no_reparse_points(boundary, boundary)
    ensure_parent_dirs_safe(boundary, boundary)
    ensure_parent_dirs_safe(boundary, boundary / "direct.ini")
    # Drive-root boundary check hits trailing-separator normalization without writing to C:\
    assert_no_reparse_points(Path("C:\\"), Path("C:\\"))
    ensure_parent_dirs_safe(Path("C:\\"), Path("C:\\top_level_nonexistent_probe.txt"))

    # Nested non-existent path succeeds and creates directories
    nested_file = boundary / "a" / "b" / "c.ini"
    ensure_parent_dirs_safe(boundary, nested_file)
    assert (boundary / "a" / "b").is_dir()

    # Intermediate file blocking directory creation raises NotADirectoryError
    blocker = boundary / "file_not_dir"
    blocker.write_bytes(b"x")
    with pytest.raises(NotADirectoryError):
        ensure_parent_dirs_safe(boundary, blocker / "child.ini")

    # Junction boundary, intermediate junction, and leaf junction rejected
    junc_boundary = tmp_path / "junc_root"
    _create_junction(junc_boundary, outside)
    junc_mid = boundary / "junc_mid"
    _create_junction(junc_mid, outside)
    try:
        assert is_reparse_point(junc_mid) is True
        with pytest.raises(ModStackError, match="Reparse point"):
            assert_no_reparse_points(junc_boundary, junc_boundary)
        with pytest.raises(ModStackError, match="Reparse point"):
            assert_no_reparse_points(junc_boundary, junc_boundary / "nested" / "a.ini")
        with pytest.raises(ModStackError, match="Reparse point"):
            assert_no_reparse_points(boundary, junc_mid)
        with pytest.raises(ModStackError, match="Reparse point"):
            assert_no_reparse_points(boundary, junc_mid / "leaf.ini")

        # Defense-in-depth reparse check inside ensure_parent_dirs_safe loop
        monkeypatch.setattr(
            modstack_fs, "assert_no_reparse_points", lambda _b, _t: None
        )
        with pytest.raises(ModStackError, match="Reparse point"):
            ensure_parent_dirs_safe(boundary, junc_mid / "leaf.ini")
    finally:
        junc_mid.rmdir()
        junc_boundary.rmdir()

    # NFC boundary vs NFD target containing an intermediate junction must not slice mid-codepoint
    nfc_root = tmp_path / "Caf\u00e9"
    nfc_root.mkdir()
    nfd_parent = tmp_path / "Cafe\u0301"
    nfd_parent.mkdir(exist_ok=True)
    nfd_junc = nfd_parent / "junc"
    _create_junction(nfd_junc, outside)
    try:
        with pytest.raises(ModStackError, match="Reparse point"):
            assert_no_reparse_points(nfc_root, nfd_junc / "leaf.ini")
    finally:
        nfd_junc.rmdir()


def test_hardlink_unlink_replace_and_bigarchive_parity(tmp_path: Path) -> None:
    """Verify hardlink, unlink (with surviving read-only restore), replace, and BigArchive unlock parity."""
    lib_dir = tmp_path / "library"
    game_dir = tmp_path / "game"
    outside = tmp_path / "outside"
    lib_dir.mkdir()
    game_dir.mkdir()
    outside.mkdir()

    # Build a synthetic .big archive and hardlink it read-only into game_dir
    big_bytes = pack_to_memory({"data/a.txt": b"hello big"})
    lib_big = lib_dir / "mod.big"
    lib_big.write_bytes(big_bytes)
    game_big = game_dir / "mod.big"

    create_hardlink(lib_big, game_big, set_dest_readonly=True)
    assert is_readonly(lib_big) is True
    assert is_readonly(game_big) is True
    assert get_file_identity(lib_big)[3:5] == get_file_identity(game_big)[3:5]

    # Open with BigArchive, read payload, exit context manager, then unlink immediately
    with BigArchive(game_big) as arc:
        assert arc.read_entry("data/a.txt") == b"hello big"
    unlink_file(game_big, surviving_link_path=lib_big, restore_surviving_readonly=True)
    assert not game_big.exists()
    assert lib_big.exists()
    assert is_readonly(lib_big) is True
    assert lib_big.read_bytes() == big_bytes

    # Duplicate hardlink destination fails with OSError
    create_hardlink(lib_big, game_big, set_dest_readonly=False)
    with pytest.raises(OSError):
        create_hardlink(lib_big, game_big)
    with pytest.raises(FileNotFoundError):
        create_hardlink(tmp_path / "missing.bin", game_dir / "x.bin")

    # replace_file_atomic overwrites a read-only destination and can re-apply read-only
    replacement = tmp_path / "replacement.bin"
    replacement.write_bytes(b"new payload")
    set_readonly(game_big, True)
    replace_file_atomic(replacement, game_big, set_dest_readonly=True)
    assert game_big.read_bytes() == b"new payload"
    assert is_readonly(game_big) is True
    with pytest.raises(OSError):
        replace_file_atomic(tmp_path / "missing.bin", game_big)
    with pytest.raises(IsADirectoryError):
        replace_file_atomic(lib_big, game_dir)

    # unlink_file errors: missing, directory, locked, reparse point
    with pytest.raises(FileNotFoundError):
        unlink_file(tmp_path / "missing.bin")
    with pytest.raises(IsADirectoryError):
        unlink_file(game_dir)

    locked = tmp_path / "locked.bin"
    locked.write_bytes(b"locked")
    handle = _open_exclusive_handle(locked)
    try:
        with pytest.raises(FileLockError) as lock_exc:
            unlink_file(locked)
        assert lock_exc.value.windows_error_code == ERROR_SHARING_VIOLATION
    finally:
        _KERNEL32.CloseHandle(handle)

    junc = tmp_path / "junc"
    _create_junction(junc, outside)
    try:
        with pytest.raises(ModStackError, match="reparse point"):
            unlink_file(junc)
        with pytest.raises(ModStackError, match="reparse point"):
            create_hardlink(junc, game_dir / "bad_link")
        with pytest.raises(ModStackError, match="reparse point"):
            replace_file_atomic(lib_big, junc)
    finally:
        junc.rmdir()


def test_stream_copy_and_move_with_hash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify single-pass hash-on-copy, cancellation, locking, and cross-volume move fallback."""
    outside = tmp_path / "outside"
    outside.mkdir()

    # Empty file copy + progress + empty cancellation
    empty_src = tmp_path / "empty.bin"
    empty_src.write_bytes(b"")
    empty_dst = tmp_path / "empty_copy.bin"
    empty_events: list[tuple[int, int]] = []
    assert stream_copy_with_hash(
        empty_src,
        empty_dst,
        on_progress=lambda a, b: empty_events.append((a, b)),
    ) == xxh3_64_bytes(b"")
    assert empty_events == [(0, 0)]
    assert empty_dst.read_bytes() == b""

    checks = 0

    def _cancel_second() -> bool:
        nonlocal checks
        checks += 1
        return checks >= 2

    with pytest.raises(ModStackCancelledError):
        stream_copy_with_hash(
            empty_src, tmp_path / "empty_cancelled.bin", is_cancelled=_cancel_second
        )

    # Multi-chunk copy with hash verification and read-only destination
    payload = bytes((i * 19 + 3) % 256 for i in range(4096))
    src = tmp_path / "src.bin"
    src.write_bytes(payload)
    dst = tmp_path / "dst.bin"
    events: list[tuple[int, int]] = []
    digest = stream_copy_with_hash(
        src,
        dst,
        chunk_size=1024,
        set_dest_readonly=True,
        on_progress=lambda a, b: events.append((a, b)),
    )
    assert digest == xxh3_64_bytes(payload)
    assert dst.read_bytes() == payload
    assert is_readonly(dst) is True
    assert events == [(1024, 4096), (2048, 4096), (3072, 4096), (4096, 4096)]

    # Validation and source errors
    for bad_chunk in (0, -5):
        with pytest.raises(ValueError, match="chunk_size"):
            stream_copy_with_hash(src, tmp_path / "x", chunk_size=bad_chunk)
    with pytest.raises(ModStackCancelledError):
        stream_copy_with_hash(src, tmp_path / "x", is_cancelled=lambda: True)
    with pytest.raises(FileNotFoundError):
        stream_copy_with_hash(tmp_path / "missing.bin", tmp_path / "x")
    with pytest.raises(IsADirectoryError):
        stream_copy_with_hash(outside, tmp_path / "x")

    junc = tmp_path / "src_junc"
    _create_junction(junc, outside)
    try:
        with pytest.raises(ModStackError, match="reparse point"):
            stream_copy_with_hash(junc, tmp_path / "x")
        with pytest.raises(ModStackError, match="reparse point"):
            move_file_with_hash(junc, tmp_path / "x")
        with pytest.raises(ModStackError, match="reparse point"):
            move_file_with_hash(src, junc)
    finally:
        junc.rmdir()

    # Mid-stream cancellation removes sibling temp file
    mid_checks = 0

    def _cancel_mid() -> bool:
        nonlocal mid_checks
        mid_checks += 1
        return mid_checks >= 3

    explicit_tmp = make_sibling_temp_path(tmp_path / "cancelled.bin")
    with pytest.raises(ModStackCancelledError):
        stream_copy_with_hash(
            src,
            tmp_path / "cancelled.bin",
            temp_path=explicit_tmp,
            chunk_size=1024,
            is_cancelled=_cancel_mid,
        )
    assert not explicit_tmp.exists()

    # Exclusive open lock and byte-range read lock translate to FileLockError
    handle = _open_exclusive_handle(src)
    try:
        with pytest.raises(FileLockError) as open_lock_exc:
            stream_copy_with_hash(src, tmp_path / "open_locked.bin")
        assert open_lock_exc.value.windows_error_code == ERROR_SHARING_VIOLATION
    finally:
        _KERNEL32.CloseHandle(handle)

    range_handle = _KERNEL32.CreateFileW(
        to_extended_path(src),
        _GENERIC_READ,
        _FILE_SHARE_READ | _FILE_SHARE_WRITE,
        None,
        _OPEN_EXISTING,
        _FILE_ATTRIBUTE_NORMAL,
        None,
    )
    assert range_handle != _INVALID_HANDLE_VALUE
    try:
        assert _KERNEL32.LockFile(range_handle, 0, 0, 1024, 0) != 0
        try:
            with pytest.raises(FileLockError) as range_exc:
                stream_copy_with_hash(src, tmp_path / "range_locked.bin")
            assert range_exc.value.windows_error_code == ERROR_LOCK_VIOLATION
        finally:
            _KERNEL32.UnlockFile(range_handle, 0, 0, 1024, 0)
    finally:
        _KERNEL32.CloseHandle(range_handle)

    # Locked read-only targets preserve FILE_ATTRIBUTE_READONLY after failed unlink/replace/move
    ro_locked = tmp_path / "ro_locked.bin"
    ro_locked.write_bytes(b"protected")
    set_readonly(ro_locked, True)
    ro_handle = _open_exclusive_handle(ro_locked)
    try:
        with pytest.raises(FileLockError):
            unlink_file(ro_locked)
        assert is_readonly(ro_locked) is True

        repl_src = tmp_path / "repl_src.bin"
        repl_src.write_bytes(b"replacement")
        # MoveFileExW over an exclusively locked handle raises ERROR_ACCESS_DENIED (5)
        with pytest.raises((FileLockError, PermissionError)):
            replace_file_atomic(repl_src, ro_locked)
        assert is_readonly(ro_locked) is True

        with pytest.raises((FileLockError, PermissionError)):
            move_file_with_hash(repl_src, ro_locked)
        assert is_readonly(ro_locked) is True
    finally:
        _KERNEL32.CloseHandle(ro_handle)

    # Non-lock OSError paths (Win32 ReadFile error + cleanup OSError suppression)
    real_get_err_read = ctypes.get_last_error
    read_err: int | None = None

    def _fake_read_fail(*_args: Any) -> int:
        nonlocal read_err
        read_err = ERROR_ACCESS_DENIED
        return 0

    def _fake_read_err() -> int:
        nonlocal read_err
        if read_err is not None:
            err = read_err
            read_err = None
            return err
        return int(real_get_err_read())

    def _fail_unlink(_path: Any) -> None:
        raise OSError("cleanup failed")

    with monkeypatch.context() as mp:
        mp.setattr(modstack_fs._KERNEL32, "ReadFile", _fake_read_fail)
        mp.setattr(ctypes, "get_last_error", _fake_read_err)
        mp.setattr(modstack_fs, "unlink_file", _fail_unlink)
        cleanup_tmp = tmp_path / ".cleanup.lotm_tmp"
        with pytest.raises(OSError):
            stream_copy_with_hash(src, tmp_path / "read_err.bin", temp_path=cleanup_tmp)
    if cleanup_tmp.exists():
        cleanup_tmp.unlink()

    # chunk_size type/bounds validation and dest pre-checks
    for bad_bool in (True, False):
        with pytest.raises(TypeError, match="chunk_size"):
            stream_copy_with_hash(src, tmp_path / "bad.bin", chunk_size=bad_bool)
    for bad_size in (0, -1, MAX_HASH_CHUNK_SIZE + 1):
        with pytest.raises(ValueError, match="chunk_size"):
            stream_copy_with_hash(src, tmp_path / "bad.bin", chunk_size=bad_size)
    with pytest.raises(IsADirectoryError):
        stream_copy_with_hash(src, outside)
    dest_junc = tmp_path / "dest_junc_copy"
    _create_junction(dest_junc, outside)
    try:
        with pytest.raises(ModStackError, match="reparse point"):
            stream_copy_with_hash(src, dest_junc)
    finally:
        dest_junc.rmdir()

    # Failed/cancelled cross-volume move restores read-only bit on destination
    ro_xvol_dst = tmp_path / "ro_xvol_dst.bin"
    ro_xvol_dst.write_bytes(b"existing ro")
    set_readonly(ro_xvol_dst, True)
    cancel_calls = 0

    def _cancel_in_copy() -> bool:
        nonlocal cancel_calls
        cancel_calls += 1
        return cancel_calls >= 2

    with monkeypatch.context() as mp:
        mp.setattr(modstack_fs._KERNEL32, "MoveFileExW", lambda _s, _d, _f: 0)
        mp.setattr(ctypes, "get_last_error", lambda: ERROR_NOT_SAME_DEVICE)
        with pytest.raises(ModStackCancelledError):
            move_file_with_hash(src, ro_xvol_dst, is_cancelled=_cancel_in_copy)
    assert is_readonly(ro_xvol_dst) is True

    # move_file_with_hash: same-volume move over read-only dest
    move_src = tmp_path / "move_src.bin"
    move_src.write_bytes(b"move me")
    move_dst = tmp_path / "move_dst.bin"
    move_dst.write_bytes(b"old ro")
    set_readonly(move_dst, True)
    cross, move_digest = move_file_with_hash(move_src, move_dst, set_dest_readonly=True)
    assert (cross, move_digest) == (False, None)
    assert not move_src.exists()
    assert move_dst.read_bytes() == b"move me"
    assert is_readonly(move_dst) is True

    # move_file_with_hash validation errors
    with pytest.raises(ModStackCancelledError):
        move_file_with_hash(move_dst, tmp_path / "x", is_cancelled=lambda: True)
    with pytest.raises(FileNotFoundError):
        move_file_with_hash(tmp_path / "missing.bin", tmp_path / "x")
    with pytest.raises(IsADirectoryError):
        move_file_with_hash(outside, tmp_path / "x")
    with pytest.raises(IsADirectoryError):
        move_file_with_hash(move_dst, outside)

    # move_file_with_hash non-cross-volume MoveFileExW failure
    real_get_last_error = ctypes.get_last_error
    move_err: int | None = None

    def _fake_get_last_error() -> int:
        nonlocal move_err
        if move_err is not None:
            err = move_err
            move_err = None
            return err
        return int(real_get_last_error())

    def _fake_move_fail(_s: Any, _d: Any, _f: Any) -> int:
        nonlocal move_err
        move_err = ERROR_SHARING_VIOLATION
        return 0

    with monkeypatch.context() as mp:
        mp.setattr(modstack_fs._KERNEL32, "MoveFileExW", _fake_move_fail)
        mp.setattr(ctypes, "get_last_error", _fake_get_last_error)
        with pytest.raises(FileLockError):
            move_file_with_hash(move_dst, tmp_path / "move_locked.bin")

    # move_file_with_hash cross-volume fallback (ERROR_NOT_SAME_DEVICE = 17)
    xvol_src = tmp_path / "xvol_src.bin"
    xvol_src.write_bytes(b"cross volume payload")
    xvol_dst = tmp_path / "xvol_dst.bin"
    real_move = modstack_fs._KERNEL32.MoveFileExW
    calls = 0
    move_err = None

    def _fake_move_xvol(s: Any, d: Any, f: Any) -> int:
        nonlocal calls, move_err
        calls += 1
        if calls == 1:
            move_err = ERROR_NOT_SAME_DEVICE
            return 0
        move_err = None
        return int(real_move(s, d, f))

    with monkeypatch.context() as mp:
        mp.setattr(modstack_fs._KERNEL32, "MoveFileExW", _fake_move_xvol)
        mp.setattr(ctypes, "get_last_error", _fake_get_last_error)
        was_xvol, xvol_digest = move_file_with_hash(
            xvol_src, xvol_dst, set_dest_readonly=True
        )
    assert was_xvol is True
    assert xvol_digest == xxh3_64_bytes(b"cross volume payload")
    assert not xvol_src.exists()
    assert xvol_dst.read_bytes() == b"cross volume payload"
    assert is_readonly(xvol_dst) is True


def test_prune_empty_dirs_and_purge_orphan_temp_files(tmp_path: Path) -> None:
    """Verify upward empty-dir pruning boundary protection and recursive .lotm_tmp cleanup."""
    boundary = tmp_path / "root"
    outside = tmp_path / "outside"
    boundary.mkdir()
    outside.mkdir()

    deep = boundary / "a" / "b" / "c"
    deep.mkdir(parents=True)
    # Missing start dir walks up and prunes empty parents without removing boundary
    prune_empty_dirs(deep / "missing", boundary)
    assert boundary.is_dir()
    assert not (boundary / "a").exists()

    # Stops at non-empty dir, regular file, outside path, or junction
    keep_dir = boundary / "keep" / "empty_sub"
    keep_dir.mkdir(parents=True)
    keep_file = boundary / "keep" / "stay.txt"
    keep_file.write_bytes(b"stay")
    prune_empty_dirs(keep_dir, boundary)
    assert not keep_dir.exists()
    assert (boundary / "keep").is_dir()
    prune_empty_dirs(keep_file, boundary)
    prune_empty_dirs(outside, boundary)
    assert outside.is_dir()

    junc = boundary / "junc_empty"
    _create_junction(junc, outside)
    try:
        prune_empty_dirs(junc, boundary)
        assert junc.exists()
    finally:
        junc.rmdir()

    # purge_orphan_temp_files
    assert purge_orphan_temp_files(tmp_path / "nonexistent_store") == 0
    store = tmp_path / "store"
    nested = store / "library" / "ModA"
    nested.mkdir(parents=True)
    tmp1 = store / ".root.abc.lotm_tmp"
    tmp2 = nested / ".manifest.json.def.lotm_tmp"
    keep = nested / "manifest.json"
    tmp1.write_bytes(b"1")
    tmp2.write_bytes(b"2")
    set_readonly(tmp2, True)
    keep.write_bytes(b"{}")

    # Junction inside store must never be traversed
    outside_tmp = outside / ".outside.lotm_tmp"
    outside_tmp.write_bytes(b"keep me")
    store_junc = store / "junc_skip"
    _create_junction(store_junc, outside)
    try:
        removed = purge_orphan_temp_files(store)
        assert removed == 2
        assert not tmp1.exists()
        assert not tmp2.exists()
        assert keep.exists()
        assert outside_tmp.exists()
        assert purge_orphan_temp_files(store_junc) == 0
    finally:
        store_junc.rmdir()


def test_store_lock_contention_and_holder_metadata(tmp_path: Path) -> None:
    """Verify exclusive .modstack.lock acquisition, holder JSON inspection, and non-unlink release."""
    store = tmp_path / "store"
    store.mkdir()

    lock1 = StoreLock(store)
    assert lock1.lock_path == store / ".modstack.lock"
    assert lock1.acquired is False

    with lock1:
        assert lock1.acquired is True
        lock1.acquire()  # idempotent when already acquired

        lock2 = StoreLock(store)
        with pytest.raises(StoreLockError) as exc_info:
            lock2.acquire()
        holder = exc_info.value.lock_holder
        assert holder is not None
        assert holder["pid"] > 0
        assert "process_name" in holder
        assert "acquired_at_utc" in holder

    # File remains on disk after release and can be re-acquired cleanly
    assert lock1.acquired is False
    assert lock1.lock_path.is_file()
    with StoreLock(store) as lock3:
        assert lock3.acquired is True

    # _read_lock_holder handles missing, empty, invalid JSON, non-dict JSON, and >64 KiB
    assert _read_lock_holder(tmp_path / "missing.lock") is None
    empty_lock = tmp_path / "empty.lock"
    empty_lock.write_bytes(b"")
    assert _read_lock_holder(empty_lock) is None
    bad_lock = tmp_path / "bad.lock"
    bad_lock.write_bytes(b"{partial")
    assert _read_lock_holder(bad_lock) is None
    list_lock = tmp_path / "list.lock"
    list_lock.write_bytes(b"[1, 2, 3]")
    assert _read_lock_holder(list_lock) is None
    huge_lock = tmp_path / "huge.lock"
    huge_lock.write_bytes(b" " * 70000)
    assert _read_lock_holder(huge_lock) is None

    # Acquiring lock in nonexistent directory raises OSError
    with pytest.raises(OSError):
        StoreLock(tmp_path / "no_such_dir").acquire()

    # Pre-planted reparse point at .modstack.lock is rejected
    outside = tmp_path / "lock_outside"
    outside.mkdir()
    junc_store = tmp_path / "junc_store"
    junc_store.mkdir()
    junc_lock = junc_store / ".modstack.lock"
    _create_junction(junc_lock, outside)
    try:
        with pytest.raises(ModStackError, match="reparse point"):
            StoreLock(junc_store).acquire()
    finally:
        junc_lock.rmdir()


def test_detect_running_processes_in_roots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify running-game process detection matches a real child process and skips access-denied entries."""
    assert detect_running_processes_in_roots({}) == ((), ())

    # Spawn a deterministic child Python process waiting on stdin (zero sleep)
    py_dir = canonicalize_directory(Path(sys.executable).parent)
    proc = subprocess.Popen(
        [sys.executable, "-c", "import sys; sys.stdin.read()"],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        matches, _warnings = detect_running_processes_in_roots({"py": py_dir})
        matched_pids = {pid for pid, _exe, root_id in matches if root_id == "py"}
        assert proc.pid in matched_pids
    finally:
        if proc.stdin is not None:
            proc.stdin.close()
        proc.wait(timeout=10)

    # Deterministic check of ERROR_ACCESS_DENIED skip warning and QueryFullProcessImageNameW retry/error paths
    with monkeypatch.context() as mp:
        mp.setattr(modstack_fs._KERNEL32, "OpenProcess", lambda _a, _b, _pid: 0)
        mp.setattr(ctypes, "get_last_error", lambda: ERROR_ACCESS_DENIED)
        empty_matches, denied_warnings = detect_running_processes_in_roots(
            {"game": tmp_path}
        )
        assert empty_matches == ()
        assert len(denied_warnings) == 1
        assert "ERROR_ACCESS_DENIED" in denied_warnings[0]

    # Exercise QueryFullProcessImageNameW buffer growth (122) and non-122 break
    q_calls = 0

    def _fake_query(_h: Any, _f: Any, _buf: Any, _size: Any) -> int:
        nonlocal q_calls
        q_calls += 1
        return 0

    def _next_err() -> int:
        return 122 if q_calls == 1 else ERROR_ACCESS_DENIED

    with monkeypatch.context() as mp:
        mp.setattr(modstack_fs._KERNEL32, "QueryFullProcessImageNameW", _fake_query)
        mp.setattr(ctypes, "get_last_error", _next_err)
        matches_err, _ = detect_running_processes_in_roots({"game": tmp_path})
        assert matches_err == ()
        assert q_calls >= 1


def test_expected_hash_precommit_and_volume_hardlink_support(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify F1 pre-commit expected_hash guards and F7 volume_supports_hardlinks branches."""
    src = tmp_path / "src.bin"
    src.write_bytes(b"original content")
    dst = tmp_path / "dst.bin"
    dst.write_bytes(b"existing dest")
    tmp_file = tmp_path / ".precommit.lotm_tmp"

    # stream_copy_with_hash mismatch leaves dest untouched and removes temp file
    with pytest.raises(DriftError, match="changed during copy"):
        stream_copy_with_hash(
            src,
            dst,
            temp_path=tmp_file,
            expected_hash="0000000000000000",
        )
    assert dst.read_bytes() == b"existing dest"
    assert not tmp_file.exists()

    # Cross-volume move_file_with_hash mismatch leaves source intact, dest untouched, and temp removed
    set_readonly(dst, True)
    with monkeypatch.context() as mp:
        mp.setattr(modstack_fs._KERNEL32, "MoveFileExW", lambda _s, _d, _f: 0)
        mp.setattr(ctypes, "get_last_error", lambda: ERROR_NOT_SAME_DEVICE)
        with pytest.raises(DriftError, match="changed during copy"):
            move_file_with_hash(
                src,
                dst,
                temp_path=tmp_file,
                expected_hash="0000000000000000",
            )
    assert src.read_bytes() == b"original content"
    assert dst.read_bytes() == b"existing dest"
    assert is_readonly(dst) is True
    assert not tmp_file.exists()

    # volume_supports_hardlinks returns True on NTFS and False on Win32 failures or non-hardlink flags
    assert volume_supports_hardlinks(tmp_path) is True
    with monkeypatch.context() as mp:
        mp.setattr(modstack_fs._KERNEL32, "GetVolumePathNameW", lambda _p, _b, _c: 0)
        assert volume_supports_hardlinks(tmp_path) is False
    with monkeypatch.context() as mp:
        mp.setattr(
            modstack_fs._KERNEL32,
            "GetVolumeInformationW",
            lambda *_args: 0,
        )
        assert volume_supports_hardlinks(tmp_path) is False
    with monkeypatch.context() as mp:

        def _no_hl_flags(
            _r: Any, _n: Any, _ns: Any, _s: Any, _m: Any, flags: Any, _f: Any, _fs: Any
        ) -> int:
            flags._obj.value = 0
            return 1

        mp.setattr(modstack_fs._KERNEL32, "GetVolumeInformationW", _no_hl_flags)
        assert volume_supports_hardlinks(tmp_path) is False
