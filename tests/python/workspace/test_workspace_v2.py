"""
@file tests/python/workspace/test_workspace_v2.py
@brief Exhaustive Pytest suite for Workspace v2 features (progress, cancellation, coordinates,
       overrides, incremental update_entry, composite archives, UI/binary scanning, scoping).

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from lotm import big, game_ui, ini, lua, strings, workspace
from lotm.workspace import tracer as tracer_module
from lotm.workspace.preprocessor import _parse_error_location


def _build_const_bytes(str_items: list[str]) -> bytes:
    """Build a minimal valid SAGE `.const` constant-pool payload containing `str_items`."""
    header_size = 32
    table_size = len(str_items) * 8
    data_start = header_size + table_size
    blob = bytearray()
    entries: list[tuple[int, int]] = []
    for text in str_items:
        offset = data_start + len(blob)
        entries.append((1, offset))
        blob.extend(text.encode("cp1252") + b"\x00")
    header = (
        game_ui.CONST_MAGIC
        + b"\x00\x00"
        + struct.pack("<III", 0, len(entries), header_size)
    )
    table = b"".join(struct.pack("<II", t, v) for t, v in entries)
    return header + table + bytes(blob)


def _build_const_bomb_bytes() -> bytes:
    """Build a `.const` payload triggering GameUiSecurityError via pointer amplification."""
    header_size = 32
    entry_count = 16
    table_size = entry_count * 8
    data_start = header_size + table_size
    # Distinct offsets stepping by 1 byte into a 200-byte non-NUL tail exceed 4x total size.
    blob = b"A" * 200 + b"\x00"
    entries = [(1, data_start + idx) for idx in range(entry_count)]
    header = (
        game_ui.CONST_MAGIC
        + b"\x00\x00"
        + struct.pack("<III", 0, len(entries), header_size)
    )
    table = b"".join(struct.pack("<II", t, v) for t, v in entries)
    return header + table + blob


def _build_apt_bytes(str_items: list[str]) -> bytes:
    """Build a minimal synthetic `.apt` binary payload embedding `str_items`."""
    body = b"\x00".join(text.encode("cp1252") for text in str_items) + b"\x00"
    return game_ui.APT_MAGIC_PREFIX + b"74\x1a\x00" + body


def _pack_big(path: Path, files: dict[str, bytes]) -> Path:
    """Pack `files` into a synthetic `.big` archive at `path`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(big.pack_to_memory(files))
    return path


def _make_standard_workspace(root: Path) -> Path:
    """Create a small multi-domain workspace containing INI, INC, STR, LUA, and UI files."""
    ini_dir = root / "data" / "ini"
    (ini_dir / "includes").mkdir(parents=True)
    (root / "lang").mkdir(parents=True)
    (root / "data" / "scripts").mkdir(parents=True)
    (root / "data" / "apt").mkdir(parents=True)

    (ini_dir / "includes" / "defs.inc").write_text(
        "#define HERO_HP 2500\n",
        encoding="utf-8",
    )
    (ini_dir / "unit.ini").write_text(
        '#include "includes/defs.inc"\n'
        "Weapon GondorSword\n"
        "    Damage = HERO_HP\n"
        "End\n"
        "Object GondorHero\n"
        "    DisplayName = OBJECT:GondorHero\n"
        "    WeaponSet\n"
        "        Weapon = PRIMARY GondorSword\n"
        "    End\n"
        "End\n",
        encoding="utf-8",
    )
    (root / "lang" / "lotr.str").write_text(
        'OBJECT:GondorHero\n    "Aragorn"\nEnd\nAPT:PlayGame\n    "Play"\nEnd\n',
        encoding="utf-8",
    )
    (root / "data" / "scripts" / "hero.lua").write_text(
        'function OnHero()\n    CurDrawableShowSubObject("BLADE")\nend\n',
        encoding="utf-8",
    )
    (root / "data" / "apt" / "mainmenu.const").write_bytes(
        _build_const_bytes(["$APT:PlayGame"])
    )
    return root


# ---------------------------------------------------------------------------
# Progress, Cancellation & Released Documents
# ---------------------------------------------------------------------------


def test_progress_and_cancellation_across_workspace_apis(tmp_path: Path) -> None:
    """Verify WorkspaceProgress telemetry and WorkspaceCancelledError across all pipeline APIs."""
    assert issubclass(workspace.WorkspaceCancelledError, RuntimeError)
    ws_root = _make_standard_workspace(tmp_path / "prog_ws")

    # PreprocessorIndex.from_source / index_preprocessor progress & cancellation
    pre_events: list[workspace.WorkspaceProgress] = []
    pre_idx = workspace.index_preprocessor(
        ws_root,
        progress_callback=pre_events.append,
    )
    assert len(pre_events) == 2
    assert [e.files_processed for e in pre_events] == [1, 2]
    assert all(e.total_files == 2 and e.phase == "indexing" for e in pre_events)

    with pytest.raises(workspace.WorkspaceCancelledError):
        workspace.PreprocessorIndex.from_source(
            ws_root,
            progress_callback=lambda p: p.files_processed != 1,
        )

    # WorkspaceIndex.from_source / index_workspace unified total_files (2 INI + 1 STR + 1 LUA + 1 UI = 5)
    idx_events: list[workspace.WorkspaceProgress] = []
    ws_idx = workspace.index_workspace(
        ws_root,
        progress_callback=idx_events.append,
    )
    assert len(idx_events) == 5
    assert [e.files_processed for e in idx_events] == [1, 2, 3, 4, 5]
    assert all(e.total_files == 5 and e.phase == "indexing" for e in idx_events)
    assert {e.current_file for e in idx_events} == {
        "data/ini/includes/defs.inc",
        "data/ini/unit.ini",
        "lang/lotr.str",
        "data/scripts/hero.lua",
        "data/apt/mainmenu.const",
    }

    # find_include_references: path, PreprocessorIndex, and WorkspaceIndex
    inc_path_events: list[workspace.WorkspaceProgress] = []
    inc_from_path = workspace.find_include_references(
        ws_root,
        "includes/defs.inc",
        progress_callback=inc_path_events.append,
    )
    assert len(inc_from_path) == 1
    assert len(inc_path_events) == 2
    assert (
        workspace.find_include_references(pre_idx, "includes/defs.inc") == inc_from_path
    )
    assert (
        workspace.find_include_references(ws_idx, "includes/defs.inc") == inc_from_path
    )
    with pytest.raises(workspace.WorkspaceCancelledError):
        workspace.find_include_references(
            ws_root,
            "includes/defs.inc",
            progress_callback=lambda _p: False,
        )

    # find_define_references: path, PreprocessorIndex, WorkspaceIndex, plus tracing cancellation
    def_path_events: list[workspace.WorkspaceProgress] = []
    def_from_path = workspace.find_define_references(
        ws_root,
        "HERO_HP",
        progress_callback=def_path_events.append,
    )
    assert len(def_from_path) == 1
    assert [e.phase for e in def_path_events] == [
        "indexing",
        "indexing",
        "tracing",
        "tracing",
    ]
    assert workspace.find_define_references(pre_idx, "HERO_HP") == def_from_path
    assert workspace.find_define_references(ws_idx, "HERO_HP") == def_from_path

    with pytest.raises(workspace.WorkspaceCancelledError):
        workspace.find_define_references(
            ws_idx,
            "HERO_HP",
            progress_callback=lambda p: p.phase != "tracing",
        )

    # collect_all_str_references progress & cancellation
    str_events: list[workspace.WorkspaceProgress] = []
    str_refs = workspace.collect_all_str_references(
        ws_idx,
        progress_callback=str_events.append,
    )
    assert len(str_refs) == 2
    assert [e.phase for e in str_events] == ["tracing", "tracing"]
    with pytest.raises(workspace.WorkspaceCancelledError):
        workspace.collect_all_str_references(
            ws_idx,
            progress_callback=lambda _p: False,
        )

    # trace_construct_usage indexing + tracing phases and cancellation
    ct_events: list[workspace.WorkspaceProgress] = []
    ct_res = workspace.trace_construct_usage(
        ws_root,
        "GondorSword",
        block_class="Weapon",
        progress_callback=ct_events.append,
    )
    assert len(ct_res.definitions) == 1
    assert len(ct_res.references) == 1
    assert [e.phase for e in ct_events] == ["indexing"] * 5 + ["tracing"] * 2
    with pytest.raises(workspace.WorkspaceCancelledError):
        workspace.trace_construct_usage(
            ws_idx,
            "GondorSword",
            progress_callback=lambda p: p.phase != "tracing",
        )

    # trace_str_usage indexing + tracing phases and cancellation
    st_events: list[workspace.WorkspaceProgress] = []
    st_res = workspace.trace_str_usage(
        ws_root,
        "OBJECT:GondorHero",
        progress_callback=st_events.append,
    )
    assert len(st_res.definitions) == 1
    assert len(st_res.references) == 1
    assert [e.phase for e in st_events] == ["indexing"] * 5 + ["tracing"] * 2
    with pytest.raises(workspace.WorkspaceCancelledError):
        workspace.trace_str_usage(
            ws_idx,
            "OBJECT:GondorHero",
            progress_callback=lambda p: p.phase != "tracing",
        )

    # analyze_workspace emits analyzing steps 1/5..5/5 and supports cancellation
    an_events: list[workspace.WorkspaceProgress] = []
    report = workspace.analyze_workspace(
        ws_idx,
        progress_callback=an_events.append,
    )
    assert not report.has_issues
    assert [
        (e.phase, e.files_processed, e.total_files, e.current_file) for e in an_events
    ] == [
        ("analyzing", 1, 5, "includes"),
        ("analyzing", 2, 5, "constructs"),
        ("analyzing", 3, 5, "strings"),
        ("analyzing", 4, 5, "duplicates"),
        ("analyzing", 5, 5, "scripts"),
    ]

    for cancel_step in (1, 3, 5):
        seen_steps: list[int] = []

        def _cancel_at(
            progress: workspace.WorkspaceProgress,
            target: int = cancel_step,
            bucket: list[int] = seen_steps,
        ) -> bool:
            bucket.append(progress.files_processed)
            return progress.files_processed < target

        with pytest.raises(workspace.WorkspaceCancelledError):
            workspace.analyze_workspace(ws_idx, progress_callback=_cancel_at)
        assert seen_steps == list(range(1, cancel_step + 1))


def test_cancellation_closes_owned_archive_handles(tmp_path: Path) -> None:
    """Verify cancelling WorkspaceIndex.from_source on a .big releases the OS handle immediately."""
    arc_path = _pack_big(
        tmp_path / "cancel_me.big",
        {
            "data\\ini\\a.ini": b"Weapon A\nEnd\n",
            "data\\ini\\b.ini": b"Weapon B\nEnd\n",
            "lang\\lotr.str": b'OBJECT:A\n    "A"\nEnd\n',
        },
    )

    with pytest.raises(workspace.WorkspaceCancelledError):
        workspace.WorkspaceIndex.from_source(
            arc_path,
            progress_callback=lambda p: p.files_processed != 1,
        )

    # On Windows, unlinking fails with PermissionError if any BigArchive handle leaked.
    arc_path.unlink()
    assert not arc_path.exists()


def test_retain_documents_false_and_release_documents(tmp_path: Path) -> None:
    """Verify retain_documents=False and release_documents() preserve lookup tables and guard AST APIs."""
    ws_root = _make_standard_workspace(tmp_path / "release_ws")

    idx_no_retain = workspace.index_workspace(ws_root, retain_documents=False)
    idx_manual = workspace.index_workspace(ws_root, retain_documents=True)
    assert idx_manual.documents_released is False
    assert len(idx_manual.ini_documents) == 2
    assert len(idx_manual.str_documents) == 1
    assert len(idx_manual.lua_documents) == 1
    idx_manual.release_documents()

    for released in (idx_no_retain, idx_manual):
        assert released.documents_released is True
        assert dict(released.ini_documents) == {}
        assert dict(released.str_documents) == {}
        assert dict(released.lua_documents) == {}

        # Retained lookup tables and metadata remain fully queryable
        assert len(released.constructs) >= 2
        assert len(released.str_definitions) == 2
        assert len(released.ui_str_references) == 1
        assert len(released.preprocessor.includes) == 1
        assert len(released.preprocessor.defines) == 1
        assert len(released.find_construct_definitions("GondorSword")) == 1
        assert len(released.find_str_definitions("OBJECT:GondorHero")) == 1
        assert (
            len(workspace.find_include_references(released, "includes/defs.inc")) == 1
        )

        # Operations requiring retained AST documents must raise WorkspaceDocumentsReleasedError
        with pytest.raises(workspace.WorkspaceDocumentsReleasedError):
            released.update_entry("data/ini/unit.ini", b"Weapon X\nEnd\n")
        with pytest.raises(workspace.WorkspaceDocumentsReleasedError):
            released.preprocessor.find_define_references("HERO_HP")
        with pytest.raises(workspace.WorkspaceDocumentsReleasedError):
            workspace.find_define_references(released, "HERO_HP")
        with pytest.raises(workspace.WorkspaceDocumentsReleasedError):
            workspace.collect_all_str_references(released)
        with pytest.raises(workspace.WorkspaceDocumentsReleasedError):
            workspace.trace_construct_usage(released, "GondorSword")
        with pytest.raises(workspace.WorkspaceDocumentsReleasedError):
            workspace.trace_str_usage(released, "OBJECT:GondorHero")
        with pytest.raises(workspace.WorkspaceDocumentsReleasedError):
            workspace.analyze_workspace(released)


# ---------------------------------------------------------------------------
# Exact Source Coordinates & FileIndexError
# ---------------------------------------------------------------------------


def test_exact_source_coordinates_and_construct_definition_schema(
    tmp_path: Path,
) -> None:
    """Verify 1-based source_line/source_end_line, 0-based node_path, and ConstructDefinition fields."""
    ws_root = tmp_path / "coords_ws"
    ini_dir = ws_root / "data" / "ini"
    ini_dir.mkdir(parents=True)
    (ws_root / "lang").mkdir()
    (ws_root / "data" / "scripts").mkdir(parents=True)
    (ws_root / "data" / "apt").mkdir(parents=True)

    (ini_dir / "macros.inc").write_text(
        "#define SHARED_DMG 100\n"
        "#define ALIAS_REF GondorSword\n"
        "#define STR_ALIAS OBJECT:HeroName\n",
        encoding="utf-8",
    )
    (ini_dir / "main.ini").write_text(
        '#include "macros.inc"\n'
        "Weapon GondorSword\n"
        "    Damage = SHARED_DMG\n"
        "End\n"
        "Object BaseHero\n"
        "    DisplayName = OBJECT:HeroName\n"
        "    Draw = W3DScriptedModelDraw ModuleTag_Draw\n"
        "        AnimationState = IDLE\n"
        "            BeginScript\n"
        "                local x = SHARED_DMG\n"
        '                CurDrawableShowSubObject("GondorSword")\n'
        '                local s = "OBJECT:HeroName"\n'
        "            EndScript\n"
        "        End\n"
        "    End\n"
        "    WeaponSet\n"
        "        Weapon = PRIMARY GondorSword\n"
        "    End\n"
        "    CommandSet = MissingCmdSet\n"
        "End\n"
        "ChildObject HeroChild GondorSword\n"
        "End\n"
        "ChildObject BadChild MissingParent\n"
        "End\n"
        "Object OBJECT:HeroName\n"
        "End\n",
        encoding="utf-8",
    )
    (ws_root / "lang" / "lotr.str").write_text(
        "// header comment\n"
        "OBJECT:HeroName\n"
        '    "Hero"\n'
        "End\n"
        "APT:MenuPlay\n"
        '    "Play"\n'
        "End\n",
        encoding="utf-8",
    )
    (ws_root / "data" / "scripts" / "standalone.lua").write_text(
        'function Boot()\n    ObjectGrantUpgrade(self, "GondorSword")\nend\n',
        encoding="utf-8",
    )
    (ws_root / "data" / "apt" / "ui.const").write_bytes(
        _build_const_bytes(["APT:MenuPlay"])
    )
    bin_path = ws_root / "game.dat"
    bin_path.write_bytes(b"\x00\x00OBJECT:HeroName\x00\x00")

    idx = workspace.index_workspace(ws_root)

    # ConstructDefinition schema alignment (property, delimiter, args; no legacy attributes)
    sword_defs = idx.find_construct_definitions("GondorSword")
    assert len(sword_defs) == 1
    sword = sword_defs[0]
    assert sword.property == ""
    assert sword.delimiter == "Weapon"
    assert sword.args == ("GondorSword",)
    assert sword.is_top_level is True
    assert sword.source_line == 2
    assert sword.source_end_line == 4
    assert sword.node_path == (1,)
    assert not hasattr(sword, "block_class")
    assert not hasattr(sword, "name")
    assert not hasattr(sword, "identifier")

    nested_draws = [
        c for c in idx.constructs if not c.is_top_level and c.delimiter == "Draw"
    ]
    assert len(nested_draws) == 1
    draw_def = nested_draws[0]
    assert draw_def.property == ""
    assert draw_def.delimiter == "Draw"
    assert draw_def.args == ("W3DScriptedModelDraw", "ModuleTag_Draw")
    assert draw_def.source_line == 7
    assert draw_def.source_end_line == 15
    assert draw_def.node_path == (2, 1)

    # IncludeReference coordinates
    inc_refs = idx.preprocessor.includes
    assert len(inc_refs) == 1
    assert inc_refs[0].source_line == 1
    assert inc_refs[0].source_end_line == 1
    assert inc_refs[0].node_path == (0,)

    # DefineDefinition & DefineReference coordinates
    def_defs = idx.preprocessor.find_define_definitions("SHARED_DMG")
    assert len(def_defs) == 1
    assert def_defs[0].source_line == 1
    assert def_defs[0].source_end_line == 1
    assert def_defs[0].node_path == (0,)

    def_refs = idx.preprocessor.find_define_references("SHARED_DMG")
    def_ref_map = {
        (r.context, r.source_line, r.source_end_line, r.node_path) for r in def_refs
    }
    assert ("statement", 3, 3, (1, 0)) in def_ref_map
    assert ("script", 10, 10, (2, 1, 0, 0)) in def_ref_map

    # ConstructReference across statement, block_header, define_value, embedded script, standalone .lua
    sword_trace = workspace.trace_construct_usage(
        idx, "GondorSword", block_class="Weapon"
    )
    ref_coords = {
        (r.source_entry.path, r.context, r.source_line, r.source_end_line, r.node_path)
        for r in sword_trace.references
    }
    assert ("data/ini/macros.inc", "define_value", 2, 2, (1,)) in ref_coords
    assert ("data/ini/main.ini", "script", 11, 11, (2, 1, 0, 0)) in ref_coords
    assert ("data/ini/main.ini", "statement", 17, 17, (2, 2, 0)) in ref_coords
    assert ("data/ini/main.ini", "block_header", 21, 22, (3,)) in ref_coords
    assert ("data/scripts/standalone.lua", "script", 2, 2, ()) in ref_coords

    # StrDefinition coordinates match StrDocument.entries
    str_doc = idx.str_documents["lang/lotr.str"]
    hero_str_defs = idx.find_str_definitions("OBJECT:HeroName")
    assert len(hero_str_defs) == 1
    hero_str_def = hero_str_defs[0]
    assert hero_str_def.source_line == 2
    assert hero_str_def.source_end_line == 4
    assert hero_str_def.entry_index == 0
    hero_ast = str_doc.entries[hero_str_def.entry_index]
    assert isinstance(hero_ast, strings.StrEntry)
    assert hero_ast.identifier == "HeroName"

    apt_str_defs = idx.find_str_definitions("APT:MenuPlay")
    assert len(apt_str_defs) == 1
    apt_str_def = apt_str_defs[0]
    assert apt_str_def.source_line == 5
    assert apt_str_def.source_end_line == 7
    assert apt_str_def.entry_index == 1
    apt_ast = str_doc.entries[apt_str_def.entry_index]
    assert isinstance(apt_ast, strings.StrEntry)
    assert apt_ast.identifier == "MenuPlay"

    # StrReference across statement, block_header, define_value, script, ui, binary
    all_str_refs = workspace.collect_all_str_references(idx, scan_binaries=True)
    str_ref_coords = {
        (r.context, r.key, r.source_line, r.source_end_line, r.node_path)
        for r in all_str_refs
    }
    assert ("define_value", "OBJECT:HeroName", 3, 3, (2,)) in str_ref_coords
    assert ("statement", "OBJECT:HeroName", 6, 6, (2, 0)) in str_ref_coords
    assert ("script", "OBJECT:HeroName", 12, 12, (2, 1, 0, 0)) in str_ref_coords
    assert ("block_header", "OBJECT:HeroName", 25, 26, (5,)) in str_ref_coords
    assert ("ui", "APT:MenuPlay", 0, 0, ()) in str_ref_coords
    assert ("binary", "OBJECT:HeroName", 0, 0, ()) in str_ref_coords

    # MissingConstructReference coordinates (statement + block_header)
    report = workspace.analyze_workspace(idx)
    missing_map = {
        (m.target_name, m.context, m.source_line, m.source_end_line, m.node_path)
        for m in report.missing_construct_references
    }
    assert ("MissingCmdSet", "statement", 19, 19, (2, 3)) in missing_map
    assert ("MissingParent", "block_header", 23, 24, (4,)) in missing_map


def test_file_index_error_location_extraction(tmp_path: Path) -> None:
    """Verify FileIndexError.line/column extraction for INI, STR, Lua, Line/Column, and unlocated errors."""
    # Direct pattern checks including colon, Line/Column, file:line, and no-location
    assert _parse_error_location("scripts/foo.lua:12:7: syntax error") == (12, 7)
    assert _parse_error_location("Syntax error at Line 8, Column 3") == (8, 3)
    assert _parse_error_location("Parse error on line 42") == (42, None)
    assert _parse_error_location("Error at data/ini/a.ini:15 unexpected End") == (
        15,
        None,
    )
    assert _parse_error_location("Malformed entry in lotr.str:3-6") == (3, None)
    assert _parse_error_location("Completely generic failure without coordinates") == (
        None,
        None,
    )

    # Real INI, STR, and Lua parse errors captured via WorkspaceIndex
    ws_root = tmp_path / "err_coords_ws"
    (ws_root / "data" / "ini").mkdir(parents=True)
    (ws_root / "lang").mkdir(parents=True)
    (ws_root / "data" / "scripts").mkdir(parents=True)

    (ws_root / "data" / "ini" / "bad.ini").write_text(
        "Object Broken\nEnd\nEnd\n", encoding="utf-8"
    )
    (ws_root / "lang" / "bad.str").write_text(
        'OrphanedLine\nOBJECT:Ok\n    "Ok"\nEnd\n', encoding="utf-8"
    )
    deep_lua = "if x then\n" * (lua.MAX_LUA_DEPTH + 2) + "end\n" * (
        lua.MAX_LUA_DEPTH + 2
    )
    (ws_root / "data" / "scripts" / "deep.lua").write_text(deep_lua, encoding="utf-8")

    # Real Lua parse error message format (<file>.lua:<line>:<col>:)
    with pytest.raises(lua.LuaParseError) as lua_exc:
        lua.parse_lua(
            "data/scripts/bad.lua",
            strict=True,
            file_content="local x = a % b\n",
        )
    assert _parse_error_location(str(lua_exc.value)) == (1, 13)

    idx = workspace.index_workspace(ws_root, strict=False)
    by_path = {e.entry.path: e for e in idx.parse_errors}
    assert "data/ini/bad.ini" in by_path
    assert by_path["data/ini/bad.ini"].line == 3
    assert by_path["data/ini/bad.ini"].column is None
    assert "lang/bad.str" in by_path
    assert by_path["lang/bad.str"].line == 1
    assert by_path["lang/bad.str"].column is None
    assert "data/scripts/deep.lua" in by_path
    assert by_path["data/scripts/deep.lua"].line is None
    assert by_path["data/scripts/deep.lua"].column is None


def test_preprocessor_get_defines_for(tmp_path: Path) -> None:
    """Verify PreprocessorIndex.get_defines_for with relative, virtual-root-relative, absolute, and missing paths."""
    ws_root = tmp_path / "defs_for_ws"
    inc_dir = ws_root / "data" / "ini" / "includes"
    inc_dir.mkdir(parents=True)
    macros_file = inc_dir / "macros.inc"
    macros_file.write_text("#define ALPHA 1\n#define BETA 2\n", encoding="utf-8")
    (ws_root / "data" / "ini" / "empty.ini").write_text(
        "GameData\nEnd\n", encoding="utf-8"
    )

    pre = workspace.index_preprocessor(ws_root)
    rel_defs = pre.get_defines_for("data/ini/includes/macros.inc")
    assert [(d.name, d.value) for d in rel_defs] == [("ALPHA", "1"), ("BETA", "2")]
    assert pre.get_defines_for("includes/macros.inc") == rel_defs
    assert pre.get_defines_for(macros_file) == rel_defs
    assert pre.get_defines_for("data/ini/empty.ini") == []
    assert pre.get_defines_for("data/ini/does_not_exist.inc") == []


# ---------------------------------------------------------------------------
# Live overrides & Incremental WorkspaceIndex.update_entry()
# ---------------------------------------------------------------------------


def test_workspace_source_live_overrides_and_cleanup_on_init_error(
    tmp_path: Path,
) -> None:
    """Verify live overrides on disk/archives, virtual-only entries, cross-layer includes, and init cleanup."""
    # Disk workspace with existing files overridden plus virtual-only entries
    ws_root = tmp_path / "override_disk_ws"
    (ws_root / "data" / "ini").mkdir(parents=True)
    (ws_root / "lang").mkdir(parents=True)
    (ws_root / "data" / "scripts").mkdir(parents=True)
    (ws_root / "data" / "apt").mkdir(parents=True)

    (ws_root / "data" / "ini" / "hero.ini").write_text(
        '#include "virtual_only.inc"\n'
        '#include "../../escape.inc"\n'
        "Weapon OldSword\nEnd\n",
        encoding="utf-8",
    )
    (ws_root / "lang" / "lotr.str").write_text(
        'OBJECT:Old\n    "Old"\nEnd\n', encoding="utf-8"
    )
    (ws_root / "data" / "scripts" / "s.lua").write_text(
        "local a = 1\n", encoding="utf-8"
    )
    (ws_root / "data" / "apt" / "hud.const").write_bytes(
        _build_const_bytes(["GUI:Old"])
    )

    overrides: dict[str, bytes] = {
        "": b"ignored_empty",
        "/": b"ignored_slash",
        "readme.txt": b"ignored_unsupported_ext",
        "data/ini/hero.ini": (
            b'#include "virtual_only.inc"\n'
            b'#include "../../escape.inc"\n'
            b"Weapon LiveSword\nEnd\n"
        ),
        "data\\ini\\virtual_only.inc": b"#define FROM_VIRTUAL 77\n",
        "lang/lotr.str": b'OBJECT:Live\n    "Live"\nEnd\n',
        "data/scripts/s.lua": b'function LiveFn()\n    CurDrawableShowSubObject("X")\nend\n',
        "data/apt/hud.const": _build_const_bytes(["GUI:LiveHud"]),
        "data/apt/extra.apt": _build_apt_bytes(["APT:VirtualOnly"]),
    }

    with workspace.WorkspaceSource(ws_root, overrides=overrides) as ws:
        hero_entry = ws.resolve_entry_path("data/ini/hero.ini")
        assert hero_entry is not None
        assert b"LiveSword" in ws.read_bytes(hero_entry)
        hero_doc = ws.parse_ini(hero_entry)
        assert any(
            isinstance(n, ini.ConstructLevel) and n.args == ["LiveSword"]
            for n in hero_doc.items
        )

        # Cross-layer resolve_include: disk .ini -> virtual-only override .inc succeeds;
        # traversal escape still yields security_violation.
        inc_nodes = [n for n in hero_doc.items if isinstance(n, ini.IncludeNode)]
        assert len(inc_nodes) == 2
        resolved_virt, status_virt, err_virt = ws.resolve_include(
            inc_nodes[0], hero_entry
        )
        assert status_virt == "resolved"
        assert err_virt is None
        assert resolved_virt is not None
        assert resolved_virt.key == "data/ini/virtual_only.inc"

        resolved_esc, status_esc, _ = ws.resolve_include(inc_nodes[1], hero_entry)
        assert resolved_esc is None
        assert status_esc == "security_violation"

        str_entry = ws.resolve_entry_path("lang/lotr.str")
        assert str_entry is not None
        str_doc = ws.parse_str(str_entry)
        assert [
            e.identifier for e in str_doc.entries if isinstance(e, strings.StrEntry)
        ] == ["Live"]

        lua_entry = ws.resolve_entry_path("data/scripts/s.lua")
        assert lua_entry is not None
        lua_doc = ws.parse_lua(lua_entry)
        assert [fn.name for fn in lua_doc.functions] == ["LiveFn"]

        ui_by_key = {e.key: e for e in ws.ui_entries}
        assert set(ui_by_key.keys()) == {"data/apt/extra.apt", "data/apt/hud.const"}
        assert [
            r.key for r in ws.extract_ui_str_keys(ui_by_key["data/apt/hud.const"])
        ] == ["GUI:LiveHud"]
        assert [
            r.key for r in ws.extract_ui_str_keys(ui_by_key["data/apt/extra.apt"])
        ] == ["APT:VirtualOnly"]

    # Archive without data/ini/: adding a virtual-only data/ini/*.ini override triggers virtual_root="data/ini"
    no_ini_arc = _pack_big(
        tmp_path / "no_data_ini.big",
        {
            "lang\\lotr.str": b'OBJECT:Arc\n    "Arc"\nEnd\n',
        },
    )
    with workspace.WorkspaceSource(
        no_ini_arc,
        overrides={
            "data/ini/added.ini": b"Weapon VirtualWeapon\nEnd\n",
            "lang/lotr.str": b'OBJECT:ArcOverride\n    "ArcOverride"\nEnd\n',
        },
    ) as arc_ws:
        assert arc_ws.virtual_root == "data/ini"
        assert arc_ws.resolve_entry_path("added.ini") is not None

    # Exception during WorkspaceSource.__init__ closes mounted composite .big handle cleanly
    fail_dir = tmp_path / "fail_init_dir"
    fail_arc = _pack_big(
        fail_dir / "base.big",
        {"data\\ini\\a.ini": b"Weapon A\nEnd\n"},
    )
    with pytest.raises(FileNotFoundError, match="Virtual root directory not found"):
        workspace.WorkspaceSource(fail_dir, virtual_root="nonexistent_vroot")
    # Unlinking immediately confirms no leaked .big file descriptor on Windows.
    fail_arc.unlink()
    assert not fail_arc.exists()


def test_workspace_index_update_entry_happy_paths_and_ordering(tmp_path: Path) -> None:
    """Verify update_entry() for existing & new INI/INC/STR/LUA/UI entries and deterministic ordering."""
    ws_root = tmp_path / "update_ws"
    ini_dir = ws_root / "data" / "ini"
    ini_dir.mkdir(parents=True)
    (ws_root / "lang").mkdir(parents=True)
    (ws_root / "data" / "scripts").mkdir(parents=True)
    (ws_root / "data" / "apt").mkdir(parents=True)

    (ini_dir / "unit.ini").write_text(
        '#include "late_added.inc"\n'
        '#include "still_missing.inc"\n'
        "Weapon OldWep\n"
        "    Damage = 10\n"
        "End\n",
        encoding="utf-8",
    )
    (ws_root / "lang" / "a.str").write_text(
        'OBJECT:Shared\n    "FromA_Initial"\nEnd\n', encoding="utf-8"
    )
    (ws_root / "lang" / "b.str").write_text(
        'OBJECT:Shared\n    "FromB_Winner"\nEnd\n', encoding="utf-8"
    )
    (ws_root / "data" / "scripts" / "a.lua").write_text(
        'function F()\n    CurDrawableShowSubObject("OLD_MESH")\nend\n',
        encoding="utf-8",
    )
    (ws_root / "data" / "apt" / "menu.const").write_bytes(
        _build_const_bytes(["APT:OldBtn"])
    )

    idx = workspace.index_workspace(ws_root)
    assert len(idx.preprocessor.get_unresolved_includes()) == 2

    # Insert brand-new .inc resolving the previously missing #include (while still_missing stays missing)
    idx.update_entry("data/ini/late_added.inc", b"#define LATE_VAL 42\n")
    unresolved = idx.preprocessor.get_unresolved_includes()
    assert [r.clean_path for r in unresolved] == ["still_missing.inc"]
    assert len(idx.preprocessor.find_include_references("data/ini/late_added.inc")) == 1
    assert idx.preprocessor.find_define_definitions("LATE_VAL")[0].value == "42"

    # Update existing .ini in place
    idx.update_entry(
        "data/ini/unit.ini",
        b'#include "late_added.inc"\nWeapon NewWep\n    Damage = LATE_VAL\nEnd\n',
    )
    assert idx.find_construct_definitions("OldWep") == []
    assert len(idx.find_construct_definitions("NewWep")) == 1

    # Update lang/a.str and verify deterministic file order keeps lang/b.str as last-wins effective_text
    idx.update_entry("lang/a.str", b'OBJECT:Shared\n    "FromA_Updated"\nEnd\n')
    report = workspace.analyze_workspace(idx)
    dup_str = [d for d in report.duplicate_str_definitions if d.key == "OBJECT:Shared"]
    assert len(dup_str) == 1
    assert [d.source_entry.key for d in dup_str[0].definitions] == [
        "lang/a.str",
        "lang/b.str",
    ]
    assert dup_str[0].effective_text == "FromB_Winner"

    # Insert brand-new .str
    idx.update_entry("lang/c.str", b'OBJECT:BrandNew\n    "BrandNew"\nEnd\n')
    assert idx.find_str_definitions("OBJECT:BrandNew")[0].text == "BrandNew"
    assert list(idx.str_documents.keys()) == ["lang/a.str", "lang/b.str", "lang/c.str"]

    # Update existing .lua and insert brand-new .lua
    idx.update_entry(
        "data/scripts/a.lua",
        b'function F()\n    CurDrawableShowSubObject("NEW_MESH")\nend\n',
    )
    idx.update_entry(
        "data/scripts/b.lua",
        b'function G()\n    CurDrawableHideSubObject("HIDE_MESH")\nend\n',
    )
    assert {s.subobject_name for s in idx.subobject_references} == {
        "NEW_MESH",
        "HIDE_MESH",
    }
    assert list(idx.lua_documents.keys()) == [
        "data/scripts/a.lua",
        "data/scripts/b.lua",
    ]

    # Update existing UI .const and insert brand-new UI .apt
    idx.update_entry("data/apt/menu.const", _build_const_bytes(["APT:NewBtn"]))
    idx.update_entry("data/apt/extra.apt", _build_apt_bytes(["GUI:ExtraBtn"]))
    assert {r.key for r in idx.ui_str_references} == {"APT:NewBtn", "GUI:ExtraBtn"}
    assert [e.key for e in idx.ui_entries] == [
        "data/apt/extra.apt",
        "data/apt/menu.const",
    ]

    # Narrowed filter_pattern: new entry not matching glob does not enter scoped_entries
    narrow_idx = workspace.index_workspace(ws_root, filter_pattern="data/ini/*")
    narrow_idx.update_entry(
        "lang/extra_outside_filter.str", b'OBJECT:Out\n"Out"\nEnd\n'
    )
    assert narrow_idx.get_entry("lang/extra_outside_filter.str") is not None
    assert all(
        e.key != "lang/extra_outside_filter.str" for e in narrow_idx.scoped_entries
    )


def test_workspace_index_update_entry_errors_and_strict_rollback(
    tmp_path: Path,
) -> None:
    """Verify update_entry validation, lenient FileIndexError recording, and strict rollback."""
    ws_root = _make_standard_workspace(tmp_path / "update_err_ws")

    # Lenient index error handling
    lenient = workspace.index_workspace(ws_root, strict=False)
    with pytest.raises(ValueError, match="Entry key cannot be empty"):
        lenient.update_entry("", b"")
    with pytest.raises(ValueError, match="Unsupported workspace entry extension"):
        lenient.update_entry("data/ini/notes.txt", b"hello")

    # Non-fatal INI doc.errors + embedded BeginScript LuaSecurityError (preprocessor stays clean of Lua errors)
    deep_lua = "if x then\n" * (lua.MAX_LUA_DEPTH + 2) + "end\n" * (
        lua.MAX_LUA_DEPTH + 2
    )
    lenient.update_entry(
        "data/ini/unit.ini",
        (
            "Object BrokenHero\n"
            "    Draw = W3DScriptedModelDraw ModuleTag_Draw\n"
            "        AnimationState = IDLE\n"
            "            BeginScript\n"
            f"{deep_lua}"
            "            EndScript\n"
            "        End\n"
            "    End\n"
            "End\n"
            "End\n"
        ).encode(),
    )
    unit_ws_errs = [
        e for e in lenient.parse_errors if e.entry.key == "data/ini/unit.ini"
    ]
    unit_pre_errs = [
        e
        for e in lenient.preprocessor.parse_errors
        if e.entry.key == "data/ini/unit.ini"
    ]
    assert len(unit_ws_errs) == 2

    # Fatal IniError under strict=False removes document from preprocessor.documents
    overlong_ini = f"Object {'X' * (ini.SAGE_MAX_BLOCK_NAME_LEN + 5)}\nEnd\n".encode()
    lenient.update_entry("data/ini/unit.ini", overlong_ini)
    assert "data/ini/unit.ini" not in lenient.ini_documents
    assert any(e.entry.key == "data/ini/unit.ini" for e in lenient.parse_errors)

    # Non-fatal .str doc.errors and fatal StrError under strict=False
    lenient.update_entry("lang/lotr.str", b'OBJECT:Unclosed\n    "No end"\n')
    assert "lang/lotr.str" in lenient.str_documents
    assert any(e.entry.key == "lang/lotr.str" for e in lenient.parse_errors)

    overlong_str = (
        f'OBJECT:{"I" * (strings.SAGE_MAX_IDENTIFIER_LEN + 5)}\n    "TooLong"\nEnd\n'
    ).encode()
    lenient.update_entry("lang/lotr.str", overlong_str)
    assert "lang/lotr.str" not in lenient.str_documents
    assert any(e.entry.key == "lang/lotr.str" for e in lenient.parse_errors)

    # Fatal LuaError under strict=False pops lua_documents
    lenient.update_entry("data/scripts/hero.lua", deep_lua.encode())
    assert "data/scripts/hero.lua" not in lenient.lua_documents
    assert any(e.entry.key == "data/scripts/hero.lua" for e in lenient.parse_errors)

    # Corrupt UI .const bomb under strict=False records FileIndexError and clears UI refs
    lenient.update_entry("data/apt/mainmenu.const", _build_const_bomb_bytes())
    assert any(e.entry.key == "data/apt/mainmenu.const" for e in lenient.parse_errors)
    assert all(
        r.source_entry.key != "data/apt/mainmenu.const"
        for r in lenient.ui_str_references
    )

    # Strict mode rollback: failures leave WorkspaceIndex & PreprocessorIndex 100% unchanged
    strict_idx = workspace.index_workspace(ws_root, strict=True)
    snap_constructs = strict_idx.constructs
    snap_ini_keys = set(strict_idx.ini_documents.keys())
    snap_pre_includes = strict_idx.preprocessor.includes
    snap_pre_defines = strict_idx.preprocessor.defines
    snap_str_defs = strict_idx.str_definitions
    snap_calls = strict_idx.script_calls
    snap_ui_refs = strict_idx.ui_str_references

    with pytest.raises(ini.IniError):
        strict_idx.update_entry("data/ini/new_bad.ini", b"Object Bad\nEnd\nEnd\n")
    with pytest.raises(lua.LuaError):
        strict_idx.update_entry(
            "data/ini/new_bad_embed.ini",
            (
                b"Object EmbedFail\n"
                b"    Draw = W3DScriptedModelDraw ModuleTag_Draw\n"
                b"        AnimationState = IDLE\n"
                b"            BeginScript\n"
                b"                local x = a % b\n"
                b"            EndScript\n"
                b"        End\n"
                b"    End\n"
                b"End\n"
            ),
        )
    with pytest.raises(strings.StrError):
        strict_idx.update_entry("lang/new_bad.str", b'OBJECT:Bad\n    "Unclosed"\n')
    with pytest.raises(lua.LuaError):
        strict_idx.update_entry("data/scripts/new_bad.lua", b"local x = a % b\n")
    with pytest.raises(game_ui.GameUiError):
        strict_idx.update_entry("data/apt/new_bomb.const", _build_const_bomb_bytes())

    assert strict_idx.constructs == snap_constructs
    assert set(strict_idx.ini_documents.keys()) == snap_ini_keys
    assert strict_idx.preprocessor.includes == snap_pre_includes
    assert strict_idx.preprocessor.defines == snap_pre_defines
    assert strict_idx.str_definitions == snap_str_defs
    assert strict_idx.script_calls == snap_calls
    assert strict_idx.ui_str_references == snap_ui_refs

    # Preprocessor parse_errors must remain clean of embedded Lua errors
    assert len(unit_pre_errs) == 1
    assert all("depth" not in e.message.lower() for e in unit_pre_errs)


def test_preprocessor_update_include_resolution_edges(tmp_path: Path) -> None:
    """Verify PreprocessorIndex._resolve_include_node across disk and archive update_entry paths."""
    # Disk workspace with existing .inc, non-workspace .txt inside disk_root, and external virtual_root
    ws_root = tmp_path / "inc_disk_ws"
    ini_dir = ws_root / "data" / "ini"
    ini_dir.mkdir(parents=True)
    (ini_dir / "existing.inc").write_text("#define EXIST 1\n", encoding="utf-8")
    (ini_dir / "extra.txt").write_text("#define TXT 2\n", encoding="utf-8")
    (ini_dir / "caller.ini").write_text("GameData\nEnd\n", encoding="utf-8")

    disk_idx = workspace.index_workspace(ws_root)
    disk_idx.update_entry("data/ini/virtual.inc", b"#define VIRT 3\n")
    disk_idx.update_entry(
        "data/ini/caller.ini",
        (
            b'#include "existing.inc"\n'
            b'#include "extra.txt"\n'
            b'#include "virtual.inc"\n'
            b'#include "missing.inc"\n'
            b'#include "../../../escape.inc"\n'
        ),
    )
    by_clean = {
        r.clean_path: r
        for r in disk_idx.preprocessor.get_includes_for("data/ini/caller.ini")
    }
    assert by_clean["existing.inc"].status == "resolved"
    assert by_clean["extra.txt"].status == "resolved"
    assert by_clean["extra.txt"].resolved_entry is not None
    assert by_clean["extra.txt"].resolved_entry.path == "data/ini/extra.txt"
    assert by_clean["virtual.inc"].status == "resolved"
    assert by_clean["missing.inc"].status == "missing"
    assert by_clean["../../../escape.inc"].status == "security_violation"

    # External virtual_root outside disk_root hits relative_to ValueError fallback
    ext_vroot = tmp_path / "external_vroot"
    ext_vroot.mkdir()
    ext_inc = ext_vroot / "ext.inc"
    ext_inc.write_text("#define EXT 9\n", encoding="utf-8")
    ext_disk_ws = tmp_path / "ext_caller_ws"
    ext_disk_ws.mkdir()
    (ext_disk_ws / "main.ini").write_text("GameData\nEnd\n", encoding="utf-8")
    ext_idx = workspace.index_workspace(ext_disk_ws, virtual_root=ext_vroot)
    ext_idx.update_entry("main.ini", b'#include "ext.inc"\nGameData\nEnd\n')
    ext_refs = ext_idx.preprocessor.get_includes_for("main.ini")
    assert len(ext_refs) == 1
    assert ext_refs[0].status == "resolved"
    assert ext_refs[0].resolved_entry is not None
    assert ext_refs[0].resolved_entry.disk_path == ext_inc.resolve()

    # Exercise _register_entry with disk_path directly
    extra_disk_file = ext_disk_ws / "added_disk.inc"
    extra_disk_file.write_text("#define D 1\n", encoding="utf-8")
    ext_idx.preprocessor._register_entry(
        workspace.WorkspaceEntry(
            key="added_disk.inc",
            path="added_disk.inc",
            extension=".inc",
            disk_path=extra_disk_file,
        )
    )
    assert ext_idx.preprocessor._resolve_target_key(extra_disk_file) == "added_disk.inc"

    # Archive workspace: virtual resolution covering local, root, empty clean_path, security_violation, missing
    arc_path = _pack_big(
        tmp_path / "inc_arc.big",
        {
            "data\\ini\\root_target.inc": b"#define R 1\n",
            "data\\ini\\sub\\local_target.inc": b"#define L 1\n",
            "data\\ini\\sub\\caller.ini": b"GameData\nEnd\n",
        },
    )
    arc_idx = workspace.index_workspace(arc_path)
    arc_idx.update_entry(
        "data/ini/sub/caller.ini",
        (
            b'#include "local_target.inc"\n'
            b'#include "root_target.inc"\n'
            b'#include ""\n'
            b'#include "../../outside.inc"\n'
            b'#include "missing_arc.inc"\n'
        ),
    )
    arc_by_clean = {
        r.clean_path: r
        for r in arc_idx.preprocessor.get_includes_for("data/ini/sub/caller.ini")
    }
    assert arc_by_clean["local_target.inc"].status == "resolved"
    assert arc_by_clean["root_target.inc"].status == "resolved"
    assert arc_by_clean[""].status == "missing"
    assert arc_by_clean["../../outside.inc"].status == "security_violation"
    assert arc_by_clean["missing_arc.inc"].status == "missing"


# ---------------------------------------------------------------------------
# Composite Directories, UI/Engine/Binary .str Scanning & Scoped Orphans
# ---------------------------------------------------------------------------


def test_composite_directory_archives_loose_overrides_and_ui_entries(
    tmp_path: Path,
) -> None:
    """Verify composite directory archive mounting, loose override precedence, UI entries, and cross-layer includes."""
    comp_dir = tmp_path / "composite_game"
    base_arc = _pack_big(
        comp_dir / "01_base.big",
        {
            "data\\ini\\includes\\arc_macros.inc": b"#define ARC_DMG 50\n",
            "data\\ini\\weapon.ini": b"Weapon SharedWep\n    Damage = 10\nEnd\n",
            "data\\apt\\hud.const": _build_const_bytes(["APT:BaseHud"]),
        },
    )
    patch_arc = _pack_big(
        comp_dir / "02_patch.big",
        {
            "data\\ini\\weapon.ini": b"Weapon SharedWep\n    Damage = 25\nEnd\n",
        },
    )
    lang_arc = _pack_big(
        comp_dir / "lang" / "english.big",
        {
            "data\\lotr.str": b'OBJECT:Hero\n    "Base English"\nEnd\n',
        },
    )
    lang_patch_arc = _pack_big(
        comp_dir / "lang" / "englishpatch.big",
        {
            "data\\lotr.str": b'OBJECT:Hero\n    "Patch English"\nEnd\n',
            "data\\apt\\patch_ui.apt": _build_apt_bytes(["APT:PatchUi"]),
        },
    )

    # First check composite dir with NO loose data/ini/ folder infers virtual_root_key="data/ini" from archives
    with workspace.WorkspaceSource(comp_dir, include_archives=True) as ws_no_loose_ini:
        assert ws_no_loose_ini._virtual_root_key == "data/ini"
        assert ws_no_loose_ini.mounted_archives == (
            base_arc.resolve(),
            patch_arc.resolve(),
            lang_arc.resolve(),
            lang_patch_arc.resolve(),
        )

    # Add loose disk overrides (overriding weapon.ini and hud.const) plus loose-only INI/UI files
    (comp_dir / "data" / "ini").mkdir(parents=True)
    (comp_dir / "data" / "apt").mkdir(parents=True)
    (comp_dir / "data" / "ini" / "weapon.ini").write_text(
        '#include "includes/arc_macros.inc"\n'
        '#include "../../../escape.inc"\n'
        "Weapon SharedWep\n    Damage = ARC_DMG\nEnd\n",
        encoding="utf-8",
    )
    (comp_dir / "data" / "ini" / "loose_only.ini").write_text(
        "GameData\n    MaxUnits = 10\nEnd\n", encoding="utf-8"
    )
    (comp_dir / "data" / "apt" / "hud.const").write_bytes(
        _build_const_bytes(["APT:LooseHud"])
    )
    (comp_dir / "data" / "apt" / "loose_only.apt").write_bytes(
        _build_apt_bytes(["APT:LooseOnly"])
    )

    with workspace.WorkspaceSource(comp_dir, include_archives=True) as ws:
        assert ws.mounted_archives == (
            base_arc.resolve(),
            patch_arc.resolve(),
            lang_arc.resolve(),
            lang_patch_arc.resolve(),
        )
        # ws.entries excludes .apt/.const; ws.ui_entries / list_ui_entries() includes them
        assert all(e.extension not in workspace.UI_EXTENSIONS for e in ws.entries)
        ui_by_key = {e.key: e for e in ws.ui_entries}
        assert set(ui_by_key.keys()) == {
            "data/apt/hud.const",
            "data/apt/loose_only.apt",
            "data/apt/patch_ui.apt",
        }
        assert ws.list_ui_entries(extensions=(".apt",)) == [
            ui_by_key["data/apt/loose_only.apt"],
            ui_by_key["data/apt/patch_ui.apt"],
        ]

        # Loose override of archive UI file increments override_count and clears source_archive
        assert ui_by_key["data/apt/hud.const"].override_count == 1
        assert ui_by_key["data/apt/hud.const"].disk_path is not None
        assert ui_by_key["data/apt/hud.const"].source_archive is None
        assert ui_by_key["data/apt/loose_only.apt"].override_count == 0
        assert (
            ui_by_key["data/apt/patch_ui.apt"].source_archive
            == lang_patch_arc.resolve()
        )

        # Loose override of weapon.ini (which was already overridden once across base->patch) gets override_count=2
        wep_entry = ws.resolve_entry_path("data/ini/weapon.ini")
        assert wep_entry is not None
        assert wep_entry.override_count == 2
        assert wep_entry.disk_path is not None
        assert wep_entry.source_archive is None

        loose_only_entry = ws.resolve_entry_path("data/ini/loose_only.ini")
        assert loose_only_entry is not None
        assert loose_only_entry.override_count == 0

        str_entry = ws.resolve_entry_path("data/lotr.str")
        assert str_entry is not None
        assert str_entry.source_archive == lang_patch_arc.resolve()
        assert str_entry.override_count == 1

        # Cross-layer #include from loose disk .ini -> .inc inside .big resolves cleanly; escape fails
        wep_doc = ws.parse_ini(wep_entry)
        inc_nodes = [n for n in wep_doc.items if isinstance(n, ini.IncludeNode)]
        res_arc, st_arc, _ = ws.resolve_include(inc_nodes[0], wep_entry)
        assert st_arc == "resolved"
        assert res_arc is not None
        assert res_arc.source_archive == base_arc.resolve()
        _, st_esc, _ = ws.resolve_include(inc_nodes[1], wep_entry)
        assert st_esc == "security_violation"

    # include_archives=False ignores .big archives completely
    with workspace.WorkspaceSource(comp_dir, include_archives=False) as ws_loose:
        assert ws_loose.mounted_archives == ()
        assert ws_loose.resolve_entry_path("data/lotr.str") is None
        assert {e.key for e in ws_loose.ui_entries} == {
            "data/apt/hud.const",
            "data/apt/loose_only.apt",
        }
        wep_loose = ws_loose.resolve_entry_path("data/ini/weapon.ini")
        assert wep_loose is not None
        assert wep_loose.override_count == 0


def test_ui_apt_const_scanning_and_corrupt_error_handling(tmp_path: Path) -> None:
    """Verify .apt/.const UI scanning across disk, BigArchive, BigOverlay, include_ui=False, and corrupt files."""
    # Single .big archive containing .str + .const + .apt
    single_big = _pack_big(
        tmp_path / "ui_single.big",
        {
            "lang\\lotr.str": (
                b'APT:MenuStart\n    "Start"\nEnd\nGUI:PanelTitle\n    "Title"\nEnd\n'
            ),
            "data\\apt\\main.const": _build_const_bytes(["$APT:MenuStart"]),
            "data\\apt\\panel.apt": _build_apt_bytes(["GUI:PanelTitle"]),
        },
    )
    single_idx = workspace.index_workspace(single_big)
    assert [e.key for e in single_idx.ui_entries] == [
        "data/apt/main.const",
        "data/apt/panel.apt",
    ]
    assert {r.key for r in single_idx.ui_str_references} == {
        "APT:MenuStart",
        "GUI:PanelTitle",
    }
    assert all(r.context == "ui" for r in single_idx.ui_str_references)

    # UI references satisfy trace_str_usage and prevent orphan_str_definitions
    ui_trace = workspace.trace_str_usage(single_idx, "APT:MenuStart")
    assert len(ui_trace.references) == 1
    assert ui_trace.references[0].context == "ui"
    assert (
        workspace.trace_str_usage(
            single_idx, "APT:MenuStart", include_ui=False
        ).references
        == ()
    )

    clean_report = workspace.analyze_workspace(single_idx, include_ui=True)
    assert clean_report.orphan_str_definitions == ()
    no_ui_report = workspace.analyze_workspace(single_idx, include_ui=False)
    assert {d.key for d in no_ui_report.orphan_str_definitions} == {
        "APT:MenuStart",
        "GUI:PanelTitle",
    }

    # BigOverlay with UI entry override
    ov_patch = _pack_big(
        tmp_path / "ui_patch.big",
        {
            "data\\apt\\main.const": _build_const_bytes(["APT:PatchedStart"]),
        },
    )
    ov_idx = workspace.index_workspace([single_big, ov_patch])
    assert {r.key for r in ov_idx.ui_str_references} == {
        "APT:PatchedStart",
        "GUI:PanelTitle",
    }

    # Corrupt .const pointer-aliasing bomb on disk: strict=False records FileIndexError, strict=True raises
    corrupt_ws = tmp_path / "corrupt_ui_ws"
    (corrupt_ws / "data" / "apt").mkdir(parents=True)
    (corrupt_ws / "data" / "apt" / "bomb.const").write_bytes(_build_const_bomb_bytes())
    (corrupt_ws / "data" / "apt" / "ok.apt").write_bytes(_build_apt_bytes(["APT:Ok"]))

    lenient_ui = workspace.index_workspace(corrupt_ws, strict=False)
    assert [e.entry.path for e in lenient_ui.parse_errors] == ["data/apt/bomb.const"]
    assert [r.key for r in lenient_ui.ui_str_references] == ["APT:Ok"]

    with pytest.raises(game_ui.GameUiSecurityError):
        workspace.index_workspace(corrupt_ws, strict=True)


def test_engine_reserved_str_allowlist_and_binary_scanning(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify engine-reserved .str allowlist, opt-in binary scanning, explicit binary_paths, and errors."""
    ws_root = tmp_path / "engine_bin_ws"
    (ws_root / "lang").mkdir(parents=True)
    (ws_root / "subdir_ignored").mkdir(parents=True)

    engine_keys = [
        "NETWORK:Ping",
        "FESL:Login",
        "WOL:Lobby",
        "CHAT:Say",
        "ERROR:Fatal",
        "VERSION:1",
        "NUMBER:Zero",
        "TIME:Sec",
        "SIDE:Men",
        "RANK:General",
        "RANK_ONE:Hero",
    ]
    user_keys = [
        "OBJECT:Unused",
        "GUI:Unused",
        "TOOLTIP:Unused",
        "OBJECT:FromGameDat",
        "GUI:FromDll",
        "TOOLTIP:FromExtraExe",
    ]
    str_lines = "".join(f'{k}\n    "Text"\nEnd\n' for k in (*engine_keys, *user_keys))
    (ws_root / "lang" / "lotr.str").write_text(str_lines, encoding="utf-8")

    # Empty-binary directory returns cleanly when scan_binaries=True
    idx_no_bins = workspace.index_workspace(ws_root)
    assert idx_no_bins.disk_root == ws_root.resolve()
    assert workspace.collect_all_str_references(idx_no_bins, scan_binaries=True) == []

    # Engine allowlist active by default vs disabled
    rep_allow = workspace.analyze_workspace(idx_no_bins, exclude_engine_str_keys=True)
    assert {d.key for d in rep_allow.orphan_str_definitions} == set(user_keys)

    rep_all = workspace.analyze_workspace(idx_no_bins, exclude_engine_str_keys=False)
    assert {d.key for d in rep_all.orphan_str_definitions} == {
        *engine_keys,
        *user_keys,
    }

    # Place root binaries (game.dat, engine.dll, broken.exe) + external explicit binary outside disk_root
    # Include duplicate key inside game.dat AND an undefined binary key (must NOT flag missing_str_references)
    (ws_root / "game.dat").write_bytes(
        b"\x00OBJECT:FromGameDat\x00OBJECT:FromGameDat\x00OBJECT:UndefinedBinaryOnly\x00"
    )
    (ws_root / "engine.dll").write_bytes(b"\x00GUI:FromDll\x00")
    broken_exe = ws_root / "broken.exe"
    broken_exe.write_bytes(b"\x00not_scanned_when_error\x00")
    ext_bin = tmp_path / "external_tool.exe"
    ext_bin.write_bytes(b"\x00TOOLTIP:FromExtraExe\x00")

    real_extract = game_ui.extract_apt_str_keys_from_file

    def _extract_with_broken(
        path: Path | str,
        *,
        categories: object = None,
    ) -> list[game_ui.AptStringReference]:
        if Path(path).resolve() == broken_exe.resolve():
            raise game_ui.GameUiError("Simulated unreadable binary")
        return real_extract(path, categories=categories)  # type: ignore[arg-type]

    monkeypatch.setattr(
        tracer_module, "extract_apt_str_keys_from_file", _extract_with_broken
    )

    # Additive union of scan_binaries=True + relative & absolute binary_paths (deduplicated)
    idx_bins = workspace.index_workspace(ws_root)
    bin_refs = workspace.collect_all_str_references(
        idx_bins,
        scan_binaries=True,
        binary_paths=["game.dat", ext_bin],
    )
    assert all(r.context == "binary" for r in bin_refs)
    assert [r.key for r in bin_refs] == [
        "GUI:FromDll",
        "OBJECT:FromGameDat",
        "OBJECT:UndefinedBinaryOnly",
        "TOOLTIP:FromExtraExe",
    ]
    assert any(r.source_entry.path == "game.dat" for r in bin_refs)
    assert any(r.source_entry.path == ext_bin.resolve().as_posix() for r in bin_refs)

    # analyze_workspace exempts binary-referenced keys from orphans and does NOT flag undefined binary keys as missing
    rep_bins = workspace.analyze_workspace(
        idx_bins,
        scan_binaries=True,
        binary_paths=[ext_bin],
    )
    assert {d.key for d in rep_bins.orphan_str_definitions} == {
        "OBJECT:Unused",
        "GUI:Unused",
        "TOOLTIP:Unused",
    }
    assert rep_bins.missing_str_references == ()

    # Archive-only index (disk_root is None) with explicit binary_paths
    arc_only = _pack_big(
        tmp_path / "str_only.big",
        {"lang\\lotr.str": b'TOOLTIP:FromExtraExe\n    "Tip"\nEnd\n'},
    )
    arc_idx = workspace.index_workspace(arc_only)
    assert arc_idx.disk_root is None
    arc_bin_trace = workspace.trace_str_usage(
        arc_idx,
        "TOOLTIP:FromExtraExe",
        binary_paths=[ext_bin],
    )
    assert len(arc_bin_trace.references) == 1
    assert arc_bin_trace.references[0].context == "binary"

    # Error paths: bare str / Path -> TypeError, missing explicit binary -> FileNotFoundError
    with pytest.raises(TypeError, match="binary_paths must be a sequence"):
        workspace.collect_all_str_references(
            idx_bins,
            binary_paths="game.dat",
        )
    with pytest.raises(TypeError, match="binary_paths must be a sequence"):
        workspace.collect_all_str_references(
            idx_bins,
            binary_paths=ext_bin,  # type: ignore[arg-type]
        )
    with pytest.raises(FileNotFoundError, match="Binary file not found"):
        workspace.collect_all_str_references(
            idx_bins,
            binary_paths=[tmp_path / "no_such_binary.exe"],
        )


def test_scoped_orphan_suppression_and_report_filter_all_13_fields(
    tmp_path: Path,
) -> None:
    """Verify automatic orphan suppression on narrowed indices and report_filter across all 13 report fields."""
    ws_root = tmp_path / "scoping_ws"
    ini_dir = ws_root / "data" / "ini"
    ini_dir.mkdir(parents=True)
    (ws_root / "lang").mkdir(parents=True)
    (ws_root / "data" / "scripts").mkdir(parents=True)

    # Base archive so data/ini/a.ini has override_count > 0 (shadowed_entries)
    _pack_big(
        ws_root / "01_base.big",
        {
            "data\\ini\\a.ini": b"Weapon ShadowBase\nEnd\n",
            "data\\ini\\b.ini": b"Weapon ShadowBaseB\nEnd\n",
        },
    )

    # Two orphan .inc files (one matching a.*, one matching b.*)
    (ini_dir / "a_orphan.inc").write_text("#define A_INC 1\n", encoding="utf-8")
    (ini_dir / "b_orphan.inc").write_text("#define B_INC 1\n", encoding="utf-8")

    # File A: exercises all INI-originating diagnostic categories + references UsedFromB
    (ini_dir / "a.ini").write_text(
        '#include "missing_a.inc"\n'
        "#define DUP_DEF 1\n"
        "Weapon UsedFromA\n"
        "    Damage = 10\n"
        "End\n"
        "Weapon OrphanWepA\n"
        "    Damage = 5\n"
        "End\n"
        "Object DupObj\n"
        "    Side = Men\n"
        "    DisplayName = OBJECT:MissingInA\n"
        "    CommandSet = MissingCmdA\n"
        "    WeaponSet\n"
        "        Weapon = PRIMARY UsedFromB\n"
        "    End\n"
        "    Draw = W3DScriptedModelDraw ModuleTag_Draw\n"
        "        AnimationState = IDLE\n"
        "            BeginScript\n"
        "                local bad = x % y\n"
        '                CurDrawableSetTransitionAnimState("TRANS_MissingA")\n'
        "            EndScript\n"
        "        End\n"
        "    End\n"
        "End\n"
        "End\n",  # triggers parse_errors on a.ini
        encoding="utf-8",
    )
    # File B: independent diagnostics + references UsedFromA (so UsedFromA is NOT an orphan in full analysis!)
    (ini_dir / "b.ini").write_text(
        '#include "missing_b.inc"\n'
        "#define DUP_DEF 2\n"
        "Weapon UsedFromB\n"
        "    Damage = 20\n"
        "End\n"
        "Weapon OrphanWepB\n"
        "    Damage = 7\n"
        "End\n"
        "Object DupObj\n"
        "    Side = Elves\n"
        "    DisplayName = OBJECT:MissingInB\n"
        "    CommandSet = MissingCmdB\n"
        "    WeaponSet\n"
        "        Weapon = PRIMARY UsedFromA\n"
        "    End\n"
        "    Draw = W3DScriptedModelDraw ModuleTag_Draw\n"
        "        AnimationState = IDLE\n"
        "            BeginScript\n"
        "                local bad2 = x % y\n"
        '                CurDrawableSetTransitionAnimState("TRANS_MissingB")\n'
        "            EndScript\n"
        "        End\n"
        "    End\n"
        "End\n"
        "End\n",
        encoding="utf-8",
    )
    (ws_root / "lang" / "a.str").write_text(
        'OBJECT:OrphanStrA\n    "A"\nEnd\nOBJECT:DupStr\n    "A"\nEnd\n',
        encoding="utf-8",
    )
    (ws_root / "lang" / "b.str").write_text(
        'OBJECT:OrphanStrB\n    "B"\nEnd\nOBJECT:DupStr\n    "B"\nEnd\n',
        encoding="utf-8",
    )

    # Narrowed index automatically suppresses cross-file orphans unless report_orphans=True
    narrow_idx = workspace.index_workspace(ws_root, filter_pattern="data/ini/a*")
    narrow_default = workspace.analyze_workspace(narrow_idx)
    assert narrow_default.orphan_includes == ()
    assert narrow_default.orphan_constructs == ()
    assert narrow_default.orphan_str_definitions == ()

    narrow_forced = workspace.analyze_workspace(narrow_idx, report_orphans=True)
    assert [e.path for e in narrow_forced.orphan_includes] == ["data/ini/a_orphan.inc"]
    # Because b.ini wasn't indexed, UsedFromA looks orphaned when forcing orphans on a narrowed index
    assert {c.args[0] for c in narrow_forced.orphan_constructs} == {
        "OrphanWepA",
        "UsedFromA",
    }

    # Full index with report_orphans=False suppresses orphans explicitly
    full_idx = workspace.index_workspace(ws_root)
    full_no_orphans = workspace.analyze_workspace(full_idx, report_orphans=False)
    assert full_no_orphans.orphan_includes == ()
    assert full_no_orphans.orphan_constructs == ()
    assert full_no_orphans.orphan_str_definitions == ()

    # Full index with report_filter keeps full cross-file visibility (UsedFromA is NOT falsely orphaned)
    # and filters all 13 WorkspaceDiagnosticReport fields cleanly.
    rep_a = workspace.analyze_workspace(full_idx, report_filter="data/ini/a.ini")
    assert [e.entry.path for e in rep_a.parse_errors] == ["data/ini/a.ini"]
    assert [r.source_entry.path for r in rep_a.unresolved_includes] == [
        "data/ini/a.ini"
    ]
    assert rep_a.orphan_includes == ()
    assert [c.args[0] for c in rep_a.orphan_constructs] == ["OrphanWepA"]
    assert rep_a.orphan_str_definitions == ()
    assert [m.target_name for m in rep_a.missing_construct_references] == [
        "MissingCmdA"
    ]
    assert [r.key for r in rep_a.missing_str_references] == ["OBJECT:MissingInA"]
    assert [d.name for d in rep_a.duplicate_constructs] == ["DupObj"]
    assert [d.name for d in rep_a.duplicate_defines] == ["DUP_DEF"]
    assert rep_a.duplicate_str_definitions == ()
    assert [s.entry.path for s in rep_a.shadowed_entries] == ["data/ini/a.ini"]
    assert [m.target_name for m in rep_a.missing_script_references] == [
        "TRANS_MissingA"
    ]
    assert len(rep_a.script_diagnostics) >= 1
    assert all(
        d.source_entry.path == "data/ini/a.ini" for d in rep_a.script_diagnostics
    )

    # Also verify report_filter matching .inc and .str files keeps only their corresponding diagnostics
    rep_inc = workspace.analyze_workspace(
        full_idx, report_filter="data/ini/a_orphan.inc"
    )
    assert [e.path for e in rep_inc.orphan_includes] == ["data/ini/a_orphan.inc"]
    assert rep_inc.duplicate_constructs == ()
    assert rep_inc.duplicate_defines == ()

    rep_str = workspace.analyze_workspace(full_idx, report_filter="lang/a.str")
    assert {s.key for s in rep_str.orphan_str_definitions} == {
        "OBJECT:DupStr",
        "OBJECT:OrphanStrA",
    }
    assert [d.key for d in rep_str.duplicate_str_definitions] == ["OBJECT:DupStr"]
    assert rep_str.parse_errors == ()
