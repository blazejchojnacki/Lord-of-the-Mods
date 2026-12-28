# Lord-of-the-Mods
# `lotm.map` — EA SAGE `.map` & World Data API

[← Back to Python API Reference](../python-api.md) | [`lotm.big`](big.md) | [`lotm.pipeline`](pipeline.md) | [`lotm.workspace`](workspace.md)

The `lotm.map` package provides a native C++20 `EAR\0` RefPack codec, handle-free `CkMp` chunk container, lossless binary `Dict` encoder/decoder, fast-path cross-file reference extractor, world/script decoders and mutators, BFME2/BFME1 programmatic `MapBuilder`, terrain/minimap renderers, zero-dependency PNG/TGA exporters, batch inspection diagnostics, and the action-first `lotm map check/fix/inspect` CLI. See [CLI Reference](../cli.md#15-validating-maps-lotm-map-check) for terminal usage.

---

## Constants, Limits & Exceptions

* **Security & Format Constants** (all exported directly on `lotm.map`):
  * **`MAX_MAP_COMPRESSED_SIZE`**: `128 MiB` (`134_217_728` bytes).
  * **`MAX_MAP_UNCOMPRESSED_SIZE`**: `256 MiB` (`268_435_456` bytes).
  * **`MAX_MAP_AMPLIFICATION_RATIO`**: `64` (verified `Failed = 0` across 115 BFME1 and 67 BFME2 retail maps).
  * **`MAX_MAP_AMPLIFICATION_FLOOR`**: `16 MiB` (`16_777_216` bytes — exempts small sparse outputs from ratio rejection while still bounding total output size).
  * **`MAX_MAP_CHUNK_DEPTH`**: `32` (enforced iteratively during parsing, serialisation, and script scanning).
  * **`MAX_MAP_TOC_ENTRIES`**: `65_536`.
  * **`MAX_MAP_TOC_ID`**: `0x00FFFFFF` (24-bit SAGE packed-key limit).
  * **`SCRIPT_PARAM_COORD3D`**: `16` (`0x10`).
  * **`MAX_BLEND_TEXTURE_CLASSES`**: `4_096`.
* **`MapDictValue`**: Python `TypeAlias` (`bool | int | float | str`).
* **Exception Hierarchy** (all inherit from `MapError(ValueError)`):
  * **`MapError`**: Base exception for all `lotm.map` operations.
  * **`MapParseError`**: Malformed `EAR\0` / RefPack stream, invalid `CkMp` headers, truncated chunks, invalid UTF-8, or type/bounds mismatches.
  * **`MapIoError`**: Missing, unreadable, or locked `.map` files on disk.
  * **`MapSecurityError`**: Size, amplification, TOC count/ID, or chunk/script nesting depth limits exceeded.
  * **`MapValidationError`**: Semantic validation errors (for example, `MapBuilder` side/`script_lists` or side/`build_lists` count mismatches).

---

## High-Level Loaders, RefPack & Reference Extraction

### `open_map(source, *, max_bytes=None) -> MapFile`
Opens and parses an EA SAGE `.map` file from disk (`str | os.PathLike[str]`) or a zero-copy `Buffer` (`bytes`, `bytearray`, `memoryview`). The returned `MapFile` is **handle-free** (matching `ConstructFile`, `StrDocument`, and `LuaDocument`): OS file mappings opened during disk reads are released immediately before `open_map()` returns. Optional `max_bytes` (`1..MAX_MAP_UNCOMPRESSED_SIZE`, booleans rejected with `TypeError`) bounds both compressed input and uncompressed `CkMp` sizes.

### `save_map(map_file, output_path, *, compressed=False, create_parents=True) -> Path`
Serialises `map_file` (`CkMp` or `EAR\0` RefPack-compressed when `compressed=True`) and writes atomically via `lotm._io.write_atomic_bytes()`. Rejects `\x00` and NTFS Alternate Data Streams (`:` in filename) with `ValueError`.

### `is_ear_compressed(data) -> bool`
Returns `True` when `data` begins with the 4-byte ASCII magic `b"EAR\x00"`.

### `decompress_map(source, *, max_bytes=None) -> bytes` / `compress_map(source, *, max_bytes=None) -> bytes`
High-level format-normalising helpers over file paths or buffers. `compress_map()` decompresses and validates already-compressed `EAR\0` inputs first so outputs are never double-wrapped. Low-level `decompress_refpack(data, *, max_bytes=None)` and `compress_refpack(data)` operate directly on raw buffers.

### `extract_map_references(source, *, include_terrain=True, max_bytes=None) -> MapReferenceSet`
Stateless zero-copy scanner skipping terrain, lighting, water, and camera chunks (`cur += data_size`) without allocating `MapChunk` trees. Returns `MapReferenceSet` with sorted, deduplicated lists: `objects`, `audio_events`, `upgrades`, `sciences`, `special_powers`, `terrain_textures`, `string_keys`, `waypoint_names`, `object_names`, and `original_owners`.

---

## Core Container, World, Script & Terrain Types

* **`MapFile`** (handle-free):
  * Metadata & raw access: `was_compressed`, `compressed_size`, `uncompressed_size`, `raw_ckmp_bytes`, `toc`, `toc_map`, `name_to_id`, `chunks`, `find_chunk(name)`, `ensure_toc_entry(name)`, `encode_dict_entries(entries)`, `serialize_ckmp()`, `to_bytes(compressed=False)`.
  * Lossless roundtrip: untouched chunks retain raw payloads and existing TOC IDs verbatim; parsed pure containers (`ObjectsList`, `MPPositionList`, `PlayerScriptsList`, `ScriptList`, `OrCondition`, `LibraryMapLists`) keep children without duplicating raw parent bytes.
  * Domain accessors/mutators: `world_info()`/`set_world_info()`, `objects()`/`set_objects()`, `sides_list()`/`set_sides_list()`, `teams()`/`set_teams()`, `build_lists()`/`set_build_lists()`, `triggers()`, `trigger_areas()`/`set_trigger_areas()`, `polygon_triggers()`/`set_polygon_triggers()`, `waypoints()`, `waypoint_links()`/`set_waypoint_links()`, `mp_positions()`/`set_mp_positions()`, `skybox_settings()`/`set_skybox_settings()`, `environment_data()`/`set_environment_data()`, `global_lighting()`/`set_global_lighting()`, `player_scripts()`/`set_player_scripts()`, `heightmap()`, `blend_tile_data()`.
* **Supporting Data Types:** `TocEntry`, `MapChunk`, `MapDictValueType` (`Bool`, `Int`, `Real`, `AsciiString`, `UnicodeString`), `MapDictEntry`, `MapPoint3D`, `MapObject`, `MapBuildListItem`, `MapSide`, `MapSidesList`, `MapTeam`, `MapBuildListEntry`, `MapTriggerPolygon`, `MapWaypoint`, `MapWaypointLink`, `MapMPPositionInfo`, `MapSkyboxSettings`, `MapEnvironmentData`, `MapGlobalLighting`, `MapScriptParam` (`.is_coord3d`), `MapCondition`, `MapAction`, `MapScript` (`.disassemble()`), `MapScriptGroup`, `MapScriptList`, `MapBorderRect`, `MapHeightData` (`.to_grayscale_u8(normalize=True, flip_y=True)`, `.to_rgba_u8(normalize=True, flip_y=True)`), `MapTextureClass`, `MapBlendTileData` (`.to_minimap_rgba_u8(heightmap=None, flip_y=True)`).
* **North-Up Orientation:** EA SAGE stores heightmap and terrain rows south-to-north (`y = 0` is the southern edge). The native renderers (`to_grayscale_u8()`, `to_rgba_u8()`, `to_minimap_rgba_u8()`) default to `flip_y=True` to emit north-up images; pass `flip_y=False` to preserve raw south-to-north row order.
* **Standalone Helpers:** `decode_dict()`, `disassemble_script()`, `disassemble_scripts()`, `decode_heightmap()`, `decode_blend_tile_data()`.

---

## Programmatic Map Authoring (`MapBuilder`)

`MapBuilder(width, height, border=16, profile=MapProfile.Bfme2)` (and convenience factory `create_map_builder(width, height, *, border=16, profile="bfme2")`, accepting `MapProfileInput = MapProfile | str`) generates playable `"CkMp"` (or `EAR\0`-compressed) maps from scratch for both **`MapProfile.Bfme2`** (default: `BlendTileData v18`, `GlobalLighting v8`, `PlayerScriptsList v1`, `Script v4`, `TriggerAreas v1`) and **`MapProfile.Bfme1`** (`BlendTileData v15`, `GlobalLighting v7`, `PlayerScriptsList v5`, `Script v2`, `PolygonTriggers v5`, `SkyboxSettings v1`).

Fluent setters: `set_name()`, `set_description()`, `set_world_info()`, `set_flat_elevation()`, `set_elevations()`, `set_terrain_textures()`, `set_tile_indices()`, `add_player_start()`, `add_object()`, `add_side()`, `add_team()`, `add_trigger()`, `add_waypoint_link()`, `set_scripts()`, `set_build_lists()`, `set_environment()`, `set_skybox()`, `set_global_lighting()`, finishing with `.build() -> MapFile` or `.build_bytes(compressed=False) -> bytes`. If explicit `script_lists` or `build_lists` counts do not match the side count, `.build()` and `.build_bytes()` raise `MapValidationError`; when `build_lists` are omitted, faction names are derived from each side's `"playerFaction"` property.

---

## Zero-Dependency PNG & TGA Exporters (`lotm.map.exporter`)

To preserve `lotm`'s zero-runtime-dependency wheel contract (no Pillow dependency), `src/lotm/map/exporter.py` uses Python stdlib `zlib` and `struct`:

* **`encode_png(width, height, pixels, *, color_type=2, flip_y=False) -> bytes`**: Deterministic 8-bit PNG writer (`color_type`: `0` grayscale, `2` RGB, `6` RGBA; dimensions `1..0x7FFFFFFF`; rejects `bool`/non-`int` with `TypeError`; optional `flip_y` reverses rows before encoding).
* **`encode_tga(width, height, pixels, *, channels=4, top_down=True, flip_y=False) -> bytes`**: Uncompressed TGA writer (`channels`: `1`, `3` RGB→BGR, `4` RGBA→BGRA; dimensions `1..65535`; optional `flip_y` reverses rows before encoding).
* **`export_heightmap(elevations, width, height, output_path, *, image_format=None, normalize=True, is_16bit=True, top_down=True, flip_y=None) -> Path`**: Writes grayscale PNG or TGA atomically. Raw integer sequences (`Sequence[int]`) default to `flip_y=True` to convert south-to-north SAGE rows to north-up images, whereas pre-rendered byte buffers (`Buffer`, such as `to_grayscale_u8()`) default to `flip_y=False` to avoid double-flipping.
* **`export_minimap(pixels, width, height, output_path, *, channels=4, image_format=None, top_down=True, flip_y=False) -> Path`**: Writes RGB/RGBA minimap PNG or TGA atomically (defaults to `flip_y=False` for pre-rendered north-up buffers).

Both file exporters reject `\x00` and NTFS Alternate Data Streams (`:` in filename) with `ValueError` and clean up temporary `.lotm_tmp` files on failure.

---

## Diagnostics (`inspect_map`, `scan_maps`)

* **`inspect_map(source, *, label=None, max_bytes=None) -> MapInspectionReport`**: Read-only structural validator returning `valid`, compression/size metadata, `toc_count`, `top_chunk_count`, `chunk_versions`, `width`/`height`/`border_size`, `object_count`, `waypoint_count`, `trigger_count`, `script_list_count`, `script_count`, `texture_count`, and `errors`.
* **`scan_maps(target, *, recursive=True, max_bytes=None) -> list[MapInspectionReport]`**: Batch validator over a single `.map` file or directory, sorted deterministically by normalised path.

---

## Confirmed Retail Binary Format Summary (BFME1 & BFME2 Corpus)

Verified across **115/115 BFME1** and **67/67 BFME2** retail `.map` files (`Failed = 0` at `MAX_MAP_AMPLIFICATION_RATIO = 64`):

* **Container & `Dict`:** Optional `"EAR\0"` + `u32` LE uncompressed size + EA RefPack (`flag1 == 0xFB`), decompressing to `"CkMp"` + `u32` LE `toc_count` + `(u8 len, ASCII, u32 LE id)` pairs + `[u32 id, u16 version, u32 data_size, payload]` chunks. Binary `Dict`: `u16 pair_count` + `(u32 (key_id << 8) | type, value)` with `0=BOOL`, `1=INT`, `2=REAL`, `3=ASCII_STRING`, `4=UNICODE_STRING` (BOM-less UTF-16LE).
* **Top-Level Chunks:** `SidesList v6`, `Teams v1`, `BuildLists v1`, `WaypointsList v1`, and `PlayerScriptsList v1/v5` are **separate top-level chunks** (not nested inside `SidesList`). `MPPositionList v0` holds 8 × `MPPositionInfo v1` (`11 B` each). `LibraryMapLists v1` is a pure container of `LibraryMaps v1`.
* **`HeightMapData v5`:** `20 + border_count * 8` byte header + 16-bit `uint16_t` LE elevations (`2.00 B/cell`).
* **`BlendTileData`:** Grid prefix before `TextureClass` header: `v14` = `4 + 14*W*H + 4*ceil(W/8)*H`; `v15` (BFME1) = `4 + 14*W*H + 5*ceil(W/8)*H` (`bitfields[0]` active); `v18` (BFME2) = `4 + 15*W*H + 6*ceil(W/8)*H` (`bitfields[5]` active). Tail: `(num_blended_tiles - 1) * 18 + (num_cliff_info - 1) * 38 + 8` bytes.
* **Triggers & Lighting:** `TriggerAreas v1` (BFME2, `f32` x/y points); `PolygonTriggers v5` (BFME1 + shellmap, water textures + `i32` x/y/z points); `GlobalLighting v7` (`1,348 B`) / `v8` (`1,360 B`, +3 × `f32`); `SkyboxSettings v1` (`32 B`); `EnvironmentData v3`.
* **Scripts:** `ScriptGroup v3` and `Script v2` (BFME1) / `v4` (BFME2) store mixed binary headers followed by child chunks (`OrCondition`, `Condition v4/v6`, `ScriptAction v2/v3`, `ScriptActionFalse v2/v3`). `COORD3D` parameter type is **`16` (`0x10`)** (3 × `f32`).

