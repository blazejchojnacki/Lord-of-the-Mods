"""
@file tests/python/modstack/test_models_and_paths.py
@brief Unit tests for lotm.modstack exceptions, NTFS path utilities, and Template-1 manifest models.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import codecs
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from lotm.modstack import (
    MANIFEST_TEMPLATE_VERSION,
    SUPPORTED_MANIFEST_TEMPLATES,
    CrossVolumePolicy,
    DependencyLockError,
    DevelopmentModeError,
    DriftError,
    DriftRecord,
    DriftResolution,
    FileLockError,
    FileOperationType,
    LibraryRevision,
    LibraryScanResult,
    ManifestDiffResult,
    ManifestEntry,
    ManifestValidationError,
    ModManifest,
    ModOrigin,
    ModRecord,
    ModStackCancelledError,
    ModStackError,
    ModStatus,
    MutableDriftError,
    PlannedAction,
    ProgressEvent,
    ProjectedFile,
    RecoveryReport,
    RecoveryRequiredError,
    ReloadSummary,
    RequirementError,
    StoreLockError,
    SyncDirection,
    SyncSummary,
    TransactionPlan,
    TransferMode,
    TransferPolicyError,
    UnsupportedTemplateError,
)
from lotm.modstack.paths import (
    canonicalize_directory,
    is_hex_digest,
    is_path_within,
    normalize_path_key,
    ntfs_casefold,
    paths_overlap,
    split_and_validate_path_key,
    strip_extended_prefix,
    to_display_path,
    to_extended_path,
    validate_mod_id,
    validate_root_id,
    validate_roots_no_overlap,
)

_HASH_A = "0123456789abcdef"
_HASH_B = "fedcba9876543210"


def _create_junction(link_path: Path, target_dir: Path) -> None:
    """Create an NTFS directory junction without requiring administrator privileges."""
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link_path), str(target_dir)],
        check=True,
        capture_output=True,
        text=True,
    )


def test_exception_hierarchy_and_attributes() -> None:
    """Verify all ModStackError subclasses, bases, default messages, and metadata attributes."""
    assert issubclass(ModStackError, RuntimeError)
    assert issubclass(UnsupportedTemplateError, (ModStackError, ValueError))
    assert issubclass(ManifestValidationError, (ModStackError, ValueError))
    assert issubclass(MutableDriftError, DriftError)

    ut_default = UnsupportedTemplateError(2)
    assert ut_default.template == 2
    assert ut_default.supported_templates == (1,)
    assert "2" in str(ut_default)
    ut_custom = UnsupportedTemplateError(99, (1, 2), message="custom template error")
    assert str(ut_custom) == "custom template error"

    mve = ManifestValidationError("bad manifest", mod_id="ModA", path_key="game/a.ini")
    assert mve.mod_id == "ModA"
    assert mve.path_key == "game/a.ini"

    sle_none = StoreLockError("locked")
    assert sle_none.lock_holder is None
    holder = {"pid": 42, "process_name": "python.exe"}
    sle_holder = StoreLockError("locked", lock_holder=holder)
    assert sle_holder.lock_holder == holder
    assert sle_holder.lock_holder is not holder

    rre = RecoveryRequiredError("recover", mod_id="ModA", path_key="game/a.ini")
    assert rre.mod_id == "ModA"
    assert rre.path_key == "game/a.ini"

    dle = DependencyLockError(
        "blocked",
        mod_id="Base",
        blocking_mods=("Upper",),
        blocking_paths=("game/a.ini",),
    )
    assert dle.mod_id == "Base"
    assert dle.blocking_mods == ("Upper",)
    assert dle.blocking_paths == ("game/a.ini",)

    dme = DevelopmentModeError(
        "dev mode active", mod_id="ModB", active_development_mod_id="ModA"
    )
    assert dme.mod_id == "ModB"
    assert dme.active_development_mod_id == "ModA"

    req_err = RequirementError(
        "req failed",
        mod_id="ModA",
        root_id="game",
        relative_path="ini.big",
        required_hash=_HASH_A,
        actual_hash=_HASH_B,
        blocking_mod_id="ModReq",
    )
    assert req_err.required_hash == _HASH_A
    assert req_err.actual_hash == _HASH_B
    assert req_err.blocking_mod_id == "ModReq"

    drift = DriftRecord(
        root_id="game",
        relative_path="data/a.ini",
        expected_hash=_HASH_A,
        actual_hash=_HASH_B,
        owner_mod_id="ModA",
        is_mutable=True,
    )
    mde_default = MutableDriftError((drift,))
    assert mde_default.records == (drift,)
    assert mde_default.root_id == "game"
    assert mde_default.owner_mod_id == "ModA"
    assert "game/data/a.ini" in str(mde_default)

    mde_empty = MutableDriftError((), message="explicit empty drift")
    assert mde_empty.records == ()
    assert mde_empty.root_id is None
    assert str(mde_empty) == "explicit empty drift"

    tpe = TransferPolicyError(
        "cross volume",
        root_id="game",
        relative_path="a.big",
        requested_mode="hardlink",
    )
    assert tpe.requested_mode == "hardlink"

    fle_default = FileLockError("C:/game/ini.big", 32)
    assert fle_default.filesystem_path == Path("C:/game/ini.big")
    assert fle_default.windows_error_code == 32
    assert "32" in str(fle_default)
    fle_custom = FileLockError(Path("a.big"), 33, message="byte-range lock")
    assert str(fle_custom) == "byte-range lock"

    assert issubclass(ModStackCancelledError, ModStackError)


def test_ntfs_casefold_and_path_helpers(tmp_path: Path) -> None:
    """Verify 1:1 BMP NTFS case folding, extended-length path handling, and overlap detection."""
    assert ntfs_casefold("") == ""
    assert ntfs_casefold("Data/INI/Weapon.ini") == "DATA/INI/WEAPON.INI"

    # Sharp-s (ß), dotted-I (İ), ligature (ﬁ), and non-BMP surrogate pairs stay 1:1 / safe
    sharp_s = ntfs_casefold("Straße")
    assert len(sharp_s) == len("Straße")
    assert sharp_s != "STRASSE"
    ligature = ntfs_casefold("ﬁle")
    assert len(ligature) == len("ﬁle")
    assert ligature != "FILE"
    dotted_i = ntfs_casefold("\u0130")
    assert len(dotted_i) == 1
    assert ntfs_casefold("mod_😀.big") == "MOD_😀.BIG"

    # NFD and NFC compose to identical NTFS keys
    assert ntfs_casefold("Cafe\u0301") == ntfs_casefold("Caf\u00e9")
    assert normalize_path_key(r"game\Data\Hero.ini") == "GAME/DATA/HERO.INI"

    # Extended-length path normalization & prefix stripping
    with pytest.raises(ValueError, match="empty"):
        to_extended_path("")
    with pytest.raises(ValueError, match="NUL"):
        to_extended_path("bad\x00path")

    assert to_extended_path(r"\\?\C:\game\a.big") == r"\\?\C:\game\a.big"
    assert to_extended_path(r"\\.\PhysicalDrive0") == r"\\.\PhysicalDrive0"
    assert to_extended_path("//?/C:/Games/BFME2") == r"\\?\C:\Games\BFME2"
    assert to_extended_path("//./pipe/sample") == r"\\.\pipe\sample"
    assert (
        to_extended_path(r"\\server\share\dir\file.big")
        == r"\\?\UNC\server\share\dir\file.big"
    )
    assert strip_extended_prefix(r"\\?\UNC\server\share\a") == r"\\server\share\a"
    assert strip_extended_prefix(r"\\?\C:\a\b") == r"C:\a\b"
    assert strip_extended_prefix(r"C:\a\b") == r"C:\a\b"

    short_display = to_display_path(tmp_path / "short.txt")
    assert not str(short_display).startswith("\\\\?\\")

    # Win32 MAX_PATH = 260 includes NUL terminator, so 259 is standard and 260 uses \\?\
    path_259 = "C:\\" + ("x" * 256)
    path_260 = "C:\\" + ("x" * 257)
    assert len(path_259) == 259
    assert len(path_260) == 260
    assert not str(to_display_path(path_259)).startswith("\\\\?\\")
    assert str(to_display_path(path_260)).startswith("\\\\?\\")

    long_path = tmp_path / ("a" * 80) / ("b" * 80) / ("c" * 80) / ("d" * 80) / "x.bin"
    assert len(str(long_path)) > 260
    ext_long = to_extended_path(long_path)
    assert ext_long.startswith("\\\\?\\")
    long_display = to_display_path(long_path)
    assert str(long_display).startswith("\\\\?\\")

    # Separator-boundary containment including drive roots
    assert is_path_within(r"C:\Game\data\a.ini", r"C:\Game") is True
    assert is_path_within(r"C:\Game", r"C:\Game") is True
    assert is_path_within(r"C:\Game2\data\a.ini", r"C:\Game") is False
    assert is_path_within(r"C:\Game", r"C:\\") is True
    assert is_path_within(r"C:\\", r"C:\\") is True
    assert paths_overlap(r"C:\Game", r"C:\Game\Sub") is True
    assert paths_overlap(r"C:\Game\Sub", r"C:\Game") is True
    assert paths_overlap(r"C:\GameA", r"C:\GameB") is False


def test_canonicalize_directory_and_root_overlap_validation(tmp_path: Path) -> None:
    """Verify GetFinalPathNameByHandleW canonicalization, junction alias rejection, and store-in-root policy."""
    game_dir = tmp_path / "game"
    maps_dir = tmp_path / "maps"
    game_dir.mkdir()
    maps_dir.mkdir()

    assert canonicalize_directory(game_dir) == game_dir.resolve()

    sample_file = tmp_path / "not_a_dir.txt"
    sample_file.write_bytes(b"x")
    with pytest.raises(NotADirectoryError):
        canonicalize_directory(sample_file)
    with pytest.raises(OSError):
        canonicalize_directory(tmp_path / "missing_dir")

    # Long directory path > MAX_PATH exercises GetFinalPathNameByHandleW buffer growth & store check
    deep_dir = tmp_path / ("d" * 70) / ("e" * 70) / ("f" * 70) / ("g" * 70)
    ext_deep = Path(f"\\\\?\\{deep_dir.resolve()}")
    ext_deep.mkdir(parents=True)
    try:
        canon_deep = canonicalize_directory(deep_dir)
        assert str(canon_deep).startswith("\\\\?\\")
        with pytest.raises(ValueError, match="store directory"):
            validate_roots_no_overlap({"deep": deep_dir}, store_directory=deep_dir)
    finally:
        for cur in (
            ext_deep,
            ext_deep.parent,
            ext_deep.parent.parent,
            ext_deep.parent.parent.parent,
        ):
            if cur.exists():
                cur.rmdir()

    with pytest.raises(ValueError, match="At least one root"):
        validate_roots_no_overlap({})

    # Store directory inside a target root is allowed (existing or not yet created)
    store_inside = game_dir / ".lotm-modstack"
    resolved_pending = validate_roots_no_overlap(
        {"game": game_dir, "maps": maps_dir}, store_directory=store_inside
    )
    assert resolved_pending["game"] == game_dir.resolve()

    store_inside.mkdir()
    resolved_existing = validate_roots_no_overlap(
        {"game": game_dir, "maps": maps_dir}, store_directory=store_inside
    )
    assert resolved_existing["maps"] == maps_dir.resolve()

    # Root equal to or inside store directory is forbidden
    with pytest.raises(ValueError, match="store directory"):
        validate_roots_no_overlap({"game": store_inside}, store_directory=store_inside)
    nested_in_store = store_inside / "sub"
    nested_in_store.mkdir()
    with pytest.raises(ValueError, match="store directory"):
        validate_roots_no_overlap(
            {"game": nested_in_store}, store_directory=store_inside
        )

    # Ancestor/descendant root overlap is forbidden
    sub_game = game_dir / "data"
    sub_game.mkdir()
    with pytest.raises(ValueError, match="overlaps"):
        validate_roots_no_overlap({"game": game_dir, "sub": sub_game})

    # Junction-aliased root canonicalizes to the same directory and is rejected
    alias_link = tmp_path / "game_alias"
    _create_junction(alias_link, game_dir)
    try:
        assert canonicalize_directory(alias_link) == game_dir.resolve()
        with pytest.raises(ValueError, match="overlaps"):
            validate_roots_no_overlap({"game": game_dir, "alias": alias_link})
    finally:
        alias_link.rmdir()


def test_mod_id_root_id_and_path_key_validation() -> None:
    """Verify strict Template-1 mod_id, root_id, hex digest, and path key validation."""
    assert validate_mod_id("Edain_4.5-rc1") == "Edain_4.5-rc1"
    assert validate_mod_id("A") == "A"
    bad_mod_ids: list[Any] = [
        123,
        "",
        ".hidden",
        "trailing.",
        "has space",
        "CON",
        "con.big",
        "NUL.1",
        "ModA\n",
        "a" * 129,
    ]
    for bad in bad_mod_ids:
        with pytest.raises(ManifestValidationError):
            validate_mod_id(bad)

    assert validate_root_id("game") == "game"
    assert validate_root_id("user_data-1") == "user_data-1"
    bad_root_ids: list[Any] = [
        123,
        "",
        "Game",
        "1game",
        "game\n",
        "library\n",
        "library",
        "archive",
        "revisions",
        "state",
    ]
    for bad in bad_root_ids:
        with pytest.raises(ManifestValidationError):
            validate_root_id(bad)

    assert is_hex_digest(_HASH_A) is True
    assert is_hex_digest(_HASH_A.upper()) is False
    assert is_hex_digest(f"{_HASH_A}\n") is False
    assert is_hex_digest("0123") is False
    assert is_hex_digest(123456) is False

    assert split_and_validate_path_key("game/data/ini/weapon.ini") == (
        "game",
        "data/ini/weapon.ini",
    )
    bad_keys: list[Any] = [
        123,
        "",
        "game\n/a.ini",
        "game/a\x00b.ini",
        r"game\a.ini",
        "/game/a.ini",
        "game/a.ini/",
        "game",
        "library/a.ini",
        "game/C:evil.ini",
        "game/a//b.ini",
        "game/../escape.ini",
        "game/CON.big",
        "game/trailing.",
        "game/ads:stream.ini",
    ]
    for bad_key in bad_keys:
        with pytest.raises(ManifestValidationError):
            split_and_validate_path_key(bad_key)


def test_template1_manifest_matrix_and_serialization(tmp_path: Path) -> None:
    """Verify full Template-1 operation matrix, strict JSON parsing, roundtrip save/load, and models."""
    assert MANIFEST_TEMPLATE_VERSION == 1
    assert SUPPORTED_MANIFEST_TEMPLATES == (1,)

    # Valid DEPLOY, REMOVE, REQUIRE combinations + mutable DEPLOY
    entries = (
        ManifestEntry("game", "new.big", None, _HASH_A, mutable=False),
        ManifestEntry("game", "patch.big", _HASH_A, _HASH_B, mutable=True),
        ManifestEntry("game", "opt.ini", "?", _HASH_A, mutable=False),
        ManifestEntry("game", "any.ini", "*", _HASH_B, mutable=False),
        ManifestEntry("game", "old.big", _HASH_A, None, mutable=False),
        ManifestEntry("game", "old_any.big", "*", None, mutable=False),
        ManifestEntry("game", "req_exact.big", _HASH_A, "=", mutable=False),
        ManifestEntry("game", "req_any.big", "*", "=", mutable=False),
        ManifestEntry("game", "req_absent.big", None, "=", mutable=False),
    )
    assert entries[0].operation_type == FileOperationType.DEPLOY
    assert entries[0].to_dict() == {"required": None, "expected": _HASH_A}
    assert entries[1].to_dict() == {
        "required": _HASH_A,
        "expected": _HASH_B,
        "mutable": True,
    }
    assert entries[4].operation_type == FileOperationType.REMOVE
    assert entries[6].operation_type == FileOperationType.REQUIRE

    manifest = ModManifest(
        template=1,
        mod_id="TestMod",
        transfer=TransferMode.HARDLINK,
        requires_mods=("BaseGame",),
        entries=entries,
    )
    manifest_path = tmp_path / "library" / "TestMod" / "manifest.json"
    saved = manifest.save(manifest_path)
    assert saved == manifest_path
    assert not manifest_path.read_bytes().startswith(codecs.BOM_UTF8)
    loaded = ModManifest.load(manifest_path)
    assert loaded == manifest

    # Zero-file meta-mod with non-empty requires_mods is allowed
    meta_mod = ModManifest.from_dict(
        {
            "template": 1,
            "mod_id": "MetaPack",
            "requires_mods": ["BaseGame", "Addon"],
            "files": {},
        }
    )
    assert meta_mod.transfer == TransferMode.HARDLINK
    assert meta_mod.entries == ()

    # Invalid operation matrix combinations
    with pytest.raises(ManifestValidationError, match="mutable"):
        ManifestEntry("game", "a.ini", None, _HASH_A, mutable=1)  # type: ignore[arg-type]
    with pytest.raises(ManifestValidationError, match="required"):
        ManifestEntry("game", "a.ini", "NOTHEX", _HASH_A)
    with pytest.raises(ManifestValidationError, match="REQUIRE"):
        ManifestEntry("game", "a.ini", "?", "=")
    with pytest.raises(ManifestValidationError, match="mutable"):
        ManifestEntry("game", "a.ini", "*", "=", mutable=True)
    with pytest.raises(ManifestValidationError, match="REMOVE"):
        ManifestEntry("game", "a.ini", None, None)
    with pytest.raises(ManifestValidationError, match="REMOVE"):
        ManifestEntry("game", "a.ini", "?", None)
    with pytest.raises(ManifestValidationError, match="mutable"):
        ManifestEntry("game", "a.ini", "*", None, mutable=True)
    with pytest.raises(ManifestValidationError, match="expected"):
        ManifestEntry("game", "a.ini", None, "NOTHEX")

    # Explicit mutable: false on REMOVE/REQUIRE is still forbidden in JSON
    with pytest.raises(ManifestValidationError, match="forbidden"):
        ModManifest.from_dict(
            {
                "template": 1,
                "mod_id": "BadMutable",
                "files": {
                    "game/a.ini": {
                        "required": "*",
                        "expected": None,
                        "mutable": False,
                    }
                },
            }
        )

    # Direct dataclass validation branches
    with pytest.raises(ManifestValidationError, match="relative_path"):
        ManifestEntry("game", 123, None, _HASH_A)  # type: ignore[arg-type]
    with pytest.raises(ManifestValidationError, match="integer"):
        ModManifest(True, "ModA", TransferMode.COPY, ("Base",), ())
    with pytest.raises(UnsupportedTemplateError):
        ModManifest(2, "ModA", TransferMode.COPY, ("Base",), ())
    with pytest.raises(ManifestValidationError, match="transfer"):
        ModManifest(1, "ModA", "copy", ("Base",), ())  # type: ignore[arg-type]
    with pytest.raises(ManifestValidationError, match="require itself"):
        ModManifest(1, "ModA", TransferMode.COPY, ("moda",), ())
    with pytest.raises(ManifestValidationError, match="Duplicate dependency"):
        ModManifest(1, "ModA", TransferMode.COPY, ("Base", "base"), ())
    with pytest.raises(ManifestValidationError, match="at least one"):
        ModManifest(1, "ModA", TransferMode.COPY, (), ())
    with pytest.raises(ManifestValidationError, match="duplicate path key"):
        ModManifest(
            1,
            "ModA",
            TransferMode.COPY,
            (),
            (
                ManifestEntry("game", "Foo.ini", None, _HASH_A),
                ManifestEntry("game", "foo.ini", None, _HASH_B),
            ),
        )

    # Strict from_dict negative cases
    bad_dicts: list[tuple[Any, type[Exception]]] = [
        ("not-a-dict", ManifestValidationError),
        ({}, ManifestValidationError),
        ({"template": True}, ManifestValidationError),
        ({"template": 99}, UnsupportedTemplateError),
        ({"template": 1, "extra": 1}, ManifestValidationError),
        ({"template": 1}, ManifestValidationError),
        ({"template": 1, "mod_id": "A", "transfer": 1}, ManifestValidationError),
        (
            {"template": 1, "mod_id": "A", "transfer": "symlink"},
            ManifestValidationError,
        ),
        ({"template": 1, "mod_id": "A", "requires_mods": "B"}, ManifestValidationError),
        ({"template": 1, "mod_id": "A", "files": []}, ManifestValidationError),
        (
            {"template": 1, "mod_id": "A", "files": {123: {}}},
            ManifestValidationError,
        ),
        (
            {"template": 1, "mod_id": "A", "files": {"game/a.ini": "bad"}},
            ManifestValidationError,
        ),
        (
            {
                "template": 1,
                "mod_id": "A",
                "files": {
                    "game/a.ini": {
                        "required": None,
                        "expected": _HASH_A,
                        "extra": 1,
                    }
                },
            },
            ManifestValidationError,
        ),
        (
            {
                "template": 1,
                "mod_id": "A",
                "files": {"game/a.ini": {"required": None}},
            },
            ManifestValidationError,
        ),
    ]
    for payload, exc_cls in bad_dicts:
        with pytest.raises(exc_cls):
            ModManifest.from_dict(payload)

    # File-level load errors: BOM, invalid UTF-8, bad JSON, duplicate JSON keys
    bom_path = tmp_path / "bom.json"
    bom_path.write_bytes(codecs.BOM_UTF8 + json.dumps(manifest.to_dict()).encode())
    with pytest.raises(ManifestValidationError, match="without BOM"):
        ModManifest.load(bom_path)

    bad_utf8 = tmp_path / "bad_utf8.json"
    bad_utf8.write_bytes(b"\xff\xfe")
    with pytest.raises(ManifestValidationError, match="UTF-8"):
        ModManifest.load(bad_utf8)

    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not json", encoding="utf-8")
    with pytest.raises(ManifestValidationError, match="Invalid JSON"):
        ModManifest.load(bad_json)

    dup_json = tmp_path / "dup.json"
    dup_json.write_text(
        '{"template": 1, "mod_id": "A", "mod_id": "B", "files": {}}',
        encoding="utf-8",
    )
    with pytest.raises(ManifestValidationError, match="Duplicate JSON key"):
        ModManifest.load(dup_json)

    # Extended-length (>MAX_PATH) manifest save() and load()
    deep_dir = tmp_path / ("m" * 70) / ("n" * 70) / ("o" * 70) / ("p" * 70)
    ext_deep = Path(f"\\\\?\\{deep_dir.resolve()}")
    deep_manifest = deep_dir / "manifest.json"
    assert len(str(deep_manifest)) > 260
    try:
        saved = manifest.save(deep_manifest)
        assert str(saved).startswith("\\\\?\\")
        assert ModManifest.load(deep_manifest) == manifest
    finally:
        Path(f"\\\\?\\{deep_manifest.resolve()}").unlink(missing_ok=True)
        for cur in (
            ext_deep,
            ext_deep.parent,
            ext_deep.parent.parent,
            ext_deep.parent.parent.parent,
        ):
            if cur.exists():
                cur.rmdir()


def test_enums_and_frozen_dataclasses() -> None:
    """Verify all StrEnums and frozen slotted dataclasses instantiate cleanly."""
    assert CrossVolumePolicy.ERROR.value == "error"
    assert ModStatus.DISABLING_ROLLBACK.value == "disabling_rollback"
    assert ModOrigin.DISCOVERED.value == "discovered"
    assert DriftResolution.QUARANTINE.value == "quarantine"
    assert SyncDirection.FROM_LIBRARY.value == "from_library"

    action = PlannedAction(
        operation_type=FileOperationType.DEPLOY,
        root_id="game",
        relative_path="a.ini",
        transfer_mode=TransferMode.HARDLINK,
        required_hash=None,
        expected_hash=_HASH_A,
        is_mutable=False,
        archive_needed=False,
    )
    proj = ProjectedFile("game", "a.ini", Path("C:/game/a.ini"), "ModA", _HASH_A)
    drift = DriftRecord("game", "a.ini", _HASH_A, _HASH_B, "ModA", False)
    plan = TransactionPlan(
        action="enable",
        mod_id="ModA",
        actions=(action,),
        requirements=(),
        projected_files=(proj,),
        blocking_mods=(),
        drift_records=(drift,),
        warnings=(),
    )
    rec = ModRecord(
        mod_id="ModA",
        status=ModStatus.ENABLED,
        order_index=1,
        origin=ModOrigin.MANAGED,
        has_payload=True,
        development_mode=False,
        requires_mods=(),
        locked_by=(),
        file_count=1,
    )
    scan = LibraryScanResult(("ModA",), (), (("BadMod", "invalid"),))
    rev = LibraryRevision(
        revision_id="rev1",
        mod_id="ModA",
        root_id="game",
        relative_path="a.ini",
        reason="sync",
        hash_value=_HASH_A,
        created_at_utc="2026-12-30T00:00:00+00:00",
        archive_path=Path("revisions/ModA/rev1/game/a.ini"),
    )
    sync_sum = SyncSummary("ModA", ("game/a.ini",), (), (), 0)
    reload_sum = ReloadSummary("ModA", (), ("game/b.ini",), (), 1, ())
    recovery = RecoveryReport(False, "none", None, None)
    manifest = ModManifest(
        1,
        "Delta",
        TransferMode.COPY,
        (),
        (ManifestEntry("game", "a.ini", None, _HASH_A),),
    )
    diff_res = ManifestDiffResult(manifest, ("game/a.ini",), (), ())
    prog = ProgressEvent("ModA", "enable", 1, 1, 10, 10, "game/a.ini")

    assert plan.actions == (action,)
    assert rec.file_count == 1
    assert scan.registered == ("ModA",)
    assert rev.reason == "sync"
    assert sync_sum.unchanged_count == 0
    assert reload_sum.added == ("game/b.ini",)
    assert recovery.had_pending_transaction is False
    assert diff_res.manifest is manifest
    assert prog.completed_bytes == 10
