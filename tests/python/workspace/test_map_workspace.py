"""
@file tests/python/workspace/test_map_workspace.py
@brief Tests for .map discovery, reference extraction, tracing, diagnostics, and incremental updates in lotm.workspace.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from pathlib import Path
from types import MappingProxyType

import pytest

from lotm.big import BigArchive, BigOverlay, pack_to_memory
from lotm.map import (
    MAX_MAP_UNCOMPRESSED_SIZE,
    MapAction,
    MapBuilder,
    MapError,
    MapObject,
    MapScript,
    MapScriptList,
    MapScriptParam,
    MapSecurityError,
)
from lotm.workspace import (
    MAP_EXTENSIONS,
    WorkspaceCancelledError,
    WorkspaceIndex,
    WorkspaceProgress,
    WorkspaceSource,
    analyze_workspace,
    collect_all_str_references,
    trace_construct_usage,
    trace_str_usage,
)


def _build_map_with_refs(
    *,
    object_name: str = "GondorMapHero",
    terrain_name: str = "GrassShire01",
    str_key: str = "MAP:HeroBanner",
    compressed: bool = True,
) -> bytes:
    """Build a synthetic .map referencing an Object, Terrain texture, and STR key."""
    action = MapAction()
    action.version = 3
    action.opcode = 1
    action.name = "NAMED_DISPLAY_TEXT"
    action.params = [
        MapScriptParam(param_type=5, string_value=str_key),
    ]
    script = MapScript()
    script.name = "ShowBanner"
    script.actions = [action]
    script_list = MapScriptList()
    script_list.scripts = [script]

    return (
        MapBuilder(8, 8, 1)
        .set_terrain_textures([terrain_name])
        .add_object(MapObject(type_name=object_name, x=10.0, y=20.0))
        .set_scripts([script_list, MapScriptList(), MapScriptList()])
        .build_bytes(compressed=compressed)
    )


def test_workspace_source_map_discovery_and_extraction(tmp_path: Path) -> None:
    """Verify MAP_EXTENSIONS separation across disk, composite, archive, overlay, and overrides."""
    assert MAP_EXTENSIONS == (".map",)
    map_bytes = _build_map_with_refs()
    override_bytes = _build_map_with_refs(
        object_name="OverrideHero", terrain_name="SnowErebor01"
    )

    disk_dir = tmp_path / "ws"
    (disk_dir / "maps" / "disk").mkdir(parents=True)
    (disk_dir / "data" / "ini").mkdir(parents=True)
    (disk_dir / "data" / "ini" / "unit.ini").write_text(
        "Object GondorMapHero\n  Side = Men\nEnd\n", encoding="utf-8"
    )
    (disk_dir / "maps" / "disk" / "a.map").write_bytes(map_bytes)

    # Disk source keeps .map out of text-AST entries
    with WorkspaceSource(
        disk_dir,
        overrides={
            "maps/override/b.map": override_bytes,
            "maps/disk/a.map": override_bytes,
        },
    ) as ws:
        assert all(e.extension != ".map" for e in ws.entries)
        assert [e.key for e in ws.map_entries] == [
            "maps/disk/a.map",
            "maps/override/b.map",
        ]
        assert len(ws.list_map_entries(filter_pattern="*override*")) == 1
        ov_entry = ws.list_map_entries(filter_pattern="*override*")[0]
        refs = ws.extract_map_references(ov_entry, include_terrain=True)
        assert "OverrideHero" in refs.objects
        assert "SnowErebor01" in refs.terrain_textures
        with pytest.raises(ValueError, match="between 1 and"):
            ws.extract_map_references(ov_entry, max_bytes=-1)
        with pytest.raises(TypeError, match="integer or None"):
            ws.extract_map_references(ov_entry, max_bytes=True)
        with pytest.raises(ValueError, match="between 1 and"):
            ws.extract_map_references(ov_entry, max_bytes=MAX_MAP_UNCOMPRESSED_SIZE + 1)
        with pytest.raises(MapSecurityError):
            ws.extract_map_references(ov_entry, max_bytes=16)

    # Composite disk + .big archive + BigOverlay + BigArchive direct
    arc_path = disk_dir / "maps.big"
    arc_path.write_bytes(pack_to_memory({"maps/arc/c.map": map_bytes}))

    with WorkspaceSource(disk_dir, include_archives=True) as comp_ws:
        keys = [e.key for e in comp_ws.map_entries]
        assert keys == ["maps/arc/c.map", "maps/disk/a.map"]
        disk_entry = comp_ws.list_map_entries(filter_pattern="*disk*")[0]
        assert "GondorMapHero" in comp_ws.extract_map_references(disk_entry).objects
        arc_entry = comp_ws.list_map_entries(filter_pattern="*arc*")[0]
        assert "GondorMapHero" in comp_ws.extract_map_references(arc_entry).objects

    with BigArchive(arc_path) as arc, WorkspaceSource(arc) as arc_ws:
        assert [e.key for e in arc_ws.map_entries] == ["maps/arc/c.map"]

    with BigOverlay.from_archives([arc_path]) as ov, WorkspaceSource(ov) as ov_ws:
        assert [e.key for e in ov_ws.map_entries] == ["maps/arc/c.map"]


def test_workspace_index_tracing_diagnostics_and_incremental_update(
    tmp_path: Path,
) -> None:
    """Verify WorkspaceIndex .map indexing, cancellation, tracing, orphan suppression, and update_entry."""
    ws_dir = tmp_path / "mod"
    (ws_dir / "data" / "ini").mkdir(parents=True)
    (ws_dir / "lang").mkdir(parents=True)
    (ws_dir / "maps" / "demo").mkdir(parents=True)

    (ws_dir / "data" / "ini" / "unit.ini").write_text(
        "Object GondorMapHero\n  Side = Men\nEnd\n"
        "Object UnusedHero\n  Side = Men\nEnd\n",
        encoding="utf-8",
    )
    (ws_dir / "lang" / "lotr.str").write_text(
        'MAP:HeroBanner\n  "Hero Banner"\nEnd\n',
        encoding="utf-8",
    )
    good_map = _build_map_with_refs(
        object_name="GondorMapHero",
        terrain_name="GrassShire01",
        str_key="MAP:HeroBanner",
    )
    (ws_dir / "maps" / "demo" / "good.map").write_bytes(good_map)
    (ws_dir / "maps" / "demo" / "bad.map").write_bytes(b"NOT_A_VALID_MAP")

    # Lenient mode records parse error without aborting
    seen_progress: list[WorkspaceProgress] = []

    def _record_progress(progress: WorkspaceProgress) -> bool:
        seen_progress.append(progress)
        return True

    idx = WorkspaceIndex.from_source(
        ws_dir,
        strict=False,
        progress_callback=_record_progress,
    )
    assert any(e.entry.key == "maps/demo/bad.map" for e in idx.parse_errors)
    assert "maps/demo/good.map" in idx.map_references
    assert isinstance(idx.map_references, MappingProxyType)
    with pytest.raises(TypeError):
        idx.map_references["x"] = idx.map_references["maps/demo/good.map"]  # type: ignore[index]
    assert len(idx.map_str_references) == 1
    assert idx.map_str_references[0].context == "map"
    assert any(p.current_file.endswith("good.map") for p in seen_progress)

    # Strict mode raises on corrupt .map
    with pytest.raises(MapError):
        WorkspaceIndex.from_source(ws_dir, strict=True)

    # Cooperative cancellation fires during .map indexing
    def _cancel_on_map(progress: WorkspaceProgress) -> bool:
        return not progress.current_file.endswith(".map")

    with pytest.raises(WorkspaceCancelledError):
        WorkspaceIndex.from_source(ws_dir, progress_callback=_cancel_on_map)

    # Construct and STR tracing include .map references by default, and exclude them when include_maps=False
    trace = trace_construct_usage(idx, "GondorMapHero")
    assert any(r.context == "map" for r in trace.references)
    trace_no_maps = trace_construct_usage(idx, "GondorMapHero", include_maps=False)
    assert all(r.context != "map" for r in trace_no_maps.references)

    all_str = collect_all_str_references(idx)
    assert any(r.key == "MAP:HeroBanner" and r.context == "map" for r in all_str)
    all_str_no_maps = collect_all_str_references(idx, include_maps=False)
    assert all(r.context != "map" for r in all_str_no_maps)

    str_trace = trace_str_usage(idx, "MAP:HeroBanner")
    assert any(r.context == "map" for r in str_trace.references)
    str_trace_no_maps = trace_str_usage(idx, "MAP:HeroBanner", include_maps=False)
    assert all(r.context != "map" for r in str_trace_no_maps.references)

    # analyze_workspace protects .map-referenced Object and .str definitions from orphan flags
    report = analyze_workspace(idx, orphan_construct_classes=("Object",))
    orphan_names = {d.args[0] for d in report.orphan_constructs}
    assert "GondorMapHero" not in orphan_names
    assert "UnusedHero" in orphan_names
    orphan_str_keys = {d.key for d in report.orphan_str_definitions}
    assert "MAP:HeroBanner" not in orphan_str_keys

    report_no_maps = analyze_workspace(
        idx, orphan_construct_classes=("Object",), include_maps=False
    )
    orphan_names_no_maps = {d.args[0] for d in report_no_maps.orphan_constructs}
    assert "GondorMapHero" in orphan_names_no_maps
    orphan_str_keys_no_maps = {d.key for d in report_no_maps.orphan_str_definitions}
    assert "MAP:HeroBanner" in orphan_str_keys_no_maps

    # Incremental update_entry handles new, valid, and corrupt .map entries
    updated_map = _build_map_with_refs(
        object_name="UnusedHero",
        terrain_name="GrassShire01",
        str_key="MAP:UpdatedKey",
    )
    idx.update_entry("maps/demo/added.map", updated_map)
    assert "maps/demo/added.map" in idx.map_references
    assert any(r.key == "MAP:UpdatedKey" for r in idx.map_str_references)

    idx.update_entry("maps/demo/bad.map", b"STILL_BAD")
    assert any(e.entry.key == "maps/demo/bad.map" for e in idx.parse_errors)
    assert "maps/demo/bad.map" not in idx.map_references

    # Fix the bad map and confirm its parse error clears
    idx.update_entry("maps/demo/bad.map", good_map)
    assert not any(e.entry.key == "maps/demo/bad.map" for e in idx.parse_errors)

    # Strict update_entry raises on corrupt .map bytes
    strict_idx = WorkspaceIndex.from_source(
        ws_dir, filter_pattern="good.map", strict=True
    )
    with pytest.raises(MapError):
        strict_idx.update_entry("maps/demo/corrupt.map", b"CORRUPT")
