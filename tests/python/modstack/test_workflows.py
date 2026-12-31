"""
@file tests/python/modstack/test_workflows.py
@brief Integration and fault-injection tests for ModStack P5 workflows (snapshots, discovery, dev mode, sync, reload, revisions).

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from lotm.hash import xxh3_64_bytes
from lotm.modstack import (
    DependencyLockError,
    DevelopmentModeError,
    DriftError,
    DriftResolution,
    FileLockError,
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
    RecoveryRequiredError,
    RequirementError,
    SyncDirection,
    TransferMode,
    TransferPolicyError,
)
from lotm.modstack import devmode as modstack_devmode
from lotm.modstack import reload as modstack_reload
from lotm.modstack import revisions as modstack_revisions
from lotm.modstack import snapshots as modstack_snapshots
from lotm.modstack import store_ops as modstack_store_ops
from lotm.modstack.filesystem import (
    StoreLock,
    create_hardlink,
    get_file_identity,
    hash_file_checked,
    is_readonly,
    move_file_with_hash,
    set_readonly,
    stream_copy_with_hash,
)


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
    """Create a Template-1 staging directory for ``import_mod()``."""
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


def test_initiate_game_materialize_shadowed_and_library_discovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify initiate_game, shadowed materialize_payloads from upper archive/, and library discovery."""
    game_dir = tmp_path / "game"
    maps_dir = tmp_path / "maps"
    store_dir = game_dir / ".lotm-modstack"
    staging = tmp_path / "staging"
    game_dir.mkdir()
    maps_dir.mkdir()

    (game_dir / "ini.big").write_bytes(b"vanilla ini")
    (game_dir / "asset.big").write_bytes(b"vanilla asset")
    (maps_dir / "skirmish.map").write_bytes(b"vanilla map")

    with ModStack.init(
        store_dir,
        {"game": game_dir, "maps": maps_dir},
        check_running_game=False,
    ) as ms:
        # Type/value validation on initiate_game
        with pytest.raises(TypeError, match="copy_payloads"):
            ms.initiate_game("Vanilla", ["game"], copy_payloads=1)  # type: ignore[arg-type]
        with pytest.raises(TypeError, match="allow_active_mods"):
            ms.initiate_game("Vanilla", ["game"], allow_active_mods=1)  # type: ignore[arg-type]
        with pytest.raises(TypeError, match="roots"):
            ms.initiate_game("Vanilla", "game")
        with pytest.raises(ValueError, match="empty"):
            ms.initiate_game("Vanilla", [])
        with pytest.raises(TypeError, match="strings"):
            ms.initiate_game("Vanilla", [123])  # type: ignore[list-item]
        with pytest.raises(ModStackError, match="not registered"):
            ms.initiate_game("Vanilla", ["missing"])
        with pytest.raises(ModStackCancelledError):
            ms.initiate_game("Vanilla", ["game"], is_cancelled=lambda: True)

        # Cancel mid-loop cleans up partial library directory
        seen_one = False

        def _flip_init(evt: ProgressEvent) -> None:
            nonlocal seen_one
            if evt.completed_files == 1:
                seen_one = True

        with pytest.raises(ModStackCancelledError):
            ms.initiate_game(
                "VanillaCancel",
                ["game"],
                on_progress=_flip_init,
                is_cancelled=lambda: seen_one,
            )
        assert not (store_dir / "library" / "VanillaCancel").exists()

        # Snapshot-only initiate_game (has_payload=0, transfer=TransferMode.COPY in manifest)
        events: list[ProgressEvent] = []
        v_rec = ms.initiate_game(
            "Vanilla",
            ["game", "game"],
            copy_payloads=False,
            on_progress=events.append,
        )
        assert v_rec.status == ModStatus.ENABLED
        assert v_rec.has_payload is False
        assert v_rec.file_count == 2
        assert len(events) == 2
        assert ms.get_manifest("Vanilla").transfer == TransferMode.COPY
        assert not (store_dir / "library" / "Vanilla" / "game" / "ini.big").exists()
        assert ms.verify("Vanilla") == ()

        # allow_active_mods=False blocks second initiate_game; allow_active_mods=True succeeds on maps
        with pytest.raises(DependencyLockError, match="active mod"):
            ms.initiate_game("VanillaMaps", ["maps"])
        with pytest.raises(ModStackError, match="already registered"):
            ms.initiate_game("vanilla", ["maps"], allow_active_mods=True)
        (store_dir / "library" / "PreDir").mkdir()
        with pytest.raises(ModStackError, match="Library directory already exists"):
            ms.initiate_game("PreDir", ["maps"], allow_active_mods=True)
        with pytest.raises(DependencyLockError, match="already tracked"):
            ms.initiate_game("VanillaDup", ["game"], allow_active_mods=True)

        empty_root = tmp_path / "empty_root"
        empty_root.mkdir()
        ms.set_root("empty", empty_root)
        with pytest.raises(ModStackError, match="No regular files"):
            ms.initiate_game("EmptySnap", ["empty"], allow_active_mods=True)

        # Snapshot-only cannot disable or enter dev mode; copy_payloads=True works on maps
        with pytest.raises(TransferPolicyError, match="has_payload=0"):
            ms.disable("Vanilla")
        with pytest.raises(DevelopmentModeError, match="Snapshot-only"):
            ms.set_development_mode("Vanilla", True)

        maps_rec = ms.initiate_game(
            "VanillaMaps", ["maps"], copy_payloads=True, allow_active_mods=True
        )
        assert maps_rec.has_payload is True
        assert ms.materialize_payloads("VanillaMaps").has_payload is True

        # Enable an overriding mod on game/ini.big -> materialize_payloads reads original from OverIni's archive/!
        override_dir = _make_staging_mod(
            staging,
            "OverIni",
            files={"game/ini.big": ("*", b"mod ini", False)},
            transfer=TransferMode.COPY,
        )
        ms.import_mod(override_dir)
        ms.enable("OverIni")

        # Missing/corrupted archive or archived=0 on overriding mod raises DriftError
        arc_over = store_dir / "archive" / "OverIni" / "game" / "ini.big"
        arc_over.write_bytes(b"corrupted arc")
        with pytest.raises(DriftError, match="hash mismatch"):
            ms.materialize_payloads("Vanilla")
        arc_over.unlink()
        with pytest.raises(DriftError, match="Missing source file"):
            ms.materialize_payloads("Vanilla")
        arc_over.write_bytes(b"vanilla ini")

        with ms._db.transaction() as conn:
            conn.execute(
                "UPDATE stack_entries SET archived = 0 WHERE mod_id = 'OverIni';"
            )
        with pytest.raises(DriftError, match="did not archive"):
            ms.materialize_payloads("Vanilla")
        with ms._db.transaction() as conn:
            conn.execute(
                "UPDATE stack_entries SET archived = 1 WHERE mod_id = 'OverIni';"
            )

        # Cancel before start, mid-loop, and mid-copy TOCTOU drift clean up created files
        with pytest.raises(ModStackCancelledError):
            ms.materialize_payloads("Vanilla", is_cancelled=lambda: True)

        mat_seen = False

        def _flip_mat(evt: ProgressEvent) -> None:
            nonlocal mat_seen
            if evt.completed_files == 1:
                mat_seen = True

        with pytest.raises(ModStackCancelledError):
            ms.materialize_payloads(
                "Vanilla", on_progress=_flip_mat, is_cancelled=lambda: mat_seen
            )
        assert not (store_dir / "library" / "Vanilla" / "game" / "asset.big").exists()

        with monkeypatch.context() as mp:
            def _bad_mat_copy(*_a: Any, **kw: Any) -> str:
                assert kw.get("expected_hash") in {
                    xxh3_64_bytes(b"vanilla ini"),
                    xxh3_64_bytes(b"vanilla asset"),
                }
                raise DriftError(
                    "simulated materialize TOCTOU mismatch",
                    expected_hash=kw.get("expected_hash"),
                    actual_hash="ffffffffffffffff",
                )

            mp.setattr(modstack_snapshots, "stream_copy_with_hash", _bad_mat_copy)
            with pytest.raises(DriftError, match="changed while materializing"):
                ms.materialize_payloads("Vanilla")

        # Materialize while OverIni is STILL enabled -> pulls vanilla ini from OverIni archive and asset.big from game/
        mat_events: list[ProgressEvent] = []
        mat_rec = ms.materialize_payloads("Vanilla", on_progress=mat_events.append)
        assert mat_rec.has_payload is True
        assert len(mat_events) == 2
        assert (
            store_dir / "library" / "Vanilla" / "game" / "ini.big"
        ).read_bytes() == b"vanilla ini"
        assert (
            store_dir / "library" / "Vanilla" / "game" / "asset.big"
        ).read_bytes() == b"vanilla asset"
        ms.disable("OverIni")

        # Disabled mod with has_payload=0 rejected on materialize_payloads
        with ms._db.transaction() as conn:
            conn.execute("UPDATE mods SET has_payload = 0 WHERE mod_id = 'OverIni';")
        with pytest.raises(ModStackError, match="Cannot materialize payloads"):
            ms.materialize_payloads("OverIni")
        with ms._db.transaction() as conn:
            conn.execute("UPDATE mods SET has_payload = 1 WHERE mod_id = 'OverIni';")

        # Library discovery: valid discovered mod, invalid folders, folders without manifest.json, file & junction
        _make_staging_mod(
            store_dir / "library",
            "DiscoveredMod",
            files={
                "game/disc.ini": (None, b"disc", False),
                "game/req_only.ini": ("*", "=", False),
            },
            requires_mods=("Vanilla",),
        )
        (store_dir / "library" / "NoManifest").mkdir()
        mismatch_dir = _make_staging_mod(
            store_dir / "library",
            "WrongName",
            files={"game/w.ini": (None, b"w", False)},
        )
        mismatch_dir.rename(store_dir / "library" / "RenamedFolder")
        miss_payload_dir = _make_staging_mod(
            store_dir / "library",
            "MissingPay",
            files={"game/m.ini": (None, b"m", False)},
        )
        (miss_payload_dir / "game" / "m.ini").unlink()
        bad_hash_dir = _make_staging_mod(
            store_dir / "library",
            "BadHash",
            files={"game/b.ini": (None, b"b", False)},
        )
        (bad_hash_dir / "game" / "b.ini").write_bytes(b"wrong")
        (store_dir / "library" / "stray.txt").write_bytes(b"ignored")

        outside = tmp_path / "outside"
        outside.mkdir()
        junc_lib = store_dir / "library" / "JuncMod"
        _create_junction(junc_lib, outside)
        try:
            # list_unregistered_library_mods only returns unregistered folders containing manifest.json
            unreg = ms.list_unregistered_library_mods()
            assert "DiscoveredMod" in unreg
            assert "NoManifest" not in unreg
            assert "JuncMod" not in unreg

            with pytest.raises(TypeError, match="register"):
                ms.scan_library(register=1)  # type: ignore[arg-type]

            # Read-only scan_library(register=False) works under external StoreLock
            with (
                StoreLock(store_dir),
                ModStack.open(store_dir, check_running_game=False) as reader,
            ):
                ro_scan = reader.scan_library(register=False)
                assert ro_scan.unregistered == ("DiscoveredMod",)
                invalid_names = {name for name, _ in ro_scan.invalid}
                assert invalid_names == {
                    "BadHash",
                    "MissingPay",
                    "NoManifest",
                    "PreDir",
                    "RenamedFolder",
                }

            reg_scan = ms.scan_library(register=True)
            assert "DiscoveredMod" in reg_scan.registered
            assert reg_scan.unregistered == ()
            disc_rec = next(m for m in ms.list_mods() if m.mod_id == "DiscoveredMod")
            assert disc_rec.origin == ModOrigin.DISCOVERED
            assert disc_rec.status == ModStatus.DISABLED
            assert disc_rec.requires_mods == ("Vanilla",)
        finally:
            junc_lib.rmdir()

        empty_store = tmp_path / "empty_lib_store"
        with ModStack.init(
            empty_store, {"game": empty_root}, check_running_game=False
        ) as ems:
            (empty_store / "library").rmdir()
            assert ems.list_unregistered_library_mods() == ()
            assert ems.scan_library(register=False).unregistered == ()


def test_devmode_sync_and_revisions_lifecycle(tmp_path: Path) -> None:
    """Verify set_development_mode (disabled & enabled), sticky dev mode, sync, and revision restore/delete/prune."""
    game_dir = tmp_path / "game"
    store_dir = tmp_path / "store"
    staging = tmp_path / "staging"
    game_dir.mkdir()

    (game_dir / "rem_path.ini").write_bytes(b"to remove")
    rem_hash = xxh3_64_bytes(b"to remove")

    mod_dev = _make_staging_mod(
        staging,
        "DevMod",
        files={
            "game/hl.ini": (None, b"hl v1", False),
            "game/mut.ini": (None, b"mut v1", True),
            "game/keep.ini": (None, b"keep v1", True),
            "game/rem_path.ini": (rem_hash, None, False),
        },
        transfer=TransferMode.HARDLINK,
    )
    mod_move = _make_staging_mod(
        staging,
        "MoveDev",
        files={"game/mv.ini": (None, b"mv v1", False)},
        transfer=TransferMode.MOVE,
    )
    mod_req_anchor = _make_staging_mod(
        staging,
        "ReqAnchor",
        files={"game/hl.ini": (xxh3_64_bytes(b"hl v1"), "=", False)},
    )
    mod_upper = _make_staging_mod(
        staging,
        "UpperLock",
        files={"game/hl.ini": ("*", b"upper override", False)},
        transfer=TransferMode.COPY,
    )

    with ModStack.init(store_dir, {"game": game_dir}, check_running_game=False) as ms:
        ms.import_mod(mod_dev)
        ms.import_mod(mod_move)
        ms.import_mod(mod_req_anchor)
        ms.import_mod(mod_upper)

        # Type validation
        with pytest.raises(TypeError, match="enabled"):
            ms.set_development_mode("DevMod", 1)  # type: ignore[arg-type]
        with pytest.raises(TypeError, match="SyncDirection"):
            ms.sync("DevMod", direction="auto")  # type: ignore[arg-type]
        with pytest.raises(DevelopmentModeError, match="development mode"):
            ms.sync("DevMod")

        # Disabled mod with has_payload=1 CAN enter dev mode, edit library, sync, and exit
        lib_hl = store_dir / "library" / "DevMod" / "game" / "hl.ini"
        lib_mut = store_dir / "library" / "DevMod" / "game" / "mut.ini"
        set_readonly(store_dir / "library" / "DevMod" / "manifest.json", True)
        assert (
            ms.set_development_mode("DevMod", False).development_mode is False
        )  # no-op
        assert ms.set_development_mode("DevMod", True).development_mode is True
        assert is_readonly(lib_hl) is False
        assert is_readonly(store_dir / "library" / "DevMod" / "manifest.json") is False

        # Disabled dev-mode sync: missing file raises DriftError; edit updates manifest.json; cancel mid-loop flushes
        lib_hl.unlink()
        with pytest.raises(DriftError, match="Library payload missing"):
            ms.sync("DevMod")
        lib_hl.write_bytes(b"hl v1_disabled")

        dis_cancel_seen = False

        def _flip_dis_sync(evt: ProgressEvent) -> None:
            nonlocal dis_cancel_seen
            if evt.completed_files == 1:
                dis_cancel_seen = True

        with pytest.raises(ModStackCancelledError):
            ms.sync(
                "DevMod",
                on_progress=_flip_dis_sync,
                is_cancelled=lambda: dis_cancel_seen,
            )

        dis_sum = ms.sync("DevMod")
        assert dis_sum.unchanged_count == 3  # hl already flushed in finally above!
        lib_hl.write_bytes(b"hl v1")
        # Exiting dev mode while library has unsynced drift raises DriftError
        with pytest.raises(DriftError, match="unsynced library drift"):
            ms.set_development_mode("DevMod", False)
        ms.sync("DevMod")
        ms.set_development_mode("DevMod", False)
        assert is_readonly(lib_hl) is True

        # Enable DevMod + UpperLock -> locked mod cannot enter dev mode
        ms.enable("DevMod")
        ms.enable("MoveDev")
        ms.enable("UpperLock")
        with pytest.raises(DependencyLockError, match="blocked by UpperLock"):
            ms.set_development_mode("DevMod", True)
        ms.disable("UpperLock")

        # Put ReqAnchor at depth 1 (before DevMod? No: disable DevMod, enable ReqAnchor? ReqAnchor requires hl v1,
        # so seed a lower-depth REQUIRE row at depth 0 to verify active REQUIRE blocking sync & restore)
        ms.set_development_mode("DevMod", True)
        assert is_readonly(game_dir / "hl.ini") is False
        assert is_readonly(lib_hl) is False
        assert ms.set_development_mode("DevMod", True).development_mode is True

        # Single global dev mode blocks MoveDev
        with pytest.raises(DevelopmentModeError) as second_dev:
            ms.set_development_mode("MoveDev", True)
        assert second_dev.value.active_development_mod_id == "DevMod"
        with pytest.raises(DevelopmentModeError) as not_dev_sync:
            ms.sync("MoveDev")
        assert not_dev_sync.value.active_development_mod_id == "DevMod"

        # Seed a REQUIRE at depth 0 on hl.ini held by MoveDev so DevMod stays unlocked while REQUIRE is active
        with ms._db.transaction() as conn:
            conn.execute(
                "INSERT INTO stack_entries "
                "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
                "stage, required_hash, expected_hash, is_mutable, archived, restore_readonly) "
                "VALUES ('GAME/HL.INI', 0, 'game', 'hl.ini', 'MoveDev', 'require', "
                "'committed', ?, '=', 0, 0, 0);",
                (xxh3_64_bytes(b"hl v1"),),
            )
        (game_dir / "hl.ini").write_bytes(b"hl v2")
        with pytest.raises(RequirementError, match="violates active REQUIRE"):
            ms.sync("DevMod")
        with ms._db.transaction() as conn:
            conn.execute("DELETE FROM stack_entries WHERE depth = 0;")

        # Sync hardlink edit + mutable target-only edit -> archives old library file and updates manifest
        (game_dir / "mut.ini").write_bytes(b"mut v2")
        sync_events: list[ProgressEvent] = []
        s1 = ms.sync("DevMod", on_progress=sync_events.append)
        assert set(s1.updated_hashes) == {"game/hl.ini", "game/mut.ini"}
        assert s1.copied_to_library == ("game/mut.ini",)
        assert len(s1.archived_revisions) == 1
        assert s1.unchanged_count == 1
        assert len(sync_events) == 3
        assert ms.verify("DevMod", full_hash=True) == ()

        # Library-only edit syncs to target in AUTO; target-only edit with FROM_LIBRARY reverts target & updates cache
        lib_mut.write_bytes(b"mut v3 lib")
        s2 = ms.sync("DevMod", direction=SyncDirection.AUTO)
        assert (game_dir / "mut.ini").read_bytes() == b"mut v3 lib"
        assert s2.updated_hashes == ("game/mut.ini",)

        (game_dir / "mut.ini").write_bytes(b"mut v4 target")
        ms.sync("DevMod", direction=SyncDirection.FROM_LIBRARY)
        assert (game_dir / "mut.ini").read_bytes() == b"mut v3 lib"
        assert ms.verify("DevMod", full_hash=False) == ()

        # Equal target & library edits update hash without extra copy
        (game_dir / "mut.ini").write_bytes(b"mut v5 both")
        lib_mut.write_bytes(b"mut v5 both")
        s_same = ms.sync("DevMod", direction=SyncDirection.AUTO)
        assert s_same.updated_hashes == ("game/mut.ini",)
        assert s_same.copied_to_library == ()

        # Two-way conflict raises DriftError in AUTO, resolved via FROM_TARGET and FROM_LIBRARY
        (game_dir / "mut.ini").write_bytes(b"mut conflict target")
        lib_mut.write_bytes(b"mut conflict lib")
        with pytest.raises(DriftError, match="Two-way conflict"):
            ms.sync("DevMod", direction=SyncDirection.AUTO)
        s_ft = ms.sync("DevMod", direction=SyncDirection.FROM_TARGET)
        assert lib_mut.read_bytes() == b"mut conflict target"
        assert len(s_ft.archived_revisions) == 1

        (game_dir / "mut.ini").write_bytes(b"mut c2 target")
        lib_mut.write_bytes(b"mut c2 lib")
        ms.sync("DevMod", direction=SyncDirection.FROM_LIBRARY)
        assert (game_dir / "mut.ini").read_bytes() == b"mut c2 lib"

        # Missing target/library sync branches + non-regular path + cancel
        (game_dir / "mut.ini").unlink()
        with pytest.raises(DriftError, match="Target file missing"):
            ms.sync("DevMod", direction=SyncDirection.FROM_TARGET)
        ms.sync("DevMod", direction=SyncDirection.AUTO)
        assert (game_dir / "mut.ini").read_bytes() == b"mut c2 lib"

        lib_mut.unlink()
        with pytest.raises(DriftError, match="Library payload missing"):
            ms.sync("DevMod", direction=SyncDirection.FROM_LIBRARY)
        ms.sync("DevMod", direction=SyncDirection.AUTO)
        assert lib_mut.read_bytes() == b"mut c2 lib"

        (game_dir / "mut.ini").unlink()
        lib_mut.unlink()
        with pytest.raises(
            DriftError, match="Both target and library payloads missing"
        ):
            ms.sync("DevMod")
        (game_dir / "mut.ini").write_bytes(b"mut c2 lib")
        lib_mut.write_bytes(b"mut c2 lib")

        (game_dir / "mut.ini").unlink()
        (game_dir / "mut.ini").mkdir()
        with pytest.raises(DriftError, match="Non-regular path"):
            ms.sync("DevMod")
        (game_dir / "mut.ini").rmdir()
        (game_dir / "mut.ini").write_bytes(b"mut c2 lib")

        with pytest.raises(ModStackCancelledError):
            ms.sync("DevMod", is_cancelled=lambda: True)

        scan_cancel = 0

        def _cancel_scan() -> bool:
            nonlocal scan_cancel
            scan_cancel += 1
            return scan_cancel >= 2

        with pytest.raises(ModStackCancelledError):
            ms.sync("DevMod", is_cancelled=_cancel_scan)

        sync_seen = False

        def _flip_sync(evt: ProgressEvent) -> None:
            nonlocal sync_seen
            if evt.completed_files == 1:
                sync_seen = True

        with pytest.raises(ModStackCancelledError):
            ms.sync("DevMod", on_progress=_flip_sync, is_cancelled=lambda: sync_seen)

        # Revision restore in dev mode (COPY + REQUIRE check + non-DEPLOY rejection)
        revs = ms.list_revisions("DevMod")
        assert len(revs) >= 2
        first_rev = revs[-1]

        with pytest.raises(ValueError, match="revision_id"):
            ms.restore_library_revision("", "game/mut.ini")
        with pytest.raises(TypeError, match="path_key"):
            ms.restore_library_revision(first_rev.revision_id, 123)  # type: ignore[arg-type]
        with pytest.raises(ModStackError, match="No revision matching"):
            ms.restore_library_revision("nonexistent_rev", "game/mut.ini")

        # Revision pointing to a REMOVE path is rejected
        with ms._db.transaction() as conn:
            conn.execute(
                "INSERT INTO revisions "
                "(revision_id, mod_id, normalized_key, root_id, relative_path, reason, "
                "hash_value, created_at_utc, archive_relpath) "
                "VALUES ('rem_rev', 'DevMod', 'GAME/REM_PATH.INI', 'game', 'rem_path.ini', "
                "'quarantine', ?, '2026-01-01T00:00:00+00:00', 'rem_rev/game/rem_path.ini');",
                (rem_hash,),
            )
        with pytest.raises(ModStackError, match="not a DEPLOY entry"):
            ms.restore_library_revision("rem_rev", "game/rem_path.ini")
        assert ms.delete_revision("rem_rev", "game/rem_path.ini") == 1
        assert ms.delete_revision("no_such_rev") == 0

        # Active REQUIRE blocks restore_library_revision
        with ms._db.transaction() as conn:
            conn.execute(
                "INSERT INTO stack_entries "
                "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
                "stage, required_hash, expected_hash, is_mutable, archived, restore_readonly) "
                "VALUES ('GAME/MUT.INI', 0, 'game', 'mut.ini', 'MoveDev', 'require', "
                "'committed', '0000000000000000', '=', 0, 0, 0);"
            )
        with pytest.raises(RequirementError, match="violates active REQUIRE"):
            ms.restore_library_revision(first_rev.revision_id, "game/mut.ini")
        with ms._db.transaction() as conn:
            conn.execute("DELETE FROM stack_entries WHERE depth = 0;")

        ms.restore_library_revision(first_rev.revision_id, "game/mut.ini")
        assert (game_dir / "mut.ini").read_bytes() == b"mut v1"
        assert lib_mut.read_bytes() == b"mut v1"
        assert any(r.reason == "restore_backup" for r in ms.list_revisions("DevMod"))

        # HARDLINK restore in dev mode preserves shared inode between library and target
        hl_rev_path = store_dir / "revisions" / "DevMod" / "hl_rev" / "game" / "hl.ini"
        hl_rev_path.parent.mkdir(parents=True, exist_ok=True)
        hl_rev_path.write_bytes(b"hl v1 restored")
        with ms._db.transaction() as conn:
            conn.execute(
                "INSERT INTO revisions "
                "(revision_id, mod_id, normalized_key, root_id, relative_path, reason, "
                "hash_value, created_at_utc, archive_relpath) "
                "VALUES ('hl_rev', 'DevMod', 'GAME/HL.INI', 'game', 'hl.ini', 'sync', "
                "?, '2026-01-01T00:00:00+00:00', 'hl_rev/game/hl.ini');",
                (xxh3_64_bytes(b"hl v1 restored"),),
            )
        ms.restore_library_revision("hl_rev", "game/hl.ini")
        assert (game_dir / "hl.ini").read_bytes() == b"hl v1 restored"
        assert (
            get_file_identity(game_dir / "hl.ini")[3:5]
            == get_file_identity(lib_hl)[3:5]
        )

        # set_development_mode(False) rejects unsynced target drift, missing target, REMOVE intruder, missing library
        (game_dir / "mut.ini").write_bytes(b"unsynced edit")
        with pytest.raises(DriftError, match="unsynced target drift"):
            ms.set_development_mode("DevMod", False)
        (game_dir / "mut.ini").unlink()
        with pytest.raises(DriftError, match="deployed target missing"):
            ms.set_development_mode("DevMod", False)
        (game_dir / "mut.ini").write_bytes(b"mut v1")

        (game_dir / "rem_path.ini").write_bytes(b"intruder")
        with pytest.raises(DriftError, match="REMOVE path"):
            ms.set_development_mode("DevMod", False)
        (game_dir / "rem_path.ini").unlink()

        lib_mut.unlink()
        with pytest.raises(DriftError, match="library payload missing"):
            ms.set_development_mode("DevMod", False)
        lib_mut.write_bytes(b"mut v1")

        # Clean exit restores RO on immutable files and leaves mutable writable
        exited = ms.set_development_mode("DevMod", False)
        assert exited.development_mode is False
        assert is_readonly(game_dir / "hl.ini") is True
        assert is_readonly(lib_hl) is True
        assert is_readonly(game_dir / "mut.ini") is False

        # Active non-dev mod cannot restore revisions
        with pytest.raises(ModStackError, match="outside development mode"):
            ms.restore_library_revision(first_rev.revision_id, "game/mut.ini")

        # Sticky dev mode across disable -> enable, plus MoveDev MOVE revision restore
        ms.set_development_mode("MoveDev", True)
        (game_dir / "mv.ini").unlink()
        with pytest.raises(DriftError, match="Moved target file missing"):
            ms.sync("MoveDev")
        (game_dir / "mv.ini").write_bytes(b"mv v2")
        assert ms.sync("MoveDev").updated_hashes == ("game/mv.ini",)
        assert ms.sync("MoveDev").unchanged_count == 1

        mv_rev_path = store_dir / "revisions" / "MoveDev" / "mv_rev" / "game" / "mv.ini"
        mv_rev_path.parent.mkdir(parents=True, exist_ok=True)
        mv_rev_path.write_bytes(b"mv v1")
        with ms._db.transaction() as conn:
            conn.execute(
                "INSERT INTO revisions "
                "(revision_id, mod_id, normalized_key, root_id, relative_path, reason, "
                "hash_value, created_at_utc, archive_relpath) "
                "VALUES ('mv_rev', 'MoveDev', 'GAME/MV.INI', 'game', 'mv.ini', 'sync', "
                "?, '2026-01-01T00:00:00+00:00', 'mv_rev/game/mv.ini');",
                (xxh3_64_bytes(b"mv v1"),),
            )
        ms.restore_library_revision("mv_rev", "game/mv.ini")
        assert (game_dir / "mv.ini").read_bytes() == b"mv v1"
        assert not (store_dir / "library" / "MoveDev" / "game" / "mv.ini").exists()

        # Sticky across disable -> enable
        ms.disable("MoveDev")
        assert next(m for m in ms.list_mods() if m.mod_id == "MoveDev").development_mode
        ms.enable("MoveDev")
        assert is_readonly(game_dir / "mv.ini") is False
        ms.set_development_mode("MoveDev", False)

        # Locked active dev mod cannot sync or restore_library_revision
        ms.set_development_mode("DevMod", True)
        with ms._db.transaction() as conn:
            conn.execute(
                "INSERT INTO mod_dependencies (mod_id, required_mod_id) VALUES ('MoveDev', 'DevMod');"
            )
        with pytest.raises(DependencyLockError, match="blocked by MoveDev"):
            ms.sync("DevMod")
        with pytest.raises(DependencyLockError, match="blocked by MoveDev"):
            ms.restore_library_revision(first_rev.revision_id, "game/mut.ini")
        with ms._db.transaction() as conn:
            conn.execute(
                "DELETE FROM mod_dependencies WHERE mod_id = 'MoveDev' AND required_mod_id = 'DevMod';"
            )
        ms.set_development_mode("DevMod", False)

        # Disabled restore (sets RO on immutable payload), corrupt/missing revision, has_payload=0 guard, delete/prune
        ms.disable("DevMod")
        with ms._db.transaction() as conn:
            conn.execute("UPDATE mods SET has_payload = 0 WHERE mod_id = 'DevMod';")
        with pytest.raises(TransferPolicyError, match="has_payload=0"):
            ms.restore_library_revision("hl_rev", "game/hl.ini")
        with ms._db.transaction() as conn:
            conn.execute("UPDATE mods SET has_payload = 1 WHERE mod_id = 'DevMod';")

        orig_rev_bytes = hl_rev_path.read_bytes()
        hl_rev_path.write_bytes(b"tampered rev")
        with pytest.raises(DriftError, match="Revision archive hash mismatch"):
            ms.restore_library_revision("hl_rev", "game/hl.ini")
        hl_rev_path.unlink()
        with pytest.raises(DriftError, match="Revision archive file missing"):
            ms.restore_library_revision("hl_rev", "game/hl.ini")
        hl_rev_path.write_bytes(orig_rev_bytes)

        ms.restore_library_revision("hl_rev", "game/hl.ini")
        assert is_readonly(lib_hl) is True

        # delete_revision & prune_revisions (keep_latest + older_than_utc with Z & naive timestamps)
        with pytest.raises(ValueError, match="revision_id"):
            ms.delete_revision("")
        with pytest.raises(TypeError, match="path_key"):
            ms.delete_revision("hl_rev", 123)  # type: ignore[arg-type]
        assert ms.delete_revision("hl_rev") == 1

        with pytest.raises(ValueError, match="at least one"):
            ms.prune_revisions()
        with pytest.raises(TypeError, match="keep_latest"):
            ms.prune_revisions(keep_latest=True)
        with pytest.raises(ValueError, match="keep_latest"):
            ms.prune_revisions(keep_latest=-1)
        with pytest.raises(TypeError, match="older_than_utc"):
            ms.prune_revisions(older_than_utc=123)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="non-empty"):
            ms.prune_revisions(older_than_utc="")

        future_cutoff = (datetime.now(UTC) + timedelta(hours=1)).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        past_naive = "2020-01-01T00:00:00"
        assert ms.prune_revisions(mod_id="DevMod", older_than_utc=past_naive) == 0
        pruned_one = ms.prune_revisions(mod_id="DevMod", keep_latest=1)
        assert pruned_one >= 1
        pruned_all = ms.prune_revisions(older_than_utc=future_cutoff)
        assert pruned_all >= 1
        assert ms.list_revisions() == ()


def test_reload_internal_external_renames_and_crash_rollback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify dev-mode internal/external reload, case-only renames, REMOVE/REQUIRE preservation, and rollback."""
    game_dir = tmp_path / "game"
    store_dir = game_dir / ".lotm-modstack"
    staging = tmp_path / "staging"
    outside = tmp_path / "outside"
    game_dir.mkdir()
    outside.mkdir()

    # Pre-create files on disk matching the exact manifest paths for RelMod
    (game_dir / "drop_dep.ini").write_bytes(b"orig displaced")
    set_readonly(game_dir / "drop_dep.ini", True)
    disp_hash = xxh3_64_bytes(b"orig displaced")

    (game_dir / "rem_keep.ini").write_bytes(b"removed by mod")
    rem_keep_hash = xxh3_64_bytes(b"removed by mod")
    (game_dir / "req_keep.ini").write_bytes(b"req anchor")

    v1_dir = _make_staging_mod(
        staging / "v1",
        "RelMod",
        files={
            "game/keep.ini": (None, b"keep v1", False),
            "game/upd.ini": (None, b"upd v1", False),
            "game/case.ini": (None, b"case v1", False),
            "game/drop_dep.ini": (disp_hash, b"drop_dep v1", False),
            "game/drop_mut.ini": (None, b"drop_mut v1", True),
            "game/rem_keep.ini": (rem_keep_hash, None, False),
            "game/req_keep.ini": ("*", "=", False),
        },
        transfer=TransferMode.COPY,
    )

    with ModStack.init(store_dir, {"game": game_dir}, check_running_game=False) as ms:
        ms.import_mod(v1_dir)
        # Disabled mod cannot reload
        with pytest.raises(ModStackError, match="cannot be reloaded"):
            ms.plan_reload("RelMod")

        ms.enable("RelMod")
        # Non-dev mod cannot reload; snapshot-only cannot reload
        with pytest.raises(DevelopmentModeError, match="development mode"):
            ms.plan_reload("RelMod")
        with ms._db.transaction() as conn:
            conn.execute("UPDATE mods SET has_payload = 0 WHERE mod_id = 'RelMod';")
        with pytest.raises(TransferPolicyError, match="has_payload=0"):
            ms.plan_reload("RelMod")
        with ms._db.transaction() as conn:
            conn.execute("UPDATE mods SET has_payload = 1 WHERE mod_id = 'RelMod';")

        ms.set_development_mode("RelMod", True)

        # No-op internal reload (no library changes)
        noop = ms.reload("RelMod")
        assert noop.added == ()
        assert noop.updated == ()
        assert noop.removed == ()
        assert noop.unchanged_count == 5

        # External source overlapping store_dir rejected
        overlap_src = store_dir / "ext_overlap"
        overlap_src.mkdir()
        with pytest.raises(ModStackError, match="overlap store directory"):
            ms.plan_reload("RelMod", source_directory=overlap_src)
        overlap_src.rmdir()

        # Stray file, reparse point, preserved REMOVE/REQUIRE collision, unregistered root, store target, dir target
        bad_src = tmp_path / "bad_reload_src"
        (bad_src / "game").mkdir(parents=True)
        (bad_src / "stray.txt").write_bytes(b"stray")
        with pytest.raises(ManifestValidationError, match="Unexpected top-level file"):
            ms.plan_reload("RelMod", source_directory=bad_src)
        (bad_src / "stray.txt").unlink()

        junc_top = bad_src / "extra"
        _create_junction(junc_top, outside)
        try:
            with pytest.raises(ModStackError, match="Reparse point"):
                ms.plan_reload("RelMod", source_directory=bad_src)
        finally:
            junc_top.rmdir()

        junc_nest = bad_src / "game" / "junc"
        _create_junction(junc_nest, outside)
        try:
            with pytest.raises(ModStackError, match="Reparse point"):
                ms.plan_reload("RelMod", source_directory=bad_src)
        finally:
            junc_nest.rmdir()

        (bad_src / "game" / "rem_keep.ini").write_bytes(b"clash")
        with pytest.raises(ManifestValidationError, match="collides with preserved"):
            ms.plan_reload("RelMod", source_directory=bad_src)
        (bad_src / "game" / "rem_keep.ini").unlink()

        (bad_src / "ghost").mkdir()
        (bad_src / "ghost" / "x.ini").write_bytes(b"x")
        with pytest.raises(ModStackError, match="unregistered root"):
            ms.plan_reload("RelMod", source_directory=bad_src)
        (bad_src / "ghost" / "x.ini").unlink()
        (bad_src / "ghost").rmdir()

        (bad_src / "game" / ".lotm-modstack").mkdir()
        (bad_src / "game" / ".lotm-modstack" / "x.ini").write_bytes(b"x")
        with pytest.raises(ManifestValidationError, match="protected ModStack store"):
            ms.plan_reload("RelMod", source_directory=bad_src)
        (bad_src / "game" / ".lotm-modstack" / "x.ini").unlink()
        (bad_src / "game" / ".lotm-modstack").rmdir()

        (game_dir / "dir_col").mkdir()
        (bad_src / "game" / "dir_col").write_bytes(b"file")
        with pytest.raises(ModStackError, match="directory or reparse point"):
            ms.plan_reload("RelMod", source_directory=bad_src)
        (bad_src / "game" / "dir_col").unlink()
        (game_dir / "dir_col").rmdir()

        # Prepare external v2 source: keep unchanged, upd modified, case renamed to CASE.INI,
        # drop_dep & drop_mut removed, add_disp (target exists -> required='?') & add_new (absent -> required=None) added
        (game_dir / "add_disp.ini").write_bytes(b"vanilla add_disp")
        v2_src = tmp_path / "v2_src"
        (v2_src / "game").mkdir(parents=True)
        (v2_src / "game" / "keep.ini").write_bytes(b"keep v1")
        (v2_src / "game" / "upd.ini").write_bytes(b"upd v2")
        (v2_src / "game" / "CASE.INI").write_bytes(b"case v1")
        (v2_src / "game" / "add_disp.ini").write_bytes(b"added disp v2")
        (v2_src / "game" / "add_new.ini").write_bytes(b"added new v2")

        # Running-game warning in plan_reload and FileLockError in reload
        with monkeypatch.context() as mp:
            ms._check_running_game = True
            mp.setattr(
                modstack_store_ops,
                "detect_running_processes_in_roots",
                lambda _r: (((999, game_dir / "game.exe", "game"),), ()),
            )
            rg_plan = ms.plan_reload("RelMod", source_directory=v2_src)
            assert any("Running process" in w for w in rg_plan.warnings)
            with pytest.raises(FileLockError, match="Running process"):
                ms.reload("RelMod", source_directory=v2_src)
            ms._check_running_game = False

        # Cancel before start, during remove, during update, and during add -> rolls back cleanly
        # AND never unlinks untouched vanilla file add_disp.ini when cancelled before add!
        with pytest.raises(ModStackCancelledError):
            ms.reload("RelMod", source_directory=v2_src, is_cancelled=lambda: True)

        for stop_at in (1, 3, 5):
            stop_box = [False]

            def _flip_stop(
                evt: ProgressEvent,
                target_n: int = stop_at,
                box: list[bool] = stop_box,
            ) -> None:
                if evt.completed_files == target_n:
                    box[0] = True

            def _is_stopped(box: list[bool] = stop_box) -> bool:
                return box[0]

            with pytest.raises(ModStackCancelledError):
                ms.reload(
                    "RelMod",
                    source_directory=v2_src,
                    on_progress=_flip_stop,
                    is_cancelled=_is_stopped,
                )
            assert (game_dir / "drop_dep.ini").read_bytes() == b"drop_dep v1"
            assert (game_dir / "upd.ini").read_bytes() == b"upd v1"
            assert (game_dir / "add_disp.ini").read_bytes() == b"vanilla add_disp"
            assert not (game_dir / "add_new.ini").exists()
            assert ms.verify("RelMod", full_hash=True) == ()

        # Missing & corrupted archive during reload remove roll back cleanly
        arc_drop = store_dir / "archive" / "RelMod" / "game" / "drop_dep.ini"
        arc_drop.write_bytes(b"corrupt arc")
        with pytest.raises(DriftError, match="Archive backup hash mismatch"):
            ms.reload("RelMod", source_directory=v2_src)
        assert (game_dir / "drop_dep.ini").read_bytes() == b"drop_dep v1"

        arc_drop.unlink()
        with pytest.raises(DriftError, match="Archive backup missing"):
            ms.reload("RelMod", source_directory=v2_src)
        arc_drop.write_bytes(b"orig displaced")

        # Inline rollback failure chains RecoveryRequiredError and recovers cleanly via ms.recover()
        rb_seen = False

        def _flip_rb(evt: ProgressEvent) -> None:
            nonlocal rb_seen
            if evt.completed_files == 1:
                rb_seen = True

        with monkeypatch.context() as mp:
            mp.setattr(
                modstack_reload,
                "run_reload_rollback",
                lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("rb fail")),
            )
            with pytest.raises(RecoveryRequiredError, match="Inline rollback"):
                ms.reload(
                    "RelMod",
                    source_directory=v2_src,
                    on_progress=_flip_rb,
                    is_cancelled=lambda: rb_seen,
                )
        rep = ms.recover()
        assert rep.action_taken == "rolled_back_reload"
        assert ms.verify("RelMod", full_hash=True) == ()

        # Full external v2 reload with drift on drop_mut.ini (QUARANTINE)
        (game_dir / "drop_mut.ini").write_bytes(b"user edited before drop")
        plan_v2 = ms.plan_reload("RelMod", source_directory=v2_src)
        assert len(plan_v2.drift_records) == 1
        rel_events: list[ProgressEvent] = []
        summary = ms.reload(
            "RelMod",
            source_directory=v2_src,
            drift_resolutions={"game/drop_mut.ini": DriftResolution.QUARANTINE},
            on_progress=rel_events.append,
        )
        assert summary.unchanged_count == 1
        assert set(summary.updated) == {"game/upd.ini", "game/CASE.INI"}
        assert set(summary.added) == {"game/add_disp.ini", "game/add_new.ini"}
        assert set(summary.removed) == {"game/drop_dep.ini", "game/drop_mut.ini"}
        assert len(summary.archived_revisions) >= 2
        assert len(rel_events) == 6

        assert (game_dir / "upd.ini").read_bytes() == b"upd v2"
        assert (game_dir / "drop_dep.ini").read_bytes() == b"orig displaced"
        assert is_readonly(game_dir / "drop_dep.ini") is True
        assert not (game_dir / "drop_mut.ini").exists()
        assert (game_dir / "add_disp.ini").read_bytes() == b"added disp v2"
        assert (game_dir / "add_new.ini").read_bytes() == b"added new v2"

        # Preserved REMOVE and REQUIRE entries remain intact; added entries set required='?' vs None
        m_after = ms.get_manifest("RelMod")
        m_by_key = {e.path_key: e for e in m_after.entries}
        assert m_by_key["game/rem_keep.ini"].operation_type == FileOperationType.REMOVE
        assert m_by_key["game/req_keep.ini"].operation_type == FileOperationType.REQUIRE
        assert m_by_key["game/add_disp.ini"].required == "?"
        assert m_by_key["game/add_new.ini"].required is None
        assert ms.verify("RelMod", full_hash=True) == ()

        # Internal reload (source_directory=None) directly scans library/<mod_id>/ edits (add + update + remove)
        lib_rel = store_dir / "library" / "RelMod" / "game"
        (lib_rel / "upd.ini").write_bytes(b"upd v3 internal")
        (lib_rel / "add_new.ini").unlink()
        (lib_rel / "internal_new.ini").write_bytes(b"from lib")
        int_sum = ms.reload("RelMod")
        assert int_sum.updated == ("game/upd.ini",)
        assert int_sum.added == ("game/internal_new.ini",)
        assert int_sum.removed == ("game/add_new.ini",)
        assert (game_dir / "upd.ini").read_bytes() == b"upd v3 internal"
        assert (game_dir / "internal_new.ini").read_bytes() == b"from lib"
        assert not (game_dir / "add_new.ini").exists()
        assert ms.verify("RelMod", full_hash=True) == ()


def test_reload_hardlink_move_locks_and_require_guards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify reload with hardlink case-rename, MOVE rejection on internal reload, upper locks, and REQUIRE guards."""
    game_dir = tmp_path / "game"
    store_dir = tmp_path / "store"
    staging = tmp_path / "staging"
    game_dir.mkdir()

    hl_dir = _make_staging_mod(
        staging / "hl",
        "HlMod",
        files={
            "game/a.ini": (None, b"a1", False),
            "game/b.ini": (None, b"b1", False),
            "game/c.ini": (None, b"c1", False),
        },
        transfer=TransferMode.HARDLINK,
    )
    mv_dir = _make_staging_mod(
        staging / "mv",
        "MvMod",
        files={"game/m.ini": (None, b"m1", False)},
        transfer=TransferMode.MOVE,
    )
    dep_mod = _make_staging_mod(
        staging / "dep",
        "DepOnHl",
        files={"game/dep.ini": (None, b"d1", False)},
        requires_mods=("HlMod",),
        transfer=TransferMode.COPY,
    )

    with ModStack.init(store_dir, {"game": game_dir}, check_running_game=False) as ms:
        ms.import_mod(hl_dir)
        ms.import_mod(mv_dir)
        ms.import_mod(dep_mod)
        ms.enable("HlMod")
        ms.enable("MvMod")

        # Internal reload on MOVE-deployed mod raises TransferPolicyError; external reload works
        ms.set_development_mode("MvMod", True)
        with pytest.raises(TransferPolicyError, match="move-deployed"):
            ms.plan_reload("MvMod")

        mv_ext = tmp_path / "mv_ext"
        (mv_ext / "game").mkdir(parents=True)
        (mv_ext / "game" / "m.ini").write_bytes(b"m2")
        (mv_ext / "game" / "m_add.ini").write_bytes(b"m_add")

        # Cross-volume TOCTOU mismatch on MOVE and COPY inside reload (with real bytes written)
        real_copy = stream_copy_with_hash

        def _write_bad_reload_copy(src: Any, dst: Any, **kw: Any) -> str:
            assert kw.get("expected_hash") == xxh3_64_bytes(b"m2")
            raise DriftError(
                "simulated reload copy TOCTOU mismatch",
                expected_hash=kw.get("expected_hash"),
                actual_hash="ffffffffffffffff",
            )

        with monkeypatch.context() as mp:
            mp.setattr(
                modstack_reload,
                "stream_copy_with_hash",
                _write_bad_reload_copy,
            )
            with pytest.raises(DriftError, match="changed during copy"):
                ms.reload("MvMod", source_directory=mv_ext)
        assert (game_dir / "m.ini").read_bytes() == b"m1"

        real_move = move_file_with_hash
        mv_calls = 0

        def _bad_xvol_reload(
            src: Any, dst: Any, **kwargs: Any
        ) -> tuple[bool, str | None]:
            nonlocal mv_calls
            mv_calls += 1
            if mv_calls == 2:
                assert kwargs.get("expected_hash") == xxh3_64_bytes(b"m2")
                raise DriftError(
                    "simulated reload xvol mismatch",
                    expected_hash=kwargs.get("expected_hash"),
                    actual_hash="ffffffffffffffff",
                )
            return real_move(src, dst, **kwargs)

        with monkeypatch.context() as mp:
            mp.setattr(modstack_reload, "move_file_with_hash", _bad_xvol_reload)
            with pytest.raises(DriftError, match="changed during reload move"):
                ms.reload("MvMod", source_directory=mv_ext)
        assert (game_dir / "m.ini").read_bytes() == b"m1"
        assert ms._db.get_pending_intent() is None
        assert callable(real_copy)

        # Clean external reload on MOVE-deployed mod
        mv_sum = ms.reload("MvMod", source_directory=mv_ext)
        assert mv_sum.updated == ("game/m.ini",)
        assert mv_sum.added == ("game/m_add.ini",)
        assert (game_dir / "m.ini").read_bytes() == b"m2"
        assert (game_dir / "m_add.ini").read_bytes() == b"m_add"
        ms.set_development_mode("MvMod", False)

        # Switch dev mode to HlMod; test internal hardlink edit & case-only rename
        ms.set_development_mode("HlMod", True)
        lib_hl = store_dir / "library" / "HlMod" / "game"
        (lib_hl / "a.ini").write_bytes(b"a2_shared_inode")
        (lib_hl / "b.ini").rename(lib_hl / "B.INI")
        hl_sum = ms.reload("HlMod")
        assert set(hl_sum.updated) == {"game/a.ini", "game/B.INI"}
        assert (game_dir / "a.ini").read_bytes() == b"a2_shared_inode"
        assert ms.verify("HlMod", full_hash=True) == ()

        # Empty external source with no preserved entries -> ManifestValidationError
        empty_ext = tmp_path / "empty_ext"
        empty_ext.mkdir()
        with pytest.raises(ManifestValidationError, match="no payload files"):
            ms.plan_reload("HlMod", source_directory=empty_ext)

        # Dependent mod (requires_mods) blocks reload via blocking_mods / DependencyLockError
        ms.enable("DepOnHl")
        hl_v2 = tmp_path / "hl_v2"
        (hl_v2 / "game").mkdir(parents=True)
        (hl_v2 / "game" / "a.ini").write_bytes(b"a3")
        (hl_v2 / "game" / "B.INI").write_bytes(b"b1")
        (hl_v2 / "game" / "c.ini").write_bytes(b"c1")
        assert (
            "DepOnHl" in ms.plan_reload("HlMod", source_directory=hl_v2).blocking_mods
        )
        with pytest.raises(DependencyLockError, match="blocked by DepOnHl"):
            ms.reload("HlMod", source_directory=hl_v2)
        ms.disable("DepOnHl")

        # Active REQUIRE guards on remove (*, hex, absent), update, and add
        with ms._db.transaction() as conn:
            conn.execute(
                "INSERT INTO stack_entries "
                "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
                "stage, required_hash, expected_hash, is_mutable, archived, restore_readonly) "
                "VALUES ('GAME/C.INI', 0, 'game', 'c.ini', 'MvMod', 'require', 'committed', '*', '=', 0, 0, 0);"
            )
            conn.execute(
                "INSERT INTO stack_entries "
                "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
                "stage, required_hash, expected_hash, is_mutable, archived, restore_readonly) "
                "VALUES ('GAME/B.INI', 0, 'game', 'B.INI', 'MvMod', 'require', 'committed', ?, '=', 0, 0, 0);",
                (xxh3_64_bytes(b"b1"),),
            )
            conn.execute(
                "INSERT INTO stack_entries "
                "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
                "stage, required_hash, expected_hash, is_mutable, archived, restore_readonly) "
                "VALUES ('GAME/FORBID.INI', 0, 'game', 'forbid.ini', 'MvMod', 'require', 'committed', NULL, '=', 0, 0, 0);"
            )

        # Dropping c.ini violates '*' REQUIRE
        (hl_v2 / "game" / "c.ini").unlink()
        with pytest.raises(RequirementError, match="active '\\*' REQUIRE"):
            ms.plan_reload("HlMod", source_directory=hl_v2)
        (hl_v2 / "game" / "c.ini").write_bytes(b"c1")

        # Dropping B.INI violates exact hex REQUIRE
        (hl_v2 / "game" / "B.INI").unlink()
        with pytest.raises(RequirementError, match="violates active REQUIRE"):
            ms.plan_reload("HlMod", source_directory=hl_v2)

        # Updating B.INI to mismatched hash violates exact hex REQUIRE
        (hl_v2 / "game" / "B.INI").write_bytes(b"b2")
        with pytest.raises(RequirementError, match="Cannot update"):
            ms.plan_reload("HlMod", source_directory=hl_v2)
        (hl_v2 / "game" / "B.INI").write_bytes(b"b1")

        # Adding forbid.ini violates absent REQUIRE
        (hl_v2 / "game" / "forbid.ini").write_bytes(b"nope")
        with pytest.raises(RequirementError, match="Cannot add"):
            ms.plan_reload("HlMod", source_directory=hl_v2)
        (hl_v2 / "game" / "forbid.ini").unlink()

        with ms._db.transaction() as conn:
            conn.execute("DELETE FROM stack_entries WHERE depth = 0;")

        # Clean external hardlink reload updates a.ini and adds new_hl.ini
        (hl_v2 / "game" / "new_hl.ini").write_bytes(b"new hl")
        ext_hl_sum = ms.reload("HlMod", source_directory=hl_v2)
        assert ext_hl_sum.updated == ("game/a.ini",)
        assert ext_hl_sum.added == ("game/new_hl.ini",)
        assert (game_dir / "new_hl.ini").read_bytes() == b"new hl"
        assert ms.verify("HlMod", full_hash=True) == ()

        # Internal reload on HARDLINK edits shared inode directly (no drift record / revision needed)
        (game_dir / "a.ini").write_bytes(b"a_shared_edit")
        hl_edit_sum = ms.reload("HlMod")
        assert hl_edit_sum.updated == ("game/a.ini",)
        assert ms.verify("HlMod", full_hash=True) == ()

        # Add-only internal reload (updated == () and removed == ()) persists add_mode ('hardlink')
        add_only_lib = store_dir / "library" / "HlMod" / "game" / "add_only.ini"
        add_only_lib.write_bytes(b"add only payload")
        add_only_sum = ms.reload("HlMod")
        assert add_only_sum.updated == ()
        assert add_only_sum.removed == ()
        assert add_only_sum.added == ("game/add_only.ini",)
        assert (game_dir / "add_only.ini").read_bytes() == b"add only payload"
        add_only_row = ms._db.connection.execute(
            "SELECT transfer_used FROM stack_entries "
            "WHERE mod_id = 'HlMod' AND normalized_key = 'GAME/ADD_ONLY.INI';"
        ).fetchone()
        assert add_only_row is not None
        assert add_only_row["transfer_used"] == "hardlink"

        # Internal reload + pre-flight SAVE on COPY-deployed drifted updated entry
        # plus reload guardrails: absent REQUIRE on remove, directory target on update, and
        # _journaled_place_deploy COPY TOCTOU mismatch with real bytes written
        ms.set_development_mode("HlMod", False)
        cp_save_dir = _make_staging_mod(
            staging / "cp_save",
            "CpSave",
            files={
                "game/s.ini": (None, b"s1", False),
                "game/t.ini": (None, b"t1", False),
            },
            transfer=TransferMode.COPY,
        )
        ms.import_mod(cp_save_dir)
        ms.enable("CpSave")
        ms.set_development_mode("CpSave", True)

        # Target edit + library edit on s.ini -> pre-flight SAVE resolves drift without stale hash error
        (game_dir / "s.ini").write_bytes(b"s_target_edit")
        (store_dir / "library" / "CpSave" / "game" / "s.ini").write_bytes(b"s_lib_edit")
        save_sum = ms.reload("CpSave", drift_resolutions=DriftResolution.SAVE)
        assert save_sum.archived_revisions
        assert ms.verify("CpSave", full_hash=True) == ()

        # Directory target on updated entry -> ModStackError
        cp_ext = tmp_path / "cp_ext"
        (cp_ext / "game").mkdir(parents=True)
        (cp_ext / "game" / "s.ini").write_bytes(b"s_v3")
        (cp_ext / "game" / "t.ini").write_bytes(b"t1")
        t_path = game_dir / "t.ini"
        t_backup = t_path.read_bytes()
        t_path.unlink()
        t_path.mkdir()
        (cp_ext / "game" / "t.ini").write_bytes(b"t_v3")
        try:
            with pytest.raises(ModStackError, match="directory or reparse point"):
                ms.plan_reload("CpSave", source_directory=cp_ext)
        finally:
            t_path.rmdir()
            t_path.write_bytes(t_backup)
            (cp_ext / "game" / "t.ini").write_bytes(b"t1")

        # Absent REQUIRE on removed archived entry -> RequirementError
        (store_dir / "archive" / "CpSave" / "game").mkdir(parents=True, exist_ok=True)
        (store_dir / "archive" / "CpSave" / "game" / "t.ini").write_bytes(b"orig_t")
        with ms._db.transaction() as conn:
            conn.execute(
                "UPDATE stack_entries SET archived = 1, archived_hash = ? "
                "WHERE mod_id = 'CpSave' AND normalized_key = 'GAME/T.INI';",
                (xxh3_64_bytes(b"orig_t"),),
            )
            conn.execute(
                "INSERT INTO stack_entries "
                "(normalized_key, depth, root_id, relative_path, mod_id, operation_type, "
                "stage, required_hash, expected_hash, is_mutable, archived, restore_readonly) "
                "VALUES ('GAME/T.INI', 0, 'game', 't.ini', 'MvMod', 'require', 'committed', NULL, '=', 0, 0, 0);"
            )
        (cp_ext / "game" / "t.ini").unlink()
        try:
            with pytest.raises(RequirementError, match="active absent REQUIRE"):
                ms.plan_reload("CpSave", source_directory=cp_ext)
        finally:
            with ms._db.transaction() as conn:
                conn.execute("DELETE FROM stack_entries WHERE depth = 0;")
                conn.execute(
                    "UPDATE stack_entries SET archived = 0, archived_hash = NULL "
                    "WHERE mod_id = 'CpSave' AND normalized_key = 'GAME/T.INI';"
                )
            (cp_ext / "game" / "t.ini").write_bytes(b"t1")

        # _journaled_place_deploy COPY TOCTOU mismatch (pre-commit DriftError)
        copy_n = 0

        def _bad_second_copy(src: Any, dst: Any, **kwargs: Any) -> str:
            nonlocal copy_n
            copy_n += 1
            if copy_n == 2:
                assert kwargs.get("expected_hash") == xxh3_64_bytes(b"s_v3")
                raise DriftError(
                    "simulated place copy TOCTOU mismatch",
                    expected_hash=kwargs.get("expected_hash"),
                    actual_hash="ffffffffffffffff",
                )
            return real_copy(src, dst, **kwargs)

        with monkeypatch.context() as mp:
            mp.setattr(modstack_reload, "stream_copy_with_hash", _bad_second_copy)
            with pytest.raises(DriftError, match="changed during reload copy"):
                ms.reload("CpSave", source_directory=cp_ext)
        assert (game_dir / "s.ini").read_bytes() == b"s_target_edit"


def test_audit_workflow_fixes_f3_f4_f6(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify F3/F4.1 reload evacuation guards, F4.2 sync hardlink re-linking & TOCTOU, and F6 restore_library_revision rollback."""
    game_dir = tmp_path / "game"
    store_dir = tmp_path / "store"
    staging = tmp_path / "staging"
    game_dir.mkdir()

    # Create pre-existing RO file to verify reload add-entry evacuation RO preservation & TOCTOU
    (game_dir / "evac_add.ini").write_bytes(b"evac orig")
    set_readonly(game_dir / "evac_add.ini", True)

    hl_mod_dir = _make_staging_mod(
        staging / "hl_sync",
        "HlSync",
        files={"game/h.ini": (None, b"h1", False)},
        transfer=TransferMode.HARDLINK,
    )
    cp_mod_dir = _make_staging_mod(
        staging / "cp_rev",
        "CpRev",
        files={"game/c.ini": (None, b"c1", False)},
        transfer=TransferMode.COPY,
    )
    mv_mod_dir = _make_staging_mod(
        staging / "mv_rev",
        "MvRev",
        files={"game/m.ini": (None, b"m1", False)},
        transfer=TransferMode.MOVE,
    )
    low_dir = _make_staging_mod(
        staging / "low_ro",
        "LowRo",
        files={"game/evac_add.ini": (None, b"evac orig", False)},
        transfer=TransferMode.HARDLINK,
    )

    with ModStack.init(store_dir, {"game": game_dir}, check_running_game=False) as ms:
        ms.import_mod(hl_mod_dir)
        ms.import_mod(cp_mod_dir)
        ms.import_mod(mv_mod_dir)
        ms.import_mod(low_dir)

        # F4.2: sync_mod re-establishes broken hardlinks across equal-hash, FROM_TARGET, FROM_LIBRARY, and checks TOCTOU
        ms.enable("HlSync")
        ms.set_development_mode("HlSync", True)
        h_target = game_dir / "h.ini"
        h_lib = store_dir / "library" / "HlSync" / "game" / "h.ini"

        # Break hardlink with equal content -> sync re-links
        h_target.unlink()
        h_target.write_bytes(b"h1")
        assert get_file_identity(h_target)[3:5] != get_file_identity(h_lib)[3:5]
        ms.sync("HlSync")
        assert get_file_identity(h_target)[3:5] == get_file_identity(h_lib)[3:5]

        # Break hardlink with same modified content in both -> sync updates hash and re-links
        h_target.unlink()
        h_target.write_bytes(b"h2")
        h_lib.write_bytes(b"h2")
        ms.sync("HlSync")
        assert get_file_identity(h_target)[3:5] == get_file_identity(h_lib)[3:5]

        # Break hardlink with target edit (FROM_TARGET) -> copies to lib and re-links
        h_target.unlink()
        h_target.write_bytes(b"h3_target")
        ms.sync("HlSync", direction=SyncDirection.FROM_TARGET)
        assert get_file_identity(h_target)[3:5] == get_file_identity(h_lib)[3:5]
        assert h_lib.read_bytes() == b"h3_target"

        # Break hardlink with library edit (FROM_LIBRARY) -> detects TOCTOU, then re-links cleanly
        h_target.unlink()
        h_target.write_bytes(b"h4_old")
        h_lib.write_bytes(b"h4_lib")
        real_hash = hash_file_checked
        seen_lib = 0

        def _lib_toctou(path: Any, **kwargs: Any) -> str:
            nonlocal seen_lib
            if Path(path) == h_lib:
                seen_lib += 1
                if seen_lib == 2:
                    return "0000000000000000"
            return real_hash(path, **kwargs)

        with monkeypatch.context() as mp:
            mp.setattr(modstack_devmode, "hash_file_checked", _lib_toctou)
            with pytest.raises(DriftError, match="changed during sync"):
                ms.sync("HlSync", direction=SyncDirection.FROM_LIBRARY)

        # Atomic relink failure in sync_mod leaves target intact and cleans up temp link
        h_target.unlink()
        h_target.write_bytes(b"h4_keep_intact")
        h_lib.write_bytes(b"h4_keep_intact")
        with monkeypatch.context() as mp:
            mp.setattr(
                modstack_devmode,
                "create_hardlink",
                lambda *_a, **_kw: (_ for _ in ()).throw(
                    RuntimeError("relink failed")
                ),
            )
            with pytest.raises(RuntimeError, match="relink failed"):
                ms.sync("HlSync")
        assert h_target.read_bytes() == b"h4_keep_intact"
        assert not list(game_dir.glob("*.lotm_tmp"))

        # Atomic relink cleanup removes temp hardlink when replace_file_atomic fails
        with monkeypatch.context() as mp:
            mp.setattr(
                modstack_devmode,
                "replace_file_atomic",
                lambda *_a, **_kw: (_ for _ in ()).throw(
                    RuntimeError("replace failed")
                ),
            )
            with pytest.raises(RuntimeError, match="replace failed"):
                ms.sync("HlSync")
        assert h_target.read_bytes() == b"h4_keep_intact"
        assert not list(game_dir.glob("*.lotm_tmp"))

        # Restore h4_lib for remaining tests
        h_target.unlink()
        h_target.write_bytes(b"h4_old")
        h_lib.write_bytes(b"h4_lib")
        ms.sync("HlSync", direction=SyncDirection.FROM_LIBRARY)
        assert get_file_identity(h_target)[3:5] == get_file_identity(h_lib)[3:5]
        assert h_target.read_bytes() == b"h4_lib"

        # F6: restore_library_revision rolls back lib_dest & target (and skips manifest rewrite) on failure
        hl_rev = ms.list_revisions("HlSync")[0]
        old_manifest_bytes = (
            store_dir / "library" / "HlSync" / "manifest.json"
        ).read_bytes()
        hl_fail_count = 0

        def _fail_first_hl(src: Any, dst: Any, **kw: Any) -> None:
            nonlocal hl_fail_count
            hl_fail_count += 1
            if hl_fail_count == 1:
                raise RuntimeError("hl boom")
            create_hardlink(src, dst, **kw)

        with monkeypatch.context() as mp:
            mp.setattr(modstack_revisions, "create_hardlink", _fail_first_hl)
            with pytest.raises(RuntimeError, match="hl boom"):
                ms.restore_library_revision(hl_rev.revision_id, "game/h.ini")
        assert h_lib.read_bytes() == b"h4_lib"
        assert h_target.read_bytes() == b"h4_lib"
        assert get_file_identity(h_target)[3:5] == get_file_identity(h_lib)[3:5]
        assert (
            store_dir / "library" / "HlSync" / "manifest.json"
        ).read_bytes() == old_manifest_bytes

        # Broken-inode hardlink restore rollback (target_backup_tmp path) + missing target rollback
        h_target.unlink()
        h_target.write_bytes(b"h4_broken")
        with monkeypatch.context() as mp:
            mp.setattr(
                modstack_revisions,
                "create_hardlink",
                lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("hl broken")),
            )
            with pytest.raises(RuntimeError, match="hl broken"):
                ms.restore_library_revision(hl_rev.revision_id, "game/h.ini")
        assert h_target.read_bytes() == b"h4_broken"
        assert h_lib.read_bytes() == b"h4_lib"

        h_target.unlink()
        with monkeypatch.context() as mp:
            mp.setattr(
                modstack_revisions,
                "create_hardlink",
                lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("hl absent")),
            )
            with pytest.raises(RuntimeError, match="hl absent"):
                ms.restore_library_revision(hl_rev.revision_id, "game/h.ini")
        assert not h_target.exists()
        assert h_lib.read_bytes() == b"h4_lib"

        # F3/F4.1: reload added-entry evacuation guards (stale live hash, mid-evac TOCTOU, RO preservation)
        ms.sync("HlSync", direction=SyncDirection.FROM_LIBRARY)
        h_ext = tmp_path / "hl_evac_ext"
        (h_ext / "game").mkdir(parents=True)
        (h_ext / "game" / "h.ini").write_bytes(b"h4_lib")
        (h_ext / "game" / "evac_add.ini").write_bytes(b"new evac")
        evac_real_hash = hash_file_checked

        def _stale_add_hash(path: Any, **kwargs: Any) -> str:
            if Path(path) == game_dir / "evac_add.ini":
                return "0000000000000000"
            return evac_real_hash(path, **kwargs)

        with monkeypatch.context() as mp:
            mp.setattr(modstack_reload, "hash_file_checked", _stale_add_hash)
            with pytest.raises(DriftError, match="changed before reload evacuation"):
                ms.reload("HlSync", source_directory=h_ext)

        def _bad_add_move(src: Any, dst: Any, **kwargs: Any) -> tuple[bool, str | None]:
            assert kwargs.get("expected_hash") == xxh3_64_bytes(b"evac orig")
            raise DriftError(
                "add evac mismatch",
                expected_hash=kwargs.get("expected_hash"),
                actual_hash="2222222222222222",
            )

        with monkeypatch.context() as mp:
            mp.setattr(modstack_reload, "move_file_with_hash", _bad_add_move)
            with pytest.raises(DriftError, match="changed during reload evacuation"):
                ms.reload("HlSync", source_directory=h_ext)
        assert ms._db.get_pending_intent() is None
        assert is_readonly(game_dir / "evac_add.ini") is True
        ms.set_development_mode("HlSync", False)

        # F6: COPY and MOVE restore_library_revision rollback on DB failure
        ms.enable("CpRev")
        ms.set_development_mode("CpRev", True)
        c_target = game_dir / "c.ini"
        c_lib = store_dir / "library" / "CpRev" / "game" / "c.ini"
        c_target.write_bytes(b"c2")
        ms.sync("CpRev")
        cp_rev = ms.list_revisions("CpRev")[0]
        cp_manifest_before = (
            store_dir / "library" / "CpRev" / "manifest.json"
        ).read_bytes()
        with monkeypatch.context() as mp:
            mp.setattr(
                ms._db,
                "upsert_cached_hash",
                lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("db boom")),
            )
            with pytest.raises(RuntimeError, match="db boom"):
                ms.restore_library_revision(cp_rev.revision_id, "game/c.ini")
        assert c_lib.read_bytes() == b"c2"
        assert c_target.read_bytes() == b"c2"
        assert (
            store_dir / "library" / "CpRev" / "manifest.json"
        ).read_bytes() == cp_manifest_before

        # COPY restore rollback when target didn't exist before
        c_target.unlink()
        with monkeypatch.context() as mp:
            mp.setattr(
                ms._db,
                "upsert_cached_hash",
                lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("db boom2")),
            )
            with pytest.raises(RuntimeError, match="db boom2"):
                ms.restore_library_revision(cp_rev.revision_id, "game/c.ini")
        assert not c_target.exists()
        assert c_lib.read_bytes() == b"c2"
        ms.sync("CpRev", direction=SyncDirection.FROM_LIBRARY)
        ms.set_development_mode("CpRev", False)

        ms.enable("MvRev")
        ms.set_development_mode("MvRev", True)
        m_target = game_dir / "m.ini"
        mv_rev_path = store_dir / "revisions" / "MvRev" / "mv_r1" / "game" / "m.ini"
        mv_rev_path.parent.mkdir(parents=True)
        mv_rev_path.write_bytes(b"m0")
        with ms._db.transaction() as conn:
            conn.execute(
                "INSERT INTO revisions "
                "(revision_id, mod_id, normalized_key, root_id, relative_path, reason, "
                "hash_value, created_at_utc, archive_relpath) "
                "VALUES ('mv_r1', 'MvRev', 'GAME/M.INI', 'game', 'm.ini', 'sync', "
                "?, '2026-01-01T00:00:00+00:00', 'mv_r1/game/m.ini');",
                (xxh3_64_bytes(b"m0"),),
            )
        mv_manifest_before = (
            store_dir / "library" / "MvRev" / "manifest.json"
        ).read_bytes()
        with monkeypatch.context() as mp:
            mp.setattr(
                ms._db,
                "upsert_cached_hash",
                lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("mv db boom")),
            )
            with pytest.raises(RuntimeError, match="mv db boom"):
                ms.restore_library_revision("mv_r1", "game/m.ini")
        assert m_target.read_bytes() == b"m1"
        assert (
            store_dir / "library" / "MvRev" / "manifest.json"
        ).read_bytes() == mv_manifest_before

        # MOVE restore rollback when target did not exist before
        m_target.unlink()
        with monkeypatch.context() as mp:
            mp.setattr(
                ms._db,
                "upsert_cached_hash",
                lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("mv db boom2")),
            )
            with pytest.raises(RuntimeError, match="mv db boom2"):
                ms.restore_library_revision("mv_r1", "game/m.ini")
        assert not m_target.exists()
        m_target.write_bytes(b"m1")

        # HARDLINK rollback with target_same_inode DB failure (target exists), missing target DB failure, and lib_backup_rev=None
        ms.set_development_mode("MvRev", False)
        ms.set_development_mode("HlSync", True)
        with monkeypatch.context() as mp:
            mp.setattr(
                ms._db,
                "upsert_cached_hash",
                lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("hl db boom")),
            )
            with pytest.raises(RuntimeError, match="hl db boom"):
                ms.restore_library_revision(hl_rev.revision_id, "game/h.ini")
        assert h_lib.read_bytes() == b"h4_lib"
        assert h_target.read_bytes() == b"h4_lib"
        assert get_file_identity(h_target)[3:5] == get_file_identity(h_lib)[3:5]

        h_target.unlink()
        with monkeypatch.context() as mp:
            mp.setattr(
                ms._db,
                "upsert_cached_hash",
                lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("hl db absent")),
            )
            with pytest.raises(RuntimeError, match="hl db absent"):
                ms.restore_library_revision(hl_rev.revision_id, "game/h.ini")
        assert not h_target.exists()
        assert h_lib.read_bytes() == b"h4_lib"

        h_lib.unlink()
        with monkeypatch.context() as mp:
            mp.setattr(
                modstack_revisions,
                "create_hardlink",
                lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("no lib rb")),
            )
            with pytest.raises(RuntimeError, match="no lib rb"):
                ms.restore_library_revision(hl_rev.revision_id, "game/h.ini")
        assert not h_lib.exists()

        # F6: save_manifest_clearing_ro failure rolls back DB + files (active_dev AND disabled)
        h_lib.write_bytes(b"h4_lib")
        ms.sync("HlSync", direction=SyncDirection.FROM_LIBRARY)
        pre_db_hash = ms._db.connection.execute(
            "SELECT expected_hash FROM stack_entries "
            "WHERE mod_id = 'HlSync' AND normalized_key = 'GAME/H.INI';"
        ).fetchone()["expected_hash"]
        with monkeypatch.context() as mp:
            mp.setattr(
                modstack_revisions,
                "save_manifest_clearing_ro",
                lambda *_a, **_kw: (_ for _ in ()).throw(
                    OSError("manifest write failed")
                ),
            )
            with pytest.raises(OSError, match="manifest write failed"):
                ms.restore_library_revision(hl_rev.revision_id, "game/h.ini")
        post_db_hash = ms._db.connection.execute(
            "SELECT expected_hash FROM stack_entries "
            "WHERE mod_id = 'HlSync' AND normalized_key = 'GAME/H.INI';"
        ).fetchone()["expected_hash"]
        assert post_db_hash == pre_db_hash
        assert h_lib.read_bytes() == b"h4_lib"

        ms.set_development_mode("HlSync", False)
        ms.disable("HlSync")
        with monkeypatch.context() as mp:
            mp.setattr(
                modstack_revisions,
                "save_manifest_clearing_ro",
                lambda *_a, **_kw: (_ for _ in ()).throw(
                    OSError("disabled manifest fail")
                ),
            )
            with pytest.raises(OSError, match="disabled manifest fail"):
                ms.restore_library_revision(hl_rev.revision_id, "game/h.ini")
        assert h_lib.read_bytes() == b"h4_lib"

        set_readonly(h_lib, False)
        h_lib.unlink()
        with monkeypatch.context() as mp:
            mp.setattr(
                modstack_revisions,
                "save_manifest_clearing_ro",
                lambda *_a, **_kw: (_ for _ in ()).throw(
                    OSError("disabled no-backup manifest fail")
                ),
            )
            with pytest.raises(OSError, match="disabled no-backup manifest fail"):
                ms.restore_library_revision(hl_rev.revision_id, "game/h.ini")
        assert not h_lib.exists()
