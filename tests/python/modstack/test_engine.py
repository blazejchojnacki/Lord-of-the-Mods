"""
@file tests/python/modstack/test_engine.py
@brief Integration and edge-case tests for ModStack core transactions, locks, verify, plan, import, and remove.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from lotm.hash import xxh3_64_bytes
from lotm.modstack import (
    CrossVolumePolicy,
    DependencyLockError,
    DriftError,
    DriftResolution,
    FileLockError,
    ManifestEntry,
    ManifestValidationError,
    ModManifest,
    ModOrigin,
    ModStack,
    ModStackCancelledError,
    ModStackError,
    ModStatus,
    MutableDriftError,
    ProgressEvent,
    RecoveryRequiredError,
    RequirementError,
    StoreLockError,
    TransferMode,
    TransferPolicyError,
)
from lotm.modstack import store_ops as modstack_store_ops
from lotm.modstack import transactions as modstack_tx
from lotm.modstack.filesystem import (
    StoreLock,
    create_hardlink,
    get_file_identity,
    hash_file_checked,
    is_readonly,
    move_file_with_hash,
    set_readonly,
    unlink_file,
)
from lotm.modstack.paths import canonicalize_directory, validate_roots_no_overlap


def _create_junction(link_path: Path, target_dir: Path) -> None:
    """Create an NTFS directory junction without requiring administrator privileges."""
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link_path), str(target_dir)],
        check=True,
        capture_output=True,
        text=True,
    )


def _make_staging_mod(
    base_dir: Path,
    mod_id: str,
    *,
    files: dict[str, tuple[str | None, bytes | None | str, bool]],
    transfer: TransferMode = TransferMode.HARDLINK,
    requires_mods: tuple[str, ...] = (),
) -> Path:
    """
    Create a Template-1 staging directory for ``import_mod()``.

    ``files`` maps ``<root_id>/<relative_path>`` to ``(required, expected_spec, mutable)``:
    - ``bytes`` payload -> DEPLOY entry (writes payload into staging dir)
    - ``None`` -> REMOVE entry
    - ``"="`` -> REQUIRE entry
    """
    mod_dir = base_dir / mod_id
    mod_dir.mkdir(parents=True, exist_ok=True)
    entries: list[ManifestEntry] = []
    for path_key, (req, exp_spec, mutable) in files.items():
        root_id, rel = path_key.split("/", 1)
        if isinstance(exp_spec, bytes):
            dest = mod_dir / root_id / Path(rel)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(exp_spec)
            exp_val: str | None = xxh3_64_bytes(exp_spec)
        else:
            exp_val = exp_spec
        entries.append(
            ManifestEntry(
                root_id=root_id,
                relative_path=rel,
                required=req,
                expected=exp_val,
                mutable=mutable,
            )
        )
    manifest = ModManifest(
        template=1,
        mod_id=mod_id,
        transfer=transfer,
        requires_mods=requires_mods,
        entries=tuple(entries),
    )
    manifest.save(mod_dir / "manifest.json")
    return mod_dir


def test_init_open_roots_and_set_root_guards(tmp_path: Path) -> None:
    """Verify store initialization, re-open, closed guards, set_root locking, and store-in-root Option (a)."""
    game_dir = tmp_path / "game"
    maps_dir = tmp_path / "maps"
    maps_dir_2 = tmp_path / "maps2"
    outside = tmp_path / "outside"
    for d in (game_dir, maps_dir, maps_dir_2, outside):
        d.mkdir()

    # Invalid cross_volume_policy rejected
    with pytest.raises(TypeError, match="cross_volume_policy"):
        ModStack.init(
            tmp_path / "bad_policy",
            {"game": game_dir},
            cross_volume_policy="invalid",  # type: ignore[arg-type]
        )

    # Pre-existing file or junction at store_directory rejected
    file_store = tmp_path / "file_store"
    file_store.write_bytes(b"x")
    with pytest.raises(NotADirectoryError):
        ModStack.init(file_store, {"game": game_dir})

    junc_store = tmp_path / "junc_store"
    _create_junction(junc_store, outside)
    try:
        with pytest.raises(ModStackError, match="reparse point"):
            ModStack.init(junc_store, {"game": game_dir})
    finally:
        junc_store.rmdir()

    # Store directory inside game_dir (Option a) works and is excluded from projected_files
    store_dir = game_dir / ".lotm-modstack"
    (game_dir / "vanilla.big").write_bytes(b"vanilla")

    with ModStack.init(
        store_dir,
        {"game": game_dir, "maps": maps_dir},
        cross_volume_policy=CrossVolumePolicy.COPY,
        check_running_game=False,
    ) as ms:
        assert ms.store_directory == store_dir.resolve()
        assert ms.closed is False
        assert ms.roots() == {"game": game_dir.resolve(), "maps": maps_dir.resolve()}

        # Re-initializing an existing store raises ModStackError
        with pytest.raises(ModStackError, match="already initialized"):
            ModStack.init(store_dir, {"game": game_dir})

        # projected_files excludes store_dir internals and lists untracked files without hashing
        proj = ms.projected_files("game")
        assert [p.relative_path for p in proj] == ["vanilla.big"]
        assert proj[0].owner_mod_id is None
        assert proj[0].expected_hash is None

        with pytest.raises(ModStackError, match="not registered"):
            ms.projected_files("missing_root")

        # set_root succeeds when no active deployments touch that root
        ms.set_root("maps", maps_dir_2)
        assert ms.roots()["maps"] == maps_dir_2.resolve()

    assert ms.closed is True
    with pytest.raises(ModStackError, match="closed"):
        ms.roots()

    # Open existing store read-only without acquiring lock; missing cross_volume_policy defaults to ERROR
    with ModStack.open(store_dir, check_running_game=False) as reopened:
        assert reopened.roots()["maps"] == maps_dir_2.resolve()
        with reopened._db.transaction() as conn:
            conn.execute(
                "DELETE FROM store_metadata WHERE key = 'cross_volume_policy';"
            )
        assert reopened._cross_volume_policy() == CrossVolumePolicy.ERROR


def test_import_remove_enable_disable_and_transfer_modes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify import_mod (copy/move/hardening), enable/disable across hardlink/copy/move/mutable, and remove_mod."""
    game_dir = tmp_path / "game"
    store_dir = tmp_path / "store"
    staging = tmp_path / "staging"
    game_dir.mkdir()

    # Existing vanilla file that will be displaced (read-only) and restored on disable
    vanilla_path = game_dir / "data" / "base.ini"
    vanilla_path.parent.mkdir(parents=True)
    vanilla_bytes = b"vanilla base"
    vanilla_hash = xxh3_64_bytes(vanilla_bytes)
    vanilla_path.write_bytes(vanilla_bytes)
    set_readonly(vanilla_path, True)

    opt_removed = game_dir / "old.big"
    opt_removed_bytes = b"obsolete archive"
    opt_removed_hash = xxh3_64_bytes(opt_removed_bytes)
    opt_removed.write_bytes(opt_removed_bytes)

    mod_a_dir = _make_staging_mod(
        staging,
        "ModA",
        files={
            "game/data/base.ini": (vanilla_hash, b"mod_a base", False),
            "game/config.ini": (None, b"mutable cfg", True),
            "game/opt_new.ini": ("?", b"optional new", False),
            "game/old.big": (opt_removed_hash, None, False),
        },
        transfer=TransferMode.HARDLINK,
    )

    with ModStack.init(store_dir, {"game": game_dir}, check_running_game=False) as ms:
        # Invalid ingest_mode, missing/directory manifest.json, and store-overlap errors
        with pytest.raises(ValueError, match="ingest_mode"):
            ms.import_mod(mod_a_dir, ingest_mode="link")  # type: ignore[arg-type]
        empty_dir = tmp_path / "no_manifest"
        empty_dir.mkdir()
        with pytest.raises(
            ManifestValidationError, match="missing regular manifest.json"
        ):
            ms.import_mod(empty_dir)
        (empty_dir / "manifest.json").mkdir()
        with pytest.raises(
            ManifestValidationError, match="missing regular manifest.json"
        ):
            ms.import_mod(empty_dir)
        nested_in_store = store_dir / "inside_src"
        nested_in_store.mkdir()
        with pytest.raises(ModStackError, match="overlap store directory"):
            ms.import_mod(nested_in_store)
        nested_in_store.rmdir()

        events: list[ProgressEvent] = []
        rec = ms.import_mod(mod_a_dir, ingest_mode="copy", on_progress=events.append)
        assert rec.mod_id == "ModA"
        assert rec.status == ModStatus.DISABLED
        assert rec.origin == ModOrigin.MANAGED
        assert rec.has_payload is True
        assert rec.file_count == 4
        assert len(events) == 3
        # Immutable library payloads are set read-only on import; mutable payloads remain writable
        assert (
            is_readonly(store_dir / "library" / "ModA" / "game" / "data" / "base.ini")
            is True
        )
        assert (
            is_readonly(store_dir / "library" / "ModA" / "game" / "config.ini") is False
        )

        # Case-insensitive duplicate import rejected
        dup_dir = _make_staging_mod(
            staging / "dup",
            "moda",
            files={"game/z.ini": (None, b"z", False)},
        )
        with pytest.raises(ModStackError, match="already registered"):
            ms.import_mod(dup_dir)

        # Pre-existing unregistered library folder rejected on import
        pre_dir = _make_staging_mod(
            staging,
            "PreExist",
            files={"game/p.ini": (None, b"p", False)},
        )
        (store_dir / "library" / "PreExist").mkdir(parents=True)
        with pytest.raises(ModStackError, match="Library directory already exists"):
            ms.import_mod(pre_dir)

        # Dry-run plan_enable points pending DEPLOYs at library/ and excludes REMOVEs
        plan = ms.plan_enable("ModA")
        assert plan.action == "enable"
        assert plan.blocking_mods == ()
        proj_by_rel = {p.relative_path: p for p in plan.projected_files}
        assert "old.big" not in proj_by_rel
        assert proj_by_rel["data/base.ini"].owner_mod_id == "ModA"
        assert "library" in str(proj_by_rel["data/base.ini"].filesystem_path)

        # Enable ModA
        en_events: list[ProgressEvent] = []
        enabled_rec = ms.enable("ModA", on_progress=en_events.append)
        assert enabled_rec.status == ModStatus.ENABLED
        assert enabled_rec.order_index == 1
        assert len(en_events) == 4
        assert vanilla_path.read_bytes() == b"mod_a base"
        assert is_readonly(vanilla_path) is True
        assert (game_dir / "config.ini").read_bytes() == b"mutable cfg"
        assert is_readonly(game_dir / "config.ini") is False
        assert not opt_removed.exists()
        assert ms.verify() == ()
        assert ms.verify("ModA", full_hash=True) == ()

        # set_root and remove_mod blocked while active
        with pytest.raises(DependencyLockError) as root_lock:
            ms.set_root("game", tmp_path / "other_game")
        assert "ModA" in root_lock.value.blocking_mods
        with pytest.raises(ModStackError, match="disable it first"):
            ms.remove_mod("ModA")
        with pytest.raises(ModStackError, match="cannot be enabled"):
            ms.enable("ModA")

        # projected_files reflects active state
        live_proj = {p.relative_path: p for p in ms.projected_files("game")}
        assert "old.big" not in live_proj
        assert live_proj["data/base.ini"].owner_mod_id == "ModA"

        # plan_disable projects restoration of displaced files
        dis_plan = ms.plan_disable("ModA")
        assert dis_plan.drift_records == ()
        dis_proj = {p.relative_path: p for p in dis_plan.projected_files}
        assert "old.big" in dis_proj
        assert "opt_new.ini" not in dis_proj

        # Disable ModA and verify exact restoration including read-only flag
        dis_events: list[ProgressEvent] = []
        disabled_rec = ms.disable("ModA", on_progress=dis_events.append)
        assert disabled_rec.status == ModStatus.DISABLED
        assert disabled_rec.order_index is None
        assert len(dis_events) == 4
        assert vanilla_path.read_bytes() == vanilla_bytes
        assert is_readonly(vanilla_path) is True
        assert opt_removed.read_bytes() == opt_removed_bytes
        assert not (game_dir / "config.ini").exists()
        assert not (store_dir / "archive" / "ModA").exists()
        assert (
            is_readonly(store_dir / "library" / "ModA" / "game" / "data" / "base.ini")
            is True
        )

        # Enable with explicit TransferMode.COPY and TransferMode.MOVE
        ms.enable("ModA", transfer=TransferMode.COPY)
        assert is_readonly(vanilla_path) is True
        ms.disable("ModA")

        ms.enable("ModA", transfer=TransferMode.MOVE)
        assert is_readonly(vanilla_path) is False
        assert not (
            store_dir / "library" / "ModA" / "game" / "data" / "base.ini"
        ).exists()
        ms.disable("ModA")
        assert (store_dir / "library" / "ModA" / "game" / "data" / "base.ini").is_file()
        assert (
            is_readonly(store_dir / "library" / "ModA" / "game" / "data" / "base.ini")
            is True
        )

        # Cross-volume policy resolution (COPY, MOVE, ERROR) via mocked st_dev mismatch
        real_lstat = os.lstat
        lib_base_str = str((store_dir / "library" / "ModA").resolve()).lower()

        class _FakeStat:
            def __init__(self, real_st: os.stat_result, st_dev: int) -> None:
                self.st_size = real_st.st_size
                self.st_mtime_ns = real_st.st_mtime_ns
                self.st_ctime_ns = real_st.st_ctime_ns
                self.st_ino = real_st.st_ino
                self.st_dev = st_dev

        def _fake_lstat(p: str) -> Any:
            real_st = real_lstat(p)
            if lib_base_str in p.lower():
                return _FakeStat(real_st, 111)
            return _FakeStat(real_st, 222)

        with monkeypatch.context() as mp:
            mp.setattr(os, "lstat", _fake_lstat)
            with ms._db.transaction():
                ms._db.set_metadata(
                    "cross_volume_policy", CrossVolumePolicy.ERROR.value
                )
            with pytest.raises(
                TransferPolicyError, match="cross_volume_policy='error'"
            ):
                ms.plan_enable("ModA")

            with ms._db.transaction():
                ms._db.set_metadata("cross_volume_policy", CrossVolumePolicy.COPY.value)
            plan_cv_copy = ms.plan_enable("ModA")
            assert plan_cv_copy.actions[0].transfer_mode == TransferMode.COPY

            with ms._db.transaction():
                ms._db.set_metadata("cross_volume_policy", CrossVolumePolicy.MOVE.value)
            plan_cv_move = ms.plan_enable("ModA")
            assert plan_cv_move.actions[0].transfer_mode == TransferMode.MOVE
        assert os.lstat is real_lstat

        # Import with ingest_mode="move", plus cancel/drift/TOCTOU error paths
        move_mod_dir = _make_staging_mod(
            staging,
            "ModMove",
            files={"game/moved.ini": (None, b"moved", False)},
        )
        ms.import_mod(move_mod_dir, ingest_mode="move")
        assert not (move_mod_dir / "game" / "moved.ini").exists()
        ms.remove_mod("ModMove", delete_revisions=True)
        assert not (store_dir / "library" / "ModMove").exists()

        # Import TOCTOU hash mismatch on copy and cross-volume move
        toctou_dir = _make_staging_mod(
            staging,
            "ToctouMod",
            files={"game/t.ini": (None, b"ttt", False)},
        )
        with monkeypatch.context() as mp:

            def _bad_import_copy(*_a: Any, **kw: Any) -> str:
                assert kw.get("expected_hash") == xxh3_64_bytes(b"ttt")
                raise DriftError(
                    "simulated copy TOCTOU mismatch",
                    expected_hash=kw.get("expected_hash"),
                    actual_hash="ffffffffffffffff",
                )

            mp.setattr(modstack_tx, "stream_copy_with_hash", _bad_import_copy)
            with pytest.raises(DriftError, match="changed during import copy"):
                ms.import_mod(toctou_dir, ingest_mode="copy")
        assert not (store_dir / "library" / "ToctouMod").exists()

        def _fake_xvol_bad_move(
            src: Any, dst: Any, **kwargs: Any
        ) -> tuple[bool, str | None]:
            assert kwargs.get("expected_hash") == xxh3_64_bytes(b"ttt")
            raise DriftError(
                "simulated move TOCTOU mismatch",
                expected_hash=kwargs.get("expected_hash"),
                actual_hash="ffffffffffffffff",
            )

        with monkeypatch.context() as mp:
            mp.setattr(modstack_tx, "move_file_with_hash", _fake_xvol_bad_move)
            with pytest.raises(DriftError, match="changed during import move"):
                ms.import_mod(toctou_dir, ingest_mode="move")
        assert (toctou_dir / "game" / "t.ini").is_file()
        assert not (store_dir / "library" / "ToctouMod").exists()

        # Import error cases: missing payload, tampered payload, cancel during validation & transfer
        bad_missing_dir = _make_staging_mod(
            staging,
            "BadMissing",
            files={"game/a.ini": (None, b"aaa", False)},
        )
        (bad_missing_dir / "game" / "a.ini").unlink()
        with pytest.raises(DriftError, match="Missing payload"):
            ms.import_mod(bad_missing_dir)

        bad_tamper_dir = _make_staging_mod(
            staging,
            "BadTamper",
            files={"game/a.ini": (None, b"aaa", False)},
        )
        (bad_tamper_dir / "game" / "a.ini").write_bytes(b"corrupted")
        with pytest.raises(DriftError, match="hash mismatch"):
            ms.import_mod(bad_tamper_dir)

        cancel_dir = _make_staging_mod(
            staging,
            "CancelMod",
            files={"game/a.ini": (None, b"aaa", False)},
        )
        with pytest.raises(ModStackCancelledError):
            ms.import_mod(cancel_dir, is_cancelled=lambda: True)

        calls = 0

        def _cancel_on_transfer() -> bool:
            nonlocal calls
            calls += 1
            return calls >= 3

        with pytest.raises(ModStackCancelledError):
            ms.import_mod(cancel_dir, is_cancelled=_cancel_on_transfer)
        assert not (store_dir / "library" / "CancelMod").exists()

        ms.remove_mod("ModA")
        assert ms.list_mods() == ()


def test_dag_locks_require_invariants_and_zero_file_meta_mod(tmp_path: Path) -> None:
    """Verify requires_mods, path locks, sibling REQUIRE non-locking, active REQUIRE guards, and 0-file meta-mods."""
    game_dir = tmp_path / "game"
    store_dir = tmp_path / "store"
    staging = tmp_path / "staging"
    game_dir.mkdir()

    base_bytes = b"base file"
    base_hash = xxh3_64_bytes(base_bytes)
    patch_bytes = b"patched file"
    patch_hash = xxh3_64_bytes(patch_bytes)

    base_dir = _make_staging_mod(
        staging,
        "BaseMod",
        files={"game/core.big": (None, base_bytes, False)},
    )
    req_exact_dir = _make_staging_mod(
        staging,
        "ReqExact",
        files={"game/core.big": (base_hash, "=", False)},
        requires_mods=("BaseMod",),
    )
    req_wild_dir = _make_staging_mod(
        staging,
        "ReqWild",
        files={"game/core.big": ("*", "=", False)},
    )
    req_absent_dir = _make_staging_mod(
        staging,
        "ReqAbsent",
        files={"game/forbidden.big": (None, "=", False)},
    )
    conflict_deploy_dir = _make_staging_mod(
        staging,
        "ConflictDeploy",
        files={"game/core.big": ("*", patch_bytes, False)},
    )
    conflict_remove_dir = _make_staging_mod(
        staging,
        "ConflictRemove",
        files={"game/core.big": ("*", None, False)},
    )
    conflict_absent_dir = _make_staging_mod(
        staging,
        "ConflictAbsent",
        files={"game/forbidden.big": (None, b"nope", False)},
    )
    meta_dir = _make_staging_mod(
        staging,
        "MetaMod",
        files={},
        requires_mods=("BaseMod", "ReqExact"),
    )

    with ModStack.init(store_dir, {"game": game_dir}, check_running_game=False) as ms:
        for d in (
            base_dir,
            req_exact_dir,
            req_wild_dir,
            req_absent_dir,
            conflict_deploy_dir,
            conflict_remove_dir,
            conflict_absent_dir,
            meta_dir,
        ):
            ms.import_mod(d)

        # Out-of-order enable blocked by requires_mods
        assert ms.plan_enable("ReqExact").blocking_mods == ("BaseMod",)
        with pytest.raises(DependencyLockError) as dep_exc:
            ms.enable("ReqExact")
        assert dep_exc.value.blocking_mods == ("BaseMod",)
        assert ms.get_locks("BaseMod") == ()
        assert ms.get_disable_order("BaseMod") == ()

        # Enable BaseMod + two sibling REQUIRE mods + absent REQUIRE + 0-file MetaMod
        ms.enable("BaseMod")
        ms.enable("ReqExact")
        ms.enable("ReqWild")
        ms.enable("ReqAbsent")
        ms.enable("MetaMod")

        # Sibling REQUIREs never lock each other; BaseMod is locked by ReqExact, ReqWild (path), and MetaMod
        assert ms.get_locks("ReqWild") == ()
        assert ms.get_locks("ReqExact") == ("MetaMod",)
        assert set(ms.get_locks("BaseMod")) == {"MetaMod", "ReqExact", "ReqWild"}

        # Topological disable order puts MetaMod before ReqExact and all dependents before BaseMod
        order = ms.get_disable_order("BaseMod")
        assert order[-1] == "BaseMod"
        assert order.index("MetaMod") < order.index("ReqExact")
        assert set(order) == {"MetaMod", "ReqExact", "ReqWild", "BaseMod"}

        # Active REQUIRE blocks REMOVE, mismatched DEPLOY, and absent-path DEPLOY
        with pytest.raises(RequirementError) as rem_req_exc:
            ms.plan_enable("ConflictRemove")
        assert rem_req_exc.value.blocking_mod_id in ("ReqExact", "ReqWild")

        with pytest.raises(RequirementError) as dep_req_exc:
            ms.plan_enable("ConflictDeploy")
        assert dep_req_exc.value.blocking_mod_id == "ReqExact"

        with pytest.raises(RequirementError) as abs_req_exc:
            ms.plan_enable("ConflictAbsent")
        assert abs_req_exc.value.blocking_mod_id == "ReqAbsent"

        # Disabling ReqExact leaves ReqWild ('*'), which permits ConflictDeploy
        ms.disable("MetaMod")
        ms.disable("ReqExact")
        ms.enable("ConflictDeploy")
        assert (game_dir / "core.big").read_bytes() == patch_bytes
        assert ms.verify() == ()

        # Verify catches REQUIRE drift when forbidden.big appears or core.big vanishes
        (game_dir / "forbidden.big").write_bytes(b"intruder")
        drifts = ms.verify("ReqAbsent", full_hash=True)
        assert len(drifts) == 1
        assert drifts[0].relative_path == "forbidden.big"
        (game_dir / "forbidden.big").unlink()

        set_readonly(game_dir / "core.big", False)
        (game_dir / "core.big").unlink()
        drifts_wild = ms.verify("ReqWild", full_hash=True)
        assert len(drifts_wild) == 1
        assert drifts_wild[0].expected_hash == "*"

        # Re-create core.big with wrong bytes so ConflictDeploy verify catches exact mismatch
        (game_dir / "core.big").write_bytes(b"wrong")
        assert len(ms.verify("ConflictDeploy", full_hash=True)) == 1
        (game_dir / "core.big").write_bytes(patch_bytes)
        assert ms.verify() == ()

        # Out-of-order disable blocked by DependencyLockError
        with pytest.raises(DependencyLockError):
            ms.disable("BaseMod")

        # Follow get_disable_order() to cleanly unwind the entire stack
        for mid in ms.get_disable_order("BaseMod"):
            ms.disable(mid)
        ms.disable("ReqAbsent")
        assert (game_dir / "core.big").exists() is False
        assert patch_hash != base_hash


def test_drift_resolutions_and_mid_disable_rollback_preserves_preflight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify SAVE/QUARANTINE/DISCARD/ABORT drift handling, dev-mode hardlink/move SAVE, and mid-disable rollback."""
    game_dir = tmp_path / "game"
    store_dir = tmp_path / "store"
    staging = tmp_path / "staging"
    game_dir.mkdir()

    (game_dir / "gone.big").write_bytes(b"to remove")
    mod_dir = _make_staging_mod(
        staging,
        "DriftMod",
        files={
            "game/immut.ini": (None, b"immut v1", False),
            "game/mut.ini": (None, b"mut v1", True),
            "game/gone.big": ("*", None, False),
        },
        transfer=TransferMode.COPY,
    )
    hl_dev_dir = _make_staging_mod(
        staging,
        "HlDevMod",
        files={"game/hl_dev.ini": (None, b"hl v1", False)},
        transfer=TransferMode.HARDLINK,
    )
    mv_dev_dir = _make_staging_mod(
        staging,
        "MvDevMod",
        files={"game/mv_dev.ini": (None, b"mv v1", False)},
        transfer=TransferMode.MOVE,
    )

    with ModStack.init(store_dir, {"game": game_dir}, check_running_game=False) as ms:
        ms.import_mod(mod_dir)
        ms.enable("DriftMod")

        # Modify immutable file, mutable file, and re-create removed file (intruder on REMOVE path)
        immut_path = game_dir / "immut.ini"
        mut_path = game_dir / "mut.ini"
        gone_path = game_dir / "gone.big"
        set_readonly(immut_path, False)
        immut_path.write_bytes(b"immut tampered")
        mut_path.write_bytes(b"mut user edited")
        gone_path.write_bytes(b"reappeared")

        # Immutable drift without resolution raises DriftError
        with pytest.raises(DriftError):
            ms.disable("DriftMod")

        # Immutable drift ABORT raises DriftError; SAVE on immutable raises DriftError
        with pytest.raises(DriftError):
            ms.disable(
                "DriftMod",
                drift_resolutions={
                    "game/immut.ini": DriftResolution.ABORT,
                    "game/mut.ini": DriftResolution.DISCARD,
                    "game/gone.big": DriftResolution.DISCARD,
                },
            )
        with pytest.raises(DriftError, match="SAVE is only allowed"):
            ms.disable(
                "DriftMod",
                drift_resolutions={
                    "game/immut.ini": DriftResolution.SAVE,
                    "game/mut.ini": DriftResolution.DISCARD,
                    "game/gone.big": DriftResolution.DISCARD,
                },
            )

        # Mutable drift without resolution raises MutableDriftError; ABORT raises MutableDriftError
        with pytest.raises(MutableDriftError):
            ms.disable(
                "DriftMod",
                drift_resolutions={
                    "game/immut.ini": DriftResolution.DISCARD,
                    "game/gone.big": DriftResolution.DISCARD,
                },
            )
        with pytest.raises(MutableDriftError):
            ms.disable(
                "DriftMod",
                drift_resolutions={
                    "game/immut.ini": DriftResolution.DISCARD,
                    "game/mut.ini": DriftResolution.ABORT,
                    "game/gone.big": DriftResolution.DISCARD,
                },
            )

        # Mark manifest.json read-only to confirm SAVE clears RO before atomic rewrite
        manifest_file = store_dir / "library" / "DriftMod" / "manifest.json"
        set_readonly(manifest_file, True)

        # Inject a FileLockError during Wave 1 unlink of immut.ini AFTER pre-flight SAVE + QUARANTINE
        real_unlink = unlink_file

        def _fail_on_immut(path: Path | str, **kwargs: Any) -> None:
            if Path(path).name == "immut.ini":
                raise FileLockError(path, 32)
            real_unlink(path, **kwargs)

        with monkeypatch.context() as mp:
            mp.setattr(modstack_tx, "unlink_file", _fail_on_immut)
            with pytest.raises(FileLockError):
                ms.disable(
                    "DriftMod",
                    drift_resolutions={
                        "GAME/IMMUT.INI": DriftResolution.QUARANTINE,
                        "game/mut.ini": DriftResolution.SAVE,
                        "game/gone.big": DriftResolution.DISCARD,
                    },
                )

        # Rolled back cleanly to ENABLED, while pre-flight SAVE and QUARANTINE persisted durably
        rec_after = next(m for m in ms.list_mods() if m.mod_id == "DriftMod")
        assert rec_after.status == ModStatus.ENABLED
        assert (
            store_dir / "library" / "DriftMod" / "game" / "mut.ini"
        ).read_bytes() == b"mut user edited"
        revs = ms.list_revisions("DriftMod")
        rev_reasons = {r.reason for r in revs}
        assert rev_reasons == {"mutable_save", "quarantine"}
        assert len(ms.list_revisions()) == len(revs)

        # Now disable cleanly with DISCARD: intruder on gone.big is cleared in Wave 1 and archive restored in Wave 2
        ms.disable("DriftMod", drift_resolutions=DriftResolution.DISCARD)
        assert gone_path.read_bytes() == b"to remove"
        assert not immut_path.exists()
        assert not mut_path.exists()

        # Pre-flight SAVE in dev mode preserves HARDLINK shared inode and MOVE single-copy semantics
        ms.import_mod(hl_dev_dir)
        ms.enable("HlDevMod")
        ms.set_development_mode("HlDevMod", True)
        hl_target = game_dir / "hl_dev.ini"
        hl_lib = store_dir / "library" / "HlDevMod" / "game" / "hl_dev.ini"
        orig_ino = get_file_identity(hl_lib)[3:5]
        hl_target.write_bytes(b"hl v2 edited")
        ms.disable("HlDevMod", drift_resolutions=DriftResolution.SAVE)
        assert hl_lib.read_bytes() == b"hl v2 edited"
        assert get_file_identity(hl_lib)[3:5] == orig_ino
        ms.set_development_mode("HlDevMod", False)

        ms.import_mod(mv_dev_dir)
        ms.enable("MvDevMod")
        ms.set_development_mode("MvDevMod", True)
        mv_target = game_dir / "mv_dev.ini"
        mv_lib = store_dir / "library" / "MvDevMod" / "game" / "mv_dev.ini"
        assert not mv_lib.exists()
        mv_target.write_bytes(b"mv v2 edited")
        ms.disable("MvDevMod", drift_resolutions=DriftResolution.SAVE)
        assert not mv_target.exists()
        assert mv_lib.read_bytes() == b"mv v2 edited"
        assert ms.get_manifest("MvDevMod").entries[0].expected == xxh3_64_bytes(
            b"mv v2 edited"
        )


def test_enable_disable_error_paths_and_running_game_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify precondition failures, dev-mode overlap lock, running-game block, and rollback error chaining."""
    game_dir = tmp_path / "game"
    store_dir = game_dir / ".lotm-modstack"
    staging = tmp_path / "staging"
    game_dir.mkdir()

    bad_store_mod = _make_staging_mod(
        staging,
        "BadStore",
        files={"game/.lotm-modstack/evil.txt": (None, b"evil", False)},
    )
    bad_root_mod = _make_staging_mod(
        staging,
        "BadRoot",
        files={"other/a.ini": (None, b"a", False)},
    )
    req_absent_fail = _make_staging_mod(
        staging,
        "ReqAbsentFail",
        files={"game/existing.ini": (None, b"x", False)},
    )
    req_wild_fail = _make_staging_mod(
        staging,
        "ReqWildFail",
        files={"game/missing.ini": ("*", b"x", False)},
    )
    req_exact_fail = _make_staging_mod(
        staging,
        "ReqExactFail",
        files={"game/existing.ini": ("0000000000000000", b"x", False)},
    )
    good_mod = _make_staging_mod(
        staging,
        "GoodMod",
        files={
            "game/a.ini": (None, b"aaa", False),
            "game/b.ini": (None, b"bbb", False),
        },
        transfer=TransferMode.COPY,
    )
    overlap_mod = _make_staging_mod(
        staging,
        "OverlapMod",
        files={"game/a.ini": ("*", b"ccc", False)},
    )

    (game_dir / "existing.ini").write_bytes(b"already here")
    (game_dir / "dir_target").mkdir()
    dir_collision_mod = _make_staging_mod(
        staging,
        "DirCollision",
        files={"game/dir_target": ("?", b"file", False)},
    )

    with ModStack.init(store_dir, {"game": game_dir}, check_running_game=False) as ms:
        for d in (
            bad_store_mod,
            bad_root_mod,
            req_absent_fail,
            req_wild_fail,
            req_exact_fail,
            good_mod,
            overlap_mod,
            dir_collision_mod,
        ):
            ms.import_mod(d)

        with pytest.raises(ManifestValidationError, match="protected ModStack store"):
            ms.plan_enable("BadStore")
        with pytest.raises(ModStackError, match="unregistered root"):
            ms.plan_enable("BadRoot")
        with pytest.raises(ModStackError, match="Target path is a directory"):
            ms.plan_enable("DirCollision")
        with pytest.raises(RequirementError, match="absent"):
            ms.plan_enable("ReqAbsentFail")
        with pytest.raises(RequirementError, match="exist"):
            ms.plan_enable("ReqWildFail")
        with pytest.raises(RequirementError, match="requires hash"):
            ms.plan_enable("ReqExactFail")

        # Snapshot-only mod (has_payload=0) rejected on enable and disable
        with ms._db.transaction() as conn:
            conn.execute("UPDATE mods SET has_payload = 0 WHERE mod_id = 'GoodMod';")
        with pytest.raises(TransferPolicyError, match="Snapshot-only"):
            ms.plan_enable("GoodMod")
        with ms._db.transaction() as conn:
            conn.execute(
                "UPDATE mods SET status = 'enabled', order_index = 99 WHERE mod_id = 'GoodMod';"
            )
        with pytest.raises(TransferPolicyError, match="has_payload=0"):
            ms.plan_disable("GoodMod")
        with ms._db.transaction() as conn:
            conn.execute(
                "UPDATE mods SET status = 'disabled', order_index = NULL, has_payload = 1 "
                "WHERE mod_id = 'GoodMod';"
            )

        # Tampered or missing library payload raises DriftError on plan_enable
        lib_a = store_dir / "library" / "GoodMod" / "game" / "a.ini"
        set_readonly(lib_a, False)
        lib_a.write_bytes(b"tampered")
        with pytest.raises(DriftError, match="Library payload hash mismatch"):
            ms.plan_enable("GoodMod")
        lib_a.unlink()
        with pytest.raises(DriftError, match="Library payload missing"):
            ms.plan_enable("GoodMod")
        lib_a.write_bytes(b"aaa")
        set_readonly(lib_a, True)

        # Cancellation before start, in Wave 1, and in Wave 2 rolls back cleanly to disabled
        with pytest.raises(ModStackCancelledError):
            ms.enable("GoodMod", is_cancelled=lambda: True)
        assert not (game_dir / "a.ini").exists()

        # Enable GoodMod, then mark it development_mode=1 to verify dev-mode overlap lock
        ms.enable("GoodMod")
        with ms._db.transaction() as conn:
            conn.execute(
                "UPDATE mods SET development_mode = 1 WHERE mod_id = 'GoodMod';"
            )
        with pytest.raises(DependencyLockError, match="developer-mode"):
            ms.plan_enable("OverlapMod")
        with ms._db.transaction() as conn:
            conn.execute(
                "UPDATE mods SET development_mode = 0 WHERE mod_id = 'GoodMod';"
            )

        # Mid-Wave-1 cancellation during enable of OverlapMod rolls back cleanly
        w1_calls = 0

        def _cancel_wave1() -> bool:
            nonlocal w1_calls
            w1_calls += 1
            return w1_calls >= 2

        with pytest.raises(ModStackCancelledError):
            ms.enable("OverlapMod", is_cancelled=_cancel_wave1)
        assert (game_dir / "a.ini").read_bytes() == b"aaa"

        # Mid-copy (pre-commit TOCTOU mismatch) and cross-volume-move library drift roll back cleanly
        def _write_corrupt_copy(src: Any, dst: Any, **kw: Any) -> str:
            assert kw.get("expected_hash") == xxh3_64_bytes(b"ccc")
            raise DriftError(
                "simulated copy TOCTOU mismatch",
                expected_hash=kw.get("expected_hash"),
                actual_hash="ffffffffffffffff",
            )

        with monkeypatch.context() as mp:
            mp.setattr(
                modstack_tx,
                "stream_copy_with_hash",
                _write_corrupt_copy,
            )
            with pytest.raises(DriftError, match="changed during copy"):
                ms.enable("OverlapMod", transfer=TransferMode.COPY)
        assert (game_dir / "a.ini").read_bytes() == b"aaa"

        real_move = move_file_with_hash
        move_calls = 0

        def _bad_xvol_place(
            src: Any, dst: Any, **kwargs: Any
        ) -> tuple[bool, str | None]:
            nonlocal move_calls
            move_calls += 1
            if move_calls == 2:
                assert kwargs.get("expected_hash") == xxh3_64_bytes(b"ccc")
                # Simulate real cross-volume pre-commit mismatch: source stays intact, dest untouched
                with monkeypatch.context() as xmp:
                    xmp.setattr(modstack_tx, "move_file_with_hash", real_move)
                    raise DriftError(
                        "simulated cross-volume TOCTOU mismatch",
                        expected_hash=kwargs.get("expected_hash"),
                        actual_hash="ffffffffffffffff",
                    )
            return real_move(src, dst, **kwargs)

        with monkeypatch.context() as mp:
            mp.setattr(modstack_tx, "move_file_with_hash", _bad_xvol_place)
            with pytest.raises(DriftError, match="changed during cross-volume move"):
                ms.enable("OverlapMod", transfer=TransferMode.MOVE)
        assert (game_dir / "a.ini").read_bytes() == b"aaa"
        assert ms._db.get_pending_intent() is None
        assert (
            store_dir / "library" / "OverlapMod" / "game" / "a.ini"
        ).read_bytes() == b"ccc"

        # Wave 2 cancellation during enable rolls back cleanly
        w2_calls = 0

        def _cancel_wave2() -> bool:
            nonlocal w2_calls
            w2_calls += 1
            return w2_calls >= 4

        with pytest.raises(ModStackCancelledError):
            ms.enable("OverlapMod", is_cancelled=_cancel_wave2)
        assert (game_dir / "a.ini").read_bytes() == b"aaa"

        # Enable OverlapMod cleanly, then verify Wave 2 missing/corrupt archive & disable cancel rollback
        ms.enable("OverlapMod")
        with pytest.raises(ModStackCancelledError):
            ms.disable("OverlapMod", is_cancelled=lambda: True)

        # Corrupt archive triggers DriftError and rolls back OverlapMod to enabled
        arc_a = store_dir / "archive" / "OverlapMod" / "game" / "a.ini"
        set_readonly(arc_a, False)
        arc_a.write_bytes(b"corrupted arc")
        with pytest.raises(DriftError, match="Archive backup hash mismatch"):
            ms.disable("OverlapMod")
        assert (game_dir / "a.ini").read_bytes() == b"ccc"

        arc_a.unlink()
        with pytest.raises(DriftError, match="Archive backup missing"):
            ms.disable("OverlapMod")
        arc_a.write_bytes(b"aaa")
        set_readonly(arc_a, True)

        # Disable Wave 1 and Wave 2 cancellations roll back to enabled
        d1_calls = 0

        def _cancel_d1() -> bool:
            nonlocal d1_calls
            d1_calls += 1
            return d1_calls >= 2

        with pytest.raises(ModStackCancelledError):
            ms.disable("OverlapMod", is_cancelled=_cancel_d1)
        assert (game_dir / "a.ini").read_bytes() == b"ccc"

        with pytest.raises(ModStackCancelledError, match="Wave 2"):
            ms.disable(
                "OverlapMod",
                is_cancelled=lambda: not (game_dir / "a.ini").exists(),
            )
        assert (game_dir / "a.ini").read_bytes() == b"ccc"

        # Inline rollback failure chains RecoveryRequiredError on both enable and disable
        d_rb_calls = 0

        def _cancel_d_rb() -> bool:
            nonlocal d_rb_calls
            d_rb_calls += 1
            return d_rb_calls >= 2

        with monkeypatch.context() as mp:
            mp.setattr(
                modstack_tx,
                "run_disable_rollback_waves",
                lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("rb boom")),
            )
            with pytest.raises(RecoveryRequiredError, match="Inline rollback"):
                ms.disable("OverlapMod", is_cancelled=_cancel_d_rb)
        report = ms.recover()
        assert report.had_pending_transaction is True
        assert report.action_taken == "rolled_back_disable"

        ms.disable("OverlapMod")
        (store_dir / "archive" / "GoodMod").mkdir(parents=True, exist_ok=True)
        ms.disable("GoodMod")
        assert not (store_dir / "archive" / "GoodMod").exists()

        w_rb_calls = 0

        def _cancel_w_rb() -> bool:
            nonlocal w_rb_calls
            w_rb_calls += 1
            return w_rb_calls >= 2

        with monkeypatch.context() as mp:
            mp.setattr(
                modstack_tx,
                "run_disable_waves",
                lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("en rb boom")),
            )
            with pytest.raises(RecoveryRequiredError, match="Inline rollback"):
                ms.enable("GoodMod", is_cancelled=_cancel_w_rb)
        ms.recover()

        # Missing manifest on registered disabled mod -> get_manifest raises, list_mods returns file_count=0
        (store_dir / "library" / "GoodMod" / "manifest.json").unlink()
        with pytest.raises(ModStackError, match="Manifest file missing"):
            ms.get_manifest("GoodMod")
        gm_rec = next(m for m in ms.list_mods() if m.mod_id == "GoodMod")
        assert gm_rec.file_count == 0
        with pytest.raises(ModStackError, match="not registered"):
            ms.get_manifest("NoSuchMod")
        with pytest.raises(ModStackError, match="cannot be disabled"):
            ms.plan_disable("GoodMod")

    # Running-game check emits warning in plan_* and raises FileLockError in enable/disable
    py_dir = canonicalize_directory(Path(sys.executable).parent)
    proc = subprocess.Popen(
        [sys.executable, "-c", "import sys; sys.stdin.read()"],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        rg_store = tmp_path / "rg_store"
        with ModStack.init(rg_store, {"py": py_dir}, check_running_game=True) as rg_ms:
            rg_mod = _make_staging_mod(
                staging,
                "RgMod",
                files={"py/__lotm_nonexistent_probe__.tmp": (None, b"probe", False)},
                transfer=TransferMode.COPY,
            )
            rg_ms.import_mod(rg_mod)
            p_en = rg_ms.plan_enable("RgMod")
            assert any("Running process" in w for w in p_en.warnings)
            with pytest.raises(FileLockError, match="Running process"):
                rg_ms.enable("RgMod")

            with rg_ms._db.transaction() as conn:
                conn.execute(
                    "UPDATE mods SET status = 'enabled', order_index = 1 WHERE mod_id = 'RgMod';"
                )
                conn.execute(
                    "INSERT INTO stack_entries "
                    "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
                    "stage, required_hash, expected_hash, is_mutable, archived, restore_readonly) "
                    "VALUES ('PY/__LOTM_NONEXISTENT_PROBE__.TMP', 1, 'py', '__lotm_nonexistent_probe__.tmp', "
                    "'RgMod', 'require', 'committed', NULL, '=', 0, 0, 0);"
                )
            p_dis = rg_ms.plan_disable("RgMod")
            assert any("Running process" in w for w in p_dis.warnings)
            with pytest.raises(FileLockError, match="Running process"):
                rg_ms.disable("RgMod")
    finally:
        if proc.stdin is not None:
            proc.stdin.close()
        proc.wait(timeout=10)


def test_store_lock_concurrency_and_review_regressions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify StoreLock read/write concurrency, verify/cache paths, import move rollback, drift validation, and remove_mod atomicity."""
    game_dir = tmp_path / "game"
    store_dir = tmp_path / "store"
    staging = tmp_path / "staging"
    game_dir.mkdir()

    # create_hardlink(..., set_dest_readonly=False) clears pre-existing RO on shared MFT record
    hl_src = tmp_path / "ro_src.bin"
    hl_dst = tmp_path / "rw_dst.bin"
    hl_src.write_bytes(b"shared")
    set_readonly(hl_src, True)
    create_hardlink(hl_src, hl_dst, set_dest_readonly=False)
    assert is_readonly(hl_dst) is False
    assert is_readonly(hl_src) is False

    base_bytes = b"base payload"
    base_hash = xxh3_64_bytes(base_bytes)
    top_bytes = b"top payload"
    top_hash = xxh3_64_bytes(top_bytes)
    remove_target_bytes = b"to be removed"
    remove_target_hash = xxh3_64_bytes(remove_target_bytes)
    (game_dir / "rm.ini").write_bytes(remove_target_bytes)

    mod_base = _make_staging_mod(
        staging,
        "BaseLayer",
        files={
            "game/shared.ini": (None, base_bytes, False),
            "game/chain.ini": (None, base_bytes, False),
            "game/rm.ini": (remove_target_hash, None, False),
        },
        transfer=TransferMode.COPY,
    )
    mod_mid_rm = _make_staging_mod(
        staging,
        "MidRemove",
        files={"game/chain.ini": (base_hash, None, False)},
        transfer=TransferMode.COPY,
    )
    mod_top = _make_staging_mod(
        staging,
        "TopOverride",
        files={
            "game/shared.ini": (base_hash, top_bytes, False),
            "game/chain.ini": ("?", top_bytes, False),
        },
        transfer=TransferMode.COPY,
    )
    mod_move_fail = _make_staging_mod(
        staging,
        "MoveRollback",
        files={
            "game/m1.ini": (None, b"one", False),
            "game/m2.ini": (None, b"two", False),
        },
        transfer=TransferMode.COPY,
    )

    with ModStack.init(store_dir, {"game": game_dir}, check_running_game=False) as ms:
        ms.import_mod(mod_base)
        ms.import_mod(mod_mid_rm)
        ms.import_mod(mod_top)
        ms.enable("BaseLayer")
        ms.enable("MidRemove")
        (game_dir / "chain.ini").write_bytes(b"untracked after remove")
        ms.enable("TopOverride")

        # While StoreLock is held externally, read-only methods succeed and mutating methods fail
        with (
            StoreLock(store_dir),
            ModStack.open(store_dir, check_running_game=False) as reader,
        ):
            assert len(reader.list_mods()) == 3
            assert reader.projected_files("game")
            assert reader.verify() == ()
            assert reader.plan_disable("TopOverride").action == "disable"
            with pytest.raises(StoreLockError):
                reader.set_root("extra", tmp_path / "extra")
            with pytest.raises(StoreLockError):
                reader.disable("TopOverride")
            with pytest.raises(StoreLockError):
                reader.enable("TopOverride")
            with pytest.raises(StoreLockError):
                reader.import_mod(mod_move_fail)
            with pytest.raises(StoreLockError):
                reader.remove_mod("TopOverride")
            with pytest.raises(StoreLockError):
                reader.recover()

        # plan_disable on BaseLayer preserves upper TopOverride entry for shared.ini
        base_dis_plan = ms.plan_disable("BaseLayer")
        base_proj = {p.relative_path: p for p in base_dis_plan.projected_files}
        assert base_proj["shared.ini"].owner_mod_id == "TopOverride"
        assert base_proj["shared.ini"].expected_hash == top_hash

        # plan_disable on TopOverride sees intermediate REMOVE on chain.ini -> owner_mod_id is None
        top_dis_plan = ms.plan_disable("TopOverride")
        top_proj = {p.relative_path: p for p in top_dis_plan.projected_files}
        assert top_proj["chain.ini"].owner_mod_id is None

        # projected_files still lists missing tracked DEPLOY file and plan_disable reports missing drift
        shared_path = game_dir / "shared.ini"
        set_readonly(shared_path, False)
        shared_path.unlink()
        proj_missing = {p.relative_path: p for p in ms.projected_files("game")}
        assert proj_missing["shared.ini"].owner_mod_id == "TopOverride"
        assert proj_missing["shared.ini"].expected_hash == top_hash
        missing_dis_plan = ms.plan_disable("TopOverride")
        assert any(
            d.relative_path == "shared.ini" and d.actual_hash is None
            for d in missing_dis_plan.drift_records
        )
        shared_path.write_bytes(top_bytes)
        set_readonly(shared_path, True)

        # verify() progress, cancellation, REMOVE drift, exact REQUIRE drift, and cache hit
        events: list[ProgressEvent] = []
        assert ms.verify(on_progress=events.append) == ()
        assert len(events) >= 3
        with pytest.raises(ModStackCancelledError):
            ms.verify(is_cancelled=lambda: True)

        real_hash = hash_file_checked
        hash_calls = 0

        def _counting_hash(path: Path | str, **kwargs: Any) -> str:
            nonlocal hash_calls
            hash_calls += 1
            return real_hash(path, **kwargs)

        with monkeypatch.context() as mp:
            mp.setattr(modstack_store_ops, "hash_file_checked", _counting_hash)
            assert ms.verify("TopOverride", full_hash=False) == ()
            assert hash_calls == 1
            hash_calls = 0
            assert ms.verify("TopOverride", full_hash=True) == ()
            assert hash_calls == 2

        # Re-creating a REMOVE target is reported as drift by verify()
        (game_dir / "rm.ini").write_bytes(b"intruder")
        rm_drifts = ms.verify("BaseLayer")
        assert any(
            d.relative_path == "rm.ini" and d.expected_hash is None for d in rm_drifts
        )
        (game_dir / "rm.ini").unlink()

        # Verify exact REQUIRE drift detection
        with ms._db.transaction() as conn:
            conn.execute(
                "INSERT INTO stack_entries "
                "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
                "stage, required_hash, expected_hash, is_mutable, archived, restore_readonly) "
                "VALUES ('GAME/SHARED.INI', 99, 'game', 'shared.ini', 'MidRemove', 'require', "
                "'committed', '0000000000000000', '=', 0, 0, 0);"
            )
        req_drifts = ms.verify("MidRemove")
        assert any(
            d.relative_path == "shared.ini" and d.expected_hash == "0000000000000000"
            for d in req_drifts
        )
        with ms._db.transaction() as conn:
            conn.execute("DELETE FROM stack_entries WHERE depth = 99;")

        # Disabling invalidates file_status_cache entries for the mod's paths
        assert (
            ms._db.connection.execute(
                "SELECT COUNT(*) FROM file_status_cache WHERE normalized_key = 'GAME/SHARED.INI';"
            ).fetchone()[0]
            == 1
        )
        ms.disable("TopOverride")
        assert (
            ms._db.connection.execute(
                "SELECT COUNT(*) FROM file_status_cache WHERE normalized_key = 'GAME/SHARED.INI';"
            ).fetchone()[0]
            == 0
        )

        # Verify invalid drift_resolutions types and SAVE on REMOVE rejected even in dev mode
        ms.disable("MidRemove", drift_resolutions=DriftResolution.DISCARD)
        (game_dir / "rm.ini").write_bytes(b"reappeared")
        with ms._db.transaction() as conn:
            conn.execute(
                "UPDATE mods SET development_mode = 1 WHERE mod_id = 'BaseLayer';"
            )
        with pytest.raises(TypeError, match="drift_resolutions must be"):
            ms.disable("BaseLayer", drift_resolutions=["bad"])  # type: ignore[arg-type]
        with pytest.raises(TypeError, match="Invalid drift resolution"):
            ms.disable("BaseLayer", drift_resolutions={"game/rm.ini": "discard"})  # type: ignore[dict-item]
        with pytest.raises(DriftError, match="SAVE is only allowed"):
            ms.disable(
                "BaseLayer", drift_resolutions={"game/rm.ini": DriftResolution.SAVE}
            )
        with ms._db.transaction() as conn:
            conn.execute(
                "UPDATE mods SET development_mode = 0 WHERE mod_id = 'BaseLayer';"
            )
        (game_dir / "rm.ini").unlink()

        # import_mod(ingest_mode="move") rolls back already-moved files on cancel/failure
        with pytest.raises(ModStackCancelledError, match="transfer"):
            ms.import_mod(
                mod_move_fail,
                ingest_mode="move",
                is_cancelled=lambda: not (mod_move_fail / "game" / "m1.ini").exists(),
            )
        assert (mod_move_fail / "game" / "m1.ini").read_bytes() == b"one"
        assert (mod_move_fail / "game" / "m2.ini").read_bytes() == b"two"
        assert not (store_dir / "library" / "MoveRollback").exists()

        # remove_mod keeps DB row intact when removing library/<mod_id>/ fails
        with monkeypatch.context() as mp:
            mp.setattr(
                modstack_tx,
                "remove_tree_safe",
                lambda _p: (_ for _ in ()).throw(PermissionError("locked")),
            )
            with pytest.raises(PermissionError, match="locked"):
                ms.remove_mod("TopOverride")
        assert any(m.mod_id == "TopOverride" for m in ms.list_mods())

        # set_root invalidates cache for updated root
        with ms._db.transaction() as conn:
            conn.execute(
                "INSERT INTO file_status_cache "
                "(normalized_key, size_bytes, mtime_ns, ctime_ns, st_dev, st_ino, hash_value) "
                "VALUES ('EXTRA/A.INI', 1, '0x1', '0x1', '0x1', '0x1', '0000000000000000');"
            )
        extra_dir = tmp_path / "extra_root"
        extra_dir.mkdir()
        ms.set_root("extra", extra_dir)
        assert (
            ms._db.connection.execute(
                "SELECT COUNT(*) FROM file_status_cache WHERE normalized_key = 'EXTRA/A.INI';"
            ).fetchone()[0]
            == 0
        )

        # Exercise store_ops guardrails: ensure_dir_exists on file/junction, _scan_root_files junction/subdir
        plain_file = tmp_path / "plain_file.txt"
        plain_file.write_bytes(b"x")
        with pytest.raises(NotADirectoryError):
            modstack_store_ops.ensure_dir_exists(plain_file)

        junc_dir = game_dir / "ignored_junc"
        _create_junction(junc_dir, extra_dir)
        try:
            with pytest.raises(ModStackError, match="Reparse point"):
                modstack_store_ops.ensure_dir_exists(junc_dir)
            (game_dir / "nested").mkdir(exist_ok=True)
            (game_dir / "nested" / "sub.txt").write_bytes(b"sub")
            proj_rels = {p.relative_path for p in ms.projected_files("game")}
            assert "nested/sub.txt" in proj_rels
            assert ms._scan_root_files(store_dir) == {}
            assert ms._scan_root_files(tmp_path / "does_not_exist") == {}
        finally:
            junc_dir.rmdir()

        # verify() treats directory at target path as missing, emits require progress, and honours cancel in require loop
        rm_dir_target = game_dir / "rm_dir.ini"
        rm_dir_target.mkdir()
        with ms._db.transaction() as conn:
            conn.execute(
                "INSERT INTO stack_entries "
                "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
                "stage, required_hash, expected_hash, is_mutable, archived, restore_readonly) "
                "VALUES ('GAME/RM_DIR.INI', 98, 'game', 'rm_dir.ini', 'BaseLayer', 'require', "
                "'committed', '*', '=', 0, 0, 0);"
            )
        req_events: list[ProgressEvent] = []
        dir_drifts = ms.verify("BaseLayer", on_progress=req_events.append)
        assert any(
            d.relative_path == "rm_dir.ini" and d.actual_hash is None
            for d in dir_drifts
        )
        assert any(e.current_path == "game/rm_dir.ini" for e in req_events)

        cancel_after_mutating = False

        def _flip_cancel(evt: ProgressEvent) -> None:
            nonlocal cancel_after_mutating
            if evt.completed_files == len(req_events) - 1:
                cancel_after_mutating = True

        with pytest.raises(ModStackCancelledError):
            ms.verify(
                "BaseLayer",
                on_progress=_flip_cancel,
                is_cancelled=lambda: cancel_after_mutating,
            )
        with ms._db.transaction() as conn:
            conn.execute("DELETE FROM stack_entries WHERE depth = 98;")
        rm_dir_target.rmdir()

        # ModStack.init() cleans up newly created store directory if post-canonicalization validation fails
        init_cleanup_store = tmp_path / "init_fail_store"
        with monkeypatch.context() as mp:
            calls_val = 0
            real_validate = modstack_store_ops.get_locks
            assert callable(real_validate)
            from lotm.modstack import engine as _eng

            orig_val = validate_roots_no_overlap

            def _fail_second_validate(*args: Any, **kwargs: Any) -> dict[str, Path]:
                nonlocal calls_val
                calls_val += 1
                if calls_val == 2:
                    raise ValueError("post-canon fail")
                return orig_val(*args, **kwargs)

            mp.setattr(_eng, "validate_roots_no_overlap", _fail_second_validate)
            with pytest.raises(ValueError, match="post-canon fail"):
                ModStack.init(init_cleanup_store, {"game": game_dir})
        assert not init_cleanup_store.exists()


def test_audit_safety_guards_f2_f3_f4_f5_f7(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify F2 (DISCARD/QUARANTINE), F3 (Wave 1 evacuation hash), F4.1 (RO preservation), F5 (SAVE vs REQUIRE), and F7 (non-NTFS fallback)."""
    game_dir = tmp_path / "game"
    store_dir = tmp_path / "store"
    staging = tmp_path / "staging"
    game_dir.mkdir()

    def _make_mod(
        name: str,
        files: dict[str, tuple[str | None, str | bytes | None, bool]],
        transfer: TransferMode = TransferMode.HARDLINK,
    ) -> Path:
        mod_dir = staging / name
        mod_dir.mkdir(parents=True, exist_ok=True)
        entries: list[ManifestEntry] = []
        for pk, (req, payload, mut) in files.items():
            rid, rel = pk.split("/", 1)
            if isinstance(payload, bytes):
                dst = mod_dir / rid / Path(rel)
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(payload)
                exp: str | None = xxh3_64_bytes(payload)
            else:
                exp = payload
            entries.append(ManifestEntry(rid, rel, req, exp, mut))
        ModManifest(1, name, transfer, (), tuple(entries)).save(
            mod_dir / "manifest.json"
        )
        return mod_dir

    with ModStack.init(
        store_dir,
        {"game": game_dir},
        cross_volume_policy=CrossVolumePolicy.COPY,
        check_running_game=False,
    ) as ms:
        # F7: same-volume non-NTFS volume falls back from HARDLINK to COPY via volume_supports_hardlinks
        non_ntfs_mod = _make_mod(
            "NonNtfs", {"game/n.ini": (None, b"ntfs?", False)}, TransferMode.HARDLINK
        )
        ms.import_mod(non_ntfs_mod)
        with monkeypatch.context() as mp:
            mp.setattr(
                modstack_store_ops, "volume_supports_hardlinks", lambda _p: False
            )
            ms.enable("NonNtfs")
        row_ntfs = ms._db.connection.execute(
            "SELECT transfer_used FROM stack_entries WHERE mod_id = 'NonNtfs';"
        ).fetchone()
        assert row_ntfs["transfer_used"] == "copy"
        ms.disable("NonNtfs")

        # Same-volume non-hardlink filesystem under policy='error' emits clear non-hardlink message
        with ms._db.transaction() as conn:
            conn.execute(
                "UPDATE store_metadata SET value = 'error' WHERE key = 'cross_volume_policy';"
            )
        with monkeypatch.context() as mp:
            mp.setattr(
                modstack_store_ops, "volume_supports_hardlinks", lambda _p: False
            )
            with pytest.raises(
                TransferPolicyError, match="non-hardlink-capable filesystem"
            ):
                ms.enable("NonNtfs")
        with ms._db.transaction() as conn:
            conn.execute(
                "UPDATE store_metadata SET value = 'copy' WHERE key = 'cross_volume_policy';"
            )

        # F4.1: Wave 1 evacuation preserves FILE_ATTRIBUTE_READONLY on lower mod's HARDLINK library file
        low_dir = _make_mod(
            "LowHl", {"game/shared.ini": (None, b"low", False)}, TransferMode.HARDLINK
        )
        high_dir = _make_mod(
            "HighOvr",
            {"game/shared.ini": (xxh3_64_bytes(b"low"), b"high", False)},
            TransferMode.COPY,
        )
        ms.import_mod(low_dir)
        ms.import_mod(high_dir)
        ms.enable("LowHl")
        low_lib = store_dir / "library" / "LowHl" / "game" / "shared.ini"
        assert is_readonly(low_lib) is True

        # F3: Wave 1 live hash mismatch against stale cache raises DriftError before evacuation
        with ms._db.transaction() as conn:
            conn.execute(
                "UPDATE file_status_cache SET hash_value = ? WHERE normalized_key = 'GAME/SHARED.INI';",
                (xxh3_64_bytes(b"low"),),
            )
        real_hash = hash_file_checked

        def _stale_evac_hash(path: Any, **kwargs: Any) -> str:
            if Path(path) == game_dir / "shared.ini":
                return "0000000000000000"
            return real_hash(path, **kwargs)

        with monkeypatch.context() as mp:
            mp.setattr(modstack_tx, "hash_file_checked", _stale_evac_hash)
            with pytest.raises(DriftError, match="changed before evacuation"):
                ms.enable("HighOvr")

        # F3: Wave 1 mid-evacuation TOCTOU mismatch clears transaction_intent and rolls back cleanly
        def _bad_evac_move(
            src: Any, dst: Any, **kwargs: Any
        ) -> tuple[bool, str | None]:
            assert kwargs.get("expected_hash") == xxh3_64_bytes(b"low")
            raise DriftError(
                "simulated evac mismatch",
                expected_hash=kwargs.get("expected_hash"),
                actual_hash="1111111111111111",
            )

        with monkeypatch.context() as mp:
            mp.setattr(modstack_tx, "move_file_with_hash", _bad_evac_move)
            with pytest.raises(DriftError, match="changed during evacuation"):
                ms.enable("HighOvr")
        assert ms._db.get_pending_intent() is None
        assert (game_dir / "shared.ini").read_bytes() == b"low"

        # Clean enable of HighOvr preserves RO on LowHl's library payload (F4.1)
        ms.enable("HighOvr")
        assert is_readonly(low_lib) is True
        ms.disable("HighOvr")
        ms.disable("LowHl")

        # F2: DISCARD and QUARANTINE rejected on drifted MOVE and same-inode HARDLINK
        mv_dir = _make_mod(
            "MvDrift", {"game/mv.ini": (None, b"mv1", False)}, TransferMode.MOVE
        )
        ms.import_mod(mv_dir)
        ms.enable("MvDrift")
        (game_dir / "mv.ini").write_bytes(b"mv_edited")
        for res in (DriftResolution.DISCARD, DriftResolution.QUARANTINE):
            with pytest.raises(DriftError, match="MOVE-deployed file"):
                ms.disable("MvDrift", drift_resolutions=res)
        (game_dir / "mv.ini").write_bytes(b"mv1")
        ms.disable("MvDrift")

        hl_dir = _make_mod(
            "HlDrift", {"game/hl.ini": (None, b"hl1", False)}, TransferMode.HARDLINK
        )
        ms.import_mod(hl_dir)
        ms.enable("HlDrift")
        hl_target = game_dir / "hl.ini"
        set_readonly(hl_target, False)
        hl_target.write_bytes(b"hl_edited")
        for res in (DriftResolution.DISCARD, DriftResolution.QUARANTINE):
            with pytest.raises(DriftError, match="shared-inode HARDLINK"):
                ms.disable("HlDrift", drift_resolutions=res)
        hl_target.write_bytes(b"hl1")
        set_readonly(hl_target, True)
        ms.disable("HlDrift")

        # F5: DriftResolution.SAVE rejected when new hash violates active REQUIRE (held at lower depth so disable isn't locked)
        mut_dir = _make_mod(
            "MutSave",
            {"game/cfg.ini": (None, b"cfg_v1", True)},
            TransferMode.COPY,
        )
        ms.import_mod(mut_dir)
        ms.enable("MutSave")
        with ms._db.transaction() as conn:
            conn.execute(
                "INSERT INTO mods (mod_id, status, order_index, origin, has_payload, development_mode) "
                "VALUES ('ReqHolder', 'enabled', 0, 'managed', 1, 0);"
            )
            conn.execute(
                "INSERT INTO stack_entries "
                "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
                "stage, required_hash, expected_hash, is_mutable, archived, restore_readonly) "
                "VALUES ('GAME/CFG.INI', 0, 'game', 'cfg.ini', 'ReqHolder', 'require', "
                "'committed', ?, '=', 0, 0, 0);",
                (xxh3_64_bytes(b"cfg_v1"),),
            )
        (game_dir / "cfg.ini").write_bytes(b"cfg_v2")
        with pytest.raises(RequirementError, match="violates active REQUIRE"):
            ms.disable("MutSave", drift_resolutions=DriftResolution.SAVE)
        (game_dir / "cfg.ini").write_bytes(b"cfg_v1")
        with ms._db.transaction() as conn:
            conn.execute("DELETE FROM stack_entries WHERE mod_id = 'ReqHolder';")
            conn.execute("DELETE FROM mods WHERE mod_id = 'ReqHolder';")
        ms.disable("MutSave")


def test_initiate_game_and_verify_with_wide_stat_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify initiate_game() and verify() succeed with unsigned 64-bit, 128-bit, and out-of-int64 stats."""
    game_dir = tmp_path / "game"
    game_dir.mkdir()
    file_a = game_dir / "a.ini"
    file_b = game_dir / "b.ini"
    file_a.write_bytes(b"alpha")
    file_b.write_bytes(b"beta")

    store_dir = tmp_path / "store"
    real_lstat = os.lstat
    game_prefix = str(game_dir.resolve()).lower()
    file_a_resolved = str(file_a.resolve()).lower()

    class _WideStatProxy:
        def __init__(self, real_st: os.stat_result, st_ino: int) -> None:
            self._real_st = real_st
            self.st_dev = 12550600815753082661
            self.st_ino = st_ino
            self.st_mtime_ns = -11644473600000000000
            self.st_ctime_ns = 2**63 + 42

        def __getattr__(self, name: str) -> Any:
            return getattr(self._real_st, name)

    def _wide_lstat(p: str | os.PathLike[str], *args: Any, **kwargs: Any) -> Any:
        real_st = real_lstat(p, *args, **kwargs)
        norm = str(p).lower()
        if game_prefix in norm:
            ino = 2**128 - 1 if file_a_resolved in norm else 2**128 - 2
            return _WideStatProxy(real_st, ino)
        return real_st

    with (
        ModStack.init(store_dir, {"game": game_dir}) as ms,
        monkeypatch.context() as mp,
    ):
        mp.setattr(os, "lstat", _wide_lstat)
        rec = ms.initiate_game("Vanilla", ["game"], copy_payloads=False)
        assert rec.mod_id == "Vanilla"

        row = ms._db.connection.execute(
            "SELECT st_dev, st_ino, mtime_ns, ctime_ns "
            "FROM file_status_cache WHERE normalized_key = 'GAME/A.INI';"
        ).fetchone()
        assert tuple(row) == (
            "0xae2cb0f22cb0b725",
            "0xffffffffffffffffffffffffffffffff",
            "-0xa1997b0b4c6a0000",
            "0x800000000000002a",
        )

        with monkeypatch.context() as cache_mp:

            def _fail_rehash(*_a: Any, **_kw: Any) -> str:
                raise AssertionError("unexpected cache miss")

            cache_mp.setattr(modstack_store_ops, "hash_file_checked", _fail_rehash)
            assert ms.verify(full_hash=False) == ()

        assert ms.verify(full_hash=True) == ()
