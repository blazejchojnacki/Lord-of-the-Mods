# Lord-of-the-Mods
# Roadmap

Architectural direction, completed capabilities, and planned feature tracks for **Lord of the Mods (`lotm`)**.

> **Versioning Policy:** Released history is recorded in [`docs/CHANGELOG.md`](CHANGELOG.md). Planned tracks below are intentionally version-less so priorities can shift cleanly without rewriting roadmap milestones. During `0.y.z` pre-1.0 development, breaking architectural cleanups are preferred over accumulating legacy aliases.

---

## Architectural Principles

1. **Layered, Acyclic Domains:** Keep format parsers (`lotm.big`, `lotm.ini`, `lotm.strings`, `lotm.lua`), cross-file read-only analysis (`lotm.workspace`), archive execution (`lotm.pipeline`), and high-level authoring/refactoring (`lotm.curator`) strictly decoupled over a shared `lotm_core` foundation.
2. **Zero-Copy & Heap Stability:** Parse directly over Win32 memory-mapped pages (`MMapFile`) and Python Buffer Protocol spans (`bytes`, `bytearray`, `memoryview`) using `std::string_view`, while preserving live Python AST reference validity via `StableVector<T>` (favoring zero-retirement positional operations over unsafe compaction).
3. **Resilient & Secure by Default:** Enforce strict Zip-Slip, NTFS/ADS, symlink, Zip-Bomb, nesting-depth, file-size, virtual-chroot `#include`, and 32-bit SAGE buffer bounds guards, while supporting non-strict diagnostic modes for third-party mod corpora.
4. **Formal Library, Thematic GUI:** Keep `lotm` package names formal and self-descriptive (`big`, `ini`, `strings`, `lua`, `pipeline`, `workspace`, `curator`) while reserving thematic branding for downstream GUI applications (*Forge*).
5. **Action-First CLI Symmetry:** Standardize text-domain CLIs around `check` (strictly read-only), `fix` (mutating, supporting `--dry-run`), and `inspect` (structural summary).

---

## Completed Foundations

* **Core C++20 Infrastructure & Packaging (`lotm_core` / `lotm._io`):**
  * Unified `lotm` umbrella CLI with modular domain subparsers, static MSVC CRT linkage, Python 3.12+ `STABLE_ABI` (`abi3`) wheels verified on Python 3.13/3.14, strict Mypy `.pyi` stubs, Ruff linting, Catch2/OpenCppCoverage (>=95%), and Pytest (100% Python coverage).
  * Shared `STATIC` `lotm_core` library (`endian`, `path_utils`, `string_utils`, `text_utils`, `exceptions` (`CoreError`), `stable_vector` (`StableVector<T>`, `SequenceMixin`), `sage_limits`, `encoding` (`TextEncoding`), `mmap_file`), shared `nanobind` sequence/mutation templates in `src/bindings/py_utils.hpp`, and centralised Python atomic file writes + encoding fallback helpers in `src/lotm/_io.py`.
* **EA BIG4 Archives (`lotm.big`):**
  * Native `BigArchive`, `BigPacker`, `BigDiff`, and `BigOverlay` with case-sensitive ASCII index sorting, `L219` padding alignment, $O(1)$ case-insensitive lookups, zero-copy in-memory packing/reading, bounded prefix reads (`read_entry(..., max_bytes=...)`), chunk streaming, delta patch generation, cooperative cancellation (`BigCancelledError`), `BigEntryNotFoundError`, exact entry-list `filter_pattern` sequences, `BigDiffModifiedEntry` + overlay inputs, `BigOverlay.resolve_all()` / `find_overwrites()` / `extract_all(safe_mode=...)`, transactional `safe_mode` staging/rollback (`big_staging.cpp`), and constant-memory streaming repacking (`BigPacker.pack_from_sources()`).
* **SAGE Configuration Parser & AST (`lotm.ini`):**
  * Zero-copy lexer, compile-time `.rodata` first-character-bucketed `DelimiterGroup` schemas with PascalCase names, inline arity templates, non-stackable optional wrapper levels (`AddModule`, `ReplaceModule`, `InheritableModule`), `StructuredValue` blocks (`= OVERRIDE`, `= FCurve`), and `can_nest()` / `allowed_children()` queries.
  * Modernised `ConstructLevel` (`property`, `delimiter`, `has_equals`, ordered `args`), quote-aware tokenization, `StatementNode.key`/`value`/`has_equals`, `IniError` hierarchy (`IniParseError`, `IniIoError`, `IniSecurityError`, `IniAmbiguousMatchError`), unordered glob `find_block`/`find_all`, pointer-identity overloaded `remove()`, cycle-checked cross-parent `move_to()`, `IniFormatOptions` (+ `.canonical()`), iterative validation (`ConstructFile.validate()` -> `IniDiagnostic`) and non-destructive repair (`ConstructFile.repair(unsafe=...)` / `repair_ini()`), `#include` virtual-chroot validation, source-encoding preservation, and action-first `lotm ini check/fix/inspect` CLI.
* **First-Class Localization Domain (`lotm.strings`):**
  * Standalone `lotm_strings` C++20 library, `lotm._core.strings` (`strings.pyi`), `lotm.strings` Python package, and action-first `lotm strings check/fix/inspect` CLI with `StrDocument`, `StrFormatOptions` (+ `.canonical()`), `StrError` hierarchy (`StrParseError`, `StrIoError`, `StrSecurityError`, `StrAmbiguousMatchError`), flexible `<Category>:<Identifier>` parsing, wildcard `find_entry`/`find_all`, pointer-identity `remove()`, `source_encoding`, and `clone()`.
* **Archive-to-AST Pipeline (`lotm.pipeline`):**
  * Interactive `ArchiveEditor` sessions (`has_changes`, `staged_entries`, `is_staged()`, `discard()`, `clear_staged()`, `set_format_options()`, `set_encoding()`, `preview_entry_bytes()`), lightweight BLAKE2b dirty tracking, `source_encoding` preservation with UTF-8 fallback warnings, constant-memory streaming `save()`, pluggable `EntryStage` transformations (`IniAstStage`, `StrAstStage`, `LuaAstStage`, `LuaFormatStage`, `LuaValidateStage`, `FormatConfigStage`), standalone `.lua` editing (`open_lua()` / `edit_lua()`), and one-shot `transform_archive()` repacking or delta patching.
* **Cross-File Indexing & Diagnostics (`lotm.workspace`):**
  * Read-only `WorkspaceSource` across disk directories and `BigOverlay` stacks, `PreprocessorIndex` (`#include` graph and `#define` usage), `WorkspaceIndex` (including standalone `.lua` and embedded `BeginScript` `ScriptCallSite` / `SubObjectReference` indexing), construct and `.str` usage tracers, and scoped `analyze_workspace()` diagnostics (orphans, missing references, Lua script cross-reference/lint diagnostics, SAGE incremental-patch duplicate constructs, last-wins `#define`/`.str` duplicates, and overlay shadowing).
* **First-Class Lua Support (`lotm_lua` / `lotm.lua`):**
  * Zero-dependency C++20 `lotm_lua` engine with an extensible `.rodata` dialect profile registry (`Lua 4.0 (4.0.1)` default for EA BFME2 / RotWK, `--lua-version` selection), zero-copy lexer, iterative structural parser (`LuaDocument`, `LuaFunctionInfo`, `LuaLocalInfo`, `LuaCallSite`, `LuaStringArg`), strict dialect-compatibility validator, static SAGE API linter (`sage_api_functions`), deterministic formatter & minifier, exact byte-offset refactoring (`rename_string_argument`, `rename_symbol`), `lotm._core.lua` (`lua.pyi`), high-level `lotm.lua` API, `lotm lua check/fix/inspect` CLI, and `lotm_ini` embedded `BeginScript` validation/formatting integration (`--skip-scripts`, `--format-scripts`, `LuaScriptWarning`).
* **Empirical Schema & Native Validation Tooling (`tools/`):**
  * Unified INI/INC schema usage, `0`/`1`/`2`/`3+` block-header arity histogram reporting, editable schema export, and isolated candidate schema evaluation (`tools/ini_schema_analyzer.py`, `tools/schema_suite/`), alongside standalone C++ validation, `--canonical`, `--format-scripts`, `--skip-scripts`, `--lua-version`, and throughput benchmarking (`tools/ini_validator.cpp`).

---

## Near-Term Tracks

### Track: Mod Analysis, Refactoring & Templating (`lotm.curator`)
*High-level programmatic analysis and mutating workflow package layered above `lotm.ini` and `lotm.workspace`.*
- [ ] **INI-to-INC Extraction:** Extract a selected block, module, or slice into a standalone `.inc` file at proper nesting depth, optionally replacing the source slice with an `#include` directive atomically.
- [ ] **Semantic Block Grafting & Overlay Diffing:** Emulate SAGE `ReplaceModule` insertion/replacement/deletion and inspect AST-level conflicts across `BigOverlay` load orders.
- [ ] **Template-Driven Arrangement:** Reorder blocks and properties deterministically according to user- or mod-defined templates.
- [ ] **Predictive Refactoring Advisors:** Analyze repeated property/module clusters across a workspace to recommend `.inc` extraction, `#define` macro hoisting, and `ChildObject` inheritance factoring.

---

## Long-Term & Exploratory Tracks

### Localization & Extensible Schemas
- [ ] **Binary `.csf` Support (`lotm.strings`):** Read/write EA compiled `.csf` localization tables and convert cleanly between `.csf` and `.str`.
- [ ] **Extensible Schema Profiles (`SchemaRegistry`):** Additive custom `DelimiterGroup` profiles for BFME1, BFME2, RotWK, and total conversions.

### SAGE Map & World Data (`.map`)
- [ ] **RefPack & Binary Chunk Container:** Decompress `EAR\0` RefPack payloads (with amplification/size guards), parse the `CkMp` TOC and versioned chunk tree (`MapFile`, `MapChunk`), and decode SAGE binary `Dict` properties.
- [ ] **Objects, Sides & Trigger Disassembly:** Decode `WorldInfo`, `ObjectsList`, `SidesList`, `BuildLists`, `PolygonTriggers`, `Waypoints`, and disassemble `PlayerScriptsList` multiplayer/campaign triggers into inspectable ASTs feeding `lotm.workspace` cross-reference checks.
- [ ] **Terrain, Minimap Exporters & Lossless Repack:** Decode `HeightMapData` and `BlendTileData`, export heightmap/passability/minimap bitmaps to PNG/TGA, and support lossless chunk patching with RefPack re-compression.

### 3D & Graphics Asset Pipelines (`.w3d` & DDS)
- [ ] **W3D Mesh & Skeleton Parser:** Parse Westwood 3D chunks (`W3D_CHUNK_MESH`, `W3D_CHUNK_HIERARCHY`, `W3D_CHUNK_ANIMATION`) for vertex buffers, bone hierarchies, UVs, and bounds.
- [ ] **Cross-Asset Sub-Object Verification:** Cross-check `CurDrawableShowSubObject` / `CurDrawableHideSubObject` calls against parsed `.w3d` hierarchies.
- [ ] **Modern Interchange & Texture Exporters:** Export meshes/skeletons/animations to glTF 2.0 (`.gltf`/`.glb`) and decode DXT1/DXT3/DXT5 `.dds`/`.tga` textures to PNG.

### Audio, Video & OpenBFME Interoperability
- [ ] **Audio Event Mapping:** Link `AudioSettings.ini` / `SoundEffects.ini` definitions with raw `.wav`/`.mp3` streams inside `audio.big`.
- [ ] **VP6 Video Demuxing:** Decode and stream EA VP6 cinematic video files.
- [ ] **OpenBFME & Godot 4 Pipeline:** Compilation pipelines translating BIG, INI, MAP, and W3D assets into native Godot 4 scenes, resources, and shaders.

### C ABI & 1.0.0 Stabilization
- [ ] **C ABI Boundary:** Stable `extern "C"` bindings for `lotm_core`, `lotm_big`, `lotm_ini`, `lotm_strings`, and `lotm_lua` for C#, Rust, and Go interop.
- [ ] **SemVer 1.0.0 Stabilization:** Formalize public API stability guarantees and deprecation policies.
