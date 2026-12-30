"""
@file tests/python/modstack/test_recovery.py
@brief Fault-injected Stage 1 (transaction_intent) and Stage 2 (mods.status) crash recovery tests.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from lotm.hash import xxh3_64_bytes
from lotm.modstack import (
    ManifestEntry,
    ModManifest,
    ModStack,
    ModStackError,
    ModStatus,
    RecoveryRequiredError,
    TransferMode,
)
from lotm.modstack.engine import _remove_tree_safe
from lotm.modstack.filesystem import create_hardlink, is_readonly, set_readonly
from lotm.modstack.recovery import _remove_empty_tree, recover_stage1_intent


def _create_junction(link_path: Path, target_dir: Path) -> None:
    """Create an NTFS directory junction without requiring administrator privileges."""
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link_path), str(target_dir)],
        check=True,
        capture_output=True,
        text=True,
    )


def _seed_store_with_mod(
    tmp_path: Path,
    *,
    mod_id: str = "ModR",
    status: ModStatus = ModStatus.ENABLING,
    order_index: int | None = 1,
    dev_mode: bool = False,
) -> tuple[Path, Path, ModStack]:
    """Initialize a fresh store with one seeded ``mods`` row for fault-injection recovery tests."""
    game_dir = tmp_path / "game"
    store_dir = tmp_path / "store"
    game_dir.mkdir(parents=True, exist_ok=True)
    ms = ModStack.init(store_dir, {"game": game_dir}, check_running_game=False)
    (store_dir / "library" / mod_id / "game").mkdir(parents=True, exist_ok=True)
    (store_dir / "archive" / mod_id / "game").mkdir(parents=True, exist_ok=True)
    with ms._db.transaction() as conn:
        conn.execute(
            "INSERT INTO mods (mod_id, status, order_index, origin, has_payload, development_mode) "
            "VALUES (?, ?, ?, 'managed', 1, ?);",
            (mod_id, status.value, order_index, int(dev_mode)),
        )
    return (game_dir, store_dir, ms)


def _insert_intent(
    ms: ModStack,
    *,
    mod_id: str = "ModR",
    action: str = "enable",
    wave: str = "evacuate",
    norm_key: str = "GAME/A.INI",
    depth: int = 1,
    root_id: str = "game",
    rel_path: str = "a.ini",
    op_type: str = "deploy",
    primitive: str = "move",
    src: Path | None = None,
    dst: Path | None = None,
    surviving: Path | None = None,
    temp_path: Path | None = None,
    file_hash: str,
    is_mutable: int = 0,
    set_ro: int = 0,
    restore_ro: int = 0,
) -> None:
    """Insert a synthetic ``transaction_intent`` row (id=1) for Stage 1 recovery tests."""
    with ms._db.transaction() as conn:
        conn.execute(
            "INSERT INTO transaction_intent "
            "(id, mod_id, transaction_action, wave, normalized_key, depth, root_id, relative_path, "
            "operation_type, primitive, source_path, destination_path, surviving_link_path, temp_path, "
            "file_hash, is_mutable, set_readonly, restore_readonly) "
            "VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);",
            (
                mod_id,
                action,
                wave,
                norm_key,
                depth,
                root_id,
                rel_path,
                op_type,
                primitive,
                str(src) if src is not None else None,
                str(dst) if dst is not None else None,
                str(surviving) if surviving is not None else None,
                str(temp_path) if temp_path is not None else None,
                file_hash,
                is_mutable,
                set_ro,
                restore_ro,
            ),
        )


def test_stage1_move_truth_table(tmp_path: Path) -> None:
    """Verify every branch of Stage 1 move recovery (revert, commit, cross-volume complete, ambiguous)."""
    payload = b"move data"
    h = xxh3_64_bytes(payload)

    # Revert move (S exists with H, D absent) + restore_readonly on evacuate + explicit temp_path purge
    game_dir, store_dir, ms = _seed_store_with_mod(tmp_path / "c1")
    try:
        src = game_dir / "a.ini"
        dst = store_dir / "archive" / "ModR" / "game" / "a.ini"
        orphan_tmp = game_dir / ".a.ini.123.lotm_tmp"
        src.write_bytes(payload)
        orphan_tmp.write_bytes(b"partial")
        _insert_intent(
            ms,
            wave="evacuate",
            primitive="move",
            src=src,
            dst=dst,
            temp_path=orphan_tmp,
            file_hash=h,
            restore_ro=1,
        )
        had, action, mid, pkey = recover_stage1_intent(ms._db, store_dir, ms.roots())
        assert (had, action, mid, pkey) == (True, "reverted_move", "ModR", "game/a.ini")
        assert is_readonly(src) is True
        assert not orphan_tmp.exists()
        assert ms._db.get_pending_intent() is None

        # Source hash mismatch -> RecoveryRequiredError
        set_readonly(src, False)
        src.write_bytes(b"corrupt")
        _insert_intent(
            ms, wave="evacuate", primitive="move", src=src, dst=dst, file_hash=h
        )
        with pytest.raises(RecoveryRequiredError, match="source hash mismatch"):
            recover_stage1_intent(ms._db, store_dir, ms.roots())
    finally:
        ms.close()

    # Commit move (S absent, D exists with H) across evacuate, disable_rollback, clear, restore, reload_stage_*
    game_dir, store_dir, ms = _seed_store_with_mod(tmp_path / "c2")
    try:
        src = game_dir / "a.ini"
        dst = store_dir / "archive" / "ModR" / "game" / "a.ini"
        dst.write_bytes(payload)
        _insert_intent(
            ms,
            wave="evacuate",
            primitive="move",
            src=src,
            dst=dst,
            file_hash=h,
            set_ro=1,
        )
        had, action, _, _ = recover_stage1_intent(ms._db, store_dir, ms.roots())
        assert (had, action) == (True, "committed_move")
        assert is_readonly(dst) is True
        row = ms._db.connection.execute(
            "SELECT stage, archived FROM stack_entries WHERE mod_id = 'ModR';"
        ).fetchone()
        assert (row["stage"], row["archived"]) == ("evacuated", 1)

        # Destination hash mismatch -> RecoveryRequiredError
        set_readonly(dst, False)
        dst.write_bytes(b"bad")
        _insert_intent(
            ms, wave="evacuate", primitive="move", src=src, dst=dst, file_hash=h
        )
        with pytest.raises(RecoveryRequiredError, match="destination hash mismatch"):
            recover_stage1_intent(ms._db, store_dir, ms.roots())
        with ms._db.transaction() as conn:
            conn.execute("DELETE FROM transaction_intent;")

        # disable_rollback evacuate, clear, restore, and reload_stage_* commit branches
        dst.write_bytes(payload)
        for act_name, w_name in (
            ("disable_rollback", "evacuate"),
            ("disable", "clear"),
            ("disable", "restore"),
        ):
            _insert_intent(
                ms,
                action=act_name,
                wave=w_name,
                primitive="move",
                src=src,
                dst=dst,
                file_hash=h,
            )
            assert (
                recover_stage1_intent(ms._db, store_dir, ms.roots())[1]
                == "committed_move"
            )

        with ms._db.transaction() as conn:
            conn.execute(
                "INSERT INTO reload_backup "
                "(normalized_key, mod_id, reload_change, depth, root_id, relative_path) "
                "VALUES ('GAME/A.INI', 'ModR', 'update', 1, 'game', 'a.ini');"
            )
        for w_name in (
            "reload_stage_target",
            "reload_stage_lib",
            "reload_stage_archive",
        ):
            _insert_intent(
                ms,
                action="reload",
                wave=w_name,
                primitive="move",
                src=src,
                dst=dst,
                file_hash=h,
            )
            assert (
                recover_stage1_intent(ms._db, store_dir, ms.roots())[1]
                == "committed_move"
            )
        bk = ms._db.connection.execute(
            "SELECT staged_old_target, staged_old_library, staged_old_archive "
            "FROM reload_backup WHERE normalized_key = 'GAME/A.INI';"
        ).fetchone()
        assert (bk[0], bk[1], bk[2]) == (1, 1, 1)
    finally:
        ms.close()

    # Cross-volume move (both S and D exist with H and temp_path set) -> auto-complete
    game_dir, store_dir, ms = _seed_store_with_mod(tmp_path / "c3")
    try:
        src = store_dir / "library" / "ModR" / "game" / "a.ini"
        dst = game_dir / "a.ini"
        src.write_bytes(payload)
        dst.write_bytes(payload)
        _insert_intent(
            ms,
            wave="place",
            primitive="move",
            src=src,
            dst=dst,
            temp_path=game_dir / ".a.ini.tmp.lotm_tmp",
            file_hash=h,
            set_ro=1,
        )
        had, action, _, _ = recover_stage1_intent(ms._db, store_dir, ms.roots())
        assert (had, action) == (True, "completed_cross_volume_move")
        assert not src.exists()
        assert dst.exists() and is_readonly(dst) is True

        # Both S and D exist with corrupt D (or missing both) -> RecoveryRequiredError
        src.write_bytes(payload)
        set_readonly(dst, False)
        dst.write_bytes(b"corrupt d")
        _insert_intent(
            ms,
            wave="place",
            primitive="move",
            src=src,
            dst=dst,
            temp_path=game_dir / ".tmp.lotm_tmp",
            file_hash=h,
        )
        with pytest.raises(RecoveryRequiredError, match="ambiguous"):
            recover_stage1_intent(ms._db, store_dir, ms.roots())
    finally:
        ms.close()


def test_stage1_hardlink_copy_and_unlink_truth_tables(tmp_path: Path) -> None:
    """Verify Stage 1 recovery for hardlink, copy, and unlink primitives (including surviving_link_path)."""
    payload = b"prim data"
    h = xxh3_64_bytes(payload)

    # Hardlink: revert, hash mismatch, commit (same inode), different-inode rejection
    game_dir, store_dir, ms = _seed_store_with_mod(tmp_path / "hl")
    try:
        src = store_dir / "library" / "ModR" / "game" / "a.ini"
        dst = game_dir / "a.ini"
        src.write_bytes(payload)

        _insert_intent(
            ms, wave="place", primitive="hardlink", src=src, dst=dst, file_hash=h
        )
        assert (
            recover_stage1_intent(ms._db, store_dir, ms.roots())[1]
            == "reverted_hardlink"
        )

        src.write_bytes(b"bad")
        _insert_intent(
            ms, wave="place", primitive="hardlink", src=src, dst=dst, file_hash=h
        )
        with pytest.raises(RecoveryRequiredError, match="source hash mismatch"):
            recover_stage1_intent(ms._db, store_dir, ms.roots())
        with ms._db.transaction() as conn:
            conn.execute("DELETE FROM transaction_intent;")

        src.write_bytes(payload)
        create_hardlink(src, dst)
        _insert_intent(
            ms,
            wave="place",
            primitive="hardlink",
            src=src,
            dst=dst,
            file_hash=h,
            set_ro=1,
        )
        assert (
            recover_stage1_intent(ms._db, store_dir, ms.roots())[1]
            == "committed_hardlink"
        )
        assert is_readonly(dst) is True

        # Separate copy (different inode) rejected
        set_readonly(dst, False)
        dst.unlink()
        dst.write_bytes(payload)
        _insert_intent(
            ms, wave="place", primitive="hardlink", src=src, dst=dst, file_hash=h
        )
        with pytest.raises(RecoveryRequiredError, match="hardlink recovery"):
            recover_stage1_intent(ms._db, store_dir, ms.roots())
    finally:
        ms.close()

    # Copy: revert, hash mismatch, commit, corrupt dest rejection
    game_dir, store_dir, ms = _seed_store_with_mod(tmp_path / "cp")
    try:
        src = store_dir / "library" / "ModR" / "game" / "a.ini"
        dst = game_dir / "a.ini"
        src.write_bytes(payload)

        _insert_intent(
            ms, wave="place", primitive="copy", src=src, dst=dst, file_hash=h
        )
        assert (
            recover_stage1_intent(ms._db, store_dir, ms.roots())[1] == "reverted_copy"
        )

        src.write_bytes(b"bad")
        _insert_intent(
            ms, wave="place", primitive="copy", src=src, dst=dst, file_hash=h
        )
        with pytest.raises(RecoveryRequiredError, match="source hash mismatch"):
            recover_stage1_intent(ms._db, store_dir, ms.roots())
        with ms._db.transaction() as conn:
            conn.execute("DELETE FROM transaction_intent;")

        src.write_bytes(payload)
        dst.write_bytes(payload)
        _insert_intent(
            ms, wave="place", primitive="copy", src=src, dst=dst, file_hash=h, set_ro=1
        )
        assert (
            recover_stage1_intent(ms._db, store_dir, ms.roots())[1] == "committed_copy"
        )
        assert is_readonly(dst) is True

        set_readonly(dst, False)
        dst.write_bytes(b"wrong")
        _insert_intent(
            ms, wave="place", primitive="copy", src=src, dst=dst, file_hash=h
        )
        with pytest.raises(RecoveryRequiredError, match="copy recovery"):
            recover_stage1_intent(ms._db, store_dir, ms.roots())
    finally:
        ms.close()

    # Unlink: revert (with restore_readonly), hash mismatch, commit (surviving RO restore & vanished check)
    game_dir, store_dir, ms = _seed_store_with_mod(
        tmp_path / "ul", status=ModStatus.DISABLING, dev_mode=False
    )
    try:
        target = game_dir / "sub" / "a.ini"
        target.parent.mkdir(parents=True)
        target.write_bytes(payload)
        lib_file = store_dir / "library" / "ModR" / "game" / "sub" / "a.ini"
        lib_file.parent.mkdir(parents=True)
        lib_file.write_bytes(payload)

        with ms._db.transaction() as conn:
            conn.execute(
                "INSERT INTO stack_entries "
                "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
                "stage, expected_hash, is_mutable, transfer_used, archived, restore_readonly) "
                "VALUES ('GAME/SUB/A.INI', 1, 'game', 'sub/a.ini', 'ModR', 'deploy', "
                "'committed', ?, 0, 'hardlink', 0, 0);",
                (h,),
            )

        _insert_intent(
            ms,
            action="disable",
            wave="clear",
            norm_key="GAME/SUB/A.INI",
            rel_path="sub/a.ini",
            primitive="unlink",
            src=target,
            surviving=lib_file,
            file_hash=h,
            restore_ro=1,
        )
        assert (
            recover_stage1_intent(ms._db, store_dir, ms.roots())[1] == "reverted_unlink"
        )
        assert is_readonly(target) is True

        set_readonly(target, False)
        target.write_bytes(b"tampered")
        _insert_intent(
            ms,
            action="disable",
            wave="clear",
            norm_key="GAME/SUB/A.INI",
            rel_path="sub/a.ini",
            primitive="unlink",
            src=target,
            file_hash=h,
        )
        with pytest.raises(RecoveryRequiredError, match="source hash mismatch"):
            recover_stage1_intent(ms._db, store_dir, ms.roots())
        with ms._db.transaction() as conn:
            conn.execute("DELETE FROM transaction_intent;")

        # Target absent -> commit prunes empty sub/ and restores RO on surviving_link_path
        target.unlink()
        _insert_intent(
            ms,
            action="disable",
            wave="clear",
            norm_key="GAME/SUB/A.INI",
            rel_path="sub/a.ini",
            primitive="unlink",
            src=target,
            surviving=lib_file,
            file_hash=h,
        )
        assert (
            recover_stage1_intent(ms._db, store_dir, ms.roots())[1]
            == "committed_unlink"
        )
        assert not target.parent.exists()
        assert is_readonly(lib_file) is True

        # Vanished surviving_link_path -> RecoveryRequiredError
        set_readonly(lib_file, False)
        lib_file.unlink()
        _insert_intent(
            ms,
            action="disable",
            wave="clear",
            norm_key="GAME/SUB/A.INI",
            rel_path="sub/a.ini",
            primitive="unlink",
            src=target,
            surviving=lib_file,
            file_hash=h,
        )
        with pytest.raises(RecoveryRequiredError, match="surviving hardlink vanished"):
            recover_stage1_intent(ms._db, store_dir, ms.roots())
    finally:
        ms.close()


def test_stage2_all_inflight_statuses_and_auto_recover(tmp_path: Path) -> None:
    """Verify Stage 2 crash recovery for enabling, disabling, disabling_rollback, reloading, and open(auto_recover)."""
    p1 = b"file one"
    h1 = xxh3_64_bytes(p1)
    p2 = b"file two"
    h2 = xxh3_64_bytes(p2)
    p3 = b"file three"
    h3 = xxh3_64_bytes(p3)
    p_arc = b"original archived"
    h_arc = xxh3_64_bytes(p_arc)

    # 'enabling' -> rolls back to 'disabled' via open(auto_recover=True)
    game_dir, store_dir, ms = _seed_store_with_mod(
        tmp_path / "s_en", status=ModStatus.ENABLING
    )
    (game_dir / "moved.ini").write_bytes(p1)
    (game_dir / "linked.ini").write_bytes(p2)
    lib_linked = store_dir / "library" / "ModR" / "game" / "linked.ini"
    lib_linked.write_bytes(p2)
    (store_dir / "archive" / "ModR" / "game" / "evac.ini").write_bytes(p_arc)
    with ms._db.transaction() as conn:
        conn.execute(
            "INSERT INTO stack_entries "
            "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
            "stage, expected_hash, is_mutable, transfer_used, archived, restore_readonly) "
            "VALUES ('GAME/MOVED.INI', 1, 'game', 'moved.ini', 'ModR', 'deploy', 'committed', ?, 0, 'move', 0, 0);",
            (h1,),
        )
        conn.execute(
            "INSERT INTO stack_entries "
            "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
            "stage, expected_hash, is_mutable, transfer_used, archived, restore_readonly) "
            "VALUES ('GAME/LINKED.INI', 1, 'game', 'linked.ini', 'ModR', 'deploy', 'committed', ?, 0, 'hardlink', 0, 0);",
            (h2,),
        )
        conn.execute(
            "INSERT INTO stack_entries "
            "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
            "stage, archived, archived_hash, restore_readonly) "
            "VALUES ('GAME/EVAC.INI', 1, 'game', 'evac.ini', 'ModR', 'remove', 'evacuated', 1, ?, 1);",
            (h_arc,),
        )
    ms.close()

    # auto_recover=False blocks mutations with RecoveryRequiredError
    with (
        ModStack.open(
            store_dir, auto_recover=False, check_running_game=False
        ) as blocked,
        pytest.raises(RecoveryRequiredError, match="in-flight"),
    ):
        blocked.set_root("extra", tmp_path)

    # auto_recover=True rolls back cleanly
    with ModStack.open(
        store_dir, auto_recover=True, check_running_game=False
    ) as recovered:
        assert recovered.list_mods()[0].status == ModStatus.DISABLED
        assert (
            store_dir / "library" / "ModR" / "game" / "moved.ini"
        ).read_bytes() == p1
        assert is_readonly(lib_linked) is True
        assert (game_dir / "evac.ini").read_bytes() == p_arc
        assert is_readonly(game_dir / "evac.ini") is True
        # Clean recover() is a no-op
        noop = recovered.recover()
        assert noop.had_pending_transaction is False
        assert noop.action_taken == "none"

    # 'disabling' -> rolls forward to 'disabled' (including non-deploy row)
    game_dir, store_dir, ms = _seed_store_with_mod(
        tmp_path / "s_dis", status=ModStatus.DISABLING
    )
    try:
        (store_dir / "archive" / "ModR" / "game" / "evac.ini").write_bytes(p_arc)
        with ms._db.transaction() as conn:
            conn.execute(
                "INSERT INTO stack_entries "
                "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
                "stage, required_hash, expected_hash, archived, archived_hash, restore_readonly) "
                "VALUES ('GAME/EVAC.INI', 1, 'game', 'evac.ini', 'ModR', 'remove', 'committed', '*', NULL, 1, ?, 0);",
                (h_arc,),
            )
        rep = ms.recover()
        assert rep.action_taken == "completed_disable"
        assert (game_dir / "evac.ini").read_bytes() == p_arc
    finally:
        ms.close()

    # 'disabling_rollback' -> finishes rollback to 'enabled' across hardlink, copy, move, and require
    game_dir, store_dir, ms = _seed_store_with_mod(
        tmp_path / "s_drb", status=ModStatus.DISABLING_ROLLBACK
    )
    try:
        (game_dir / "restored.ini").write_bytes(p_arc)
        (store_dir / "library" / "ModR" / "game" / "hl.ini").write_bytes(p1)
        (store_dir / "library" / "ModR" / "game" / "cp.ini").write_bytes(p2)
        (store_dir / "library" / "ModR" / "game" / "mv.ini").write_bytes(p3)
        with ms._db.transaction() as conn:
            conn.execute(
                "INSERT INTO stack_entries "
                "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
                "stage, expected_hash, is_mutable, transfer_used, archived, archived_hash, restore_readonly) "
                "VALUES ('GAME/RESTORED.INI', 1, 'game', 'restored.ini', 'ModR', 'remove', 'restored', NULL, 0, NULL, 1, ?, 1);",
                (h_arc,),
            )
            conn.execute(
                "INSERT INTO stack_entries "
                "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
                "stage, expected_hash, is_mutable, transfer_used, archived, restore_readonly) "
                "VALUES ('GAME/HL.INI', 1, 'game', 'hl.ini', 'ModR', 'deploy', 'cleared', ?, 0, 'hardlink', 0, 0);",
                (h1,),
            )
            conn.execute(
                "INSERT INTO stack_entries "
                "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
                "stage, expected_hash, is_mutable, transfer_used, archived, restore_readonly) "
                "VALUES ('GAME/CP.INI', 1, 'game', 'cp.ini', 'ModR', 'deploy', 'cleared', ?, 0, 'copy', 0, 0);",
                (h2,),
            )
            conn.execute(
                "INSERT INTO stack_entries "
                "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
                "stage, expected_hash, is_mutable, transfer_used, archived, restore_readonly) "
                "VALUES ('GAME/MV.INI', 1, 'game', 'mv.ini', 'ModR', 'deploy', 'cleared', ?, 0, 'move', 0, 0);",
                (h3,),
            )
        rep = ms.recover()
        assert rep.action_taken == "rolled_back_disable"
        assert ms.list_mods()[0].status == ModStatus.ENABLED
        assert (
            store_dir / "archive" / "ModR" / "game" / "restored.ini"
        ).read_bytes() == p_arc
        assert (game_dir / "hl.ini").read_bytes() == p1 and is_readonly(
            game_dir / "hl.ini"
        )
        assert (game_dir / "cp.ini").read_bytes() == p2 and is_readonly(
            game_dir / "cp.ini"
        )
        assert (game_dir / "mv.ini").read_bytes() == p3 and not is_readonly(
            game_dir / "mv.ini"
        )
    finally:
        ms.close()

    # 'reloading' -> rolls back via reload_backup + .reload_staging (add, update, remove, manifest)
    game_dir, store_dir, ms = _seed_store_with_mod(
        tmp_path / "s_rel", status=ModStatus.RELOADING, dev_mode=True
    )
    try:
        staging = store_dir / "archive" / "ModR" / ".reload_staging"
        (staging / "target" / "game").mkdir(parents=True)
        (staging / "library" / "game").mkdir(parents=True)
        (staging / "archive" / "game").mkdir(parents=True)

        # Updated file staged in target, library, archive
        (staging / "target" / "game" / "upd.ini").write_bytes(p1)
        (staging / "library" / "game" / "upd.ini").write_bytes(p1)
        (staging / "archive" / "game" / "upd.ini").write_bytes(p_arc)
        # Added file placed in target/library + displaced old file in archive
        (game_dir / "added.ini").write_bytes(p2)
        (store_dir / "library" / "ModR" / "game" / "added.ini").write_bytes(p2)
        (store_dir / "archive" / "ModR" / "game" / "added.ini").write_bytes(p3)
        # Staged original manifest
        orig_manifest = ModManifest(
            1,
            "ModR",
            TransferMode.COPY,
            (),
            (ManifestEntry("game", "upd.ini", "*", h1),),
        )
        orig_manifest.save(staging / "manifest.json")

        with ms._db.transaction() as conn:
            conn.execute(
                "INSERT INTO reload_backup "
                "(normalized_key, mod_id, reload_change, depth, root_id, relative_path, "
                "old_operation_type, old_required_hash, old_expected_hash, old_archived_hash, "
                "old_is_mutable, old_transfer_used, old_archived, old_restore_readonly, "
                "staged_old_target, staged_old_library, staged_old_archive) "
                "VALUES ('GAME/UPD.INI', 'ModR', 'update', 1, 'game', 'upd.ini', "
                "'deploy', '*', ?, ?, 0, 'copy', 1, 0, 1, 1, 1);",
                (h1, h_arc),
            )
            conn.execute(
                "INSERT INTO reload_backup "
                "(normalized_key, mod_id, reload_change, depth, root_id, relative_path, "
                "old_restore_readonly) "
                "VALUES ('GAME/ADDED.INI', 'ModR', 'add', 1, 'game', 'added.ini', 1);"
            )

        rep = ms.recover()
        assert rep.action_taken == "rolled_back_reload"
        assert ms.list_mods()[0].status == ModStatus.ENABLED
        assert (game_dir / "upd.ini").read_bytes() == p1
        assert (store_dir / "library" / "ModR" / "game" / "upd.ini").read_bytes() == p1
        assert (
            store_dir / "archive" / "ModR" / "game" / "upd.ini"
        ).read_bytes() == p_arc
        assert (game_dir / "added.ini").read_bytes() == p3 and is_readonly(
            game_dir / "added.ini"
        )
        assert not (store_dir / "library" / "ModR" / "game" / "added.ini").exists()
        assert not staging.exists()
        assert ms.get_manifest("ModR") == orig_manifest
    finally:
        ms.close()

    # Recovery error edge cases: missing archive file, corrupted archive, missing root, open() auto_recover failure
    game_dir, store_dir, ms = _seed_store_with_mod(
        tmp_path / "s_err", status=ModStatus.DISABLING
    )
    with ms._db.transaction() as conn:
        conn.execute(
            "INSERT INTO stack_entries "
            "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
            "stage, archived, archived_hash, restore_readonly) "
            "VALUES ('GAME/MISS.INI', 1, 'game', 'miss.ini', 'ModR', 'remove', 'cleared', 1, ?, 0);",
            (h1,),
        )
    ms.close()

    with pytest.raises(RecoveryRequiredError, match="archive backup missing"):
        ModStack.open(store_dir, auto_recover=True, check_running_game=False)

    # Unregistered root in stack_entries -> RecoveryRequiredError
    with ModStack.open(store_dir, auto_recover=False, check_running_game=False) as ms2:
        ms2._db.connection.execute("PRAGMA foreign_keys = OFF;")
        try:
            with ms2._db.transaction() as conn:
                conn.execute(
                    "UPDATE stack_entries SET root_id = 'ghost' WHERE mod_id = 'ModR';"
                )
        finally:
            ms2._db.connection.execute("PRAGMA foreign_keys = ON;")
        with pytest.raises(RecoveryRequiredError, match="not found during recovery"):
            ms2.recover()

        # Pending transaction_intent also blocks mutations on auto_recover=False
        _insert_intent(ms2, primitive="copy", file_hash=h1)
        with pytest.raises(RecoveryRequiredError, match="Pending transaction_intent"):
            ms2.set_root("extra", tmp_path)


def test_tree_cleanup_helpers_edge_cases(tmp_path: Path) -> None:
    """Verify _remove_tree_safe and _remove_empty_tree handle absent, file, non-empty, and junction paths."""
    outside = tmp_path / "outside"
    outside.mkdir()

    _remove_tree_safe(tmp_path / "absent")
    _remove_empty_tree(tmp_path / "absent")

    reg = tmp_path / "single.txt"
    reg.write_bytes(b"data")
    _remove_tree_safe(reg)
    assert not reg.exists()

    # Non-empty dir in _remove_empty_tree leaves non-empty dir intact and skips junction
    tree = tmp_path / "tree"
    (tree / "sub").mkdir(parents=True)
    (tree / "stay.txt").write_bytes(b"stay")
    junc = tree / "junc"
    _create_junction(junc, outside)
    try:
        _remove_empty_tree(junc)
        _remove_empty_tree(tree)
        assert not (tree / "sub").exists()
        assert (tree / "stay.txt").exists()
        assert junc.exists()

        with pytest.raises(ModStackError, match="reparse point"):
            _remove_tree_safe(junc)
        with pytest.raises(ModStackError, match="reparse point"):
            _remove_tree_safe(tree)
    finally:
        junc.rmdir()

    _remove_empty_tree(tree / "stay.txt")
    _remove_tree_safe(tree)
    assert not tree.exists()


def test_stage1_non_regular_guards_clear_pruning_and_readonly_manifest_rollback(
    tmp_path: Path,
) -> None:
    """Verify non-regular path rejection, Stage 1 wave='clear' move pruning, and RO manifest reload rollback."""
    payload = b"clear data"
    h = xxh3_64_bytes(payload)

    # Non-regular temp_path / source_path / destination_path rejected in Stage 1
    game_dir, store_dir, ms = _seed_store_with_mod(tmp_path / "nr")
    try:
        dir_path = game_dir / "a_dir"
        dir_path.mkdir()
        _insert_intent(
            ms,
            wave="place",
            primitive="copy",
            src=store_dir / "library" / "ModR" / "game" / "a.ini",
            dst=game_dir / "a.ini",
            temp_path=dir_path,
            file_hash=h,
        )
        with pytest.raises(RecoveryRequiredError, match="temp_path"):
            recover_stage1_intent(ms._db, store_dir, ms.roots())
        with ms._db.transaction() as conn:
            conn.execute("DELETE FROM transaction_intent;")

        _insert_intent(
            ms,
            wave="place",
            primitive="copy",
            src=dir_path,
            dst=game_dir / "a.ini",
            file_hash=h,
        )
        with pytest.raises(RecoveryRequiredError, match="source_path"):
            recover_stage1_intent(ms._db, store_dir, ms.roots())
        with ms._db.transaction() as conn:
            conn.execute("DELETE FROM transaction_intent;")

        _insert_intent(
            ms,
            wave="place",
            primitive="copy",
            src=store_dir / "library" / "ModR" / "game" / "a.ini",
            dst=dir_path,
            file_hash=h,
        )
        with pytest.raises(RecoveryRequiredError, match="destination_path"):
            recover_stage1_intent(ms._db, store_dir, ms.roots())
        with ms._db.transaction() as conn:
            conn.execute("DELETE FROM transaction_intent;")

        # Stage 1 wave='clear' move commit & cross-volume complete prune empty src_path.parent
        src_nested = game_dir / "empty_sub" / "a.ini"
        dst_lib = store_dir / "library" / "ModR" / "game" / "empty_sub" / "a.ini"
        src_nested.parent.mkdir(parents=True)
        dst_lib.parent.mkdir(parents=True)
        dst_lib.write_bytes(payload)
        _insert_intent(
            ms,
            action="disable",
            wave="clear",
            norm_key="GAME/EMPTY_SUB/A.INI",
            rel_path="empty_sub/a.ini",
            primitive="move",
            src=src_nested,
            dst=dst_lib,
            file_hash=h,
        )
        assert (
            recover_stage1_intent(ms._db, store_dir, ms.roots())[1] == "committed_move"
        )
        assert not src_nested.parent.exists()

        src_nested.parent.mkdir(parents=True)
        src_nested.write_bytes(payload)
        _insert_intent(
            ms,
            action="disable",
            wave="clear",
            norm_key="GAME/EMPTY_SUB/A.INI",
            rel_path="empty_sub/a.ini",
            primitive="move",
            src=src_nested,
            dst=dst_lib,
            temp_path=dst_lib.parent / ".a.ini.lotm_tmp",
            file_hash=h,
        )
        assert (
            recover_stage1_intent(ms._db, store_dir, ms.roots())[1]
            == "completed_cross_volume_move"
        )
        assert not src_nested.parent.exists()
    finally:
        ms.close()

    # run_disable_waves rejects directory at target path during Wave 1 clear
    game_dir, store_dir, ms = _seed_store_with_mod(
        tmp_path / "nr_w1", status=ModStatus.DISABLING
    )
    try:
        (game_dir / "bad_dir").mkdir()
        with ms._db.transaction() as conn:
            conn.execute(
                "INSERT INTO stack_entries "
                "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
                "stage, expected_hash, is_mutable, transfer_used, archived, restore_readonly) "
                "VALUES ('GAME/BAD_DIR', 1, 'game', 'bad_dir', 'ModR', 'deploy', "
                "'committed', ?, 0, 'copy', 0, 0);",
                (h,),
            )
        with pytest.raises(RecoveryRequiredError, match="directory or reparse point"):
            ms.recover()
    finally:
        ms.close()

    # run_reload_rollback clears read-only attribute on destination manifest.json
    game_dir, store_dir, ms = _seed_store_with_mod(
        tmp_path / "ro_mf", status=ModStatus.RELOADING
    )
    try:
        staging = store_dir / "archive" / "ModR" / ".reload_staging"
        staging.mkdir(parents=True)
        orig_manifest = ModManifest(
            1,
            "ModR",
            TransferMode.COPY,
            (),
            (ManifestEntry("game", "a.ini", "*", h),),
        )
        orig_manifest.save(staging / "manifest.json")
        dest_manifest = store_dir / "library" / "ModR" / "manifest.json"
        orig_manifest.save(dest_manifest)
        set_readonly(dest_manifest, True)
        rep = ms.recover()
        assert rep.action_taken == "rolled_back_reload"
        assert ms.get_manifest("ModR") == orig_manifest
    finally:
        ms.close()

    # _assert_file_hash rejects mismatched archive hash and run_disable_waves prunes empty archive dir
    game_dir, store_dir, ms = _seed_store_with_mod(
        tmp_path / "bad_arc_h", status=ModStatus.DISABLING
    )
    try:
        arc_file = store_dir / "archive" / "ModR" / "game" / "a.ini"
        arc_file.write_bytes(b"wrong bytes")
        with ms._db.transaction() as conn:
            conn.execute(
                "INSERT INTO stack_entries "
                "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
                "stage, archived, archived_hash, restore_readonly) "
                "VALUES ('GAME/A.INI', 1, 'game', 'a.ini', 'ModR', 'remove', "
                "'cleared', 1, ?, 0);",
                (h,),
            )
        with pytest.raises(RecoveryRequiredError, match="hash mismatch"):
            ms.recover()
        arc_file.unlink()
        (store_dir / "archive" / "ModR" / "game").rmdir()
        with ms._db.transaction() as conn:
            conn.execute("DELETE FROM stack_entries WHERE mod_id = 'ModR';")
        assert (store_dir / "archive" / "ModR").exists()
        assert ms.recover().action_taken == "completed_disable"
        assert not (store_dir / "archive" / "ModR").exists()
    finally:
        ms.close()
