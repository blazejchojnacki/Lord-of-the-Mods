# Lord-of-the-Mods
# Changelog

All notable changes to the Lord of the Mods (`lotm`) project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.12.1] - 2027-01-01

### Fixed
- **ModStack `file_status_cache` SQLite `INTEGER` Overflow (`lotm.modstack`)**:
  - Updated `file_status_cache` in `src/lotm/modstack/database.py` to store `mtime_ns`, `ctime_ns`, `st_dev`, and `st_ino` as `TEXT NOT NULL` using canonical lowercase `hex()` encoding via the private `_encode_stat_int()` helper (rejecting `bool` and non-`int` inputs with `TypeError`), while preserving `SCHEMA_USER_VERSION = 1`, `size_bytes INTEGER NOT NULL`, and the existing `int` Python parameter contract on `ModStackDB.get_cached_hash()` / `upsert_cached_hash()`.
  - Resolved `OverflowError: Python int too large to convert to SQLite INTEGER` across `initiate_game()`, `verify()`, and all other `file_status_cache` callers on Windows volumes with unsigned 64-bit NTFS `st_dev`/`st_ino`, 128-bit ReFS `st_ino`, and out-of-int64 Windows `FILETIME` timestamps (below `-2**63` or above `2**63 - 1`).
  - Added unit and integration regression tests in `tests/python/modstack/test_database.py` and `tests/python/modstack/test_engine.py`, and aligned the raw SQL cache fixture in `tests/python/modstack/test_engine.py` to canonical `0x...` literals.


## [0.12.0] - 2026-12-31

### Added
- **Native `XXH3-64` Hashing (`lotm_core`, `lotm.hash`)**:
  - Vendored `xxHash` v0.8.3 (`third_party/xxhash/xxhash.h` and BSD-2-Clause `third_party/xxhash/LICENSE`, registered in `pyproject.toml` `license-files`) with `XXH_INLINE_ALL` isolated inside `src/core/hash.cpp`.
  - Added `lotm::core::xxh3_64`, `xxh3_64_file` (Win32 `FILE_FLAG_SEQUENTIAL_SCAN`, dynamic `GetFullPathNameW` + `\\?\` / `\\?\UNC\` extended-length path normalisation, RAII handle/state guards, cooperative progress/cancellation via `HashCancelledError`), `format_xxh3_64`, and incremental `Xxh3_64Hasher` (`include/core/hash.hpp`, `src/core/hash.cpp`), plus optional `win32_error` and `is_directory` metadata on `lotm::core::IoError`.
  - Added `lotm._core.hash` nanobind `STABLE_ABI` bindings (`src/bindings/bind_hash.cpp`, `src/lotm/_core/hash.pyi`, `abi3`-safe `OSError.winerror` and `IsADirectoryError` translation, `bool` `chunk_size` rejection, GIL release during I/O), exposed private NTFS path helpers (`is_unsafe_ntfs_component`, `has_win32_namespace_prefix`, `is_drive_relative_path`) on `lotm._core`, exported `lotm.hash` (`xxh3_64_bytes`, `xxh3_64_file`, `Xxh3_64Hasher`, `HashCancelledError`, `DEFAULT_HASH_CHUNK_SIZE`, `MAX_HASH_CHUNK_SIZE`), and split core Catch2 suites into `lotm_core_tests` (`tests/cpp/core/test_hash.cpp`, `tests/python/hash/test_hash_api.py`).
- **Transactional Mod Deployment Engine & CLI (`lotm.modstack`)**:
  - Added acyclic, lock-free SQLite WAL-backed `ModStack` (`src/lotm/modstack/`) layered strictly over `lotm._core`, `lotm._io`, and `lotm.hash`, modularised behind a thin facade (`engine.py`) with `exceptions.py`, `models.py`, `paths.py`, `filesystem.py`, `database.py`, `recovery.py`, `store_ops.py`, `planning.py`, `transactions.py`, `snapshots.py`, `devmode.py`, `revisions.py`, `reload.py`, `authoring.py`, and `cli.py`.
  - Implemented Template-1 `ModManifest` (`DEPLOY`, `REMOVE`, `REQUIRE`, `mutable`, `transfer`, `requires_mods` DAG, `get_locks()`, `get_disable_order()`), two-wave transactional `enable()` / `disable()` with pre-flight drift resolution (`SAVE`, `QUARANTINE`, `DISCARD`, `ABORT`), inline rollback, two-stage crash recovery (`recover()` over `transaction_intent` and `mods.status`), `verify()` with `file_status_cache`, and `projected_files()` with Option (a) store-in-root exclusion.
  - Implemented snapshot-only vanilla baselines (`initiate_game()`, `materialize_payloads()`), explicit library discovery (`list_unregistered_library_mods()`, `scan_library()`), single global developer mode (`set_development_mode()`), bidirectional `sync()`, transactional in-place `reload()` (`plan_reload()`, staging backups, journaled rollback), revision management (`list_revisions()`, `restore_library_revision()`, `delete_revision()`, `prune_revisions()`), and manifest authoring/diffing (`register_mod_from_directory()`, `capture_installed_mod()`, `diff_snapshots()`, `diff_mod_manifests()`).
  - Registered the 19-subcommand `lotm modstack` CLI (`init`, `initiate`, `root set`, `list`, `scan`, `import`, `remove`, `backup`, `plan`, `enable`, `disable`, `dev`, `sync`, `reload`, `verify`, `recover`, `revisions`, `capture`, `diff`) with `--store` (`LOTM_MODSTACK_STORE` / `./.lotm-modstack`) and structured `--json` output in `src/lotm/cli.py`.
- **CI, Documentation & Release Parity**:
  - Added `docs/api/hash.md` and `docs/api/modstack.md`, updated `docs/python-api.md`, `docs/cli.md`, `docs/ROADMAP.md`, `docs/SECURITY.md`, `docs/CONTRIBUTING.md`, `docs/coverage-log.md` (`100%` Python statement coverage across 11,228 statements; `95%` combined C++ line coverage across 12,265 lines), `docs/_manifest.yml`, and `README.md`.
  - Added `third_party/xxhash/*`, `docs/api/hash.md`, and `docs/api/modstack.md` sdist assertions and `lotm modstack` smoke tests to `.github/workflows/ci.yml` and `.github/workflows/release.yml`, plus AST acyclic import-isolation guardrails in `tests/python/test_contract_guardrails.py`.

### Security
- Enforced strict Win32/NTFS safety across `lotm.hash` and `lotm.modstack`: dynamic `GetFullPathNameW` / `GetFinalPathNameByHandleW` extended-length path canonicalisation, 1:1 BMP NTFS case folding via `LCMapStringEx`, intermediate and leaf `FILE_ATTRIBUTE_REPARSE_POINT` rejection, symlink-to-directory and directory guards in `xxh3_64_file()`, overlapping/aliased/store-inside-root boundary checks, read-only attribute masking with `BigArchive` hardlink unlock parity, per-mutation exclusive `.modstack.lock` write locks with shared-read holder metadata, running-game process detection, strict UTF-8 BOM/duplicate-key/unknown-key/reserved-NTFS-name manifest validation, atomic `.lotm_tmp` writes with recursive orphan cleanup, and TOCTOU-hardened Stage 1/Stage 2 crash recovery.


## [0.11.0] - 2026-12-25

### Added
- **First-Class EA SAGE `.map` & World Data Support (`lotm_map`, `lotm.map`)**:
  - Added standalone `STATIC` C++20 library `lotm_map` (acyclic over `lotm_core`) implementing bounded `EAR\0` RefPack decompression and compression (`MAX_MAP_COMPRESSED_SIZE = 128 MiB`, `MAX_MAP_UNCOMPRESSED_SIZE = 256 MiB`, `MAX_MAP_AMPLIFICATION_RATIO = 64x`, `MAX_MAP_AMPLIFICATION_FLOOR = 16 MiB`, strict `ear_uncompressed_size` equality), handle-free `MapFile` (`CkMp` TOC/chunk container with lossless raw payload retention, TOC ID preservation, `rollback_toc()`, `MAX_MAP_CHUNK_DEPTH = 32`, `MAX_MAP_TOC_ENTRIES = 65536`, `MAX_MAP_TOC_ID = 0x00FFFFFF`, optional `max_bytes`), and BOM-less UTF-16LE binary `Dict` codec (`decode_dict`, `encode_dict`).
  - Added stateless zero-copy fast-path reference extractor `extract_map_references()` returning `MapReferenceSet` (`objects`, `audio_events`, `upgrades`, `sciences`, `special_powers`, `terrain_textures`, `string_keys`, `waypoint_names`, `object_names`, `original_owners`) without allocating `MapChunk` trees.
  - Added decoders, mutators, and lossless encoders for `WorldInfo v1`, `ObjectsList v3`, `SidesList v6`, `Teams v1`, `BuildLists v1`, `TriggerAreas v1`, `PolygonTriggers v5` (with finite/int32 coordinate guards), `WaypointsList v1`, `MPPositionList v0`, `SkyboxSettings v1`, `EnvironmentData v3`, `GlobalLighting v7/v8`, and `PlayerScriptsList v1/v5` (`ScriptGroup v3`, `Script v2/v4`, `COORD3D` param type `16`, `child_order`-preserving disassembler), plus fluent `MapBuilder` (`MapProfile.Bfme2` default and `MapProfile.Bfme1`).
  - Added `HeightMapData v5` (16-bit LE) and `BlendTileData v14/v15/v18` terrain decoders, cliff/passability masks, deterministic minimap renderer, and zero-dependency stdlib PNG/TGA exporters (`encode_png`, `encode_tga`, `export_heightmap`, `export_minimap` with `bool`/bounds/NTFS-ADS/NUL validation).
  - Added `lotm._core.map` nanobind `STABLE_ABI` bindings (`src/bindings/bind_map.cpp`), type stubs (`src/lotm/_core/map.pyi`), `lotm.map` Python package (incl. `MapValidationError(MapError)`, `MapProfileInput`, and `MapBuilder.set_build_lists()`), `lotm map check/fix/inspect` action-first CLI (`fix` help-by-default, `--dry-run`, no-op skip), `tools/map_inspector.cpp` (`-DLOTM_BUILD_TOOLS=ON`), and Catch2/Pytest suites (`lotm_map_tests`, `tests/python/map/`).
- **Pipeline & Workspace `.map` Integration (`lotm.pipeline`, `lotm.workspace`)**:
  - Added `open_map_from_big()`, `MapStage` (preserving original bytes verbatim on no-op), `ArchiveEditor.open_map()` (bounded upfront via `max_bytes`), and `ArchiveEditor.edit_map()` with non-sticky compression override tracking and BLAKE2b dirty tracking.
  - Added segregated `MAP_EXTENSIONS = (".map",)`, `WorkspaceSource.map_entries` / `list_map_entries()` / `extract_map_references()` (bounded upfront via `max_bytes`), read-only `MappingProxyType` `WorkspaceIndex.map_references`, `WorkspaceIndex.map_str_references`, incremental `update_entry()` support, `"map"` `UsageContext` tracing across `trace_construct_usage()` / `trace_str_usage()` / `collect_all_str_references()`, and orphan protection in `analyze_workspace()` (all accepting `include_maps: bool = True`).
- **CI, Documentation & Release Parity**:
  - Added `docs/api/map.md` and updated `docs/python-api.md`, `docs/cli.md`, `docs/api/pipeline.md`, `docs/api/workspace.md`, `docs/ROADMAP.md`, `docs/SECURITY.md`, `docs/tools.md`, `docs/CONTRIBUTING.md`, `docs/coverage-log.md` (100% Python statement coverage across 5,998 statements; 96% combined C++ line coverage across 12,070 lines), and `README.md`.
  - Centralised Python (100%) and C++ (95%) coverage thresholds in `pyproject.toml` (`[tool.coverage.run]`, `[tool.coverage.report]`, `[tool.lotm.coverage]`).
  - Added stdlib-only `tools/cpp_test_coverage.py` auto-discovering Catch2 suites from `tests/CMakeLists.txt` (including `lotm_map_tests`), replaced the manual OpenCppCoverage chain in `.github/workflows/ci.yml`, and added `lotm map` smoke tests in `.github/workflows/ci.yml` and `.github/workflows/release.yml`.

### Security
- Enforced pre-flight RefPack bounds, `MAX_MAP_UNCOMPRESSED_SIZE` bounds on `MapChunk` and `MapBlendTileData.raw_tail` Python buffers, `view.nbytes` pre-copy buffer bounds in `src/lotm/map/parser.py`, `MapSecurityError` on 32-bit child container size overflow in `src/map/world.cpp` and `src/map/scripts.cpp`, `bytearray` rejection in `ini`/`strings` `remove()` sequence overloads, boolean `max_bytes` `TypeError` rejection across all native and Python entrypoints, single-open `S_ISREG` + bounded reads in `src/lotm/map/parser.py`, `os.fdopen` descriptor leak guard in `src/lotm/_io.py`, overflow-safe `uint64_t`/`size_t` arithmetic across terrain/reference/inspector scanners, bounded `.reserve()` capacities, strong `WorldInfo`/TOC rollback safety, and full-segment NTFS ADS + drive-relative + NUL output path rejection across `save_map()` and `src/lotm/map/exporter.py`.
- Hardened packaging and CI by excluding `coverage.xml` and `cpp-coverage.xml` from `.gitignore` and `pyproject.toml` `sdist.exclude`, adding the `"map"` keyword, mirroring sdist `tarfile` checks in `.github/workflows/release.yml`, and keeping `lotm.map` single-pass in `diagnostics.py`, `cli.py`, and incremental `refpack.cpp` literal flushing.
- Defaulted terrain/minimap renderers (`to_grayscale_u8`, `to_rgba_u8`, `to_minimap_rgba_u8`) and raw-sequence `export_heightmap()` to north-up (`flip_y=True`), while keeping pre-rendered `Buffer` exports at `flip_y=False` to avoid double-flipping.


## [0.10.0] - 2026-12-18

### Added
- **Shared Native Encoding, Line-Ending & Byte-Output Fidelity (`lotm_core`, `lotm.ini`, `lotm.strings`, `lotm.lua`)**:
  - Added shared `EncodeResult` (`data`, `encoding`, `fell_back_to_utf8`, `warning`) and `EncodingError(ValueError)` in `lotm_core` / `lotm._core` (exported on `lotm`, `lotm.ini`, `lotm.strings`, and `lotm.lua`), supporting all 5 native codecs (`utf-8`, `utf-8-sig`, `cp1252`, `utf-16-le`, `utf-16-be`) with explicit BOM suppression when targeting `"utf-8"`.
  - Exposed `source_line_ending` (`"\r\n"` / `"\n"`), `has_bom`, `has_trailing_newline`, and native `to_bytes(options=None, *, encoding=None, line_ending=None, strict_encoding=True, preserve_trailing_newline=True) -> EncodeResult` on `ConstructFile`, `StrDocument`, and `LuaDocument`.
  - Added `preserve_trailing_newline: bool = False` on `IniFormatOptions` and `StrFormatOptions`, and preserved detected `source_line_ending` across `ArchiveEditor`, pipeline stages, high-level formatters, and `lotm {ini,strings,lua} fix` (including pure `--to-utf8`).
- **INI & STR AST Ergonomics, Schema Introspection & Validation (`lotm.ini`, `lotm.strings`)**:
  - Added `ChildDelimiterSpec` (`raw_token`, `delimiter`, `expects_equals`, `is_structured_value`, `arity`, `is_optional_wrapper`) and `DelimiterGroup.allowed_child_specs(parent_delimiter=None, *, level=None)`.
  - Added `ConstructFile.validate_move(source_node, target_parent, target_index=None) -> str | None` for pre-flight move validation without mutating the AST.
  - Added `.clone()` on leaf nodes (`StatementNode`, `CommentNode`, `IncludeNode`, `DefineNode`, `ScriptNode`, `StrEntry`), `StatementNode.set_key_value(key, value, *, has_equals=None)`, and atomic multi-field `update()` on `ConstructLevel`, `ScriptNode`, and `StrEntry`.
  - Exposed `source_line` on `lotm.ini.StatementNode`, and both `source_line` and `source_end_line` on `CommentNode`, `lotm.strings.StatementNode`, and `StrEntry`.
  - Added `StrDiagnostic` (`line`, `column`, `severity`, `code`, `message`), `StrDocument.validate() -> list[StrDiagnostic]`, `StrDocument.find_duplicates() -> dict[str, list[int]]`, and `lotm strings check --warnings`.
  - Added optional `max_bytes: int | None` overrides across `parse_ini`, `parse_str`, `parse_lua`, and their underlying C++ parsers.
- **BIG Offset Reads, Atomic Single-Entry Extraction & Acyclic Archive AST Openers (`lotm.big`, `lotm.pipeline`)**:
  - Added `*, offset: int = 0` to `BigArchive.read_entry()` and `BigOverlay.read_entry()` for bounded window/chunk reads without reading entire entries into RAM.
  - Added native `extract_entry_to_file(entry_name, destination_file, *, progress_callback=None, atomic=True) -> int` on `BigArchive` and `BigOverlay` with same-directory atomic temp-file staging, `MoveFileExW(..., MOVEFILE_REPLACE_EXISTING)` commit, cooperative `BigCancelledError`, and self-overwrite protection.
  - Forwarded `progress_callback` into the comparison scan phase of `BigDiff.create_patch()` and `BigDiff.create_patch_to_memory()` for full-pipeline telemetry and cooperative cancellation.
  - Added acyclic one-shot archive AST openers `open_ini_from_big()`, `open_str_from_big()`, and `open_lua_from_big()` in `lotm.pipeline` (keeping `lotm.big` strictly independent of parser domains).
- **Game UI String Extraction Domain (`lotm.game_ui`)**:
  - Added a dedicated, acyclic pure-Python `lotm.game_ui` package (`src/lotm/game_ui/apt.py`, exported on `lotm.game_ui`) for extracting string-pool entries, ActionScript ASCII strings, and `CATEGORY:Identifier` `.str` localisation keys from EA SAGE `.apt` and `.const` UI files (`extract_apt_strings`, `extract_apt_str_keys`, `extract_apt_strings_from_file`, `extract_apt_str_keys_from_file`, `AptStringReference`, `GameUiError`, `GameUiIoError`, `GameUiSecurityError`, `MAX_UI_FILE_SIZE`).
- **Workspace v2, Composite Directories & Launch Load-Order Resolution (`lotm.workspace`)**:
  - Added cooperative `progress_callback` (`WorkspaceProgress`, `WorkspacePhase`, `ProgressCallback`) and `WorkspaceCancelledError(RuntimeError)` across `index_preprocessor()`, `index_workspace()`, and `analyze_workspace()`.
  - Added exact source coordinates (`source_line`, `source_end_line`, `node_path`, `entry_index`) across construct, `.str`, `#define`, and script definitions/references/diagnostics, plus `(line, column)` on `FileIndexError`.
  - Added live in-memory `overrides: Mapping[str, bytes]` on `WorkspaceSource`, incremental single-entry re-indexing via `WorkspaceIndex.update_entry()`, `retain_documents: bool = True` and `WorkspaceIndex.release_documents()` (raising `WorkspaceDocumentsReleasedError(RuntimeError)` on subsequent AST-dependent operations), `PreprocessorIndex.get_defines_for()`, and direct `WorkspaceIndex` acceptance in `find_include_references()` / `find_define_references()`.
  - Expanded `WorkspaceSource(directory, include_archives=True)` to mount top-level `*.big` and `lang/*.big` archives in SAGE alphabetical load order beneath loose disk files (treating loose files as one top-most layer).
  - Added `resolve_game_load_order()` (`GameLoadOrder`, `LoadLayer`, `LoadLayerKind`, `ResolvedFileEntry`) in `lotm.workspace` to parse `.exe` + `-mod` launch commands into deterministic SAGE load-order layer stacks and resolved file override chains.
  - Added `report_filter` and `report_orphans` scoping to `analyze_workspace()`, `.apt`/`.const` UI `.str` reference discovery (`UsageContext` `"ui"`), `ENGINE_RESERVED_STR_CATEGORIES` / `ENGINE_RESERVED_STR_PREFIXES` allowlists, and opt-in binary `.str` string scanning (`scan_binaries=False` default, `binary_paths`, `"binary"` context).
- **Packaging, Documentation & Tests**:
  - Added an upfront `if(NOT WIN32)` CMake guard in `CMakeLists.txt`, included `lotm.game_ui` in CI/release wheel smoke tests, and added the Python 3.13/3.14 `stable-abi-smoke-test` matrix to `.github/workflows/release.yml`.
  - Added `docs/api/game_ui.md` and updated `docs/api/{big,ini,lua,strings,pipeline,workspace}.md`, `docs/python-api.md`, `docs/cli.md`, `docs/ROADMAP.md`, `docs/coverage-log.md`, and `README.md`.
  - Expanded Catch2 and Pytest suites across all new native and Python features (maintaining 97% combined C++ coverage and 100% Python statement coverage).

### Changed
- **Breaking (`lotm.workspace`)**: Aligned `ConstructDefinition` fields with `ConstructLevel` (`property`, `delimiter`, `args: tuple[str, ...]`), removing legacy `block_class`/`name`/`identifier` fields.
- **Behavioural (`lotm.workspace`)**: `analyze_workspace()` now suppresses false-positive cross-file orphan warnings by default when `WorkspaceIndex` was narrowed with `filter_pattern != "*"` (explicitly overridable via `report_orphans=True`) and skips engine-reserved `.str` categories/prefixes when reporting orphaned `.str` keys.
- **Behavioural (`lotm.strings`)**: Leniently parsed unclosed `StrEntry` blocks now keep `end_token` empty instead of fabricating `"End"` during serialisation, matching `lotm.ini.ConstructLevel`.

### Fixed & Hardened
- Guarded `BigArchive.extract_entry_to_file()` and `BigOverlay.extract_entry_to_file()` against overwriting an open source archive via `std::filesystem::equivalent`, and enforced explicit non-atomic file stream close verification.
- Aligned `StatementNode.set_key_value()` bounds and `:` rejection with `ConstructLevel.set_value()`, and closed the invalid-parent schema bypass in `ConstructFile.validate_move()`.
- Protected `lotm.game_ui` `.const` constant-pool parsing against pointer-aliasing amplification bombs using offset deduplication and a linear-time $4\times$ decoded-byte budget, skipped the `Apt Data:` header to prevent false-positive `Data:...` keys, and used descriptor-based `os.fstat()` regular-file checks to prevent TOCTOU races.
- Isolated embedded `BeginScript` errors from `preprocessor.parse_errors` during `WorkspaceIndex.update_entry()`, added full state rollback on unexpected errors, used isolated `ctypes.WinDLL` instances in `resolve_game_load_order()` for thread safety, and guaranteed handle cleanup if `WorkspaceSource.__init__` fails mid-construction.


## [0.9.0] - 2026-12-13

### Added
- **Core C++20 SAGE Lua Engine (`lotm_lua`) & Extensible Dialect Profiles**:
  - Added static C++20 library `lotm_lua` (`include/lua/`, `src/lua/`) with a modular dialect profile registry (`include/lua/dialect.hpp`, `include/lua/dialects/lua_40.hpp`) targeting EA BFME2 / RotWK **Lua 4.0 (4.0.1)** by default while supporting future dialect extensions via API and `--lua-version`.
  - Implemented zero-copy dialect-aware lexer (`lex_lua`), iterative structural parser (`LuaParser`, mutable `LuaDocument`, `LuaFunctionInfo`, `LuaLocalInfo`, `LuaCallSite`, `LuaStringArg`), strict compatibility validator (`validate_lua`), compile-time `.rodata` SAGE API registry & static linter (`sage_api_functions`, `find_sage_api_function`, `lint_lua`, `LuaLintOptions`), deterministic formatter & minifier (`format_lua`, `minify_lua`, `LuaFormatOptions`), and exact byte-offset refactoring (`rename_string_argument`, `rename_symbol`).
  - Added `LuaError` hierarchy (`LuaParseError`, `LuaIoError`, `LuaSecurityError`) and security limits (`MAX_LUA_DEPTH = 32`, `MAX_LUA_SCRIPT_SIZE = 64 MiB`).
- **`lotm_ini` Embedded `BeginScript` Integration & Native Tooling**:
  - Preserved relative indentation inside `ScriptNode.content` via longest-common-prefix dedent on both `EndScript` and unclosed EOF.
  - Enabled embedded `BeginScript` Lua validation by default in `ConstructFile::validate(validate_scripts=true, lua_dialect=...)` (with `validate_scripts=False` / `--skip-scripts` opt-out) and added opt-in Lua formatting (`IniFormatOptions.format_scripts` / `lua_options`, enabled in `.canonical()` / `--format-scripts` / `--canonical` / `--tidy`) with non-destructive verbatim fallback and `LuaScriptWarning`.
  - Extended `tools/ini_validator.cpp` with `--format-scripts`, `--skip-scripts`, and `--lua-version`.
- **Deterministic Bindings, High-Level `lotm.lua` Package & Action-First CLI**:
  - Replaced unordered static `BindingRegistrar` initialization with deterministic submodule registration in `src/bindings/main.cpp` (`big` -> `strings` -> `lua` -> `ini`) and shared `STABLE_ABI` `LuaScriptWarning` emission strictly after GIL reacquisition (`src/bindings/lua_warnings.hpp`).
  - Bound `lotm._core.lua` (`src/bindings/bind_lua.cpp`, `src/lotm/_core/lua.pyi`), exported `lotm.lua` (`parse_lua`, `parse_lua_script`, `format_lua`, `format_lua_text`, `check_lua_format`, `minify_lua`, `validate_lua`, `lint_lua`, `inspect_lua`, `rename_string_argument`, `rename_symbol`, `available_dialects`, `resolve_dialect`, `sage_api_functions`, `find_sage_api_function`), and registered `lotm lua check/fix/inspect` in `lotm.cli`.
  - Updated `lotm.ini` and `lotm ini check/fix` with `LuaScriptWarning` re-export, `--skip-scripts`, `--format-scripts`, and `--lua-version`.
- **Archive Pipeline & Workspace Cross-Referencing (`lotm.pipeline` / `lotm.workspace`)**:
  - Added `ArchiveEditor.open_lua()` / `edit_lua()`, `.lua` dispatch in `set_format_options()`, `set_encoding()`, `format_entries()`, and `transform_archive(..., lua_format_options=...)`, silent `LuaScriptWarning` suppression during read-only dirty checks, and `LuaAstStage`, `LuaFormatStage` (with `minify=True`), and `LuaValidateStage`.
  - Added `.lua` discovery and `WorkspaceSource.parse_lua()` (keeping `PreprocessorIndex` scoped to `.ini`/`.inc`), standalone `.lua` and `BeginScript` `ScriptCallSite` / `SubObjectReference` indexing on `WorkspaceIndex`, standalone `.lua` support in `trace_construct_usage()`, and `MissingScriptReference` / `ScriptDiagnostic` cross-reference diagnostics on `WorkspaceDiagnosticReport` (`Draw`-scoped `TransitionState` / `AnimationState`/`StateName` with `#include`/inheritance/patch fallback, plus `Upgrade` and `AudioEvent`/`Multisound` checks).
- **Tests, CI & Documentation**:
  - Added native Catch2 `lotm_lua_tests` (97% combined C++ coverage across 7,827 lines) and Python suites under `tests/python/lua/`, `tests/python/pipeline/test_lua_pipeline.py`, and `tests/python/workspace/test_lua_workspace.py` (100% Python statement coverage across 4,039 statements).
  - Chained `lotm_lua_tests.exe` into CI OpenCppCoverage, added `lotm.lua` / `lotm lua` CLI smoke tests to wheel and Python 3.13/3.14 `abi3` jobs, shipped `docs/lua-support.md` as a user guide in source distributions, added `docs/api/lua.md` and `examples/demo_lua_workflow.py`, and updated API/CLI/architecture docs.

### Fixed & Hardened
- Added strong exception safety in `ArchiveEditor.open_ini()` / `open_str()` / `open_lua()` so staged `put_bytes()` overrides are preserved when strict parsing raises an exception, and guarded `ArchiveEditor.apply_stage()` so pass-through stages do not mark unchanged entries dirty.
- Corrected `docs/sage-engine.md` regarding Lua 4.0 comments (`--` only; Lua 5.0+ `--[[...]]` block comments are incompatible with BFME2 / RotWK).


## [0.8.0] - 2026-12-10

### Added
- **Shared Native Core & Internal Plumbing (`lotm_core` / `lotm._io`)**:
  - Promoted `lotm_core` to a `STATIC` library housing `CoreError` (`IoError`, `FileSizeLimitError`, `BoundsError`), `StableVector<T>`, `SequenceMixin`, `validate_sage_bounds`, `MMapFile`, `text_utils.hpp`, and `TextEncoding` (`utf-8`, `utf-8-sig`, `cp1252`, `utf-16-le`, `utf-16-be`).
  - Centralized shared `nanobind` sequence/positional-mutation binding templates in `src/bindings/py_utils.hpp` and Python atomic file writes + encoding fallback helpers in `src/lotm/_io.py`.
- **First-Class `.str` Localization Domain (`lotm_strings` / `lotm.strings`)**:
  - Extracted standalone `lotm_strings` C++ library, `lotm._core.strings` (`strings.pyi`), `lotm.strings` Python package, and action-first `lotm strings check/fix/inspect` CLI.
  - Added `StrFormatOptions` (+ `.canonical()`), `StrError` hierarchy (`StrParseError`, `StrIoError`, `StrSecurityError`, `StrAmbiguousMatchError`), flexible `<Category>:<Identifier>` parsing, wildcard `find_entry`/`find_all`, pointer-identity overloaded `remove()`, `source_encoding`, and `clone()`.
- **Interactive Pipeline Sessions & Streaming Repack (`lotm.pipeline`)**:
  - Added `ArchiveEditor` interactive session controls (`has_changes`, `staged_entries`, `is_staged()`, `discard()`, `clear_staged()`, `set_format_options()`, `set_encoding()`, `preview_entry_bytes()`), BLAKE2b dirty tracking so `open_ini()`/`open_str()` do not mark entries modified until changed, and source-encoding preservation with UTF-8 fallback warnings.
  - Backed `ArchiveEditor.save()` with native 1 MiB chunk-streaming `BigPacker.pack_from_sources()` so untouched entries stream directly from source `.big` byte offsets without materializing full archives in RAM.
- **INI AST Modernization, Validation, Repair & Action-First CLI (`lotm_ini` / `lotm.ini`)**:
  - Replaced `ConstructLevel` header fields with `property`, `delimiter`, `has_equals`, ordered `args`, quote-aware tokenization, and empirically validated compile-time header arity rules.
  - Added unordered glob `find_block`/`find_all`, pointer-identity overloaded `remove()`, cycle-checked cross-parent `move_to()`, `DelimiterGroup.can_nest()`/`allowed_children()`, `ConstructFile.validate()` (`IniDiagnostic`), `StatementNode.key`/`value`/`has_equals`, `IniError` hierarchy (`IniParseError`, `IniIoError`, `IniSecurityError`, `IniAmbiguousMatchError`), non-destructive `ConstructFile.repair(unsafe=...)` / `repair_ini()`, and action-first `lotm ini check/fix/inspect` CLI subcommands.
- **BIG Multi-Overlay Parity, Bounded Reads & Ergonomics (`lotm_big` / `lotm.big`)**:
  - Added `BigEntryNotFoundError(BigArchiveError, KeyError)`, `BigCancelledError(BigArchiveError)`, and bounded prefix reads `read_entry(..., max_bytes=...)` on `BigArchive` and `BigOverlay` (with `UserWarning` for `max_bytes=0` and full upfront bounds validation).
  - Added `BigOverlay.resolve_all()` (full load-order override chain), `BigOverlay.find_overwrites()`, `BigOverlay.extract_all(..., safe_mode=...)`, and `BigOverlay` support in top-level `lotm.big.find_overwrites()`.
  - Added `BigDiffModifiedEntry` (`base_entry`, `target_entry`, `size_delta`, `.name`/`.size`/`.offset`), `BigOverlay` and mixed archive/overlay support, and `progress_callback` cancellation across `BigDiff.compare()`, `create_patch()`, and `create_patch_to_memory()`.
  - Added `filter_pattern: str | Sequence[str] | None` exact case-insensitive virtual path sequence filtering (with `UserWarning` on missing requested entries) across `unpack()`, `find_overwrites()`, `diff()`, `create_patch()`, and `create_patch_to_memory()`.
  - Added `BigPacker.pack_from_sources()` for constant-memory multi-source streaming repacking across in-memory buffers and on-disk `.big` archive slices.
- **Developer Tooling & Structural Splits**:
  - Split `big_staging.cpp`, `big_writer.cpp`, `delimiter_group.hpp`, `workspace/{diagnostic_types,duplicates,diagnostics}.py`, and large test suites; unified schema tooling under `tools/ini_schema_analyzer.py` + `tools/schema_suite/` and added `--canonical` / benchmarks to `tools/ini_validator.cpp`.

### Changed
- **Breaking (`lotm.ini`)**: Removed `.str` symbols (`RootItem`, `StrEntry`, `StrDocument`, `StrParser`, `DelimiterGroup.from_str_schema()`) from `lotm.ini` in favor of `lotm.strings`; renamed `FormatOptions` to `IniFormatOptions` (+ `.canonical()`); replaced `ConstructLevel` `_class`/`name`/`identifier` with `property`/`delimiter`/`has_equals`/`args`; replaced `lotm ini scan/format` with `lotm ini check/fix/inspect`.
- **Breaking (`lotm.big`)**: `BigDiffResult.modified` now holds `list[BigDiffModifiedEntry]` (preserving `.name`/`.size`/`.offset` convenience properties while exposing `.base_entry`, `.target_entry`, and `.size_delta`); `BigArchiveError` now explicitly subclasses `RuntimeError` at runtime matching stubs and docs.
- Updated `lotm big diff -v` output to display baseline/target sizes and signed `size_delta`.

### Fixed & Hardened
- Hardened `BigArchive.stream_entry` / `BigOverlay.stream_entry` Python bindings against 0-byte `PyMemoryView_FromMemory(NULL, ...)` crashes and attached an RAII `memoryview.release()` guard to prevent Use-After-Free on retained views.
- Enforced upfront payload bounds validation in `BigDiff::create_patch_to_memory` prior to buffer allocation and blocked self-overwrite of any open source or mounted overlay archive in `ArchiveEditor.save()` and `ArchiveEditor.save_patch()`.


## [0.7.0] - 2026-12-03

### Added
- **Archive Overwrite Detection & Transactional Safe Mode (`lotm.big`)**:
  - Added `BigOverwriteEntry`, `BigArchive.find_overwrites()`, and `lotm.big.find_overwrites()` to inspect destination directories for existing file and directory collisions prior to extraction.
  - Added transactional `safe_mode` extraction (`safe_mode=True`) across `BigArchive.extract_all()`, `lotm.big.unpack()`, and `lotm big unpack --safe`, staging entries in a hidden same-volume `.lotm_stg_*` directory and committing atomically with backup-and-rollback on cancellation, directory collisions, or mid-commit I/O errors.
  - Added overwrite collision reporting to `lotm big unpack -v`.
- **Compile-Time `.rodata` Schemas, Optional Wrappers & `StructuredValue` Blocks (`lotm.ini`)**:
  - Added compile-time `constexpr` `.rodata` rule compilation (`include/ini/schema_rules.hpp`, `include/ini/schema.hpp`) with 27-bucket case-insensitive first-character indexing (`CompiledRuleLevel<N>`, `SchemaLevel`), splitting `FXParticleSystem` and `FXList` and consolidating `SkirmishAIData`.
  - Introduced immutable `DelimiterGroup` handles (`from_builtin`, `from_str_schema`, `builtin_count`, PascalCase `.name`, `optional_levels`, `is_optional_level`, `mandatory_depth_of`, `first_schema_index_for_depth`) supporting zero-copy `.rodata` views and move-safe custom schemas.
  - Modeled non-stackable optional module-wrapper levels (`AddModule`, `ReplaceModule`, `InheritableModule`) with automatic fallthrough and logical depth mapping for `.inc` files.
  - Added `StructuredValue` delimiter rules (`= OVERRIDE`, `= FCurve`) opening `ConstructLevel` blocks for arbitrary left-hand keys, optional `=` style warnings (`ConstructFile.warnings`, `ConstructLevel.canonical_class`, `ConstructLevel.missing_equals`), and `FormatOptions.enforce_equals` (`--enforce-equals` / `--canonical` in `lotm ini format`).
  - Added multi-group schema switching and deduplication in `ConstructFile` (`delimiters: list[DelimiterGroup]`, `active_group: int | None`), caller-supplied metadata isolation, and `start_level` underflow detection in `.inc` fragments.
- **Fluent `.str` Query/Mutation & Extended Diagnostics (`lotm.ini`)**:
  - Added `find_entry`, `find_all`, `get_text`, `set_text`, and `remove_entry` on `StrDocument` and `StrEntry` with quote escaping, SAGE last-wins override precedence, and strict `CATEGORY:Identifier` validation.
  - Added `schemas` and `warnings` to `IniInspectionReport`, `include_warnings` / `warn_as_error` options to `scan_ini()` and `inspect_ini()`, and `--show-warnings` / `--warn-as-error` flags to `lotm ini scan` and `lotm ini inspect`.
- **Cross-File Workspace Indexing, Tracing & Diagnostics (`lotm.workspace`)**:
  - Added `WorkspaceSource` and `WorkspaceEntry` providing a unified read-only interface across disk mod directories, `.big` archives, `BigArchive`, `BigOverlay`, and archive sequences with virtual-root `#include` chroot confinement.
  - Added `PreprocessorIndex` (`index_preprocessor`, `find_include_references`, `find_define_references`) with direct/transitive cycle-safe `#include` graph traversal, unresolved/security-violation classification, and whole-token `#define` macro reference scanning.
  - Added `WorkspaceIndex` (`index_workspace`), `trace_construct_usage()`, `trace_str_usage()`, and `collect_all_str_references()` across statements, block headers, `#define` values, and `BeginScript` blocks.
  - Added `analyze_workspace()` (`WorkspaceDiagnosticReport`) with operational construct role classification (`classify_construct_role`, `REFERENCEABLE_CONSTRUCT_CLASSES`, `EXTERNAL_ENTRYPOINT_CLASSES`, `ENGINE_ROOT_CLASSES`), orphan and missing-reference checks, SAGE incremental merge-on-redeclaration duplicate construct diagnostics (`DuplicateConstructDiagnostic`), last-wins `#define`/`.str` duplicate diagnostics, and `BigOverlay` shadowing diagnostics.
- **Developer Schema & Corpus Tooling (`tools/`)**:
  - Added `tools/test_schema_candidate.py` and `tools/schema_suite/` for exporting C++ schemas to editable Python modules, running static conflict/overlap analysis, and evaluating candidate schemas against real corpora.
  - Extended `tools/delimiter_usage_report.py` with per-`(group, level, delimiter)` tracking in `schema.hpp` order, `0`/`1`/`2`/`3+` block-header arity histograms, sample headers, and inferred arity template hints.
- **Documentation**:
  - Added dedicated domain API references (`docs/api/big.md`, `docs/api/ini.md`, `docs/api/pipeline.md`, `docs/api/workspace.md`) and `docs/sage-engine.md`.

### Security & Hardening
- **Reserved Staging Prefix Defense**: Blocked archive entries starting with `.lotm_stg_` with `BigSecurityError` during `safe_mode` extraction so malicious archives cannot collide with staging directories.
- **Strict `.str` Header Validation**: Rejected bare `.str` category headers missing `:` or an identifier across `StrParser` and `StrDocument.set_text()`.

## [0.6.0] - 2026-11-21

### Added
- Fluent AST query and mutation methods (`find_block`, `find_all`, `get_value`, `get_all_values`, `set_value`, `remove_value`, and `remove_block`) on `ConstructFile` and `ConstructLevel`, with key/value and 32-bit SAGE bounds validation.
- `DefineNode` AST representation for `#define` directives inside `AstNode`, preserving relative ordering with `#include` directives and blocks.
- `FormatOptions` and formatting normalization options (`enforce_equals`, `normalize_end_tokens`, `normalize_header_spacing`, `normalize_statement_equals`, `normalize_comments`, `coalesce_blank_lines`) in `lotm.ini`, `format_ini`, and `lotm ini format` (including `--canonical`).
- `lotm.pipeline` archive-to-AST and multi-format stage pipeline (`ArchiveEditor`, `EntryStage`, `IniAstStage`, `StrAstStage`, `FormatConfigStage`, `TransformResult`, `transform_archive`) with zero-copy buffer ingestion, in-memory repacking, delta patch generation, and atomic writes.
- `BigArchive::resolve()` metadata lookup method in C++ and Python bindings.
- Constants `DEFAULT_END`, `MAX_INI_FILE_SIZE`, `SAGE_MAX_BLOCK_NAME_LEN`, and `SAGE_MAX_IDENTIFIER_LEN` exported in `lotm.ini`, plus `Buffer` input routing in `recognize_structure` (`recognize_structure_buffer`).
- `ConstructFile::construct(bool preserve_metadata = false)` and `construct_with_metadata()`.
- Shared core utilities in `include/core/path_utils.hpp` and `include/core/string_utils.hpp`, plus `ScopedPyBuffer` in `src/bindings/py_utils.hpp`.
- Version synchronization test (`tests/python/test_version_sync.py`), `ruff` checks, sdist validation, isolated wheel verification, and Python `3.13` / `3.14` `abi3` smoke tests in CI.

### Changed
- Replaced internal AST node storage with `StableVector<T>` (`retired_` retention) so node references remain valid across mutations and re-parses.
- Replaced `INI_ENDS` with `DEFAULT_END` (`"End"`) in `lotm.ini` / `lotm._core.ini` (closing token matching remains case-insensitive).
- Deduplicated `BigOverlay::get_entries()` over `index_map_` and shared layout/atomic writer helpers (`ArchiveLayout`, `AtomicArchiveWriter`) between `BigPacker` and `BigDiff`.
- Synced `CMakeLists.txt` version resolution and `lotm.__version__` (`importlib.metadata`) with `pyproject.toml`, updated license metadata to PEP 639 (`GPL-3.0-or-later`), and added Python `3.13`/`3.14` classifiers.
- Updated `format_ini` and pipeline atomic file writes to use `tempfile.mkstemp` and `os.fsync` prior to `os.replace`, and updated comment/statement scanning to respect escaped quotes (`\"`).

## [0.5.0] - 2026-11-14

### Added
- **Native C++20 SAGE Configuration Parser (`lotm_ini`)**:
  - Implemented zero-copy `std::string_view` line tokenization (`LexedLine`, `lex_line_into`, `for_each_line_view`) operating directly over contiguous buffers without per-line heap reallocations or separator mutations (`=`, `:`).
  - Added quote-aware and URL-aware comment detection (`detail::find_comment_start`) so `;` and `//` inside double-quoted strings or immediately following `:` (such as `http://` in `WebpageURL`) are preserved accurately.
  - Added compile-time `constexpr` delimiter lookup tables (`INI_DELIMITERS`, `INI_DELIMITER_RULES`, `STR_DELIMITERS`, `STR_DELIMITER_RULES`) for zero-cost schema initialization.
  - Modeled the configuration AST via `std::variant` in `include/ini/ast.hpp` (`CommentNode`, `StatementNode`, `IncludeNode`, `ScriptNode`, `ConstructLevel`) alongside `StrEntry`, `StrDocument`, `StrParser`, and `ConstructFile` with full C++20 equality and sequence protocols.
  - Added native handling for SAGE quirks: opaque `BeginScript ... EndScript` Lua blocks, dynamic `<key> = FCurve` block promotion, transparent `ReplaceModule` depth shifting, multi-flag block header splitting, and case-tolerant closing keywords (`End`, `END`, `end`).
  - Implemented non-recursive, stack-based iterative AST serialization (`serialize_iterative` via `SerializationFrame` and `std::visit`) guaranteeing 100% lossless roundtrip reconstruction.
- **OS Memory-Mapped, Zero-Copy Ingestion & Legacy Encodings**:
  - Added Windows `CreateFileMappingW` / `MapViewOfFile` RAII memory-mapped file ingestion (`MMapFile`) with strict UTF-8 path conversion (`std::u8string_view` / `.u8string()`) for zero-copy on-disk parsing across Unicode file paths.
  - Bound Python Buffer Protocol overloads (`bytes`, `bytearray`, `memoryview`) via `ScopedPyBuffer` in `ConstructFile`, `parse_str_buffer`, and `recognize_structure_buffer`, allowing `BigArchive.read_entry()` payloads to be parsed directly over valid UTF-8 spans without intermediate string copying.
  - Implemented automatic UTF-8 BOM stripping and single-pass UTF-8 validation with a seamless fallback to transcode legacy Windows-1252/Latin-1 bytes, preventing decoding crashes at the Python boundary.
- **Public Python API (`lotm.ini`) & Umbrella CLI (`lotm ini`)**:
  - Exposed `lotm.ini` at the top-level package (`lotm.__all__`) and bound all AST node classes and parser routines through `nanobind` (`lotm._core.ini` in `src/bindings/`) with `nb::rv_policy::reference_internal` for in-place AST mutations, full GIL release during parsing/serialization, and strict `_core.pyi` type stubs.
  - Organized high-level Python API into cohesive domain modules: `lotm.ini.parser` (`parse_ini`, `parse_str`), `lotm.ini.formatter` (`format_ini` with atomic `.lotm_tmp` sibling file replacement), and `lotm.ini.diagnostics` (`scan_ini`, `inspect_ini`, `IniInspectionReport`).
  - Registered `lotm ini scan`, `lotm ini format`, and `lotm ini inspect` subcommands under the unified `lotm` umbrella CLI runner.

### Security & Hardening
- **Nesting Depth & File Size Guards**: Enforced `MAX_INI_DEPTH = 16` across all block, `FCurve`, and `BeginScript` transitions to prevent stack exhaustion, and `MAX_INI_FILE_SIZE` (64 MiB) in `MMapFile` and buffer preparation to block Out-Of-Memory (OOM) denial-of-service payloads.
- **Virtual Chroot `#include` Sandboxing**: Implemented `validate_include` using canonical UTF-8 path resolution to confine `#include` directives strictly within the virtual `data/ini` root and block path traversal (`../`) escapes.
- **Legacy 32-Bit Engine Buffer Bounds Validation**: Enforced `SAGE_MAX_BLOCK_NAME_LEN` (256 bytes) on block classes/names and `SAGE_MAX_IDENTIFIER_LEN` (512 bytes) on identifiers via `validate_sage_bounds` across C++ AST constructors, parser routines, and Python property setters to prevent downstream buffer overflows in the 32-bit game executable.

## [0.4.0] - 2026-11-06

### Added
- **Granular Progress Telemetry & Cooperative Cancellation**:
  - Introduced `ProgressReport` structure and `ProgressCallback` (`std::function<bool(const ProgressReport&)>`) across all extraction, packing, and delta patch operations in C++ and Python.
  - Granular telemetry reports `entry_name`, `bytes_transferred`, `file_size`, `total_bytes_transferred`, and `total_archive_size` during multi-megabyte chunk streaming loops.
  - Cooperative preemption: returning `false` (or `Python False`) from `progress_callback` immediately aborts operations with `BigArchiveError` and triggers RAII cleanup.
- **Zero-Copy Buffer Protocol Integration**:
  - `BigPacker.pack_to_memory` and high-level `pack_to_memory` now accept zero-copy Python Buffer Protocol objects (`bytes`, `bytearray`, `memoryview`) via RAII `Py_buffer` pinning.
  - Introduced `BufferAllocator` and `PythonBytesAllocator` to write serialized archive buffers directly into Python `bytes` heap memory without intermediate C++ vector duplication.
- **Single-Asset Chunk Streaming**:
  - Added `stream_entry` to `BigArchive` and `BigOverlay` to stream large asset payloads (e.g. multi-gigabyte video or map files) in 1 MB chunks directly to callbacks without memory spikes.
- **Lookup Performance & Value Semantics**:
  - Optimized `BigArchive` path resolution from $O(N)$ to $O(1)$ via internal lowercase hash indexing.
  - Implemented C++20 value semantics (`operator==`, `operator<=>`) and Python magic methods (`__eq__`, `__lt__`, `__hash__`) for `BigEntry` and `BigOverlayEntry`.
  - Added lifecycle controls (`close()`, `closed`, context manager) to `BigOverlay`.
  - Added `create_directories` strict directory creation flag to `BigArchive::extract_all` and `lotm.big.unpack`.

### Security & Hardening
- **Static CRT & Stable ABI Linkage**:
  - Statically linked MSVC runtime libraries (`/MT`) in Release mode to eliminate external `MSVCP140.dll` dependencies on clean Windows 11 machines.
  - Enabled Python 3.12+ `STABLE_ABI` for forward binary compatibility across Python minor versions.
- **Atomic File Serialization**:
  - Replaced direct in-place output truncation with atomic writes to temporary sibling files (`.lotm_tmp`) followed by `std::filesystem::rename` commits, ensuring pre-existing archives are never corrupted or destroyed on mid-stream exceptions.
- **Header & 32-Bit Limit Hardening**:
  - Enforced strict `total_size >= header_size` validation during archive construction.
  - Upcasted bounds checks to `uintmax_t` to block 32-bit addition wrap-around exploits.

### Changed
- **Command-Line Interface** (Breaking): Removed individual legacy script aliases (`lotm-big-pack`, `lotm-big-unpack`, `lotm-big-diff`, `lotm-big-overlay`) in favor of a centralized subparser architecture. All commands are now invoked through the unified `lotm-big` entry point (`lotm-big pack`, `lotm-big unpack`).
- **CLI Output Isolation**:
  - Isolated CLI command results and summaries to `sys.stdout`, reserving logging handlers strictly for diagnostic telemetry.

## [0.3.0] - 2026-11-03

### Added
- **Core C++ Engine (`lotm_big`) & Python Bindings**:
  - `BigPacker::pack_to_memory`: Serialize directories or in-memory file buffers (`std::vector<std::pair<std::string, std::vector<uint8_t>>>`) directly into a contiguous BIG4 payload byte array without touching the disk.
  - Glob Filtering: Added `filter_pattern` parameter to `BigArchive::get_entries`, `BigArchive::extract_all`, and `lotm.big.unpack` (supporting `*` and `?` with slash normalization).
  - `BigDiff`: Structural and byte-level comparison engine for `BigArchive` instances categorizing added, removed, modified, and unchanged entries.
  - `BigDiff::create_patch`: Generate minimal, standalone SAGE delta patch `.big` archives directly to disk or memory containing only added and modified entries.
  - `BigOverlay`: SAGE engine load-order emulator computing the effective ("last-wins") virtual file tree across multiple overriding archives.
- **Command-Line Interface**:
  - `lotm-big-unpack`: Added `-f` / `--filter` option for selective glob extraction.
  - `lotm-big-diff`: New command evaluating differences between a base and target archive, with an `-o` / `--output` flag to automatically generate a standalone delta patch archive.
  - `lotm-big-overlay`: New command calculating and visualizing the effective file tree and override history across a specified sequence of `.big` files.

## [0.2.0] - 2026-11-01

### Added
- **Core C++ Engine (`lotm_big`) & Python Bindings**:
  - In-memory single-file extraction via `BigArchive::read_entry()` returning `std::vector<uint8_t>` / Python `bytes` (Buffer Protocol compatible).
  - Python context manager support (`__enter__`, `__exit__`) for `BigArchive` to ensure deterministic lifecycle management and memory cleanup.
  - `closed` property and `close()` method to explicitly release in-memory index structures.

### Security & Hardening
- **NTFS Path Validation**: Hardened extraction against extended Win32 and NT namespace prefixes (`\\?\`, `\\.\`, `\??\`).
- **Drive-Relative Traversal**: Blocked directory traversal attempts using Windows drive-relative paths (e.g., `C:file.txt`).
- **Component Sanitization**: Added strict rejection of NTFS reserved characters (`<`, `>`, `:`, `"`, `|`, `?`, `*`), ASCII control characters, and trailing spaces/dots on individual path components.
- **Golden Master Hex Testing**: Hardened `BigPacker` regression checks with direct raw byte layout verification against authoritative SAGE binary signatures.

### Fixed
- Corrected EA header padding tag to an 8-byte block consisting of `"L219"` followed by 4 null bytes (`\0\0\0\0`), replacing the inaccurate ASCII whitespace padding (`"L219    "`) to match official SAGE archives byte-for-byte.

## [0.1.0] - 2026-10-31

### Added
- **Core C++ Engine (`lotm_big`)**:
  - `BigArchive`: Header parsing, bounds validation, and streaming batch extraction of Electronic Arts BIG4 binary archives.
  - `BigPacker`: Directory tree traversal, SAGE-compliant ASCII sorting, EA `L219` header padding, and atomic archive packing.
  - Little-endian/big-endian conversion routines in `lotm::core` (`endian.hpp`).
- **Python Bindings (`lotm.big`)**:
  - High-level `pack(source_dir, output_file)` and `unpack(archive_path, output_dir)` programmatic APIs with `str` and `os.PathLike` support.
  - Native C++ binding bridge (`_core`) built via `nanobind` and packaged via `scikit-build-core`.
  - Contextual CLI tool (`python -m lotm.big`) supporting `pack`, `unpack`, and `list` operations with progress logging.
- **Test Infrastructure**:
  - Native Catch2 C++ unit test suite targeting endianness, packing invariants, and boundary error conditions.
  - Pytest suite covering GIL release, concurrent multi-threading, and roundtrip data fidelity.
  - OpenCppCoverage integration for MSVC/Ninja on Windows.

### Security & Hardening
- **Zip-Slip & Symlink Defense**: Added pre-flight path normalization and a strict abort policy for any directory symlinks detected along the target extraction path.
- **Zip-Bomb Amplification Limit**: Enforced a `MAX_AMPLIFICATION_RATIO` (20x) quota check across all entry records prior to extraction.
- **Win32 Device Sanitization**: Hardened path validation against reserved DOS device names (`CON`, `PRN`, `AUX`, `NUL`, `COM1-9`, `LPT1-9`) and Alternate Data Streams (`:`), including trailing whitespace/dot evasion.
- **Atomic File Cleanup**: Implemented RAII cleanup guards to automatically remove partially written `.big` archives if serialization is aborted or throws an exception.
- **Case-Insensitive Deduplication**: Added sorting and uniqueness validation in `lotm::big::detail` to prevent game-crashing hash collisions in the SAGE engine.

### Fixed
- Resolved Windows CP_ACP legacy code page crashes by replacing `.string()` conversions with `.u8string()` at the C++/Python boundary.
- Fixed GIL-unlocked reference lifetime leaks by capturing Python callbacks by reference.
- Eliminated root logger pollution by scoping configuration to CLI entry points and adding `logging.NullHandler` to the root package.
