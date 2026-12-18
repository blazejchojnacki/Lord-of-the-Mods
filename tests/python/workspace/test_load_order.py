"""
@file tests/python/workspace/test_load_order.py
@brief Exhaustive unit and integration tests for lotm.workspace.load_order.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Any

import pytest

from lotm import big, workspace
from lotm.workspace import load_order as load_order_module


def _pack_big(path: Path, files: dict[str, bytes]) -> Path:
    """Write a minimal synthetic `.big` archive to `path` and return it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(big.pack_to_memory(files))
    return path


def _pack_raw_big4_with_duplicates(
    path: Path, entries: list[tuple[str, bytes]]
) -> Path:
    """Write a minimal raw BIG4 archive preserving duplicate case-colliding entry names."""
    path.parent.mkdir(parents=True, exist_ok=True)
    header_size = 16
    index_size = sum(8 + len(name.encode("ascii")) + 1 for name, _ in entries)
    first_offset = header_size + index_size
    payloads = bytearray()
    index_buf = bytearray()
    offset = first_offset
    for name, data in entries:
        index_buf.extend(struct.pack(">II", offset, len(data)))
        index_buf.extend(name.encode("ascii") + b"\x00")
        payloads.extend(data)
        offset += len(data)
    total_size = first_offset + len(payloads)
    header = (
        b"BIG4"
        + struct.pack("<I", total_size)
        + struct.pack(">II", len(entries), first_offset)
    )
    path.write_bytes(header + bytes(index_buf) + bytes(payloads))
    return path


def test_resolve_game_load_order_windows_command_and_layer_priority(
    tmp_path: Path,
) -> None:
    """Verify Windows launch command parsing, exe inference, and full SAGE layer priority."""
    game_dir = tmp_path / "Battle for Middle Earth II"
    game_dir.mkdir(parents=True)
    exe_path = game_dir / "lotrbfme2ep1.exe"
    exe_path.write_bytes(b"MZ")

    arc_base = _pack_big(
        game_dir / "01_base.big",
        {
            "data\\ini\\shared.ini": b"base",
            "data\\ini\\base_only.ini": b"base_only",
            "data\\lotr.str": b"base_str",
        },
    )
    arc_patch = _pack_big(
        game_dir / "02_patch.big",
        {
            "data\\ini\\shared.ini": b"patch",
        },
    )
    arc_lang = _pack_big(
        game_dir / "lang" / "english.big",
        {
            "data\\lotr.str": b"lang_str",
            "data\\ini\\shared.ini": b"lang_ini",
        },
    )
    arc_lang_patch = _pack_big(
        game_dir / "lang" / "englishpatch.big",
        {
            "data\\lotr.str": b"lang_patch_str",
        },
    )
    mod_arc = _pack_big(
        game_dir / "mods" / "my mod.big",
        {
            "data\\ini\\shared.ini": b"mod_arc",
            "data\\ini\\mod_arc_only.ini": b"only",
        },
    )

    ext_mod_dir = tmp_path / "external mod"
    ext_mod_top_arc = _pack_big(
        ext_mod_dir / "a_mod.big",
        {
            "data\\ini\\shared.ini": b"ext_mod_top",
            "data\\ini\\ext_mod_arc.ini": b"ext_arc",
        },
    )
    ext_mod_lang_arc = _pack_big(
        ext_mod_dir / "lang" / "z_mod_lang.big",
        {
            "data\\lotr.str": b"ext_mod_lang_str",
        },
    )
    (ext_mod_dir / "data" / "ini").mkdir(parents=True, exist_ok=True)
    (ext_mod_dir / "data" / "ini" / "shared.ini").write_text(
        "ext_mod_loose", encoding="utf-8"
    )
    (ext_mod_dir / "data" / "ini" / "ext_loose.ini").write_text(
        "ext_loose", encoding="utf-8"
    )

    (game_dir / "data" / "ini").mkdir(parents=True, exist_ok=True)
    (game_dir / "data" / "ini" / "shared.ini").write_text(
        "base_loose_winner", encoding="utf-8"
    )
    (game_dir / "data" / "ini" / "loose_only.ini").write_text(
        "loose_only", encoding="utf-8"
    )

    cmd = (
        f'"{exe_path}" -quickstart -mod "mods\\my mod.big" '
        f'/MOD "{ext_mod_dir}" -noshellmap'
    )
    order = workspace.resolve_game_load_order(cmd)

    assert order.executable == exe_path
    assert order.base_game_dir == game_dir.resolve()
    assert order.mod_targets == (mod_arc.resolve(), ext_mod_dir.resolve())

    expected_layers = [
        ("base_archive", arc_base.resolve()),
        ("base_archive", arc_patch.resolve()),
        ("lang_archive", arc_lang.resolve()),
        ("lang_archive", arc_lang_patch.resolve()),
        ("mod_archive", mod_arc.resolve()),
        ("mod_archive", ext_mod_top_arc.resolve()),
        ("mod_archive", ext_mod_lang_arc.resolve()),
        ("mod_directory", ext_mod_dir.resolve()),
        ("loose_directory", game_dir.resolve()),
    ]
    assert [(layer.kind, layer.path) for layer in order.layers] == expected_layers
    assert [layer.priority for layer in order.layers] == list(
        range(len(expected_layers))
    )

    # Loose files in base_game_dir count as a single highest-priority layer
    loose_layers = [layer for layer in order.layers if layer.kind == "loose_directory"]
    assert len(loose_layers) == 1
    assert loose_layers[0].entry_count == 3  # exe + shared.ini + loose_only.ini

    shared = order.resolve("DATA\\INI\\SHARED.INI")
    assert shared is not None
    assert shared.key == "data/ini/shared.ini"
    assert shared.winning_layer.kind == "loose_directory"
    assert shared.override_count == 6
    assert len(shared.layers) == 7
    assert order.get_override_chain("data/ini/shared.ini") == shared.layers
    assert [layer.path for layer in shared.layers] == [
        arc_base.resolve(),
        arc_patch.resolve(),
        arc_lang.resolve(),
        mod_arc.resolve(),
        ext_mod_top_arc.resolve(),
        ext_mod_dir.resolve(),
        game_dir.resolve(),
    ]

    lotr_str = order.resolve("data/lotr.str")
    assert lotr_str is not None
    assert lotr_str.winning_layer.path == ext_mod_lang_arc.resolve()
    assert lotr_str.override_count == 3

    assert order.resolve("data/ini/does_not_exist.ini") is None
    assert order.get_override_chain("data/ini/does_not_exist.ini") == ()

    shadowed = order.shadowed_entries()
    assert [e.key for e in shadowed] == ["data/ini/shared.ini", "data/lotr.str"]


def test_resolve_game_load_order_argv_sequence_multiple_mods_and_case_dedup(
    tmp_path: Path,
) -> None:
    """Verify pre-split argv sequence, flag-only with base_game_dir, and single-archive case dedup."""
    game_dir = tmp_path / "game"
    game_dir.mkdir()

    # Single archive with case-colliding entries must not self-override
    dup_arc = _pack_raw_big4_with_duplicates(
        game_dir / "base.big",
        [
            ("data\\ini\\Unit.ini", b"first"),
            ("DATA\\INI\\unit.ini", b"second"),
        ],
    )
    mod_a = _pack_big(game_dir / "mods" / "mod_a.big", {"data\\ini\\m.ini": b"a"})
    mod_b = _pack_big(game_dir / "mods" / "mod_b.big", {"data\\ini\\m.ini": b"b"})

    order = workspace.resolve_game_load_order(
        ["-mod", "mods/mod_a.big", "/mod", str(mod_b)],
        base_game_dir=game_dir,
    )
    assert order.executable is None
    assert order.base_game_dir == game_dir.resolve()
    assert order.mod_targets == (mod_a.resolve(), mod_b.resolve())

    unit_entry = order.resolve("data/ini/unit.ini")
    assert unit_entry is not None
    assert unit_entry.winning_layer.path == dup_arc.resolve()
    assert unit_entry.override_count == 0
    assert len(unit_entry.layers) == 1

    m_entry = order.resolve("data/ini/m.ini")
    assert m_entry is not None
    assert m_entry.winning_layer.path == mod_b.resolve()
    assert m_entry.override_count == 1
    assert [e.key for e in order.shadowed_entries()] == ["data/ini/m.ini"]


def test_resolve_game_load_order_nested_and_degenerate_mod_dot_exclusion(
    tmp_path: Path,
) -> None:
    """Verify nested mod directories are pruned from base_loose and `-mod .` excludes base root."""
    game_dir = tmp_path / "game_nested"
    nested_mod = game_dir / "mods" / "nested_mod"
    (nested_mod / "data" / "ini").mkdir(parents=True)
    (nested_mod / "data" / "ini" / "mod_file.ini").write_text("mod", encoding="utf-8")
    (game_dir / "data" / "ini").mkdir(parents=True)
    (game_dir / "data" / "ini" / "base_loose.ini").write_text("base", encoding="utf-8")

    nested_order = workspace.resolve_game_load_order(
        ["-mod", "mods/nested_mod"],
        base_game_dir=game_dir,
    )
    assert [layer.kind for layer in nested_order.layers] == [
        "mod_directory",
        "loose_directory",
    ]
    # Nested mod files must appear under mod_directory as data/ini/mod_file.ini,
    # NOT leaked under loose_directory as mods/nested_mod/data/ini/mod_file.ini.
    assert nested_order.resolve("data/ini/mod_file.ini") is not None
    assert nested_order.resolve("mods/nested_mod/data/ini/mod_file.ini") is None
    assert nested_order.resolve("data/ini/base_loose.ini") is not None

    # Degenerate `-mod .` points at base_game_dir itself and must not double-mount loose_directory
    dot_dir = tmp_path / "game_dot"
    (dot_dir / "data" / "ini").mkdir(parents=True)
    (dot_dir / "data" / "ini" / "only.ini").write_text("only", encoding="utf-8")

    dot_order = workspace.resolve_game_load_order(
        ["-mod", "."],
        base_game_dir=dot_dir,
    )
    assert [layer.kind for layer in dot_order.layers] == ["mod_directory"]
    only_entry = dot_order.resolve("data/ini/only.ini")
    assert only_entry is not None
    assert only_entry.override_count == 0


def test_resolve_game_load_order_empty_base_loose_and_empty_mod_dir(
    tmp_path: Path,
) -> None:
    """Verify empty mod directories and archive-only base directories omit empty loose layers."""
    game_dir = tmp_path / "archive_only_game"
    game_dir.mkdir()
    _pack_big(game_dir / "only.big", {"data\\ini\\a.ini": b"a"})

    empty_mod = tmp_path / "empty_mod"
    empty_mod.mkdir()

    order = workspace.resolve_game_load_order(
        ["-mod", str(empty_mod)],
        base_game_dir=game_dir,
    )
    assert [layer.kind for layer in order.layers] == ["base_archive"]
    assert order.resolve("data/ini/a.ini") is not None


def test_resolve_game_load_order_errors_and_win32_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify error paths for invalid commands, missing dirs/targets, and null CommandLineToArgvW."""
    game_dir = tmp_path / "valid_game"
    game_dir.mkdir()

    with pytest.raises(ValueError, match="Cannot infer base_game_dir"):
        workspace.resolve_game_load_order("   ")

    with pytest.raises(ValueError, match="Cannot infer base_game_dir"):
        workspace.resolve_game_load_order(["-mod", "something.big"])

    with pytest.raises(FileNotFoundError, match="Base game directory not found"):
        workspace.resolve_game_load_order(
            "", base_game_dir=tmp_path / "does_not_exist_dir"
        )

    with pytest.raises(ValueError, match="requires a target path argument"):
        workspace.resolve_game_load_order(["-mod"], base_game_dir=game_dir)

    with pytest.raises(ValueError, match="requires a non-empty target path argument"):
        workspace.resolve_game_load_order(["-mod", ""], base_game_dir=game_dir)

    with pytest.raises(ValueError, match="requires a non-empty target path argument"):
        workspace.resolve_game_load_order(["/MOD", "   "], base_game_dir=game_dir)

    with pytest.raises(FileNotFoundError, match="Mod target not found"):
        workspace.resolve_game_load_order(
            ["-mod", "missing_mod.big"], base_game_dir=game_dir
        )

    def _null_command_line_to_argv_w(*_args: Any) -> int:
        """Simulate Win32 CommandLineToArgvW returning NULL."""
        return 0

    monkeypatch.setattr(
        load_order_module._SHELL32,
        "CommandLineToArgvW",
        _null_command_line_to_argv_w,
    )
    with pytest.raises(OSError):
        workspace.resolve_game_load_order('"C:\\game\\lotrbfme2.exe"')
