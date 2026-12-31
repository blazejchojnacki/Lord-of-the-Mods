"""
@file tests/python/modstack/test_authoring.py
@brief Unit and integration tests for Template-1 authoring, directory registration, game capture, and snapshot/manifest diffing.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from lotm.hash import xxh3_64_bytes
from lotm.modstack import (
    DependencyLockError,
    FileOperationType,
    ManifestEntry,
    ManifestValidationError,
    ModManifest,
    ModOrigin,
    ModStack,
    ModStackCancelledError,
    ModStackError,
    ModStatus,
    ProgressEvent,
    TransferMode,
    diff_mod_manifests,
    diff_snapshots,
)
from lotm.modstack import authoring as modstack_authoring
from lotm.modstack.filesystem import is_readonly, move_file_with_hash, set_readonly

_H1 = xxh3_64_bytes(b"v1")
_H2 = xxh3_64_bytes(b"v2")
_H3 = xxh3_64_bytes(b"v3")


def _create_junction(link_path: Path, target_dir: Path) -> None:
    """Create an NTFS directory junction without requiring administrator privileges."""
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link_path), str(target_dir)],
        check=True,
        capture_output=True,
        text=True,
    )


def test_register_mod_from_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify register_mod_from_directory copy/move ingest, baseline/default_required, mutable globs, and rollback."""
    game_dir = tmp_path / "game"
    store_dir = tmp_path / "store"
    staging = tmp_path / "staging"
    outside = tmp_path / "outside"
    for d in (game_dir, outside):
        d.mkdir()

    (staging / "game" / "data").mkdir(parents=True)
    (staging / "game" / "data" / "hero.ini").write_bytes(b"v1")
    (staging / "game" / "settings.cfg").write_bytes(b"v2")
    (staging / "manifest.json").write_text("{}", encoding="utf-8")

    baseline = ModManifest(
        1,
        "Vanilla",
        TransferMode.COPY,
        (),
        (
            ManifestEntry("game", "data/hero.ini", None, _H3),
            ManifestEntry("game", "ignored_req.ini", "*", "="),
        ),
    )

    with ModStack.init(store_dir, {"game": game_dir}, check_running_game=False) as ms:
        # Type and value validation
        with pytest.raises(TypeError, match="TransferMode"):
            ms.register_mod_from_directory("BadT", staging, transfer="copy")  # type: ignore[arg-type]
        with pytest.raises(TypeError, match="requires_mods"):
            ms.register_mod_from_directory("BadR", staging, requires_mods="Vanilla")
        with pytest.raises(TypeError, match="requires_mods"):
            ms.register_mod_from_directory("BadR2", staging, requires_mods=[123])  # type: ignore[list-item]
        with pytest.raises(TypeError, match="baseline"):
            ms.register_mod_from_directory("BadB", staging, baseline="nope")  # type: ignore[arg-type]
        with pytest.raises(TypeError, match="default_required"):
            ms.register_mod_from_directory("BadDR", staging, default_required=1)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="default_required"):
            ms.register_mod_from_directory("BadDR2", staging, default_required="bad")  # type: ignore[arg-type]
        with pytest.raises(TypeError, match="mutable_globs"):
            ms.register_mod_from_directory("BadM", staging, mutable_globs="*.cfg")
        with pytest.raises(ValueError, match="ingest_mode"):
            ms.register_mod_from_directory("BadI", staging, ingest_mode="link")  # type: ignore[arg-type]

        # Source directory overlapping store_dir rejected
        inside_store = store_dir / "nested_src"
        inside_store.mkdir()
        with pytest.raises(ModStackError, match="overlap store directory"):
            ms.register_mod_from_directory("OverlapSrc", inside_store)
        inside_store.rmdir()

        # Stray top-level file and reparse points rejected
        stray = staging / "readme.txt"
        stray.write_bytes(b"stray")
        try:
            with pytest.raises(
                ManifestValidationError, match="Unexpected top-level file"
            ):
                ms.register_mod_from_directory("StrayMod", staging)
        finally:
            stray.unlink()

        top_junc = staging / "extra"
        _create_junction(top_junc, outside)
        try:
            with pytest.raises(ModStackError, match="Reparse point"):
                ms.register_mod_from_directory("TopJunc", staging)
        finally:
            top_junc.rmdir()

        nested_junc = staging / "game" / "junc"
        _create_junction(nested_junc, outside)
        try:
            with pytest.raises(ModStackError, match="Reparse point"):
                ms.register_mod_from_directory("NestJunc", staging)
        finally:
            nested_junc.rmdir()

        # Empty staging directory with empty requires_mods rejected; with requires_mods succeeds (meta-mod)
        empty_staging = tmp_path / "empty_staging"
        empty_staging.mkdir()
        with pytest.raises(ManifestValidationError, match="no payload files"):
            ms.register_mod_from_directory("EmptyMod", empty_staging)

        meta_manifest = ms.register_mod_from_directory(
            "MetaPack", empty_staging, requires_mods=("ModCopy",)
        )
        assert meta_manifest.entries == ()
        assert meta_manifest.requires_mods == ("ModCopy",)

        # Copy ingest with baseline, mutable_globs, and progress
        events: list[ProgressEvent] = []
        manifest = ms.register_mod_from_directory(
            "ModCopy",
            staging,
            transfer=TransferMode.HARDLINK,
            requires_mods=("MetaPack",),
            baseline=baseline,
            mutable_globs=["*.cfg"],
            ingest_mode="copy",
            on_progress=events.append,
        )
        assert len(events) == 2
        by_key = {e.path_key: e for e in manifest.entries}
        assert by_key["game/data/hero.ini"].required == _H3
        assert by_key["game/data/hero.ini"].expected == _H1
        assert by_key["game/data/hero.ini"].mutable is False
        assert by_key["game/settings.cfg"].required is None
        assert by_key["game/settings.cfg"].mutable is True
        assert is_readonly(
            store_dir / "library" / "ModCopy" / "game" / "data" / "hero.ini"
        )
        assert not is_readonly(
            store_dir / "library" / "ModCopy" / "game" / "settings.cfg"
        )
        rec = next(m for m in ms.list_mods() if m.mod_id == "ModCopy")
        assert rec.origin == ModOrigin.MANAGED
        assert rec.status == ModStatus.DISABLED

        # Duplicate registration and pre-existing library folder rejected
        with pytest.raises(ModStackError, match="already registered"):
            ms.register_mod_from_directory("modcopy", staging)
        (store_dir / "library" / "PreLib").mkdir()
        with pytest.raises(ModStackError, match="Library directory already exists"):
            ms.register_mod_from_directory("PreLib", staging)

        # Cancel before start, mid-transfer (copy mode), and mid-transfer (move mode restores moved file)
        with pytest.raises(ModStackCancelledError):
            ms.register_mod_from_directory(
                "CancelBefore", staging, is_cancelled=lambda: True
            )

        copy_cancel_box = [False]

        def _cancel_after_first(evt: ProgressEvent) -> None:
            if evt.completed_files == 1:
                copy_cancel_box[0] = True

        with pytest.raises(
            ModStackCancelledError, match="register_mod_from_directory cancelled"
        ):
            ms.register_mod_from_directory(
                "CancelCopyMid",
                staging,
                ingest_mode="copy",
                on_progress=_cancel_after_first,
                is_cancelled=lambda: copy_cancel_box[0],
            )
        assert not (store_dir / "library" / "CancelCopyMid").exists()

        move_staging = tmp_path / "move_staging"
        (move_staging / "game").mkdir(parents=True)
        (move_staging / "game" / "a.ini").write_bytes(b"v1")
        (move_staging / "game" / "b.ini").write_bytes(b"v2")

        with pytest.raises(ModStackCancelledError):
            ms.register_mod_from_directory(
                "MoveCancel",
                move_staging,
                ingest_mode="move",
                is_cancelled=lambda: not (move_staging / "game" / "a.ini").exists(),
            )
        assert (move_staging / "game" / "a.ini").read_bytes() == b"v1"
        assert (move_staging / "game" / "b.ini").read_bytes() == b"v2"
        assert not (store_dir / "library" / "MoveCancel").exists()

        # Successful move ingest (same-volume and simulated cross-volume hash return)
        m_move = ms.register_mod_from_directory(
            "ModMove",
            move_staging,
            default_required="null",
            ingest_mode="move",
        )
        assert all(e.required is None for e in m_move.entries)
        assert not (move_staging / "game" / "a.ini").exists()

        xvol_staging = tmp_path / "xvol_staging"
        (xvol_staging / "game").mkdir(parents=True)
        (xvol_staging / "game" / "x.ini").write_bytes(b"v1")
        real_move = move_file_with_hash

        def _fake_xvol_move(
            src: Any, dst: Any, **kwargs: Any
        ) -> tuple[bool, str | None]:
            real_move(src, dst, **kwargs)
            return (True, _H1)

        with monkeypatch.context() as mp:
            mp.setattr(modstack_authoring, "move_file_with_hash", _fake_xvol_move)
            m_xvol = ms.register_mod_from_directory(
                "ModXvol",
                xvol_staging,
                default_required="*",
                ingest_mode="move",
            )
        assert m_xvol.entries[0].required == "*"
        assert m_xvol.entries[0].expected == _H1


def test_capture_installed_mod(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify capture_installed_mod with baseline diff, selected_paths, copy/move ingest, and guards."""
    game_dir = tmp_path / "game"
    store_dir = tmp_path / "store"
    game_dir.mkdir()

    (game_dir / "same.ini").write_bytes(b"v1")
    (game_dir / "changed.ini").write_bytes(b"v2")
    (game_dir / "added.cfg").write_bytes(b"v3")

    baseline = ModManifest(
        1,
        "Vanilla",
        TransferMode.COPY,
        (),
        (
            ManifestEntry("game", "same.ini", None, _H1),
            ManifestEntry("game", "changed.ini", None, _H1),
            ManifestEntry("game", "deleted.big", None, _H3),
        ),
    )

    with ModStack.init(store_dir, {"game": game_dir}, check_running_game=False) as ms:
        # Type and value validation
        with pytest.raises(TypeError, match="TransferMode"):
            ms.capture_installed_mod("C", transfer="copy")  # type: ignore[arg-type]
        with pytest.raises(TypeError, match="requires_mods"):
            ms.capture_installed_mod("C", requires_mods="Vanilla")
        with pytest.raises(TypeError, match="baseline"):
            ms.capture_installed_mod("C", baseline="bad")  # type: ignore[arg-type]
        with pytest.raises(TypeError, match="selected_paths"):
            ms.capture_installed_mod("C", selected_paths="game/same.ini")
        with pytest.raises(ValueError, match="ingest_mode"):
            ms.capture_installed_mod("C", ingest_mode="link")  # type: ignore[arg-type]
        with pytest.raises(TypeError, match="allow_active_mods"):
            ms.capture_installed_mod("C", allow_active_mods=1)  # type: ignore[arg-type]

        # Capture diff against baseline (skips same.ini, deploys changed.ini + added.cfg, removes deleted.big)
        events: list[ProgressEvent] = []
        cap_manifest = ms.capture_installed_mod(
            "CapturedDiff",
            baseline=baseline,
            requires_mods=("Vanilla",),
            mutable_globs=["game/*.cfg"],
            on_progress=events.append,
        )
        assert len(events) == 2
        by_key = {e.path_key: e for e in cap_manifest.entries}
        assert "game/same.ini" not in by_key
        assert by_key["game/changed.ini"].required == _H1
        assert by_key["game/changed.ini"].expected == _H2
        assert by_key["game/added.cfg"].required is None
        assert by_key["game/added.cfg"].mutable is True
        assert by_key["game/deleted.big"].required == _H3
        assert by_key["game/deleted.big"].expected is None

        # Duplicate mod_id and pre-existing library dir rejected
        with pytest.raises(ModStackError, match="already registered"):
            ms.capture_installed_mod("captureddiff", baseline=baseline)
        (store_dir / "library" / "PreCap").mkdir()
        with pytest.raises(ModStackError, match="Library directory already exists"):
            ms.capture_installed_mod("PreCap", baseline=baseline)

        # Baseline referencing unregistered root fails
        bad_base = ModManifest(
            1,
            "BadBase",
            TransferMode.COPY,
            (),
            (ManifestEntry("ghost", "a.ini", None, _H1),),
        )
        with pytest.raises(ModStackError, match="unregistered root"):
            ms.capture_installed_mod("CapBadRoot", baseline=bad_base)

        # selected_paths: regular file, absent baseline file (REMOVE), unregistered root, missing non-baseline file
        sel_manifest = ms.capture_installed_mod(
            "CapturedSel",
            baseline=baseline,
            selected_paths=["game/same.ini", "game/deleted.big"],
        )
        sel_keys = {e.path_key: e for e in sel_manifest.entries}
        assert sel_keys["game/same.ini"].expected == _H1
        assert sel_keys["game/deleted.big"].expected is None

        with pytest.raises(ModStackError, match="not registered"):
            ms.capture_installed_mod("SelBadRoot", selected_paths=["ghost/a.ini"])
        with pytest.raises(ModStackError, match="missing or not a regular file"):
            ms.capture_installed_mod("SelMissing", selected_paths=["game/missing.ini"])

        # No changes vs baseline -> ManifestValidationError
        exact_base = ModManifest(
            1,
            "Exact",
            TransferMode.COPY,
            (),
            (
                ManifestEntry("game", "same.ini", None, _H1),
                ManifestEntry("game", "changed.ini", None, _H2),
                ManifestEntry("game", "added.cfg", None, _H3),
            ),
        )
        with pytest.raises(ManifestValidationError, match="No changes"):
            ms.capture_installed_mod("NoDiff", baseline=exact_base)

        # Active mod blocks capture unless allow_active_mods=True
        ms.initiate_game("SnapBase", ["game"])
        with pytest.raises(DependencyLockError, match="active mod"):
            ms.capture_installed_mod("BlockedCap")

        # Cancel before start, during scan, and during move transfer in nested dir (rolls back moved files)
        with pytest.raises(ModStackCancelledError):
            ms.capture_installed_mod(
                "CapCancel0", allow_active_mods=True, is_cancelled=lambda: True
            )

        scan_calls = 0

        def _cancel_scan() -> bool:
            nonlocal scan_calls
            scan_calls += 1
            return scan_calls >= 2

        with pytest.raises(ModStackCancelledError):
            ms.capture_installed_mod(
                "CapCancelScan", allow_active_mods=True, is_cancelled=_cancel_scan
            )

        sub_rb = game_dir / "sub_rb"
        sub_rb.mkdir()
        (sub_rb / "a.ini").write_bytes(b"a_nested")
        (sub_rb / "b.ini").write_bytes(b"b_nested")
        cancel_next_iter = False

        def _flip_on_first_move(evt: ProgressEvent) -> None:
            nonlocal cancel_next_iter
            if evt.completed_files == 1:
                cancel_next_iter = True

        with pytest.raises(ModStackCancelledError):
            ms.capture_installed_mod(
                "CapCancelMove",
                allow_active_mods=True,
                selected_paths=["game/sub_rb/a.ini", "game/sub_rb/b.ini"],
                ingest_mode="move",
                on_progress=_flip_on_first_move,
                is_cancelled=lambda: cancel_next_iter,
            )
        assert (sub_rb / "a.ini").read_bytes() == b"a_nested"
        assert (sub_rb / "b.ini").read_bytes() == b"b_nested"
        assert not (store_dir / "library" / "CapCancelMove").exists()

        # Duplicate absent selected_paths deduplicated upfront before ingest
        dup_bl = ModManifest(
            1,
            "DupBl",
            TransferMode.COPY,
            (),
            (ManifestEntry("game", "absent_dup.ini", None, _H1),),
        )
        dup_cap = ms.capture_installed_mod(
            "CapDupAbsent",
            allow_active_mods=True,
            baseline=dup_bl,
            selected_paths=["game/absent_dup.ini", "game/ABSENT_DUP.INI"],
        )
        assert len(dup_cap.entries) == 1
        assert dup_cap.entries[0].operation_type == FileOperationType.REMOVE

        # Successful move capture (with nested directory pruning, cross-volume branch, and same-volume re-hash)
        nested = game_dir / "sub" / "extra.ini"
        nested.parent.mkdir()
        nested.write_bytes(b"v1")
        real_move = move_file_with_hash

        def _fake_xvol_cap(
            src: Any, dst: Any, **kwargs: Any
        ) -> tuple[bool, str | None]:
            real_move(src, dst, **kwargs)
            return (True, _H1)

        with monkeypatch.context() as mp:
            mp.setattr(modstack_authoring, "move_file_with_hash", _fake_xvol_cap)
            mv_cap = ms.capture_installed_mod(
                "CapMove",
                allow_active_mods=True,
                selected_paths=["game/sub/extra.ini"],
                ingest_mode="move",
            )
        assert mv_cap.entries[0].expected == _H1
        assert not nested.parent.exists()

        # Same-volume move re-hashes destination file
        sv_file = game_dir / "sv_rehash.ini"
        sv_file.write_bytes(b"original")

        def _tampered_sv_move(
            src: Any, dst: Any, **kwargs: Any
        ) -> tuple[bool, str | None]:
            res = real_move(src, dst, **kwargs)
            set_readonly(dst, False)
            Path(dst).write_bytes(b"tampered after move")
            return res

        with monkeypatch.context() as mp:
            mp.setattr(modstack_authoring, "move_file_with_hash", _tampered_sv_move)
            sv_cap = ms.capture_installed_mod(
                "CapSvMove",
                allow_active_mods=True,
                selected_paths=["game/sv_rehash.ini"],
                ingest_mode="move",
            )
        assert sv_cap.entries[0].expected == xxh3_64_bytes(b"tampered after move")

    # Option (a): selected_paths targeting protected store_directory is rejected
    inroot_game = tmp_path / "inroot_game"
    inroot_game.mkdir()
    inroot_store = inroot_game / ".lotm-modstack"
    with (
        ModStack.init(
            inroot_store, {"game": inroot_game}, check_running_game=False
        ) as inroot_ms,
        pytest.raises(ManifestValidationError, match="protected ModStack store"),
    ):
        inroot_ms.capture_installed_mod(
            "EscapeStore",
            selected_paths=["game/.lotm-modstack/modstack.db"],
        )


def test_diff_snapshots_and_diff_mod_manifests_full_matrix() -> None:
    """Verify diff_snapshots and every transition cell (including baseline & contradictions) in diff_mod_manifests."""
    snap_base = ModManifest(
        1,
        "SnapA",
        TransferMode.COPY,
        (),
        (
            ManifestEntry("game", "same.ini", None, _H1),
            ManifestEntry("game", "mod.ini", None, _H1),
            ManifestEntry("game", "del.big", None, _H3),
            ManifestEntry("maps", "m1.map", None, _H1),
        ),
    )
    snap_target = ModManifest(
        1,
        "SnapB",
        TransferMode.COPY,
        (),
        (
            ManifestEntry("game", "same.ini", None, _H1),
            ManifestEntry("game", "mod.ini", None, _H2, mutable=True),
            ManifestEntry("game", "add.ini", None, _H1),
            ManifestEntry("maps", "m1.map", None, _H1),
        ),
    )
    snap_delta = diff_snapshots(
        snap_base,
        snap_target,
        new_mod_id="SnapDelta",
        transfer=TransferMode.HARDLINK,
        requires_mods=("SnapA",),
    )
    sd_map = {e.path_key: e for e in snap_delta.entries}
    assert "game/same.ini" not in sd_map
    assert "maps/m1.map" not in sd_map
    assert sd_map["game/mod.ini"].required == _H1
    assert sd_map["game/mod.ini"].expected == _H2
    assert sd_map["game/mod.ini"].mutable is True
    assert sd_map["game/add.ini"].required is None
    assert sd_map["game/del.big"].expected is None

    # Root subset filtering and mismatched-root validation
    snap_extra_root = ModManifest(
        1,
        "SnapExtra",
        TransferMode.COPY,
        (),
        (ManifestEntry("game", "add.ini", None, _H1),),
    )
    with pytest.raises(ManifestValidationError, match="Snapshot roots mismatch"):
        diff_snapshots(snap_base, snap_extra_root, new_mod_id="BadRoots")
    subset_delta = diff_snapshots(
        snap_base, snap_extra_root, new_mod_id="SubDelta", roots=["game"]
    )
    assert all(e.root_id == "game" for e in subset_delta.entries)

    # Validation errors on diff_snapshots
    non_deploy_manifest = ModManifest(
        1,
        "NonDep",
        TransferMode.COPY,
        (),
        (ManifestEntry("game", "r.ini", "*", "="),),
    )
    with pytest.raises(TypeError, match="ModManifest"):
        diff_snapshots("bad", snap_target, new_mod_id="X")  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="TransferMode"):
        diff_snapshots(snap_base, snap_target, new_mod_id="X", transfer="copy")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="roots cannot be empty"):
        diff_snapshots(snap_base, snap_target, new_mod_id="X", roots=[])
    with pytest.raises(ManifestValidationError, match="DEPLOY entries only"):
        diff_snapshots(non_deploy_manifest, snap_target, new_mod_id="X")

    # Full diff_mod_manifests transition matrix WITH baseline resolution
    bl_snap = ModManifest(
        1,
        "Baseline",
        TransferMode.COPY,
        (),
        (
            ManifestEntry("game", "b_dep_wild_bl.ini", None, _H3),
            ManifestEntry("game", "b_rem_wild_bl.ini", None, _H3),
            ManifestEntry("game", "dep_to_req_bl.ini", None, _H3),
            ManifestEntry("game", "rem_to_req_bl.ini", None, _H3),
            ManifestEntry("game", "rem_to_req_star_bl.ini", None, _H3),
        ),
    )
    base_mod = ModManifest(
        1,
        "BaseM",
        TransferMode.HARDLINK,
        (),
        (
            # Base-only entries
            ManifestEntry("game", "b_req_only.ini", _H1, "="),
            ManifestEntry("game", "b_dep_new.ini", None, _H1),
            ManifestEntry("game", "b_dep_hex.ini", _H1, _H2),
            ManifestEntry("game", "b_dep_wild_bl.ini", "*", _H2),
            ManifestEntry("game", "b_dep_opt_abs.ini", "?", _H2),
            ManifestEntry("game", "b_dep_wild_unres.ini", "*", _H2),
            ManifestEntry("game", "b_rem_hex.ini", _H1, None),
            ManifestEntry("game", "b_rem_wild_bl.ini", "*", None),
            ManifestEntry("game", "b_rem_wild_unres.ini", "*", None),
            # Both present
            ManifestEntry("game", "dep_same.ini", None, _H1),
            ManifestEntry("game", "dep_mut_only.ini", None, _H1, mutable=False),
            ManifestEntry("game", "dep_to_rem.ini", None, _H1),
            ManifestEntry("game", "rem_to_dep.ini", _H1, None),
            ManifestEntry("game", "rem_same.ini", _H1, None),
            ManifestEntry("game", "req_same.ini", _H1, "="),
            ManifestEntry("game", "req_tighten.ini", "*", "="),
            ManifestEntry("game", "req_relax.ini", _H1, "="),
            ManifestEntry("game", "req_to_dep.ini", "*", "="),
            ManifestEntry("game", "dep_to_req_abs.ini", None, _H1),
            ManifestEntry("game", "dep_to_req_star.ini", None, _H1),
            ManifestEntry("game", "dep_to_req_bl.ini", "*", _H2),
            ManifestEntry("game", "rem_to_req_abs.ini", _H1, None),
            ManifestEntry("game", "rem_to_req_bl.ini", "*", None),
            ManifestEntry("game", "rem_to_req_star_hex.ini", _H1, None),
            ManifestEntry("game", "rem_to_req_star_bl.ini", "*", None),
            ManifestEntry("game", "rem_to_req_star_unres.ini", "*", None),
        ),
    )
    target_mod = ModManifest(
        1,
        "TargetM",
        TransferMode.COPY,
        (),
        (
            ManifestEntry("game", "t_dep_only.ini", None, _H3),
            ManifestEntry("game", "t_req_only.ini", "*", "="),
            ManifestEntry("game", "dep_same.ini", None, _H1),
            ManifestEntry("game", "dep_mut_only.ini", None, _H1, mutable=True),
            ManifestEntry("game", "dep_to_rem.ini", "*", None),
            ManifestEntry("game", "rem_to_dep.ini", None, _H2),
            ManifestEntry("game", "rem_same.ini", "*", None),
            ManifestEntry("game", "req_same.ini", _H1, "="),
            ManifestEntry("game", "req_tighten.ini", _H2, "="),
            ManifestEntry("game", "req_relax.ini", "*", "="),
            ManifestEntry("game", "req_to_dep.ini", "*", _H2),
            ManifestEntry("game", "dep_to_req_abs.ini", None, "="),
            ManifestEntry("game", "dep_to_req_star.ini", "*", "="),
            ManifestEntry("game", "dep_to_req_bl.ini", _H3, "="),
            ManifestEntry("game", "rem_to_req_abs.ini", None, "="),
            ManifestEntry("game", "rem_to_req_bl.ini", _H3, "="),
            ManifestEntry("game", "rem_to_req_star_hex.ini", "*", "="),
            ManifestEntry("game", "rem_to_req_star_bl.ini", "*", "="),
            ManifestEntry("game", "rem_to_req_star_unres.ini", "*", "="),
        ),
    )

    res = diff_mod_manifests(
        base_mod,
        target_mod,
        new_mod_id="DeltaMod",
        baseline=bl_snap,
        transfer=TransferMode.COPY,
        requires_mods=("BaseM",),
    )
    by_key = {e.path_key: e for e in res.manifest.entries}
    assert "game/b_req_only.ini" not in by_key
    assert "game/dep_same.ini" not in by_key
    assert "game/rem_same.ini" not in by_key
    assert "game/req_same.ini" not in by_key
    assert "game/req_relax.ini" not in by_key
    assert by_key["game/b_dep_new.ini"].operation_type == FileOperationType.REMOVE
    assert by_key["game/b_dep_opt_abs.ini"].operation_type == FileOperationType.REMOVE
    assert by_key["game/b_dep_wild_bl.ini"].expected == _H3
    assert by_key["game/b_rem_wild_bl.ini"].expected == _H3
    assert by_key["game/dep_mut_only.ini"].mutable is True
    assert by_key["game/req_tighten.ini"].required == _H2
    assert by_key["game/dep_to_req_bl.ini"].expected == _H3
    assert by_key["game/rem_to_req_bl.ini"].expected == _H3
    assert by_key["game/rem_to_req_star_hex.ini"].expected == _H1
    assert by_key["game/rem_to_req_star_bl.ini"].expected == _H3
    assert set(res.unresolved_wildcards) == {
        "game/b_dep_wild_unres.ini",
        "game/b_rem_wild_unres.ini",
        "game/rem_to_req_star_unres.ini",
    }

    # Unresolved wildcard DEPLOY->REQUIRE and REMOVE->REQUIRE when baseline is None
    res_nobl = diff_mod_manifests(
        ModManifest(
            1,
            "BNoBl",
            TransferMode.COPY,
            (),
            (
                ManifestEntry("game", "d.ini", "*", _H1),
                ManifestEntry("game", "r.ini", "*", None),
            ),
        ),
        ModManifest(
            1,
            "TNoBl",
            TransferMode.COPY,
            (),
            (
                ManifestEntry("game", "d.ini", _H2, "="),
                ManifestEntry("game", "r.ini", _H2, "="),
                ManifestEntry("game", "keep.ini", None, _H1),
            ),
        ),
        new_mod_id="DNoBl",
    )
    assert set(res_nobl.unresolved_wildcards) == {"game/d.ini", "game/r.ini"}

    # Contradictory REQUIRE transitions raise ManifestValidationError
    contradictions = [
        (
            ManifestEntry("game", "x.ini", None, "="),
            ManifestEntry("game", "x.ini", "*", "="),
        ),
        (
            ManifestEntry("game", "x.ini", _H1, "="),
            ManifestEntry("game", "x.ini", _H2, "="),
        ),
        (
            ManifestEntry("game", "x.ini", None, "="),
            ManifestEntry("game", "x.ini", None, _H1),
        ),
        (
            ManifestEntry("game", "x.ini", _H1, "="),
            ManifestEntry("game", "x.ini", "*", _H2),
        ),
        (
            ManifestEntry("game", "x.ini", "*", "="),
            ManifestEntry("game", "x.ini", "*", None),
        ),
        (
            ManifestEntry("game", "x.ini", None, _H1),
            ManifestEntry("game", "x.ini", _H2, "="),
        ),
        (
            ManifestEntry("game", "x.ini", _H1, None),
            ManifestEntry("game", "x.ini", _H2, "="),
        ),
        (
            ManifestEntry("game", "x.ini", "*", "="),
            ManifestEntry("game", "x.ini", None, _H1),
        ),
        (
            ManifestEntry("game", "x.ini", _H1, "="),
            ManifestEntry("game", "x.ini", None, _H1),
        ),
        (
            ManifestEntry("game", "x.ini", _H1, "="),
            ManifestEntry("game", "x.ini", _H2, _H1),
        ),
    ]
    for b_e, t_e in contradictions:
        with pytest.raises(ManifestValidationError, match="Contradictory"):
            diff_mod_manifests(
                ModManifest(1, "BC", TransferMode.COPY, (), (b_e,)),
                ModManifest(1, "TC", TransferMode.COPY, (), (t_e,)),
                new_mod_id="DC",
            )

    # Type guards on diff_mod_manifests
    with pytest.raises(TypeError, match="ModManifest"):
        diff_mod_manifests("bad", target_mod, new_mod_id="X")  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="baseline"):
        diff_mod_manifests(base_mod, target_mod, new_mod_id="X", baseline="bad")  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="TransferMode"):
        diff_mod_manifests(base_mod, target_mod, new_mod_id="X", transfer="copy")  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="requires_mods"):
        diff_mod_manifests(base_mod, target_mod, new_mod_id="X", requires_mods="BaseM")
