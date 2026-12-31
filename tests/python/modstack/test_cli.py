"""
@file tests/python/modstack/test_cli.py
@brief Comprehensive CLI tests for all lotm modstack subcommands, JSON output, error payloads, and interactive drift prompts.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import builtins
import json
from pathlib import Path

import pytest

from lotm.hash import xxh3_64_bytes
from lotm.modstack import (
    DependencyLockError,
    DevelopmentModeError,
    DriftError,
    DriftRecord,
    FileLockError,
    ManifestEntry,
    ManifestValidationError,
    ModManifest,
    ModStack,
    ModStatus,
    MutableDriftError,
    RecoveryRequiredError,
    RequirementError,
    StoreLockError,
    TransferMode,
    TransferPolicyError,
    UnsupportedTemplateError,
)
from lotm.modstack import cli as modstack_cli
from lotm.modstack import store_ops as modstack_store_ops
from lotm.modstack.filesystem import StoreLock, is_readonly, set_readonly


def _make_staging_mod(
    base_dir: Path,
    mod_id: str,
    *,
    files: dict[str, tuple[str | None, bytes | None | str, bool]],
    transfer: TransferMode = TransferMode.COPY,
    requires_mods: tuple[str, ...] = (),
) -> Path:
    """Create a Template-1 staging directory for CLI import tests."""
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


def test_store_resolution_init_root_set_and_error_serialization(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify --store resolution precedence, init/root set text & JSON output, and error payload serialization."""
    game_dir = tmp_path / "game"
    maps_dir = tmp_path / "maps"
    maps_dir_2 = tmp_path / "maps2"
    for d in (game_dir, maps_dir, maps_dir_2):
        d.mkdir()

    # Default ./.lotm-modstack store resolution via cwd
    monkeypatch.delenv("LOTM_MODSTACK_STORE", raising=False)
    monkeypatch.chdir(tmp_path)
    assert (
        modstack_cli.main(
            ["init", "--root", f"game={game_dir}", "--cross-volume", "copy"]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    out = capsys.readouterr().out
    assert "Initialized ModStack store:" in out
    assert "root game =" in out
    assert (tmp_path / ".lotm-modstack" / "modstack.db").is_file()

    # LOTM_MODSTACK_STORE env var resolution
    env_store = tmp_path / "env_store"
    monkeypatch.setenv("LOTM_MODSTACK_STORE", str(env_store))
    assert (
        modstack_cli.main(
            [
                "--json",
                "init",
                "--root",
                f"game={game_dir}",
                "--root",
                f"maps={maps_dir}",
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    init_json = json.loads(capsys.readouterr().out)
    assert init_json["ok"] is True
    assert init_json["cross_volume_policy"] == "error"
    assert set(init_json["roots"]) == {"game", "maps"}

    # root set (text + JSON)
    assert (
        modstack_cli.main(["root", "set", "maps", str(maps_dir_2)])
        == modstack_cli.EXIT_SUCCESS
    )
    assert "Set root 'maps'" in capsys.readouterr().out

    assert (
        modstack_cli.main(["root", "set", "maps", str(maps_dir), "--json"])
        == modstack_cli.EXIT_SUCCESS
    )
    root_json = json.loads(capsys.readouterr().out)
    assert root_json["ok"] is True
    assert root_json["root_id"] == "maps"

    # Invalid --root assignment syntax errors (text + JSON)
    for bad_root in ("no_equals", "=only_path", "only_id="):
        assert (
            modstack_cli.main(
                ["init", "--store", str(tmp_path / "bad"), "--root", bad_root]
            )
            == modstack_cli.EXIT_ERROR
        )
        assert "Invalid --root" in capsys.readouterr().err

    assert (
        modstack_cli.main(
            [
                "init",
                "--store",
                str(tmp_path / "dup"),
                "--root",
                f"game={game_dir}",
                "--root",
                f"game={maps_dir}",
                "--json",
            ]
        )
        == modstack_cli.EXIT_ERROR
    )
    dup_err = json.loads(capsys.readouterr().out)
    assert dup_err["ok"] is False
    assert dup_err["error"]["type"] == "ValueError"
    assert "Duplicate --root" in dup_err["error"]["message"]

    # Direct verification of _serialize_error across every ModStack exception subclass
    drift = DriftRecord(
        "game", "a.ini", "0000000000000000", "1111111111111111", "M", True
    )
    exceptions = [
        UnsupportedTemplateError(9),
        ManifestValidationError("bad", mod_id="M", path_key="game/a.ini"),
        StoreLockError("locked", lock_holder={"pid": 1}),
        RecoveryRequiredError("rec", mod_id="M", path_key="game/a.ini"),
        DependencyLockError(
            "dep", mod_id="M", blocking_mods=("U",), blocking_paths=("game/a.ini",)
        ),
        DevelopmentModeError("dev", mod_id="M", active_development_mod_id="D"),
        RequirementError(
            "req",
            mod_id="M",
            root_id="game",
            relative_path="a.ini",
            required_hash="*",
            actual_hash=None,
            blocking_mod_id="R",
        ),
        MutableDriftError((drift,)),
        DriftError(
            "dr",
            root_id="game",
            relative_path="a.ini",
            expected_hash="a" * 16,
            actual_hash="b" * 16,
            owner_mod_id="M",
        ),
        TransferPolicyError(
            "tp", root_id="game", relative_path="a.ini", requested_mode="hardlink"
        ),
        FileLockError("C:/game/a.ini", 32),
        ValueError("plain"),
    ]
    for exc in exceptions:
        payload = modstack_cli._serialize_error(exc)
        assert payload["type"] == type(exc).__name__
        assert payload["message"] == str(exc)


def test_initiate_list_scan_import_backup_remove_and_recover(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify initiate preset, list, scan, import, backup, remove, and recover in text and JSON modes."""
    game_dir = tmp_path / "game"
    maps_dir = tmp_path / "maps"
    extra_dir = tmp_path / "extra"
    staging = tmp_path / "staging"
    store_dir = tmp_path / "store"
    for d in (game_dir, maps_dir, extra_dir):
        d.mkdir()
    (game_dir / "vanilla.big").write_bytes(b"vanilla")
    (maps_dir / "skirmish.map").write_bytes(b"map")
    (extra_dir / "extra.dat").write_bytes(b"extra")

    # initiate error paths: uninitialized without roots, --game + --root game=... conflict
    assert (
        modstack_cli.main(["initiate", "--store", str(store_dir)])
        == modstack_cli.EXIT_ERROR
    )
    assert "provide --game PATH" in capsys.readouterr().err

    assert (
        modstack_cli.main(
            [
                "initiate",
                "--store",
                str(store_dir),
                "--game",
                str(game_dir),
                "--root",
                f"game={game_dir}",
            ]
        )
        == modstack_cli.EXIT_ERROR
    )
    assert "not both" in capsys.readouterr().err

    # initiate creates store + snapshot-only Vanilla mod (text)
    assert (
        modstack_cli.main(
            [
                "initiate",
                "--store",
                str(store_dir),
                "--game",
                str(game_dir),
                "--no-game-check",
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert "snapshot-only" in capsys.readouterr().out

    # initiate on existing store adds root, copies payloads, allows active mods (--json)
    assert (
        modstack_cli.main(
            [
                "initiate",
                "--store",
                str(store_dir),
                "--mod-id",
                "VanillaMaps",
                "--root",
                f"maps={maps_dir}",
                "--copy-payloads",
                "--allow-active-mods",
                "--no-game-check",
                "--json",
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    init_m_json = json.loads(capsys.readouterr().out)
    assert init_m_json["ok"] is True
    assert init_m_json["mod"]["mod_id"] == "VanillaMaps"
    assert init_m_json["mod"]["has_payload"] is True

    # initiate on existing store with no --game/--root uses all registered roots
    empty_store = tmp_path / "init_existing_store"
    assert (
        modstack_cli.main(
            ["init", "--store", str(empty_store), "--root", f"extra={extra_dir}"]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    capsys.readouterr()
    assert (
        modstack_cli.main(["list", "--store", str(empty_store)])
        == modstack_cli.EXIT_SUCCESS
    )
    assert "No registered mods." in capsys.readouterr().out
    assert (
        modstack_cli.main(["initiate", "--store", str(empty_store), "--no-game-check"])
        == modstack_cli.EXIT_SUCCESS
    )
    capsys.readouterr()

    # backup (materialize_payloads) text and JSON (idempotent)
    assert (
        modstack_cli.main(
            ["backup", "Vanilla", "--store", str(store_dir), "--no-game-check"]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert "Materialized payloads for 'Vanilla'" in capsys.readouterr().out

    assert (
        modstack_cli.main(
            [
                "backup",
                "Vanilla",
                "--store",
                str(store_dir),
                "--no-game-check",
                "--json",
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert json.loads(capsys.readouterr().out)["mod"]["has_payload"] is True

    # Drop one valid mod + one invalid folder in library/ to test list + scan (dry-run & register)
    _make_staging_mod(
        store_dir / "library",
        "DroppedMod",
        files={"game/dropped.ini": (None, b"drop", False)},
    )
    (store_dir / "library" / "BrokenFolder").mkdir()

    # list (text with unregistered + --active-only + --json)
    assert (
        modstack_cli.main(["list", "--store", str(store_dir)])
        == modstack_cli.EXIT_SUCCESS
    )
    list_out = capsys.readouterr().out
    assert "Vanilla" in list_out
    assert "Unregistered library folders: DroppedMod" in list_out

    assert (
        modstack_cli.main(
            ["list", "--store", str(store_dir), "--active-only", "--json"]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    list_json = json.loads(capsys.readouterr().out)
    assert list_json["unregistered_library_mods"] == ["DroppedMod"]
    assert all(m["status"] != "disabled" for m in list_json["mods"])

    # scan --dry-run (text + invalid listing) and scan register (--json)
    assert (
        modstack_cli.main(["scan", "--store", str(store_dir), "--dry-run"])
        == modstack_cli.EXIT_SUCCESS
    )
    scan_out = capsys.readouterr().out
    assert "Unregistered valid (1): DroppedMod" in scan_out
    assert "BrokenFolder:" in scan_out

    assert (
        modstack_cli.main(["scan", "--store", str(store_dir), "--json"])
        == modstack_cli.EXIT_SUCCESS
    )
    scan_json = json.loads(capsys.readouterr().out)
    assert "DroppedMod" in scan_json["registered"]
    assert scan_json["dry_run"] is False

    # import (copy text + move JSON) and remove (text + --delete-revisions JSON)
    mod_cp = _make_staging_mod(
        staging, "ImpCopy", files={"game/ic.ini": (None, b"ic", False)}
    )
    mod_mv = _make_staging_mod(
        staging, "ImpMove", files={"game/im.ini": (None, b"im", False)}
    )
    assert (
        modstack_cli.main(["import", str(mod_cp), "--store", str(store_dir)])
        == modstack_cli.EXIT_SUCCESS
    )
    assert "Imported mod 'ImpCopy'" in capsys.readouterr().out

    assert (
        modstack_cli.main(
            ["import", str(mod_mv), "--move", "--store", str(store_dir), "--json"]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert json.loads(capsys.readouterr().out)["mod"]["mod_id"] == "ImpMove"

    assert (
        modstack_cli.main(["remove", "ImpCopy", "--store", str(store_dir)])
        == modstack_cli.EXIT_SUCCESS
    )
    assert "Removed mod 'ImpCopy'" in capsys.readouterr().out

    assert (
        modstack_cli.main(
            [
                "remove",
                "ImpMove",
                "--delete-revisions",
                "--store",
                str(store_dir),
                "--json",
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    rem_json = json.loads(capsys.readouterr().out)
    assert rem_json["delete_revisions"] is True

    # recover (clean store, text + JSON)
    assert (
        modstack_cli.main(["recover", "--store", str(store_dir)])
        == modstack_cli.EXIT_SUCCESS
    )
    assert "Recovery complete:" in capsys.readouterr().out

    assert (
        modstack_cli.main(["recover", "--store", str(store_dir), "--json"])
        == modstack_cli.EXIT_SUCCESS
    )
    assert json.loads(capsys.readouterr().out)["recovery"]["action_taken"] == "none"


def test_plan_enable_disable_dev_sync_reload_verify_and_revisions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify full transaction, dev-mode, interactive drift prompt, reload preview/--update, verify, and revisions CLI flows."""
    game_dir = tmp_path / "game"
    store_dir = tmp_path / "store"
    staging = tmp_path / "staging"
    game_dir.mkdir()
    (game_dir / "anchor.ini").write_bytes(b"anchor")

    mod_a = _make_staging_mod(
        staging,
        "ModA",
        files={
            "game/a.ini": (None, b"a v1", False),
            "game/mut.ini": (None, b"mut v1", True),
            "game/anchor.ini": ("*", "=", False),
        },
        transfer=TransferMode.COPY,
    )
    mod_b = _make_staging_mod(
        staging,
        "ModB",
        files={"game/a.ini": ("*", b"a override", False)},
        requires_mods=("ModA",),
        transfer=TransferMode.COPY,
    )

    assert (
        modstack_cli.main(
            ["init", "--store", str(store_dir), "--root", f"game={game_dir}"]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    capsys.readouterr()
    assert (
        modstack_cli.main(["import", str(mod_a), "--store", str(store_dir)])
        == modstack_cli.EXIT_SUCCESS
    )
    assert (
        modstack_cli.main(["import", str(mod_b), "--store", str(store_dir)])
        == modstack_cli.EXIT_SUCCESS
    )
    capsys.readouterr()

    # plan validation errors
    assert (
        modstack_cli.main(
            ["plan", "disable", "ModA", "--transfer", "copy", "--store", str(store_dir)]
        )
        == modstack_cli.EXIT_ERROR
    )
    assert "--transfer is only valid" in capsys.readouterr().err
    assert (
        modstack_cli.main(
            [
                "plan",
                "enable",
                "ModA",
                "--source",
                str(staging),
                "--store",
                str(store_dir),
            ]
        )
        == modstack_cli.EXIT_ERROR
    )
    assert "--source is only valid" in capsys.readouterr().err

    # plan enable (text + JSON, covering requirements and running-game warning display)
    with monkeypatch.context() as mp:
        mp.setattr(
            modstack_store_ops,
            "detect_running_processes_in_roots",
            lambda _r: (((777, game_dir / "game.exe", "game"),), ()),
        )
        assert (
            modstack_cli.main(
                [
                    "plan",
                    "enable",
                    "ModA",
                    "--transfer",
                    "copy",
                    "--store",
                    str(store_dir),
                ]
            )
            == modstack_cli.EXIT_SUCCESS
        )
        plan_out = capsys.readouterr().out
        assert "Plan (enable) for ModA" in plan_out
        assert "Warning: Running process" in plan_out

    assert (
        modstack_cli.main(
            [
                "plan",
                "enable",
                "ModA",
                "--store",
                str(store_dir),
                "--no-game-check",
                "--json",
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    plan_json = json.loads(capsys.readouterr().out)
    assert len(plan_json["plan"]["requirements"]) == 1

    # enable ModA (text) and ModB (JSON)
    assert (
        modstack_cli.main(
            ["enable", "ModA", "--store", str(store_dir), "--no-game-check"]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert "Enabled mod 'ModA'" in capsys.readouterr().out

    assert (
        modstack_cli.main(
            [
                "enable",
                "ModB",
                "--transfer",
                "copy",
                "--store",
                str(store_dir),
                "--no-game-check",
                "--json",
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert json.loads(capsys.readouterr().out)["mod"]["order_index"] == 2

    # list displays locked-by flag; plan disable ModA prints blocking_mods & drift_records
    (game_dir / "mut.ini").write_bytes(b"mut edited")
    assert (
        modstack_cli.main(["list", "--store", str(store_dir)])
        == modstack_cli.EXIT_SUCCESS
    )
    assert "locked-by=ModB" in capsys.readouterr().out

    assert (
        modstack_cli.main(
            ["plan", "disable", "ModA", "--store", str(store_dir), "--no-game-check"]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    dis_plan_out = capsys.readouterr().out
    assert "Blocking mods: ModB" in dis_plan_out
    assert "Drift detected (2):" in dis_plan_out

    assert (
        modstack_cli.main(
            [
                "plan",
                "disable",
                "ModB",
                "--store",
                str(store_dir),
                "--no-game-check",
                "--json",
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert json.loads(capsys.readouterr().out)["plan"]["action"] == "disable"

    # verify drifted (text + JSON returns EXIT_ERROR)
    assert (
        modstack_cli.main(["verify", "ModA", "--full-hash", "--store", str(store_dir)])
        == modstack_cli.EXIT_ERROR
    )
    assert "Verify detected 1 drift" in capsys.readouterr().out

    assert (
        modstack_cli.main(["verify", "--store", str(store_dir), "--json"])
        == modstack_cli.EXIT_ERROR
    )
    assert json.loads(capsys.readouterr().out)["clean"] is False

    # disable ModB (with --on-drift ask on clean mod -> returns None)
    assert (
        modstack_cli.main(
            [
                "disable",
                "ModB",
                "--on-drift",
                "ask",
                "--store",
                str(store_dir),
                "--no-game-check",
                "--json",
            ]
        )
        == modstack_cli.EXIT_ERROR
    )
    assert "--on-drift ask" in json.loads(capsys.readouterr().out)["error"]["message"]

    assert (
        modstack_cli.main(
            [
                "disable",
                "ModB",
                "--on-drift",
                "ask",
                "--store",
                str(store_dir),
                "--no-game-check",
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert "Disabled mod 'ModB'" in capsys.readouterr().out

    # Interactive --on-drift ask with EOF -> aborts with MutableDriftError
    with monkeypatch.context() as mp:
        mp.setattr(builtins, "input", lambda _p: (_ for _ in ()).throw(EOFError()))
        assert (
            modstack_cli.main(
                [
                    "disable",
                    "ModA",
                    "--on-drift",
                    "ask",
                    "--store",
                    str(store_dir),
                    "--no-game-check",
                ]
            )
            == modstack_cli.EXIT_ERROR
        )
        assert "MutableDriftError" in capsys.readouterr().err

    # Interactive --on-drift ask with invalid choice then 'save' -> succeeds and creates revision
    answers = iter(["invalid_choice", "s"])
    with monkeypatch.context() as mp:
        mp.setattr(builtins, "input", lambda _p: next(answers))
        assert (
            modstack_cli.main(
                [
                    "disable",
                    "ModA",
                    "--on-drift",
                    "ask",
                    "--store",
                    str(store_dir),
                    "--no-game-check",
                ]
            )
            == modstack_cli.EXIT_SUCCESS
        )
        captured = capsys.readouterr()
        assert "Invalid choice" in captured.err
        assert "Disabled mod 'ModA'" in captured.out

    # Re-enable ModA, test clean verify (text + JSON), dev on/off, sync, reload preview & --update (incl. add-only)
    assert (
        modstack_cli.main(
            ["enable", "ModA", "--store", str(store_dir), "--no-game-check"]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    capsys.readouterr()

    assert (
        modstack_cli.main(["verify", "--store", str(store_dir)])
        == modstack_cli.EXIT_SUCCESS
    )
    assert "Verify clean for all active mods." in capsys.readouterr().out

    assert (
        modstack_cli.main(["verify", "ModA", "--store", str(store_dir), "--json"])
        == modstack_cli.EXIT_SUCCESS
    )
    assert json.loads(capsys.readouterr().out)["clean"] is True

    # dev on (text) and list shows 'dev' flag
    assert (
        modstack_cli.main(
            ["dev", "ModA", "on", "--store", str(store_dir), "--no-game-check"]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert "Developer mode enabled for 'ModA'" in capsys.readouterr().out

    assert (
        modstack_cli.main(["list", "--store", str(store_dir)])
        == modstack_cli.EXIT_SUCCESS
    )
    assert "dev" in capsys.readouterr().out

    # sync (text + JSON)
    (game_dir / "a.ini").write_bytes(b"a v2")
    assert (
        modstack_cli.main(
            [
                "sync",
                "ModA",
                "--direction",
                "from-target",
                "--store",
                str(store_dir),
                "--no-game-check",
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert "Synced 'ModA'" in capsys.readouterr().out

    assert (
        modstack_cli.main(
            ["sync", "ModA", "--store", str(store_dir), "--no-game-check", "--json"]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert json.loads(capsys.readouterr().out)["sync"]["unchanged_count"] == 2

    # Prepare add-only reload source (exercises add_mode fix too!)
    add_only_src = tmp_path / "add_only_src"
    (add_only_src / "game").mkdir(parents=True)
    (add_only_src / "game" / "a.ini").write_bytes(b"a v2")
    (add_only_src / "game" / "mut.ini").write_bytes(b"mut edited")
    (add_only_src / "game" / "added_cli.ini").write_bytes(b"new cli file")

    # plan reload (text)
    assert (
        modstack_cli.main(
            [
                "plan",
                "reload",
                "ModA",
                "--source",
                str(add_only_src),
                "--store",
                str(store_dir),
                "--no-game-check",
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert "Plan (reload) for ModA" in capsys.readouterr().out

    # reload without --update previews and cancels (text + JSON)
    assert (
        modstack_cli.main(
            [
                "reload",
                "ModA",
                "--source",
                str(add_only_src),
                "--store",
                str(store_dir),
                "--no-game-check",
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert "Preview only (cancelled)" in capsys.readouterr().out
    assert not (game_dir / "added_cli.ini").exists()

    assert (
        modstack_cli.main(
            [
                "reload",
                "ModA",
                "--source",
                str(add_only_src),
                "--store",
                str(store_dir),
                "--no-game-check",
                "--json",
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert json.loads(capsys.readouterr().out)["applied"] is False

    # reload --update applies add-only reload (text)
    assert (
        modstack_cli.main(
            [
                "reload",
                "ModA",
                "--update",
                "--source",
                str(add_only_src),
                "--store",
                str(store_dir),
                "--no-game-check",
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert "added=1" in capsys.readouterr().out
    assert (game_dir / "added_cli.ini").read_bytes() == b"new cli file"

    # reload --update with --on-drift discard (--json)
    (game_dir / "a.ini").write_bytes(b"drifted before reload")
    (add_only_src / "game" / "a.ini").write_bytes(b"a v3")
    assert (
        modstack_cli.main(
            [
                "reload",
                "ModA",
                "--update",
                "--source",
                str(add_only_src),
                "--on-drift",
                "discard",
                "--store",
                str(store_dir),
                "--no-game-check",
                "--json",
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    rel_json = json.loads(capsys.readouterr().out)
    assert rel_json["applied"] is True
    assert rel_json["reload"]["updated"] == ["game/a.ini"]

    # revisions validation errors
    assert (
        modstack_cli.main(
            ["revisions", "--prune", "--delete", "x", "--store", str(store_dir)]
        )
        == modstack_cli.EXIT_ERROR
    )
    assert "at most one" in capsys.readouterr().err
    assert (
        modstack_cli.main(
            ["revisions", "--path-key", "game/a.ini", "--store", str(store_dir)]
        )
        == modstack_cli.EXIT_ERROR
    )
    assert "--path-key is only valid" in capsys.readouterr().err
    assert (
        modstack_cli.main(
            ["revisions", "--keep-latest", "1", "--store", str(store_dir)]
        )
        == modstack_cli.EXIT_ERROR
    )
    assert "require --prune" in capsys.readouterr().err

    # revisions list (text + JSON), restore (text + JSON), delete (text + JSON), prune (text + JSON)
    assert (
        modstack_cli.main(["revisions", "ModA", "--store", str(store_dir)])
        == modstack_cli.EXIT_SUCCESS
    )
    assert "game/a.ini" in capsys.readouterr().out

    assert (
        modstack_cli.main(["revisions", "ModA", "--store", str(store_dir), "--json"])
        == modstack_cli.EXIT_SUCCESS
    )
    revs_json = json.loads(capsys.readouterr().out)["revisions"]
    assert len(revs_json) >= 2
    rev_a = next(r for r in revs_json if r["path_key"] == "game/a.ini")

    assert (
        modstack_cli.main(
            [
                "revisions",
                "--restore",
                rev_a["revision_id"],
                "game/a.ini",
                "--store",
                str(store_dir),
                "--no-game-check",
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert "Restored revision" in capsys.readouterr().out

    assert (
        modstack_cli.main(
            [
                "revisions",
                "--restore",
                rev_a["revision_id"],
                "game/a.ini",
                "--store",
                str(store_dir),
                "--no-game-check",
                "--json",
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert json.loads(capsys.readouterr().out)["action"] == "restore"

    assert (
        modstack_cli.main(
            [
                "revisions",
                "--delete",
                rev_a["revision_id"],
                "--path-key",
                "game/a.ini",
                "--store",
                str(store_dir),
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert "Deleted 1 revision row" in capsys.readouterr().out

    assert (
        modstack_cli.main(["revisions", "--store", str(store_dir), "--json"])
        == modstack_cli.EXIT_SUCCESS
    )
    rem_revs = json.loads(capsys.readouterr().out)["revisions"]
    assert (
        modstack_cli.main(
            [
                "revisions",
                "--delete",
                rem_revs[0]["revision_id"],
                "--store",
                str(store_dir),
                "--json",
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert json.loads(capsys.readouterr().out)["action"] == "delete"

    assert (
        modstack_cli.main(
            [
                "revisions",
                "ModA",
                "--prune",
                "--keep-latest",
                "1",
                "--store",
                str(store_dir),
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert "Pruned" in capsys.readouterr().out

    assert (
        modstack_cli.main(
            [
                "revisions",
                "--prune",
                "--keep-latest",
                "0",
                "--store",
                str(store_dir),
                "--json",
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert json.loads(capsys.readouterr().out)["action"] == "prune"

    assert (
        modstack_cli.main(["revisions", "--store", str(store_dir)])
        == modstack_cli.EXIT_SUCCESS
    )
    assert "No revisions recorded." in capsys.readouterr().out

    # dev off (--json) and disable (--json)
    assert (
        modstack_cli.main(
            [
                "dev",
                "ModA",
                "off",
                "--store",
                str(store_dir),
                "--no-game-check",
                "--json",
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert json.loads(capsys.readouterr().out)["mod"]["development_mode"] is False

    assert (
        modstack_cli.main(
            [
                "disable",
                "ModA",
                "--on-drift",
                "discard",
                "--store",
                str(store_dir),
                "--no-game-check",
                "--json",
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert (
        json.loads(capsys.readouterr().out)["mod"]["status"] == ModStatus.DISABLED.value
    )


def test_capture_and_diff_cli_commands(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify capture (--from-dir and installed roots) and diff (snapshot & manifest modes) CLI commands."""
    game_dir = tmp_path / "game"
    store_dir = tmp_path / "store"
    staging = tmp_path / "staging"
    game_dir.mkdir()
    (game_dir / "base.ini").write_bytes(b"v1")
    (game_dir / "user.cfg").write_bytes(b"cfg")

    (staging / "game").mkdir(parents=True)
    (staging / "game" / "staged.ini").write_bytes(b"staged")

    assert (
        modstack_cli.main(
            ["init", "--store", str(store_dir), "--root", f"game={game_dir}"]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    capsys.readouterr()

    # capture flag validation errors
    assert (
        modstack_cli.main(
            [
                "capture",
                "Bad1",
                "--from-dir",
                str(staging),
                "--select",
                "game/base.ini",
                "--store",
                str(store_dir),
            ]
        )
        == modstack_cli.EXIT_ERROR
    )
    assert "--select cannot be used" in capsys.readouterr().err

    assert (
        modstack_cli.main(
            [
                "capture",
                "Bad2",
                "--from-dir",
                str(staging),
                "--allow-active-mods",
                "--store",
                str(store_dir),
            ]
        )
        == modstack_cli.EXIT_ERROR
    )
    assert "--allow-active-mods cannot be used" in capsys.readouterr().err

    assert (
        modstack_cli.main(
            [
                "capture",
                "Bad3",
                "--default-required",
                "null",
                "--store",
                str(store_dir),
            ]
        )
        == modstack_cli.EXIT_ERROR
    )
    assert "--default-required is only valid" in capsys.readouterr().err

    # capture --from-dir (text)
    assert (
        modstack_cli.main(
            [
                "capture",
                "FromDirMod",
                "--from-dir",
                str(staging),
                "--transfer",
                "copy",
                "--default-required",
                "null",
                "--mutable",
                "*.cfg",
                "--store",
                str(store_dir),
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert "Captured mod 'FromDirMod'" in capsys.readouterr().out

    # capture from installed roots (--select, --mutable, --json)
    assert (
        modstack_cli.main(
            [
                "capture",
                "InstalledMod",
                "--select",
                "game/base.ini",
                "--select",
                "game/user.cfg",
                "--mutable",
                "*.cfg",
                "--no-game-check",
                "--store",
                str(store_dir),
                "--json",
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    cap_json = json.loads(capsys.readouterr().out)
    assert cap_json["ok"] is True
    assert cap_json["manifest"]["mod_id"] == "InstalledMod"

    # diff commands: snapshot & manifest modes (text, JSON, --out, error paths)
    h1 = xxh3_64_bytes(b"v1")
    h2 = xxh3_64_bytes(b"v2")
    snap_a_path = tmp_path / "snap_a.json"
    snap_b_path = tmp_path / "snap_b.json"
    ModManifest(
        1,
        "SnapA",
        TransferMode.COPY,
        (),
        (ManifestEntry("game", "a.ini", None, h1),),
    ).save(snap_a_path)
    ModManifest(
        1,
        "SnapB",
        TransferMode.COPY,
        (),
        (ManifestEntry("game", "a.ini", None, h2),),
    ).save(snap_b_path)

    # Validation errors on diff flags
    assert (
        modstack_cli.main(
            [
                "diff",
                str(snap_a_path),
                str(snap_b_path),
                "--mode",
                "snapshot",
                "--baseline",
                str(snap_a_path),
            ]
        )
        == modstack_cli.EXIT_ERROR
    )
    assert "--baseline is only valid" in capsys.readouterr().err

    assert (
        modstack_cli.main(
            [
                "diff",
                str(snap_a_path),
                str(snap_b_path),
                "--mode",
                "manifest",
                "--root",
                "game",
            ]
        )
        == modstack_cli.EXIT_ERROR
    )
    assert "--root is only valid" in capsys.readouterr().err

    out_snap = tmp_path / "delta_snap.json"
    assert (
        modstack_cli.main(
            [
                "diff",
                str(snap_a_path),
                str(snap_b_path),
                "--mode",
                "snapshot",
                "--mod-id",
                "SnapDelta",
                "--root",
                "game",
                "--out",
                str(out_snap),
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert "Snapshot diff 'SnapDelta'" in capsys.readouterr().out
    assert out_snap.is_file()

    assert (
        modstack_cli.main(
            [
                "diff",
                str(snap_a_path),
                str(snap_b_path),
                "--mode",
                "snapshot",
                "--json",
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert json.loads(capsys.readouterr().out)["mode"] == "snapshot"

    out_man = tmp_path / "delta_man.json"
    assert (
        modstack_cli.main(
            [
                "diff",
                str(snap_a_path),
                str(snap_b_path),
                "--mode",
                "manifest",
                "--baseline",
                str(snap_a_path),
                "--mod-id",
                "ManDelta",
                "--out",
                str(out_man),
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert "Manifest diff 'ManDelta'" in capsys.readouterr().out
    assert out_man.is_file()

    assert (
        modstack_cli.main(
            [
                "diff",
                str(snap_a_path),
                str(snap_b_path),
                "--mode",
                "manifest",
                "--json",
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    man_json = json.loads(capsys.readouterr().out)
    assert man_json["mode"] == "manifest"
    assert man_json["required_payloads_from_target"] == ["game/a.ini"]


def test_cli_disable_bigarchive_end_to_end_and_readonly_list_flag(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify end-to-end ModStack CLI enable -> BigArchive read -> disable hardlink unlock and snapshot-only list display."""
    from lotm.big import BigArchive, pack_to_memory

    game_dir = tmp_path / "game"
    store_dir = tmp_path / "store"
    staging = tmp_path / "staging"
    game_dir.mkdir()
    (game_dir / "vanilla.txt").write_bytes(b"v")

    big_payload = pack_to_memory({"data/a.txt": b"from_big"})
    mod_big = _make_staging_mod(
        staging,
        "BigHardlinkMod",
        files={"game/mod.big": (None, big_payload, False)},
        transfer=TransferMode.HARDLINK,
    )

    assert (
        modstack_cli.main(
            [
                "initiate",
                "--store",
                str(store_dir),
                "--game",
                str(game_dir),
                "--no-game-check",
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert (
        modstack_cli.main(["import", str(mod_big), "--store", str(store_dir)])
        == modstack_cli.EXIT_SUCCESS
    )
    assert (
        modstack_cli.main(
            ["enable", "BigHardlinkMod", "--store", str(store_dir), "--no-game-check"]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    capsys.readouterr()

    # list displays 'snapshot-only' flag on Vanilla
    assert (
        modstack_cli.main(["list", "--store", str(store_dir)])
        == modstack_cli.EXIT_SUCCESS
    )
    assert "snapshot-only" in capsys.readouterr().out

    # Open read-only hardlinked .big with BigArchive, exit, then disable immediately via CLI
    with BigArchive(game_dir / "mod.big") as arc:
        assert arc.read_entry("data/a.txt") == b"from_big"

    assert (
        modstack_cli.main(
            ["disable", "BigHardlinkMod", "--store", str(store_dir), "--no-game-check"]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert not (game_dir / "mod.big").exists()
    # Ensure surviving library hardlink is still intact and read-only
    with ModStack.open(store_dir, check_running_game=False) as ms:
        lib_big = ms.store_directory / "library" / "BigHardlinkMod" / "game" / "mod.big"
        assert lib_big.read_bytes() == big_payload
        assert is_readonly(lib_big) is True


def test_cli_review_regressions_readonly_locks_errors_and_prompts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify read-only auto_recover=False, StoreLockError JSON, sqlite/runtime errors, initiate/revisions guards, empty paths, and interactive drift prompts."""
    import sqlite3

    game_dir = tmp_path / "game"
    store_dir = tmp_path / "store"
    staging = tmp_path / "staging"
    game_dir.mkdir()
    (game_dir / "vanilla.txt").write_bytes(b"v")

    # Empty/whitespace --store and LOTM_MODSTACK_STORE rejected
    assert modstack_cli.main(["list", "--store", ""]) == modstack_cli.EXIT_ERROR
    assert "non-empty path" in capsys.readouterr().err

    with monkeypatch.context() as mp:
        mp.chdir(tmp_path)
        mp.setenv("LOTM_MODSTACK_STORE", "   ")
        assert modstack_cli.main(["list"]) == modstack_cli.EXIT_ERROR
        env_err = capsys.readouterr().err
        assert "LOTM_MODSTACK_STORE" in env_err
        assert "non-empty path" in env_err

    # --on-drift ask + --json fails BEFORE ModStack.open (never triggers auto_recover on crashed store)
    crashed_store = tmp_path / "crashed_cli_store"
    assert (
        modstack_cli.main(
            ["init", "--store", str(crashed_store), "--root", f"game={game_dir}"]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    capsys.readouterr()
    with (
        ModStack.open(
            crashed_store, auto_recover=False, check_running_game=False
        ) as ms,
        ms._db.transaction() as conn,
    ):
        conn.execute(
            "INSERT INTO mods (mod_id, status, order_index, origin, has_payload, development_mode) "
            "VALUES ('ModX', 'enabling', 1, 'managed', 1, 0);"
        )
        conn.execute(
            "INSERT INTO transaction_intent "
            "(id, mod_id, transaction_action, wave, normalized_key, depth, root_id, "
            "relative_path, operation_type, primitive, source_path, destination_path, "
            "surviving_link_path, temp_path, file_hash, is_mutable, set_readonly, restore_readonly) "
            "VALUES (1, 'ModX', 'enable', 'place', 'GAME/X.INI', 1, 'game', 'x.ini', "
            "'deploy', 'copy', ?, ?, NULL, NULL, ?, 0, 0, 0);",
            (
                str(crashed_store / "library" / "ModX" / "game" / "x.ini"),
                str(game_dir / "missing_x.ini"),
                xxh3_64_bytes(b"x"),
            ),
        )
    for bad_argv in (
        [
            "disable",
            "ModX",
            "--store",
            str(crashed_store),
            "--on-drift",
            "ask",
            "--json",
        ],
        [
            "reload",
            "ModX",
            "--store",
            str(crashed_store),
            "--update",
            "--on-drift",
            "ask",
            "--json",
        ],
    ):
        assert modstack_cli.main(bad_argv) == modstack_cli.EXIT_ERROR
        assert (
            "Cannot use --on-drift ask together with --json"
            in json.loads(capsys.readouterr().out)["error"]["message"]
        )
    with ModStack.open(
        crashed_store, auto_recover=False, check_running_game=False
    ) as ms:
        assert ms._db.get_pending_intent() is not None

    # capture mutually exclusive flags fail BEFORE loading missing --baseline
    missing_baseline = tmp_path / "does_not_exist_baseline.json"
    assert (
        modstack_cli.main(
            [
                "capture",
                "BadCap",
                "--store",
                str(crashed_store),
                "--from-dir",
                str(game_dir),
                "--select",
                "game/vanilla.txt",
                "--baseline",
                str(missing_baseline),
            ]
        )
        == modstack_cli.EXIT_ERROR
    )
    assert "--select cannot be used with --from-dir" in capsys.readouterr().err
    assert (
        modstack_cli.main(
            [
                "capture",
                "BadCap",
                "--store",
                str(crashed_store),
                "--default-required",
                "null",
                "--baseline",
                str(missing_baseline),
            ]
        )
        == modstack_cli.EXIT_ERROR
    )
    assert "--default-required is only valid with --from-dir" in capsys.readouterr().err

    # Direct _resolve_cli_drift guard check keeps helper coverage complete
    with pytest.raises(
        ValueError, match="Cannot use --on-drift ask together with --json"
    ):
        modstack_cli._resolve_cli_drift(
            "ask",
            use_json=True,
            plan_fn=lambda: (_ for _ in ()).throw(AssertionError("should not plan")),
        )

    # initiate rejects invalid --mod-id without leaving an orphaned store directory
    orphan_store = tmp_path / "orphan_store"
    assert (
        modstack_cli.main(
            [
                "initiate",
                "--store",
                str(orphan_store),
                "--game",
                str(game_dir),
                "--mod-id",
                "CON",
                "--no-game-check",
            ]
        )
        == modstack_cli.EXIT_ERROR
    )
    capsys.readouterr()
    assert not orphan_store.exists()

    # initiate creates store, then re-running with same canonical game root + --allow-active-mods succeeds
    assert (
        modstack_cli.main(
            [
                "initiate",
                "--store",
                str(store_dir),
                "--game",
                str(game_dir),
                "--no-game-check",
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    capsys.readouterr()
    assert (
        modstack_cli.main(
            [
                "initiate",
                "--store",
                str(store_dir),
                "--game",
                str(game_dir),
                "--mod-id",
                "Vanilla2",
                "--allow-active-mods",
                "--no-game-check",
            ]
        )
        == modstack_cli.EXIT_ERROR
    )
    # Reaches initiate_game() overlap guard rather than spurious set_root() DependencyLockError
    assert "already tracked by active mod" in capsys.readouterr().err

    # Import & enable a mod so we can test lock, drift, and recovery paths
    mod_a = _make_staging_mod(
        staging,
        "ModA",
        files={
            "game/a.ini": (None, b"a1", False),
            "game/mut.ini": (None, b"m1", True),
        },
        transfer=TransferMode.COPY,
    )
    mod_b = _make_staging_mod(
        staging,
        "ModB",
        files={"game/a.ini": (xxh3_64_bytes(b"a1"), b"a2", False)},
        transfer=TransferMode.COPY,
    )
    assert (
        modstack_cli.main(["import", str(mod_a), "--store", str(store_dir)])
        == modstack_cli.EXIT_SUCCESS
    )
    assert (
        modstack_cli.main(["import", str(mod_b), "--store", str(store_dir)])
        == modstack_cli.EXIT_SUCCESS
    )
    assert (
        modstack_cli.main(
            ["enable", "ModA", "--store", str(store_dir), "--no-game-check"]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert (
        modstack_cli.main(
            ["enable", "ModB", "--store", str(store_dir), "--no-game-check"]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    capsys.readouterr()

    # --on-drift ask skips prompting immediately when blocked by blocking_mods (ModB locks ModA)
    prompt_called = False

    def _fail_prompt(_p: str) -> str:
        nonlocal prompt_called
        prompt_called = True
        return "d"

    with monkeypatch.context() as mp:
        mp.setattr(builtins, "input", _fail_prompt)
        assert (
            modstack_cli.main(
                [
                    "disable",
                    "ModA",
                    "--on-drift",
                    "ask",
                    "--store",
                    str(store_dir),
                    "--no-game-check",
                ]
            )
            == modstack_cli.EXIT_ERROR
        )
    assert prompt_called is False
    assert "DependencyLockError" in capsys.readouterr().err

    # --on-drift ask rejects 'save' on immutable drift and exits immediately on 'abort'
    assert (
        modstack_cli.main(
            ["disable", "ModB", "--store", str(store_dir), "--no-game-check"]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    set_readonly(game_dir / "a.ini", False)
    (game_dir / "a.ini").write_bytes(b"immut_tampered")
    (game_dir / "mut.ini").write_bytes(b"mut_tampered")
    answers = iter(["s", "a", "d"])
    asked_count = 0

    def _scripted_input(_p: str) -> str:
        nonlocal asked_count
        asked_count += 1
        return next(answers)

    with monkeypatch.context() as mp:
        mp.setattr(builtins, "input", _scripted_input)
        assert (
            modstack_cli.main(
                [
                    "disable",
                    "ModA",
                    "--on-drift",
                    "ask",
                    "--store",
                    str(store_dir),
                    "--no-game-check",
                ]
            )
            == modstack_cli.EXIT_ERROR
        )
    # 1st answer 's' rejected on immutable file, 2nd answer 'a' stops loop immediately (3rd answer unused)
    assert asked_count == 2
    assert "quarantine, discard, or abort" in capsys.readouterr().err

    # revisions rejects positional MOD_ID combined with --restore or --delete
    assert (
        modstack_cli.main(
            ["revisions", "ModA", "--delete", "rev1", "--store", str(store_dir)]
        )
        == modstack_cli.EXIT_ERROR
    )
    assert "cannot be combined" in capsys.readouterr().err
    assert (
        modstack_cli.main(
            [
                "revisions",
                "ModA",
                "--restore",
                "rev1",
                "game/a.ini",
                "--store",
                str(store_dir),
            ]
        )
        == modstack_cli.EXIT_ERROR
    )
    assert "cannot be combined" in capsys.readouterr().err

    # Live StoreLock: mutating enable --json returns StoreLockError JSON; read-only list/verify/scan/revisions succeed
    with StoreLock(store_dir):
        assert (
            modstack_cli.main(
                [
                    "enable",
                    "ModB",
                    "--store",
                    str(store_dir),
                    "--no-game-check",
                    "--json",
                ]
            )
            == modstack_cli.EXIT_ERROR
        )
        lock_err = json.loads(capsys.readouterr().out)
        assert lock_err["ok"] is False
        assert lock_err["error"]["type"] == "StoreLockError"

        assert (
            modstack_cli.main(["list", "--store", str(store_dir), "--json"])
            == modstack_cli.EXIT_SUCCESS
        )
        assert (
            modstack_cli.main(["verify", "--store", str(store_dir), "--json"])
            == modstack_cli.EXIT_ERROR
        )
        assert (
            modstack_cli.main(
                ["scan", "--dry-run", "--store", str(store_dir), "--json"]
            )
            == modstack_cli.EXIT_SUCCESS
        )
        assert (
            modstack_cli.main(["revisions", "--store", str(store_dir), "--json"])
            == modstack_cli.EXIT_SUCCESS
        )
        capsys.readouterr()

    # Crashed store: read-only commands do NOT auto-recover; recover restores and prints path_key
    with (
        ModStack.open(store_dir, auto_recover=False, check_running_game=False) as ms,
        ms._db.transaction() as conn,
    ):
        conn.execute(
            "INSERT INTO transaction_intent "
            "(id, mod_id, transaction_action, wave, normalized_key, depth, root_id, "
            "relative_path, operation_type, primitive, source_path, destination_path, "
            "surviving_link_path, temp_path, file_hash, is_mutable, set_readonly, restore_readonly) "
            "VALUES (1, 'ModA', 'enable', 'place', 'GAME/A.INI', 1, 'game', 'a.ini', "
            "'deploy', 'copy', ?, ?, NULL, NULL, ?, 0, 0, 0);",
            (
                str(store_dir / "library" / "ModA" / "game" / "a.ini"),
                str(game_dir / "missing_intent.ini"),
                xxh3_64_bytes(b"a1"),
            ),
        )

    assert (
        modstack_cli.main(["list", "--store", str(store_dir)])
        == modstack_cli.EXIT_SUCCESS
    )
    capsys.readouterr()
    assert (
        modstack_cli.main(["plan", "enable", "ModB", "--store", str(store_dir)])
        == modstack_cli.EXIT_ERROR
    )
    assert "RecoveryRequiredError" in capsys.readouterr().err
    assert (
        modstack_cli.main(
            ["reload", "ModA", "--store", str(store_dir), "--no-game-check"]
        )
        == modstack_cli.EXIT_ERROR
    )
    assert "RecoveryRequiredError" in capsys.readouterr().err
    assert (
        modstack_cli.main(["recover", "--store", str(store_dir)])
        == modstack_cli.EXIT_SUCCESS
    )
    rec_out = capsys.readouterr().out
    assert "had_pending=True" in rec_out
    assert "path=game/a.ini" in rec_out

    # _run_command catches sqlite3.OperationalError cleanly in both --json and text modes
    with monkeypatch.context() as mp:
        mp.setattr(
            ModStack,
            "list_mods",
            lambda _self: (_ for _ in ()).throw(
                sqlite3.OperationalError("database is locked")
            ),
        )
        assert (
            modstack_cli.main(["list", "--store", str(store_dir), "--json"])
            == modstack_cli.EXIT_ERROR
        )
        sq_err = json.loads(capsys.readouterr().out)
        assert sq_err["ok"] is False
        assert sq_err["error"]["type"] == "OperationalError"
        assert (
            modstack_cli.main(["list", "--store", str(store_dir)])
            == modstack_cli.EXIT_ERROR
        )
        assert "OperationalError" in capsys.readouterr().err

    # --root preserves leading space in non-empty directory name (only root_id is stripped)
    assert modstack_cli._parse_root_assignments(["game = C:/Games/BFME2"]) == {
        "game": Path(" C:/Games/BFME2")
    }

    # capture with --baseline, --requires, --move, --allow-active-mods
    base_manifest_file = tmp_path / "base_cap.json"
    ModManifest(
        1,
        "Vanilla",
        TransferMode.COPY,
        (),
        (ManifestEntry("game", "vanilla.txt", None, xxh3_64_bytes(b"v")),),
    ).save(base_manifest_file)
    cap_new = game_dir / "cap_move.txt"
    cap_new.write_bytes(b"captured")
    assert (
        modstack_cli.main(
            [
                "capture",
                "CapCli",
                "--store",
                str(store_dir),
                "--baseline",
                str(base_manifest_file),
                "--requires",
                "Vanilla",
                "--select",
                "game/cap_move.txt",
                "--move",
                "--allow-active-mods",
                "--no-game-check",
                "--json",
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    cap_out = json.loads(capsys.readouterr().out)
    assert cap_out["ok"] is True
    assert not cap_new.exists()

    # revisions --prune --older-than works cleanly
    assert (
        modstack_cli.main(
            [
                "revisions",
                "--prune",
                "--older-than",
                "2099-01-01T00:00:00+00:00",
                "--store",
                str(store_dir),
                "--json",
            ]
        )
        == modstack_cli.EXIT_SUCCESS
    )
    assert json.loads(capsys.readouterr().out)["action"] == "prune"
