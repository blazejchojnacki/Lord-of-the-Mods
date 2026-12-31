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
from lotm.modstack.filesystem import create_hardlink, is_readonly, set_readonly
from lotm.modstack.recovery import (
    _prune_boundary_for_path,
    journaled_reload_move,
    recover_stage1_intent,
    remove_empty_tree,
)
from lotm.modstack.store_ops import remove_tree_safe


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
    store_inside_root: bool = False,
) -> tuple[Path, Path, ModStack]:
    """Initialize a fresh store with one seeded ``mods`` row for fault-injection recovery tests."""
    game_dir = tmp_path / "game"
    store_dir = game_dir / ".lotm-modstack" if store_inside_root else tmp_path / "store"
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

        # Reload 'add' intent commits update staged_old_archive / staged_old_target / staged_old_library
        with ms._db.transaction() as conn:
            conn.execute(
                "INSERT INTO reload_backup "
                "(normalized_key, mod_id, reload_change, depth, root_id, relative_path) "
                "VALUES ('GAME/B.INI', 'ModR', 'add', 1, 'game', 'b.ini');"
            )
        b_src = game_dir / "b_missing.ini"
        b_dst = store_dir / "archive" / "ModR" / "game" / "b.ini"
        b_dst.write_bytes(payload)
        _insert_intent(
            ms,
            action="reload",
            wave="evacuate",
            norm_key="GAME/B.INI",
            rel_path="b.ini",
            primitive="move",
            src=b_src,
            dst=b_dst,
            file_hash=h,
        )
        assert (
            recover_stage1_intent(ms._db, store_dir, ms.roots())[1] == "committed_move"
        )

        b_lib = store_dir / "library" / "ModR" / "game" / "b.ini"
        b_lib.write_bytes(payload)
        _insert_intent(
            ms,
            action="reload",
            wave="reload_commit_lib",
            norm_key="GAME/B.INI",
            rel_path="b.ini",
            primitive="copy",
            src=b_dst,
            dst=b_lib,
            file_hash=h,
        )
        assert (
            recover_stage1_intent(ms._db, store_dir, ms.roots())[1] == "committed_copy"
        )

        b_tgt = game_dir / "b.ini"
        b_tgt.write_bytes(payload)
        _insert_intent(
            ms,
            action="reload",
            wave="place",
            norm_key="GAME/B.INI",
            rel_path="b.ini",
            primitive="copy",
            src=b_lib,
            dst=b_tgt,
            file_hash=h,
        )
        assert (
            recover_stage1_intent(ms._db, store_dir, ms.roots())[1] == "committed_copy"
        )
        bk_b = ms._db.connection.execute(
            "SELECT staged_old_target, staged_old_library, staged_old_archive "
            "FROM reload_backup WHERE normalized_key = 'GAME/B.INI';"
        ).fetchone()
        assert (bk_b[0], bk_b[1], bk_b[2]) == (1, 1, 1)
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

        # Both S and D exist with corrupt D -> RecoveryRequiredError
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

    with (
        ModStack.open(
            store_dir, auto_recover=False, check_running_game=False
        ) as blocked,
        pytest.raises(RecoveryRequiredError, match="in-flight"),
    ):
        blocked.set_root("extra", tmp_path)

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
        noop = recovered.recover()
        assert noop.had_pending_transaction is False
        assert noop.action_taken == "none"

    # 'disabling' -> rolls forward to 'disabled' (including REMOVE with intruder file + REQUIRE row)
    game_dir, store_dir, ms = _seed_store_with_mod(
        tmp_path / "s_dis", status=ModStatus.DISABLING
    )
    try:
        (game_dir / "evac.ini").write_bytes(b"intruder on remove")
        (store_dir / "archive" / "ModR" / "game" / "evac.ini").write_bytes(p_arc)
        with ms._db.transaction() as conn:
            conn.execute(
                "INSERT INTO stack_entries "
                "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
                "stage, required_hash, expected_hash, archived, archived_hash, restore_readonly) "
                "VALUES ('GAME/EVAC.INI', 1, 'game', 'evac.ini', 'ModR', 'remove', 'committed', '*', NULL, 1, ?, 0);",
                (h_arc,),
            )
            conn.execute(
                "INSERT INTO stack_entries "
                "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
                "stage, required_hash, expected_hash, archived, archived_hash, restore_readonly) "
                "VALUES ('GAME/REQ.INI', 1, 'game', 'req.ini', 'ModR', 'require', 'committed', NULL, '=', 0, NULL, 0);"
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

    # 'reloading' -> rolls back staged update/add, preserves untouched target/library when staged flags are 0,
    # and restores read-only manifest.json + mod_dependencies
    game_dir, store_dir, ms = _seed_store_with_mod(
        tmp_path / "s_rel", status=ModStatus.RELOADING, dev_mode=True
    )
    try:
        staging = store_dir / "archive" / "ModR" / ".reload_staging"
        (staging / "target" / "game").mkdir(parents=True)
        (staging / "library" / "game").mkdir(parents=True)
        (staging / "archive" / "game").mkdir(parents=True)

        # Updated file staged in target, library, archive while v2 sits on disk (tests unlink-before-move)
        (staging / "target" / "game" / "upd.ini").write_bytes(p1)
        (staging / "library" / "game" / "upd.ini").write_bytes(p1)
        (staging / "archive" / "game" / "upd.ini").write_bytes(p_arc)
        (game_dir / "upd.ini").write_bytes(b"v2 target")
        (store_dir / "library" / "ModR" / "game" / "upd.ini").write_bytes(b"v2 lib")

        # Applied add (staged flags == 1): target & lib removed, archived original restored
        (game_dir / "added.ini").write_bytes(p2)
        (store_dir / "library" / "ModR" / "game" / "added.ini").write_bytes(p2)
        (store_dir / "archive" / "ModR" / "game" / "added.ini").write_bytes(p3)

        # Untouched add (staged flags == 0): existing vanilla target & user library file MUST remain intact
        (game_dir / "untouched.ini").write_bytes(b"vanilla untouched")
        (store_dir / "library" / "ModR" / "game" / "untouched.ini").write_bytes(
            b"user lib file"
        )

        orig_manifest = ModManifest(
            1,
            "ModR",
            TransferMode.COPY,
            ("BaseDep",),
            (ManifestEntry("game", "upd.ini", "*", h1),),
        )
        orig_manifest.save(staging / "manifest.json")
        # Pre-existing read-only manifest.json at library/<mod_id>/manifest.json
        dest_manifest = store_dir / "library" / "ModR" / "manifest.json"
        dest_manifest.write_text("{}", encoding="utf-8")
        set_readonly(dest_manifest, True)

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
                "old_restore_readonly, staged_old_target, staged_old_library, staged_old_archive) "
                "VALUES ('GAME/ADDED.INI', 'ModR', 'add', 1, 'game', 'added.ini', 1, 1, 1, 1);"
            )
            conn.execute(
                "INSERT INTO reload_backup "
                "(normalized_key, mod_id, reload_change, depth, root_id, relative_path, "
                "old_restore_readonly, staged_old_target, staged_old_library, staged_old_archive) "
                "VALUES ('GAME/UNTOUCHED.INI', 'ModR', 'add', 1, 'game', 'untouched.ini', 0, 0, 0, 0);"
            )

        rep = ms.recover()
        assert rep.action_taken == "rolled_back_reload"
        assert ms.list_mods()[0].status == ModStatus.ENABLED
        assert ms.list_mods()[0].requires_mods == ("BaseDep",)
        assert (game_dir / "upd.ini").read_bytes() == p1
        assert (store_dir / "library" / "ModR" / "game" / "upd.ini").read_bytes() == p1
        assert (
            store_dir / "archive" / "ModR" / "game" / "upd.ini"
        ).read_bytes() == p_arc
        assert (game_dir / "added.ini").read_bytes() == p3 and is_readonly(
            game_dir / "added.ini"
        )
        assert not (store_dir / "library" / "ModR" / "game" / "added.ini").exists()
        assert (game_dir / "untouched.ini").read_bytes() == b"vanilla untouched"
        assert (
            store_dir / "library" / "ModR" / "game" / "untouched.ini"
        ).read_bytes() == b"user lib file"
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

    # Corrupted archive hash mismatch
    (store_dir / "archive" / "ModR" / "game" / "miss.ini").write_bytes(b"wrong bytes")
    with pytest.raises(RecoveryRequiredError, match="archive backup hash mismatch"):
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


def test_stage1_non_regular_guards_clear_pruning_and_option_a_bounds(
    tmp_path: Path,
) -> None:
    """Verify non-regular path rejection, wave='clear' pruning, Option (a) library pruning bounds, and journaled_reload_move."""
    payload = b"clear data"
    h = xxh3_64_bytes(payload)

    # Option (a): store_dir lives inside game_dir
    game_dir, store_dir, ms = _seed_store_with_mod(
        tmp_path / "opt_a", status=ModStatus.DISABLING, store_inside_root=True
    )
    try:
        # Non-regular temp_path, source_path, destination_path rejected in Stage 1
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

        # Stage 1 wave='clear' move commit & cross-volume move prune empty parent dirs in target root
        nested_sub = game_dir / "deep" / "sub"
        nested_sub.mkdir(parents=True)
        dst_lib = store_dir / "library" / "ModR" / "game" / "deep" / "sub" / "m.ini"
        dst_lib.parent.mkdir(parents=True)
        dst_lib.write_bytes(payload)
        _insert_intent(
            ms,
            action="disable",
            wave="clear",
            norm_key="GAME/DEEP/SUB/M.INI",
            rel_path="deep/sub/m.ini",
            primitive="move",
            src=nested_sub / "m.ini",
            dst=dst_lib,
            file_hash=h,
        )
        assert (
            recover_stage1_intent(ms._db, store_dir, ms.roots())[1] == "committed_move"
        )
        assert not (game_dir / "deep").exists()

        nested_sub2 = game_dir / "deep2" / "sub"
        nested_sub2.mkdir(parents=True)
        (nested_sub2 / "m2.ini").write_bytes(payload)
        dst_lib2 = store_dir / "library" / "ModR" / "game" / "deep2" / "m2.ini"
        dst_lib2.parent.mkdir(parents=True, exist_ok=True)
        dst_lib2.write_bytes(payload)
        _insert_intent(
            ms,
            action="disable",
            wave="clear",
            norm_key="GAME/DEEP2/SUB/M2.INI",
            rel_path="deep2/sub/m2.ini",
            primitive="move",
            src=nested_sub2 / "m2.ini",
            dst=dst_lib2,
            temp_path=dst_lib2.parent / ".m2.lotm_tmp",
            file_hash=h,
        )
        assert (
            recover_stage1_intent(ms._db, store_dir, ms.roots())[1]
            == "completed_cross_volume_move"
        )
        assert not (game_dir / "deep2").exists()

        # Option (a) Stage 1 unlink inside library/<mod_id>/ prunes subdirs without touching library/<mod_id>/ or library/
        lib_mod_dir = store_dir / "library" / "ModR"
        empty_lib_nested = lib_mod_dir / "only_sub"
        empty_lib_nested.mkdir()
        _insert_intent(
            ms,
            action="reload",
            wave="reload_commit_lib",
            norm_key="GAME/ONLY_SUB/X.INI",
            rel_path="only_sub/x.ini",
            primitive="unlink",
            src=empty_lib_nested / "x.ini",
            file_hash=h,
        )
        assert (
            recover_stage1_intent(ms._db, store_dir, ms.roots())[1]
            == "committed_unlink"
        )
        assert not empty_lib_nested.exists()
        assert lib_mod_dir.is_dir()
        assert (store_dir / "library").is_dir()

        # Verify _prune_boundary_for_path covers archive/<mod_id>/ and store_directory fallback
        assert (
            _prune_boundary_for_path(
                store_dir / "archive" / "ModR" / "game" / "x.ini",
                store_dir,
                ms.roots(),
                "ModR",
                "game",
            )
            == store_dir / "archive" / "ModR"
        )
        assert (
            _prune_boundary_for_path(
                store_dir / "misc" / "x.ini",
                store_dir,
                ms.roots(),
                "ModR",
                "game",
            )
            == store_dir
        )

        # journaled_reload_move unlinks an existing mismatched destination cleanly before moving
        src_old = store_dir / "archive" / "ModR" / "game" / "old.ini"
        dst_v2 = game_dir / "old.ini"
        src_old.write_bytes(b"old v1")
        dst_v2.write_bytes(b"new v2")
        journaled_reload_move(
            ms._db,
            mod_id="ModR",
            norm_key="GAME/OLD.INI",
            depth=1,
            root_id="game",
            rel_path="old.ini",
            op_type="deploy",
            src_path=src_old,
            dst_path=dst_v2,
            is_mutable=0,
            set_ro=True,
        )
        assert dst_v2.read_bytes() == b"old v1"
        assert is_readonly(dst_v2) is True
        assert not src_old.exists()

        # Non-regular target in run_disable_waves (deploy and remove) raises RecoveryRequiredError
        with ms._db.transaction() as conn:
            conn.execute(
                "INSERT INTO stack_entries "
                "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
                "stage, expected_hash, is_mutable, transfer_used, archived, restore_readonly) "
                "VALUES ('GAME/A_DIR', 1, 'game', 'a_dir', 'ModR', 'deploy', 'committed', ?, 0, 'copy', 0, 0);",
                (h,),
            )
        with pytest.raises(RecoveryRequiredError, match="directory or reparse point"):
            ms.recover()

        with ms._db.transaction() as conn:
            conn.execute(
                "UPDATE stack_entries SET operation_type = 'remove', expected_hash = NULL, transfer_used = NULL "
                "WHERE mod_id = 'ModR' AND normalized_key = 'GAME/A_DIR';"
            )
        with pytest.raises(RecoveryRequiredError, match="directory or reparse point"):
            ms.recover()
    finally:
        ms.close()


def test_tree_cleanup_helpers_edge_cases(tmp_path: Path) -> None:
    """Verify remove_tree_safe and remove_empty_tree handle absent, file, RO dir, non-empty, and junction paths."""
    outside = tmp_path / "outside"
    outside.mkdir()

    remove_tree_safe(tmp_path / "absent")
    remove_empty_tree(tmp_path / "absent")

    reg = tmp_path / "single.txt"
    reg.write_bytes(b"data")
    remove_tree_safe(reg)
    assert not reg.exists()

    # Non-empty dir in remove_empty_tree removes read-only empty subdirs, leaves non-empty dir intact, skips junction
    tree = tmp_path / "tree"
    ro_sub = tree / "ro_sub"
    ro_sub.mkdir(parents=True)
    set_readonly(ro_sub, True)
    (tree / "stay.txt").write_bytes(b"stay")
    junc = tree / "junc"
    _create_junction(junc, outside)
    try:
        remove_empty_tree(junc)
        remove_empty_tree(tree)
        assert not ro_sub.exists()
        assert (tree / "stay.txt").exists()
        assert junc.exists()

        with pytest.raises(ModStackError, match="reparse point"):
            remove_tree_safe(junc)
        with pytest.raises(ModStackError, match="reparse point"):
            remove_tree_safe(tree)
    finally:
        junc.rmdir()

    remove_empty_tree(tree / "stay.txt")
    # remove_tree_safe clears FILE_ATTRIBUTE_READONLY on directories before os.rmdir()
    ro_dir = tree / "ro_dir"
    ro_dir.mkdir()
    (ro_dir / "f.txt").write_bytes(b"f")
    set_readonly(ro_dir, True)
    remove_tree_safe(tree)
    assert not tree.exists()


def test_reload_rollback_edge_cases(tmp_path: Path) -> None:
    """Verify reload rollback handles MOVE orphan library cleanup, HARDLINK rename re-link, and removed-archive unlink."""
    payload = b"reload rollback data"
    h = xxh3_64_bytes(payload)

    game_dir, store_dir, ms = _seed_store_with_mod(
        tmp_path / "rr_edges", status=ModStatus.RELOADING, dev_mode=True
    )
    try:
        staging = store_dir / "archive" / "ModR" / ".reload_staging"
        (staging / "archive" / "game").mkdir(parents=True)
        (staging / "target" / "game").mkdir(parents=True)

        # External MOVE update rollback unlinks orphaned v2 library file
        mv_lib = store_dir / "library" / "ModR" / "game" / "mv.ini"
        mv_lib.write_bytes(b"orphan v2")
        (staging / "target" / "game" / "mv.ini").write_bytes(payload)

        # Internal HARDLINK rename rollback re-links missing target from library
        hl_lib = store_dir / "library" / "ModR" / "game" / "hl.ini"
        hl_lib.write_bytes(payload)

        # Removed entry with archived backup where target was absent pre-reload unlinks restored target
        (staging / "archive" / "game" / "rm.ini").write_bytes(payload)
        rm_target = game_dir / "rm.ini"
        rm_target.write_bytes(payload)

        with ms._db.transaction() as conn:
            conn.execute(
                "INSERT INTO reload_backup "
                "(normalized_key, mod_id, reload_change, depth, root_id, relative_path, "
                "old_operation_type, old_expected_hash, old_is_mutable, old_transfer_used, "
                "old_archived, old_restore_readonly, staged_old_target, staged_old_library, staged_old_archive) "
                "VALUES ('GAME/MV.INI', 'ModR', 'update', 1, 'game', 'mv.ini', "
                "'deploy', ?, 0, 'move', 0, 0, 1, 0, 0);",
                (h,),
            )
            conn.execute(
                "INSERT INTO reload_backup "
                "(normalized_key, mod_id, reload_change, depth, root_id, relative_path, "
                "old_operation_type, old_expected_hash, old_is_mutable, old_transfer_used, "
                "old_archived, old_restore_readonly, staged_old_target, staged_old_library, staged_old_archive) "
                "VALUES ('GAME/HL.INI', 'ModR', 'update', 1, 'game', 'hl.ini', "
                "'deploy', ?, 0, 'hardlink', 0, 0, 0, 0, 0);",
                (h,),
            )
            conn.execute(
                "INSERT INTO reload_backup "
                "(normalized_key, mod_id, reload_change, depth, root_id, relative_path, "
                "old_operation_type, old_expected_hash, old_archived_hash, old_is_mutable, "
                "old_transfer_used, old_archived, old_restore_readonly, "
                "staged_old_target, staged_old_library, staged_old_archive) "
                "VALUES ('GAME/RM.INI', 'ModR', 'remove', 1, 'game', 'rm.ini', "
                "'deploy', ?, ?, 0, 'copy', 1, 0, 0, 0, 1);",
                (h, h),
            )

        rep = ms.recover()
        assert rep.action_taken == "rolled_back_reload"
        assert not mv_lib.exists()
        assert (game_dir / "mv.ini").read_bytes() == payload
        assert (game_dir / "hl.ini").read_bytes() == payload
        assert not rm_target.exists()
        assert (
            store_dir / "archive" / "ModR" / "game" / "rm.ini"
        ).read_bytes() == payload
    finally:
        ms.close()

    # run_disable_waves() prunes an empty archive/<mod_id>/ directory when no archived rows remain
    _gd, sd, ms_empty = _seed_store_with_mod(
        tmp_path / "empty_arc_dis", status=ModStatus.DISABLING
    )
    try:
        (sd / "archive" / "ModR" / "game").rmdir()
        assert (sd / "archive" / "ModR").is_dir()
        assert ms_empty.recover().action_taken == "completed_disable"
        assert not (sd / "archive" / "ModR").exists()
    finally:
        ms_empty.close()
