# Lord-of-the-Mods
# Roadmap

Architectural direction, completed capabilities, and planned feature tracks for **Lord of the Mods (`lotm`)**.

> **Versioning Policy:** Released history is recorded in [`docs/CHANGELOG.md`](CHANGELOG.md). Planned tracks below are intentionally version-less so priorities can shift cleanly without rewriting roadmap milestones. During `0.y.z` pre-1.0 development, breaking architectural cleanups are preferred over accumulating legacy aliases.

---

## Architectural Principles

1. **Layered, Acyclic Domains:** Keep format parsers (`lotm.big`, `lotm.ini`, `lotm.strings`, `lotm.lua`, `lotm.game_ui`, `lotm.map`), core hashing & deployment (`lotm.hash`, `lotm.modstack`), cross-file read-only analysis (`lotm.workspace`), archive execution (`lotm.pipeline`), and high-level authoring/refactoring (`lotm.curator`) strictly decoupled over a shared `lotm_core` foundation.
2. **Zero-Copy & Heap Stability:** Parse directly over Win32 memory-mapped pages (`MMapFile`) and Python Buffer Protocol spans (`bytes`, `bytearray`, `memoryview`) using `std::string_view`, while preserving live Python AST reference validity via `StableVector<T>` (favoring zero-retirement positional operations and `.clone()` over unsafe in-place compaction).
3. **Resilient & Secure by Default:** Enforce strict Zip-Slip, NTFS/ADS, symlink/reparse-point, Zip-Bomb, nesting-depth, file-size, virtual-chroot `#include`, and 32-bit SAGE buffer bounds guards, while supporting non-strict diagnostic modes for third-party mod corpora.
4. **Formal Library, Thematic GUI:** Keep `lotm` package names formal and self-descriptive (`big`, `ini`, `strings`, `lua`, `game_ui`, `map`, `hash`, `modstack`, `pipeline`, `workspace`, `curator`) while reserving thematic branding for downstream GUI applications (*Forge*).
5. **Action-First CLI Symmetry:** Standardize text- and asset-domain CLIs around `check` (strictly read-only), `fix` (mutating, supporting `--dry-run` and help-by-default), and `inspect` (structural summary).

---

## Completed Foundations

* **Core C++20 Infrastructure & Packaging (`lotm_core` / `lotm._io`):**
  * Unified `lotm` umbrella CLI with modular domain subparsers, static MSVC CRT linkage, Python 3.12+ `STABLE_ABI` (`abi3`) wheels verified on Python 3.13/3.14, deterministic submodule registration (`src/bindings/main.cpp`), strict Mypy `.pyi` stubs, Ruff linting, Catch2/OpenCppCoverage (>=95%), and Pytest (100% Python coverage).
  * Shared `STATIC` `lotm_core` library (`endian`, `path_utils`, `string_utils`, `text_utils`, `exceptions` (`CoreError`), `stable_vector` (`StableVector<T>`, `SequenceMixin`), `sage_limits`, `encoding` (`TextEncoding`, `LineEnding`, `EncodeResult`, `EncodingError`, `encode_text` with 5 native codecs and BOM suppression on explicit `"utf-8"`), `mmap_file`), shared `nanobind` sequence/mutation templates in `src/bindings/py_utils.hpp`, and centralised Python atomic file writes + encoding fallback helpers in `src/lotm/_io.py`.
* **Native `XXH3-64` Hashing (`lotm_core` / `lotm.hash`):**
  * Vendored `xxHash` v0.8.3 (`third_party/xxhash`, BSD-2-Clause) compiled strictly inside `src/core/hash.cpp` with native C++20 buffer hashing (`xxh3_64_bytes`), sequential Win32 streaming file hashing (`xxh3_64_file` using `FILE_FLAG_SEQUENTIAL_SCAN`, dynamic `GetFullPathNameW` + `\\?\` extended-length path normalization, cooperative progress/cancellation via `HashCancelledError`, and `abi3`-safe `OSError.winerror` preservation), incremental `Xxh3_64Hasher`, `lotm._core.hash` bindings, `lotm_core_tests`, and strictly isolated `lotm.hash` exports.
* **Transactional Mod Deployment (`lotm.modstack`):**
  * Acyclic SQLite WAL-backed, lock-free `ModStack` engine layered strictly over `lotm_core`/`lotm._io`/`lotm.hash` with per-mutation `.modstack.lock` write locking, Win32/NTFS reparse-point/read-only/extended-length/running-game guards, 1:1 BMP NTFS case folding, Option (a) store-in-root exclusion, Template-1 `ModManifest` (`DEPLOY`/`REMOVE`/`REQUIRE`, `requires_mods` DAG, `get_disable_order()`), two-wave `enable`/`disable` with pre-flight drift resolution and two-stage crash recovery (`transaction_intent` + `mods.status`), snapshot-only vanilla baselines (`initiate_game`/`materialize_payloads`), library discovery (`list_unregistered_library_mods`/`scan_library`), single global developer mode (`set_development_mode`), bidirectional `sync`, in-place `reload` with journaled rollback, revision history (`restore_library_revision`/`delete_revision`/`prune_revisions`), authoring/diffing (`register_mod_from_directory`/`capture_installed_mod`/`diff_snapshots`/`diff_mod_manifests`), and the 19-subcommand `lotm modstack` CLI with `--store` and `--json`.
* **EA BIG4 Archives (`lotm.big`):**
  * Native `BigArchive`, `BigPacker`, `BigDiff`, and `BigOverlay` with case-sensitive ASCII index sorting, `L219` padding alignment, $O(1)$ case-insensitive lookups, zero-copy in-memory packing/reading, offset-based bounded reads (`read_entry(..., max_bytes=..., offset=...)`), native atomic single-entry extraction (`extract_entry_to_file(..., progress_callback=..., atomic=True)`), chunk streaming, delta patch generation, cooperative cancellation (`BigCancelledError`), `BigEntryNotFoundError`, exact entry-list `filter_pattern` sequences, `BigDiffModifiedEntry` + overlay inputs, `BigOverlay.resolve_all()` / `find_overwrites()` / `extract_all(safe_mode=...)`, transactional `safe_mode` staging/rollback (`big_staging.cpp`), and constant-memory streaming repacking (`BigPacker.pack_from_sources()`).
* **SAGE Configuration Parser & AST (`lotm.ini`):**
  * Zero-copy lexer, compile-time `.rodata` first-character-bucketed `DelimiterGroup` schemas with PascalCase names, inline arity templates, non-stackable optional wrapper levels (`AddModule`, `ReplaceModule`, `InheritableModule`), `StructuredValue` blocks (`= OVERRIDE`, `= FCurve`), and `can_nest()` / `allowed_children()` / `allowed_child_specs()` (`ChildDelimiterSpec`) queries.
  * Modernised `ConstructLevel` (`property`, `delimiter`, `has_equals`, ordered `args`), quote-aware tokenization, `StatementNode.key`/`value`/`has_equals`/`set_key_value()`, leaf `.clone()`, atomic `ConstructLevel.update()` / `ScriptNode.update()`, `IniError` hierarchy (`IniParseError`, `IniIoError`, `IniSecurityError`, `IniAmbiguousMatchError`), unordered glob `find_block`/`find_all`, pointer-identity overloaded `remove()`, cycle-checked cross-parent `move_to()` + `ConstructFile.validate_move()`, `IniFormatOptions` (+ `.canonical()`, `format_scripts`, `lua_options`, `preserve_trailing_newline`), `source_line_ending`/`has_bom`/`has_trailing_newline`/`to_bytes()` -> `EncodeResult`, configurable `max_bytes`, iterative validation (`ConstructFile.validate(validate_scripts=True)` -> `IniDiagnostic`) and non-destructive repair (`ConstructFile.repair(unsafe=...)` / `repair_ini()`), `#include` virtual-chroot validation, source-encoding preservation, and action-first `lotm ini check/fix/inspect` CLI.
* **First-Class SAGE Lua 4.0 & Extensible Dialect Engine (`lotm_lua` / `lotm.lua`):**
  * Native `STATIC` `lotm_lua` C++20 engine with compile-time dialect profile registry (`LuaDialect.Lua40` default), zero-copy lexer, iterative structural parser (`LuaParser`, mutable `LuaDocument`, configurable `max_bytes`), `source_line_ending`/`has_bom`/`has_trailing_newline`/`to_bytes()` -> `EncodeResult`, strict dialect-compatibility validator (`validate_lua`), compile-time `.rodata` SAGE API registry & static linter (`lint_lua`, `LuaLintOptions`), deterministic formatter & minifier (`format_lua`, `minify_lua`, `LuaFormatOptions`), byte-offset refactoring (`rename_string_argument`, `rename_symbol`), shared `LuaScriptWarning`, and action-first `lotm lua check/fix/inspect` CLI.
* **First-Class Localization Domain (`lotm.strings`):**
  * Standalone `lotm_strings` C++20 library, `lotm._core.strings` (`strings.pyi`), `lotm.strings` Python package, and action-first `lotm strings check/fix/inspect` CLI with `StrDocument`, `StrFormatOptions` (+ `.canonical()`, `preserve_trailing_newline`), `StrError` hierarchy (`StrParseError`, `StrIoError`, `StrSecurityError`, `StrAmbiguousMatchError`), flexible `<Category>:<Identifier>` parsing (with configurable `max_bytes`), `source_line`/`source_end_line`, `source_line_ending`/`has_bom`/`has_trailing_newline`/`to_bytes()` -> `EncodeResult`, `validate()` (`StrDiagnostic`), `find_duplicates()`, wildcard `find_entry`/`find_all`, pointer-identity `remove()`, leaf `.clone()`, and atomic `StrEntry.update()`.
* **Game UI String Extraction (`lotm.game_ui`):**
  * Bounded, acyclic pure-Python scanner for EA SAGE `.apt` and `.const` UI files (`extract_apt_strings`, `extract_apt_str_keys`, `extract_apt_strings_from_file`, `extract_apt_str_keys_from_file`, `AptStringReference`, `GameUiError`/`GameUiIoError`/`GameUiSecurityError`) with pointer-aliasing amplification protection.
* **Archive-to-AST Pipeline (`lotm.pipeline`):**
  * Interactive `ArchiveEditor` sessions (`open_ini`/`open_str`/`open_lua`/`open_map`, `edit_ini`/`edit_str`/`edit_lua`/`edit_map`, `has_changes`, `staged_entries`, `is_staged()`, `discard()`, `clear_staged()`, `set_format_options()`, `set_encoding()`, `preview_entry_bytes()`), acyclic one-shot archive openers (`open_ini_from_big`, `open_str_from_big`, `open_lua_from_big`, `open_map_from_big`), lightweight BLAKE2b dirty tracking, `source_encoding` preservation with UTF-8 fallback warnings, constant-memory streaming `save()`, pluggable `EntryStage` transformations (`IniAstStage`, `StrAstStage`, `FormatConfigStage`, `LuaAstStage`, `LuaFormatStage`, `LuaValidateStage`, `MapStage`), and one-shot `transform_archive()` repacking or delta patching.
* **Cross-File Indexing & Diagnostics (`lotm.workspace`):**
  * Read-only `WorkspaceSource` across composite disk directories (`include_archives=True` mounting `*.big` + `lang/*.big` underneath loose files), `.big` archives, and `BigOverlay` stacks (`.ini`, `.inc`, `.str`, `.lua`, `.apt`, `.const`, `.map`), live in-memory `overrides`, `resolve_game_load_order()` for `.exe` + `-mod` launch resolution, `progress_callback` (`WorkspaceProgress`) + `WorkspaceCancelledError`, incremental `WorkspaceIndex.update_entry()`, `retain_documents` / `release_documents()` (`WorkspaceDocumentsReleasedError`), `PreprocessorIndex` (`#include` graph, `#define` usage, `get_defines_for()`, direct `WorkspaceIndex` support), exact coordinates (`source_line`, `source_end_line`, `node_path`, `entry_index`), `ConstructDefinition(property, delimiter, args)` alignment, construct and `.str` usage tracers (including `"ui"` `.apt`/`.const`, `"map"` `.map`, and opt-in `"binary"` scanning with `include_maps=True`), standalone/embedded Lua call-site and W3D sub-object extraction, and scoped `analyze_workspace()` diagnostics (`report_filter`, `report_orphans`, engine-reserved `.str` allowlists, SAGE incremental-patch duplicate constructs, last-wins `#define`/`.str` duplicates, and overlay shadowing).
* **SAGE Map & World Data (`lotm_map` / `lotm.map`):**
  * Native `STATIC` `lotm_map` C++20 engine (acyclic over `lotm_core`) with bounded `EAR\0` RefPack decompression/compression (`64x` amplification cap, `16 MiB` floor, `128 MiB` compressed / `256 MiB` uncompressed caps), handle-free `MapFile` (`CkMp` container with lossless raw chunk and TOC ID preservation, `rollback_toc()`, `MAX_MAP_CHUNK_DEPTH = 32`), BOM-less UTF-16LE binary `Dict` codec, zero-copy `extract_map_references()`, world/object/sides/teams/build-list/trigger/waypoint/lighting decoders and mutators, `PlayerScriptsList v1/v5` AST and `child_order`-preserving disassembler, BFME2/BFME1 `MapBuilder`, `HeightMapData v5` / `BlendTileData v14,v15,v18` terrain and minimap renderers, zero-dependency stdlib PNG/TGA exporters (`src/lotm/map/exporter.py`), `lotm_map_inspector` (`tools/map_inspector.cpp`), `lotm map check/fix/inspect` CLI, `MapStage` / `ArchiveEditor.open_map()` / `open_map_from_big()` pipeline bridge, and segregated `MAP_EXTENSIONS` / `extract_map_references()` integration in `lotm.workspace`.
* **Empirical Schema & Native Validation Tooling (`tools/`):**
  * Unified INI/INC schema usage, `0`/`1`/`2`/`3+` block-header arity histogram reporting, editable schema export, and isolated candidate schema evaluation (`tools/ini_schema_analyzer.py`, `tools/schema_suite/`), alongside standalone C++ validation, `--canonical`, `--format-scripts`, `--skip-scripts`, `--lua-version`, and throughput benchmarking (`tools/ini_validator.cpp`).

---

## Near-Term Tracks

### Track: Workspace Cross-Reference Enhancements (`lotm.workspace`)
- [ ] **`.map -> INI` Missing Reference Diagnostics:** Emit broken `.map -> INI` references (objects, upgrades, sciences, special powers, audio events) into `WorkspaceDiagnosticReport.missing_construct_references` (deferred from v0.11.0).

### Track: Mod Analysis, Refactoring & Templating (`lotm.curator`)
*High-level programmatic analysis and mutating workflow package layered above `lotm.ini` and `lotm.workspace`.*
- [ ] **INI-to-INC Extraction:** Extract a selected block, module, or slice into a standalone `.inc` file at proper nesting depth, optionally replacing the source slice with an `#include` directive atomically.
- [ ] **Semantic Block Grafting & Overlay Diffing:** Emulate SAGE `ReplaceModule` insertion/replacement/deletion and inspect AST-level conflicts across `BigOverlay` load orders.
- [ ] **Template-Driven Arrangement & Advisors:** Reorder blocks/properties deterministically and recommend `.inc` extraction, `#define` hoisting, and `ChildObject` factoring.

---

## Long-Term & Exploratory Tracks

### Localization & Extensible Schemas
- [ ] **Binary `.csf` Support (`lotm.strings`):** Read/write EA compiled `.csf` localization tables and convert cleanly between `.csf` and `.str`.
- [ ] **Extensible Schema Profiles (`SchemaRegistry`):** Additive custom `DelimiterGroup` profiles for BFME1, BFME2, RotWK, and total conversions.

### 3D & Graphics Asset Pipelines (`.w3d` & DDS)
- [ ] **W3D Mesh & Skeleton Parser:** Parse Westwood 3D chunks (`W3D_CHUNK_MESH`, `W3D_CHUNK_HIERARCHY`, `W3D_CHUNK_ANIMATION`) for vertex buffers, bone hierarchies, UVs, and bounds.
- [ ] **Cross-Asset Sub-Object Verification:** Cross-check `CurDrawableShowSubObject` / `CurDrawableHideSubObject` calls against parsed `.w3d` hierarchies.
- [ ] **Modern Interchange & Texture Exporters:** Export meshes/skeletons/animations to glTF 2.0 (`.gltf`/`.glb`) and decode DXT1/DXT3/DXT5 `.dds`/`.tga` textures to PNG.

### Audio, Video & OpenBFME Interoperability
- [ ] **Audio Event Mapping:** Link `AudioSettings.ini` / `SoundEffects.ini` definitions with raw `.wav`/`.mp3` streams inside `audio.big`.
- [ ] **VP6 Video Demuxing:** Decode and stream EA VP6 cinematic video files.
- [ ] **OpenBFME & Godot 4 Pipeline:** Compilation pipelines translating BIG, INI, MAP, and W3D assets into native Godot 4 scenes, resources, and shaders.

### C ABI & 1.0.0 Stabilization
- [ ] **C ABI Boundary:** Stable `extern "C"` bindings for `lotm_core`, `lotm_big`, `lotm_ini`, `lotm_strings`, `lotm_lua`, and `lotm_map` for C#, Rust, and Go interop.
- [ ] **SemVer 1.0.0 Stabilization:** Formalize public API stability guarantees and deprecation policies.
