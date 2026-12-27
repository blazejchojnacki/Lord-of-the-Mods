"""
@file tests/python/pipeline/test_map_pipeline.py
@brief Tests for open_map_from_big, MapStage, and ArchiveEditor.open_map/edit_map integration.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lotm.big import BigArchive, BigOverlay, pack_to_memory
from lotm.map import (
    MapBuilder,
    MapFile,
    MapObject,
    MapParseError,
    MapSecurityError,
    open_map,
)
from lotm.pipeline import (
    ArchiveEditor,
    MapStage,
    open_ini_from_big,
    open_lua_from_big,
    open_map_from_big,
    open_str_from_big,
    transform_archive,
)


def _make_archive_with_map(
    path: Path, *, compressed: bool = True, entry_name: str = "maps/demo/demo.map"
) -> Path:
    """Create a synthetic .big archive containing a single generated .map entry."""
    raw_map = (
        MapBuilder(8, 8, 1)
        .set_name("DemoMap")
        .set_terrain_textures(["GrassShire01"])
        .add_object(MapObject(type_name="GondorArcher", x=10.0, y=20.0))
        .build_bytes(compressed=compressed)
    )
    arc_bytes = pack_to_memory({entry_name: raw_map})
    path.write_bytes(arc_bytes)
    return path


def test_open_map_from_big_sources_and_validation(tmp_path: Path) -> None:
    """Verify open_map_from_big across path, BigArchive, BigOverlay, and error paths."""
    arc_path = _make_archive_with_map(tmp_path / "maps.big", compressed=True)

    mf_path = open_map_from_big(arc_path, "MAPS/DEMO/DEMO.MAP")
    assert mf_path.was_compressed
    assert mf_path.heightmap() is not None

    with BigArchive(arc_path) as arc:
        mf_arc = open_map_from_big(arc, "maps\\demo\\demo.map")
        assert len(mf_arc.objects()) == 1

    with BigOverlay.from_archives([arc_path]) as ov:
        mf_ov = open_map_from_big(ov, "maps/demo/demo.map")
        assert mf_ov.objects()[0].type_name == "GondorArcher"

    with pytest.raises(MapParseError, match="Expected a '.map'"):
        open_map_from_big(arc_path, "data/ini/object.ini")
    with pytest.raises(TypeError, match="integer or None"):
        open_map_from_big(arc_path, "maps/demo/demo.map", max_bytes=True)
    with pytest.raises(ValueError, match="between 1 and"):
        open_map_from_big(arc_path, "maps/demo/demo.map", max_bytes=0)
    with pytest.raises(MapSecurityError):
        open_map_from_big(arc_path, "maps/demo/demo.map", max_bytes=16)

    for bad_bool in (True, False):
        with pytest.raises(TypeError, match="integer or None"):
            open_ini_from_big(arc_path, "maps/demo/demo.map", max_bytes=bad_bool)
        with pytest.raises(TypeError, match="integer or None"):
            open_str_from_big(arc_path, "maps/demo/demo.map", max_bytes=bad_bool)
        with pytest.raises(TypeError, match="integer or None"):
            open_lua_from_big(arc_path, "maps/demo/demo.map", max_bytes=bad_bool)


def test_map_stage_and_transform_archive(tmp_path: Path) -> None:
    """Verify MapStage matching, mutation, compression control, and transform_archive."""
    arc_path = _make_archive_with_map(tmp_path / "maps.big", compressed=False)
    out_path = tmp_path / "maps_out.big"

    stage = MapStage(
        mutator=lambda mf: mf.set_objects(
            [MapObject(type_name="RohanPeasant", x=1.0, y=2.0)]
        ),
        compressed=True,
    )
    assert stage.matches("MAPS/DEMO/DEMO.MAP")
    assert not stage.matches("data/ini/object.ini")

    result = transform_archive(arc_path, out_path, stages=[stage])
    assert result.modified_entries == ["maps\\demo\\demo.map"]

    mf = open_map_from_big(out_path, "maps/demo/demo.map")
    assert mf.was_compressed
    assert mf.objects()[0].type_name == "RohanPeasant"

    # compressed=None preserves original compression flag and raw bytes verbatim on no-op
    preserve = MapStage()
    rebuilt = preserve.apply("maps/demo/demo.map", mf.to_bytes(compressed=False))
    assert not open_map(rebuilt).was_compressed

    orig_compressed = mf.to_bytes(compressed=True)
    assert preserve.apply("maps/demo/demo.map", orig_compressed) == orig_compressed


def test_archive_editor_map_lifecycle_and_dirty_tracking(tmp_path: Path) -> None:
    """Verify ArchiveEditor.open_map/edit_map caching, dirty tracking, discard, and save."""
    arc_path = _make_archive_with_map(tmp_path / "maps.big", compressed=True)
    out_path = tmp_path / "patched.big"

    with ArchiveEditor(arc_path) as editor:
        with pytest.raises(MapParseError, match="Expected a '.map'"):
            editor.open_map("data/ini/bad.ini")
        with pytest.raises(TypeError, match="integer or None"):
            editor.open_map("maps/demo/demo.map", max_bytes=True)
        with pytest.raises(MapSecurityError):
            editor.open_map("maps/demo/demo.map", max_bytes=16)

        mf1 = editor.open_map("maps/demo/demo.map")
        mf2 = editor.open_map("MAPS\\DEMO\\DEMO.MAP")
        assert mf1 is mf2
        assert not editor.has_changes
        assert not editor.is_staged("maps/demo/demo.map")
        assert editor.staged_entries == []
        assert open_map(editor.preview_entry_bytes("maps/demo/demo.map")).was_compressed

        # No-op MapStage on a compressed map preserves raw bytes without dirtying editor
        editor.apply_stage(MapStage())
        assert not editor.has_changes

        # Toggling compression override back to original state clears dirty flag
        editor.edit_map("maps/demo/demo.map", lambda _mf: None, compressed=False)
        assert editor.has_changes
        editor.edit_map("maps/demo/demo.map", lambda _mf: None, compressed=True)
        assert not editor.has_changes

        # Unchanged map falls through _read_current_bytes cleanly
        rebuilt_clean = editor.to_memory()
        assert isinstance(rebuilt_clean, bytes)

        # Mutate via edit_map and flip compression to uncompressed
        def _rename(mf: MapFile) -> None:
            objs = mf.objects()
            objs[0].type_name = "ElfArcher"
            mf.set_objects(objs)

        editor.edit_map("maps/demo/demo.map", _rename, compressed=False)
        assert editor.has_changes
        assert editor.is_staged("maps/demo/demo.map")
        assert editor.staged_entries == ["maps\\demo\\demo.map"]
        preview = open_map(editor.preview_entry_bytes("maps/demo/demo.map"))
        assert not preview.was_compressed
        assert preview.objects()[0].type_name == "ElfArcher"
        # Exercise _read_current_bytes dirty map branch via apply_stage
        applied = editor.apply_stage(MapStage(compressed=False))
        assert applied == ["maps\\demo\\demo.map"]

        editor.save(out_path)

    saved = open_map_from_big(out_path, "maps/demo/demo.map")
    assert not saved.was_compressed
    assert saved.objects()[0].type_name == "ElfArcher"

    # Cover raw override open_map, added map, discard, clear_staged, and remove
    with ArchiveEditor(arc_path) as editor:
        extra_raw = MapBuilder(8, 8, 1).set_name("Extra").build_bytes(compressed=False)
        editor.put_bytes("maps/extra/extra.map", extra_raw)
        extra_mf = editor.open_map("maps/extra/extra.map")
        assert not extra_mf.was_compressed
        assert editor.is_staged("maps/extra/extra.map")
        assert "maps\\extra\\extra.map" in editor.staged_entries

        # Save patch with newly added map entry
        patch_bytes = editor.to_patch_memory()
        patch_path = tmp_path / "patch.big"
        patch_path.write_bytes(patch_bytes)
        with BigArchive(patch_path) as patch_arc:
            assert any(
                e.name.lower() == "maps\\extra\\extra.map"
                for e in patch_arc.get_entries()
            )

        assert editor.discard("maps/extra/extra.map")
        assert not editor.has_changes
        assert editor.open_map("maps/demo/demo.map") is not None
        assert editor.remove("maps/demo/demo.map")
        assert editor.has_changes
        editor.clear_staged()
        assert not editor.has_changes
