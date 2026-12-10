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

* **Core C++20 Infrastructure & Packaging:**
  * Unified `lotm` umbrella CLI with modular domain subparsers, static MSVC CRT linkage, Python 3.12+ `STABLE_ABI` (`abi3`) wheels verified on Python 3.13/3.14, strict Mypy `.pyi` stubs, Ruff linting, Catch2/OpenCppCoverage (>=95%), and Pytest (100% Python coverage).
  * Shared `lotm_core` static library (`endian`, `path_utils`, `string_utils`, `text_utils`, `exceptions`, `stable_vector`, `sage_limits`, `encoding`, `mmap_file`) and `ScopedPyBuffer` / sequence-protocol RAII bindings.
* **EA BIG4 Archives (`lotm.big`):**
  * Native `BigArchive`, `BigPacker`, `BigDiff`, and `BigOverlay` with case-sensitive ASCII index sorting, `L219` padding alignment, $O(1)$ case-insensitive lookups, zero-copy in-memory packing/reading, chunk streaming, delta patch generation, cooperative cancellation, `find_overwrites()`, and transactional `safe_mode` extraction with backup-and-rollback.
* **SAGE Configuration Parser & AST (`lotm.ini`):**
  * Zero-copy lexer, compile-time `.rodata` first-character-bucketed `DelimiterGroup` schemas with PascalCase names and non-stackable optional wrapper levels (`AddModule`, `ReplaceModule`, `InheritableModule`), `StructuredValue` blocks (`= OVERRIDE`, `= FCurve`), iterative serialization, `#include` virtual-chroot validation, and fluent AST queries/mutations.
* **Archive-to-AST Pipeline (`lotm.pipeline`):**
  * Zero-copy `ArchiveEditor` sessions, pluggable `EntryStage` transformations (`IniAstStage`, `StrAstStage`, `FormatConfigStage`), and one-shot `transform_archive()` repacking or delta patching.
* **Cross-File Indexing & Diagnostics (`lotm.workspace`):**
  * Read-only `WorkspaceSource` across disk directories and `BigOverlay` stacks, `PreprocessorIndex` (`#include` graph and `#define` usage), `WorkspaceIndex`, construct and `.str` usage tracers, and scoped `analyze_workspace()` diagnostics (orphans, missing references, SAGE incremental-patch duplicate constructs, last-wins `#define`/`.str` duplicates, and overlay shadowing).
* **Empirical Schema & Native Validation Tooling (`tools/`):**
  * Unified INI/INC schema usage, `0`/`1`/`2`/`3+` block-header arity histogram reporting, editable schema export, and isolated candidate schema evaluation (`tools/ini_schema_analyzer.py`, `tools/schema_suite/`), alongside standalone C++ validation and throughput benchmarking (`tools/ini_validator.cpp`).

---

## Active Track: Core Foundation, Localization Separation, Interactive Editing & BIG Parity

### 1. Shared Core & Internal Plumbing (`lotm_core` / `lotm._io`)
- [x] Promote `CoreError` (`IoError`, `FileSizeLimitError`, `BoundsError`), `StableVector<T>`, `SequenceMixin`, `validate_sage_bounds`, `MMapFile`, `text_utils.hpp`, and `TextEncoding` (`utf-8`, `utf-8-sig`, `cp1252`, `utf-16-le`, `utf-16-be`) into `STATIC` `lotm_core`.
- [x] Promote shared `nanobind` sequence/positional-mutation binding templates (`insert`, `pop`, `__delitem__`, `move`, `clear`) into `src/bindings/py_utils.hpp` and centralize Python atomic file writes into `src/lotm/_io.py`.

### 2. First-Class Localization Domain (`lotm_strings` / `lotm.strings`)
- [x] Extract `lotm_strings` (`include/strings/`, `src/strings/`), `lotm._core.strings`, `src/lotm/_core/strings.pyi`, `lotm.strings`, and action-first `lotm strings` CLI (`check`, `fix`, `inspect`).
- [x] Introduce dedicated `StrFormatOptions`, specific exception hierarchy (`StrError` -> `StrParseError`, `StrIoError`, `StrSecurityError`, `StrAmbiguousMatchError`), flexible `<Category>:<Identifier>` parsing, wildcard `find_entry`/`find_all`, and pointer-identity overloaded `remove()`.
- [x] Clean break in `lotm_ini` / `lotm.ini`: remove `RootItem`, `StrEntry`, `StrDocument`, `StrParser`, `DelimiterGroup.from_str_schema()`, and `.str` branches; rewire `lotm.pipeline` and `lotm.workspace` to consume `lotm.strings`.
- [x] Wire `lotm_strings_tests.exe` into CI OpenCppCoverage and verify `import lotm.strings` / `lotm strings --help` in wheel and `abi3` smoke tests.
- [x] Add `source_encoding`, `clone()`, `StrFormatOptions.canonical()`, `IniFormatOptions` (clean rename from `FormatOptions`) + `IniFormatOptions.canonical()`, `encoding` preservation in `format_str`/`format_ini`, and explicit PEP 484 public re-exports.

### 3. Interactive Pipeline Session & Encoding Preservation (`lotm.pipeline`)
- [x] Add `ArchiveEditor` session controls: `has_changes`, `staged_entries`, `is_staged()`, `discard()`, `clear_staged()`, `set_format_options()`, `set_encoding()`, and `preview_entry_bytes()`.
- [x] Track dirty state via lightweight BLAKE2b digests so `open_ini()` / `open_str()` do not count as edits until mutated or explicitly reformatted/re-encoded.
- [x] Preserve each opened entry's `source_encoding` on serialization; emit a Python warning and fall back to UTF-8 if new characters cannot be represented in the original legacy encoding.

### 4. Structural Module Splits & INI-Only Schema Tooling
- [x] Split oversized modules along responsibility boundaries:
  - `src/big/big_staging.cpp` (transactional `safe_mode` staging/rollback shared by `BigArchive` and `BigOverlay`)
  - `src/big/big_writer.cpp` (shared BIG4 layout and `AtomicArchiveWriter` from `big_packer.cpp`)
  - `include/ini/delimiter_group.hpp` (`DelimiterGroup` handle from `schema_rules.hpp`)
  - `src/lotm/workspace/{diagnostic_types,duplicates,diagnostics}.py`
  - Split large test files (`test_big_safe_mode.cpp`, `test_big_diff_overlay.py`)
- [x] Fuse `tools/delimiter_usage_report.py` and `tools/test_schema_candidate.py` into an INI-only `tools/ini_schema_analyzer.py` + `tools/schema_suite/` package.
- [x] Add `--canonical` and throughput benchmarks to `tools/ini_validator.cpp`.

### 5. INI AST Modernization, Header Arity, Diagnostics & Action-First CLI (`lotm_ini` / `lotm.ini`)
- [x] **Header Model Overhaul (`ConstructLevel`):** Cleanly replace `_class`, `name`, and `identifier` with `property` (for `<property> = <delimiter>` `StructuredValue` blocks), `delimiter`, `has_equals`, and ordered `args: std::vector<std::string>` (with `std::array` in compile-time schema tables) and quote-aware header tokenization.
- [x] **Compile-Time Header Arity Rules:** Encode empirically validated arity bounds and `=` policies from retail corpus histograms into `schema_rules.hpp` / `schema.hpp` via unified inline `<arg>`/`<*>` delimiter templates to tighten `.inc` disambiguation, prevent key-value statements from falsely opening blocks, and flag header typos as warnings.
- [x] **Unordered Glob Queries, Overloaded `remove()` & Cross-Parent Moves:** Update `find_block` (raising `IniAmbiguousMatchError` on multi-match) and `find_all` to match `args` as unordered glob patterns (`*`, `?`), replace `remove_block` with pointer-identity overloaded `remove(node | nodes)`, and add cycle-checked cross-parent `move_to()`.
- [x] **Schema Nesting Queries & Post-Mutation Validation:** Add `DelimiterGroup.can_nest()`, `DelimiterGroup.allowed_children()`, and `ConstructFile.validate()` returning structured `IniDiagnostic` records (`message`, `severity`, `line`, `column`, `code`), alongside source line spans (`source_line`, `source_end_line`) and `StatementNode.key` / `value` / `has_equals` views.
- [x] **Domain Exceptions:** Introduce `IniError` (`IniParseError`, `IniIoError`, `IniSecurityError`, `IniAmbiguousMatchError`).
- [x] **Single-File Non-Destructive Repair:** Automated repair passes (`ConstructFile.repair(unsafe=...)` and `repair_ini()`) for unclosed blocks/scripts at EOF, stray `End` tokens, missing/unexpected `=`, excess header tokens (`unsafe=True`), and `--to-utf8` legacy encoding normalization.
- [x] **Action-First CLI (`check` / `fix` / `inspect`):** Standardize `lotm ini` alongside `lotm strings` on strictly read-only `check` (`--syntax`, `--format`, `--arity`, `--warnings`, `--diff`) and help-by-default mutating `fix` (`--format`, `--canonical`, `--repair`, `--unsafe-fixes`, `--tidy`, `--to-utf8`, `--dry-run`, `-o`) with recursive directory support.

### 6. Archive Multi-Overlay Parity, Streaming Repack & BIG Ergonomics (`lotm_big` / `lotm.pipeline`)
- [x] **Dedicated Exceptions & Bounded Prefix Reads:** Add `BigEntryNotFoundError(BigArchiveError, KeyError)`, `BigCancelledError(BigArchiveError)` (for `progress_callback` cancellation; `stream_entry` preserves non-throwing early stop), and `read_entry(..., max_bytes=...)` on `BigArchive` and `BigOverlay`.
- [x] **`BigOverlay` Extraction, Overwrites & Override History:** Add `BigOverlay.find_overwrites()`, `BigOverlay.extract_all(..., safe_mode=...)` (sharing `big_staging.cpp` with `BigArchive`), `BigOverlay.resolve_all()` (full load-order override chain), and `BigOverlay` support in top-level `lotm.big.find_overwrites()`.
- [x] **Exact Entry-List Filtering (`filter_pattern: str | Sequence[str] | None`):** Support case-insensitive slash-normalized virtual path sequences (with `UserWarning` on missing requested entries and clean empty-sequence handling) alongside glob patterns across extraction, overwrite scanning, diffing, and delta patch creation.
- [x] **`BigDiff` Progress, Cancellation, Paired Modified Entries & Overlay Inputs:** Add `progress_callback` with `BigCancelledError`, `BigDiffModifiedEntry` (`base_entry`, `target_entry`, `size_delta`), and `BigOverlay` (plus mixed archive/overlay) inputs on `BigDiff.compare()`, `BigDiff.create_patch()`, and `BigDiff.create_patch_to_memory()`.
- [x] **Constant-Memory Streaming Repack:** Add native C++ range-copy repacking (`BigPacker.pack_from_sources`) backing `ArchiveEditor.save()` so untouched entries stream directly from source `.big` byte offsets without materializing full archives in RAM.

---

## Near-Term Tracks

### Track: First-Class Lua Support (`lotm_lua` / `lotm.lua`)
*(Detailed architectural specification in `docs/lua-support.md`.)*
- [ ] **Core C++20 `lotm_lua` Engine & Structural AST:** Zero-copy Lua 4.0 + SAGE INI-comment lexer, iterative stack-based structural AST/symbol extractor (`LuaDocument`, `LuaCallSite`, `LuaFunctionInfo`), `LuaError` hierarchy (`LuaParseError`, `LuaIoError`, `LuaSecurityError`), `LuaDiagnostic`, and deterministic idempotent formatter (`LuaFormatOptions` with `expand_single_line_blocks = true` default and non-destructive fallback).
- [ ] **Lua 4.0 & SAGE API Linter, Minifier & Refactoring:** Flag Lua 5.x syntax incompatible with BFME's Lua 4.0 VM, unused/shadowed locals, unreachable code, and SAGE API call arity against a compile-time `.rodata` engine registry; add optional release minification (`minify_lua`) and byte-offset-accurate string-argument/symbol renaming.
- [ ] **`lotm_ini` `BeginScript` Integration:** Preserve relative inner indentation in `ScriptNode::content`, add `format_scripts` / `lua_options` to `IniFormatOptions`, propagate `LuaScriptWarning` via `PyErr_WarnEx`, and add `--format-scripts` / `--validate-scripts` to `tools/ini_validator.cpp`.
- [ ] **CLI, Pipeline & Cross-Reference Linting:** Register `lotm lua check/fix/inspect` (help-by-default `fix`), add `ArchiveEditor.open_lua()` / `edit_lua()` and `LuaFormatStage` / `LuaValidateStage` to `lotm.pipeline`, index `.lua` scripts in `lotm.workspace`, and cross-check `BeginScript` transition, animation-state, upgrade, and audio references against INI blocks.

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
- [ ] **C ABI Boundary:** Stable `extern "C"` bindings for `lotm_core`, `lotm_big`, `lotm_ini`, and `lotm_strings` for C#, Rust, and Go interop.
- [ ] **SemVer 1.0.0 Stabilization:** Formalize public API stability guarantees and deprecation policies.
