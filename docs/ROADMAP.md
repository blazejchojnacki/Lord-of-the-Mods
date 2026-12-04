# Lord-of-the-Mods
# Roadmap

Architectural direction, completed capabilities, and planned feature tracks for **Lord of the Mods (`lotm`)**.

> **Versioning Policy:** Released history is recorded in [`docs/CHANGELOG.md`](CHANGELOG.md). Planned tracks below are intentionally version-less so priorities can shift cleanly without rewriting roadmap milestones. During `0.y.z` pre-1.0 development, breaking architectural cleanups are preferred over accumulating legacy aliases.

---

## Architectural Principles

1. **Layered, Acyclic Domains:** Keep format parsers (`lotm.big`, `lotm.ini`, `lotm.strings`, `lotm.lua`), cross-file read-only analysis (`lotm.workspace`), archive execution (`lotm.pipeline`), and high-level authoring/refactoring (`lotm.curator`) strictly decoupled over a shared `lotm_core` foundation.
2. **Zero-Copy & Heap Stability:** Parse directly over Win32 memory-mapped pages (`MMapFile`) and Python Buffer Protocol spans (`bytes`, `bytearray`, `memoryview`) using `std::string_view`, while preserving live Python AST reference validity via `StableVector<T>`.
3. **Resilient & Secure by Default:** Enforce strict Zip-Slip, NTFS/ADS, symlink, Zip-Bomb, nesting-depth, file-size, virtual-chroot `#include`, and 32-bit SAGE buffer bounds guards, while supporting non-strict diagnostic modes for third-party mod corpora.
4. **Formal Library, Thematic GUI:** Keep `lotm` package names formal and self-descriptive (`big`, `ini`, `strings`, `lua`, `pipeline`, `workspace`, `curator`) while reserving thematic branding for downstream GUI applications (*Forge*).
5. **Action-First CLI Symmetry:** Standardize text-domain CLIs around `check` (strictly read-only), `fix` (mutating, supporting `--dry-run`), and `inspect` (structural summary).

---

## Completed Foundations

* **Core C++20 Infrastructure & Packaging:**
  * Unified `lotm` umbrella CLI with modular domain subparsers, static MSVC CRT linkage, Python 3.12+ `STABLE_ABI` (`abi3`) wheels verified on Python 3.13/3.14, strict Mypy `.pyi` stubs, Ruff linting, Catch2/OpenCppCoverage (>=95%), and Pytest (100% Python coverage).
  * Shared `lotm_core` static library (`endian`, `path_utils`, `string_utils`, `exceptions`, `stable_vector`, `sage_limits`, `encoding`, `mmap_file`) and `ScopedPyBuffer` RAII bindings.
* **EA BIG4 Archives (`lotm.big`):**
  * Native `BigArchive`, `BigPacker`, `BigDiff`, and `BigOverlay` with case-sensitive ASCII index sorting, `L219` padding alignment, $O(1)$ case-insensitive lookups, zero-copy in-memory packing/reading, chunk streaming, delta patch generation, cooperative cancellation, `find_overwrites()`, and transactional `safe_mode` extraction with backup-and-rollback.
* **SAGE Configuration Parser & AST (`lotm.ini`):**
  * Zero-copy lexer, compile-time `.rodata` first-character-bucketed `DelimiterGroup` schemas with PascalCase names and non-stackable optional wrapper levels (`AddModule`, `ReplaceModule`, `InheritableModule`), `StructuredValue` blocks (`= OVERRIDE`, `= FCurve`), iterative serialization with `FormatOptions`, `#include` virtual-chroot validation, and fluent AST queries/mutations.
* **Archive-to-AST Pipeline (`lotm.pipeline`):**
  * Zero-copy `ArchiveEditor` sessions, pluggable `EntryStage` transformations (`IniAstStage`, `StrAstStage`, `FormatConfigStage`), and one-shot `transform_archive()` repacking or delta patching.
* **Cross-File Indexing & Diagnostics (`lotm.workspace`):**
  * Read-only `WorkspaceSource` across disk directories and `BigOverlay` stacks, `PreprocessorIndex` (`#include` graph and `#define` usage), `WorkspaceIndex`, construct and `.str` usage tracers, and scoped `analyze_workspace()` diagnostics (orphans, missing references, SAGE incremental-patch duplicate constructs, last-wins `#define`/`.str` duplicates, and overlay shadowing).
* **Empirical Schema Tooling (`tools/`):**
  * Corpus delimiter usage and `0`/`1`/`2`/`3+` block-header arity histogram reporting (`tools/delimiter_usage_report.py`) and isolated candidate schema evaluation (`tools/test_schema_candidate.py`, `tools/schema_suite/`).

---

## Active Track: Core Foundation, Localization Separation & INI Modernization

### 1. Shared Core & Internal Plumbing (`lotm_core` / `lotm._io`)
- [x] Promote `CoreError` (`IoError`, `FileSizeLimitError`, `BoundsError`), `StableVector<T>`, `SequenceMixin`, `validate_sage_bounds`, `MMapFile`, and UTF-8/CP1252 `prepare_utf8_view` into `STATIC` `lotm_core`.
- [x] Promote shared `nanobind` sequence/index binding templates into `src/bindings/py_utils.hpp` and centralize Python atomic file writes (`tempfile.mkstemp` + `os.fsync` + `os.replace`) into `src/lotm/_io.py`.

### 2. First-Class Localization Domain (`lotm_strings` / `lotm.strings`)
- [ ] Extract `lotm_strings` (`include/strings/`, `src/strings/`), `lotm._core.strings`, `src/lotm/_core/strings.pyi`, `lotm.strings`, and `lotm strings` CLI (`check`, `fix`, `inspect`).
- [ ] Introduce dedicated `StrFormatOptions` and specific exception hierarchy (`StrError` -> `StrParseError`, `StrIoError`, `StrSecurityError`, `StrAmbiguousMatchError`).
- [ ] Replace rigid category delimiter tables and `recognize_structure` in `StrParser` with flexible `<Category>:<Identifier>` header validation.
- [ ] Clean break in `lotm_ini` / `lotm.ini`: remove `RootItem`, `StrEntry`, `StrDocument`, `StrParser`, `DelimiterGroup.from_str_schema()`, and `.str` branches; rewire `lotm.pipeline` and `lotm.workspace` to consume `lotm.strings`.
- [ ] Wire `lotm_strings_tests.exe` into CI OpenCppCoverage and verify `import lotm.strings` / `lotm strings --help` in wheel and `abi3` smoke tests.

### 3. Structural Module Splits & INI-Only Schema Tooling
- [ ] Split oversized modules along responsibility boundaries:
  - `src/big/big_staging.cpp` (transactional `safe_mode` staging/rollback from `big_archive.cpp`)
  - `src/big/big_writer.cpp` (shared BIG4 layout and `AtomicArchiveWriter` from `big_packer.cpp`)
  - `include/ini/delimiter_group.hpp` (`DelimiterGroup` handle from `schema_rules.hpp`)
  - `src/lotm/workspace/{diagnostic_types,duplicates,diagnostics}.py`
  - Split large test files (`test_big_safe_mode.cpp`, `test_big_diff_overlay.py`, `tests/python/strings/`)
- [ ] Fuse `tools/delimiter_usage_report.py` and `tools/test_schema_candidate.py` into an INI-only `tools/ini_schema_analyzer.py` + `tools/schema_suite/` package (dropping `.str` tracking).
- [ ] Add `--canonical`, `--show-warnings`, and throughput benchmarks to `tools/ini_validator.cpp`.

### 4. INI AST Modernization, Header Arity & Action-First CLI (`lotm_ini` / `lotm.ini`)
- [ ] **Header Model Overhaul (`ConstructLevel`):** Replace `_class`, `name`, and `identifier` with `property` (for `<property> = <delimiter>` `StructuredValue` blocks), `delimiter`, `has_equals`, and ordered `args: std::vector<std::string>` (with `std::array` in compile-time schema tables) and quote-aware header tokenization.
- [ ] **Compile-Time Header Arity Rules:** Encode empirically validated arity bounds and `=` policies from retail corpus histograms into `schema_rules.hpp` / `schema.hpp` to tighten `.inc` disambiguation, prevent key-value statements from falsely opening blocks, and flag header typos as warnings.
- [ ] **Unordered Glob Queries & Overloaded `remove()`:** Update `find_block` (raising `IniAmbiguousMatchError` on multi-match) and `find_all` to match `args` as unordered glob patterns (`*`, `?`), and replace `remove_block` with pointer-identity overloaded `remove(node | nodes)`.
- [ ] **Domain Exceptions & Options:** Introduce `IniError` (`IniParseError`, `IniIoError`, `IniSecurityError`, `IniAmbiguousMatchError`) and `IniFormatOptions`.
- [ ] **Single-File Non-Destructive Repair:** Automated repair passes for unclosed blocks at EOF, stray `End` tokens, missing `=`, header typos/missing `;` comment markers, and legacy Windows-1252 normalization.
- [ ] **Action-First CLI (`check` / `fix` / `inspect`):** Standardize `lotm ini` and `lotm strings` on strictly read-only `check` (`--syntax`, `--format`, `--arity`, `--warnings`, `--diff`) and mutating `fix` (`--format`, `--canonical`, `--repair`, `--dry-run`, `-o`) with recursive directory support.

### 5. Archive Streaming Repack & BIG Ergonomics (`lotm_big` / `lotm.pipeline`)
- [ ] **Constant-Memory Streaming Repack:** Add native C++ range-copy repacking in `BigPacker` backing `ArchiveEditor.save()` so untouched entries stream directly from source `.big` byte offsets without materializing full archives in RAM.
- [ ] **Typed Missing-Entry Exception:** Add `BigEntryNotFoundError(BigArchiveError, KeyError)` for `BigArchive.resolve()` and `BigOverlay.resolve()`.

---

## Near-Term Tracks

### Track: Mod Analysis, Refactoring & Templating (`lotm.curator`)
*High-level programmatic analysis and mutating workflow package layered above `lotm.ini` and `lotm.workspace`.*
- [ ] **INI-to-INC Extraction:** Extract a selected block, module, or slice into a standalone `.inc` file at proper nesting depth, optionally replacing the source slice with an `#include` directive atomically.
- [ ] **Semantic Block Grafting & Overlay Diffing:** Emulate SAGE `ReplaceModule` insertion/replacement/deletion and inspect AST-level conflicts across `BigOverlay` load orders.
- [ ] **Template-Driven Arrangement:** Reorder blocks and properties deterministically according to user- or mod-defined templates.
- [ ] **Predictive Refactoring Advisors:** Analyze repeated property/module clusters across a workspace to recommend `.inc` extraction, `#define` macro hoisting, and `ChildObject` inheritance factoring.

### Track: First-Class Lua Support (`lotm_lua` / `lotm.lua`)
*(Detailed architectural specification in `docs/lua-support.md`.)*
- [ ] **Core C++20 `lotm_lua` Engine:** Zero-copy Lua 4.0 + SAGE INI-comment lexer, iterative stack-based structural validator, and deterministic idempotent formatter (`LuaFormatOptions` with `expand_single_line_blocks = true` default and non-destructive fallback).
- [ ] **`lotm_ini` `BeginScript` Integration:** Preserve relative inner indentation in `ScriptNode::content`, add `format_scripts` / `lua_options` to `IniFormatOptions`, and propagate `LuaScriptWarning` via `PyErr_WarnEx`.
- [ ] **CLI, Pipeline & Cross-Reference Linting:** Register `lotm lua check/fix/inspect`, add `LuaFormatStage` / `LuaValidateStage` to `lotm.pipeline`, validate SAGE Lua 4.0 API calls, and cross-check `BeginScript` animation/upgrade references against INI blocks.

---

## Long-Term & Exploratory Tracks

### Localization & Extensible Schemas
- [ ] **Binary `.csf` Support (`lotm.strings`):** Read/write EA compiled `.csf` localization tables and convert cleanly between `.csf` and `.str`.
- [ ] **Extensible Schema Profiles (`SchemaRegistry`):** Additive custom `DelimiterGroup` profiles for BFME1, BFME2, RotWK, and total conversions.

### SAGE Map & World Data (`.map`)
- [ ] **Binary Chunk Parser:** Decode `.map` chunk headers, compression layers, heightmap grids, tile blend tables, and object placements.
- [ ] **Terrain & Minimap Exporter:** Extract preview bitmaps and render heightmap data to PNG/TGA.
- [ ] **Trigger Disassembly:** Parse multiplayer scripting and campaign mission triggers into inspectable ASTs.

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
