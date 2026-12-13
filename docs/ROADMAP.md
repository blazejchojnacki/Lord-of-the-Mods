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
  * Interactive `ArchiveEditor` sessions (`has_changes`, `staged_entries`, `is_staged()`, `discard()`, `clear_staged()`, `set_format_options()`, `set_encoding()`, `preview_entry_bytes()`), lightweight BLAKE2b dirty tracking, `source_encoding` preservation with UTF-8 fallback warnings, constant-memory streaming `save()`, pluggable `EntryStage` transformations (`IniAstStage`, `StrAstStage`, `FormatConfigStage`), and one-shot `transform_archive()` repacking or delta patching.
* **Cross-File Indexing & Diagnostics (`lotm.workspace`):**
  * Read-only `WorkspaceSource` across disk directories and `BigOverlay` stacks, `PreprocessorIndex` (`#include` graph and `#define` usage), `WorkspaceIndex`, construct and `.str` usage tracers, and scoped `analyze_workspace()` diagnostics (orphans, missing references, SAGE incremental-patch duplicate constructs, last-wins `#define`/`.str` duplicates, and overlay shadowing).
* **Empirical Schema & Native Validation Tooling (`tools/`):**
  * Unified INI/INC schema usage, `0`/`1`/`2`/`3+` block-header arity histogram reporting, editable schema export, and isolated candidate schema evaluation (`tools/ini_schema_analyzer.py`, `tools/schema_suite/`), alongside standalone C++ validation, `--canonical`, and throughput benchmarking (`tools/ini_validator.cpp`).

---

## Active Track: First-Class Lua Support (`lotm_lua` / `lotm.lua`)

*(User-facing behaviour, dialect rules, and API overview in [`docs/lua-support.md`](lua-support.md).)*

### 1. Core C++20 `lotm_lua` Engine & Extensible Dialect Profiles (`include/lua/`, `src/lua/`)
- [x] **Acyclic Target Layering & Dialect Profile Registry:** Add `STATIC` target `lotm_lua` (`src/lua/CMakeLists.txt`, linking `PUBLIC lotm_core`) registered before `src/ini` and `src/bindings` in root `CMakeLists.txt`. Design a modular, data-driven dialect profile architecture (`include/lua/dialect.hpp` + per-version profiles under `include/lua/dialects/`) fixing the default to **Lua 4.0 (4.0.1)** (EA BFME2 / RotWK) while allowing developers to add future version profiles (e.g., Lua `3.x`, `5.0`, `5.1`) and callers to select a dialect via API or CLI (`--lua-version`).
- [x] **Exceptions, Options & Diagnostics (`include/lua/{exceptions,options}.hpp`):** Implement `LuaError` (`LuaParseError`, `LuaIoError`, `LuaSecurityError`), `LuaFormatOptions` (+ `.canonical()`, `expand_single_line_blocks = true` default, `operator==`), `DiagnosticSeverity`, `LuaDiagnostic` (`message`, `severity`, 1-based `line`, `column`, `code`), `LuaFormatResult` (`formatted_text`, `diagnostics`, `had_errors`), and security limits (`MAX_LUA_DEPTH = 32`, `MAX_LUA_SCRIPT_SIZE = 64 MiB`).
- [x] **Zero-Copy Dialect-Aware Lexer (`include/lua/lexer.hpp`, `src/lua/lexer.cpp`):** Tokenize directly over `std::string_view` with 1-based line/column and exact `[byte_offset, byte_length]` tracking (implementing Lua-specific quote/bracket scanning rather than reusing `lotm::core::find_comment_start`). Support Lua 4.0 keywords, identifiers (`true`/`false` treated as standard identifiers rather than keywords in Lua 4.0), numeric literals, strings (`"..."`, `'...'`, nested `[[...]]` with escape handling), `--` comments, optional SAGE INI `;` / `//` comments (preserving `://` URLs), and unary `%ident` upvalue vs. binary `%` operator distinction.
- [x] **Iterative Structural AST & Mutable `LuaDocument` (`include/lua/ast.hpp`, `src/lua/parser.cpp`):** Build an iterative stack-based parser (no recursion) enforcing `MAX_LUA_DEPTH`, reusing `lotm::core::MMapFile` and `prepare_utf8_view`. Model `LuaCallSite`, `LuaFunctionInfo`, and mutable `LuaDocument` (`name`, `source`, `source_encoding`, `functions`, `calls`, `locals`, `globals`, `diagnostics`, `clone()`, `print(options)`, `operator==`) alongside `LuaParser::parse_file` / `parse_buffer` / `parse_string`.
- [x] **Strict Dialect Compatibility & SAGE API Linter (`include/lua/{sage_api,linter}.hpp`, `src/lua/linter.cpp`):** Emit strict `"error"` compatibility diagnostics for every construct incompatible with the active dialect (under Lua 4.0: Lua 5.0+ `--[[...]]` block comments, `[=[...]=]` long brackets, `#t`, binary `%`, body `...` expressions, generic `for ... in pairs/ipairs(...)` or 3+ loop vars, `goto` / `::label::`, and C-style `!=`/`&&`/`||`, while accepting valid Lua 4.0 `%ident` upvalues, `function f(...)` parameter lists, and 2-variable `for k, v in tbl do`). Add a compile-time `.rodata` SAGE Lua API registry checking hook arity and parameter kinds (`AnimState`, `TransitionState`, `SubObject`, `Upgrade`, `AudioEvent`, `ModelCondition`), unused/shadowed locals, unreachable code after `return`/`break`, and extensible custom global allowlists.
- [x] **Formatter, Minifier & Byte-Offset Refactoring (`include/lua/formatter.hpp`, `src/lua/{formatter,refactor}.cpp`):** Implement a deterministic, idempotent formatter with single-line block expansion, multi-line expression continuation indent, and non-destructive raw-line fallback on errors; add `minify_lua()` and exact lexer byte-offset `rename_string_argument()` / `rename_symbol()`.
- [x] **Native Catch2 Test Suite (`tests/cpp/lua/`):** Add `lotm_lua_tests` (`test_lua_lexer.cpp`, `test_lua_parser.cpp`, `test_lua_linter.cpp`, `test_lua_formatter.cpp`, `test_lua_refactor.cpp`) wired into `tests/CMakeLists.txt` achieving >=95% C++ coverage.

### 2. `lotm_ini` `BeginScript` Integration & Real-Corpus Validation (`lotm_ini` / `tools/`)
- [x] **Relative Indentation Preservation (`src/ini/ini_parser.cpp`):** Buffer right-trimmed raw lines inside `ScriptNode` and strip only the longest common leading whitespace prefix on both `EndScript` and unclosed EOF (before `TransientStateGuard` clears `context_stack_`), verifying existing INI AST/serializer tests.
- [x] **Opt-In Formatting & Warning Sink (`include/ini/{ast,parser}.hpp`, `src/ini/{CMakeLists.txt,serializer.cpp}`):** Link `lotm_ini PUBLIC lotm_lua`; add `bool format_scripts{ false }` and `std::optional<lotm::lua::LuaFormatOptions> lua_options{ std::nullopt }` to `IniFormatOptions` (enabled in `IniFormatOptions::canonical()`; `std::nullopt` inherits INI `indent`, `normalize_comments`, `coalesce_blank_lines` with `allow_ini_comments = true`). Thread optional `source_name` and `warnings_out` through `serialize_iterative` and `ConstructFile` / `ConstructLevel` / `ScriptNode` `.print()` overloads; emit `ScriptNode` lines directly without multi-line `append_indented_text` `lstrip_view` corruption and prevent `coalesce_blank_lines` from bleeding into scripts when explicitly disabled in `lua_options`.
- [x] **Default-On Script Validation with Opt-Out (`include/ini/diagnostics.hpp`, `src/ini/diagnostics.cpp`):** Validate embedded `BeginScript` Lua content by default in `ConstructFile::validate(bool validate_scripts = true, LuaDialect dialect = ...)` so syntax and dialect-compatibility errors surface automatically as `IniDiagnostic` records with INI file line offsets, while callers can opt out via `validate_scripts = false`.
- [x] **Native Corpus Validator (`tools/ini_validator.cpp`):** Add `--format-scripts`, `--skip-scripts`, and `--lua-version` flags and validate against retail BFME2 / RotWK `data/ini` and `data/scripts` corpora to confirm zero false positives and 100% roundtrip idempotency.

### 3. Deterministic Python Bindings, High-Level `lotm.lua` Package & Action-First CLIs (`src/bindings/`, `src/lotm/`)
- [x] **Ordered Binding Init & Shared `LuaScriptWarning` (`src/bindings/{main.cpp,lua_warnings.hpp}`):** Replace unordered `static BindingRegistrar` TU registration with explicit deterministic ordering in `main.cpp` (`big` -> `strings` -> `lua` -> `ini`) so `LuaFormatOptions` and `LuaScriptWarning` are always registered before `bind_ini.cpp`. Share `PyErr_NewException("lotm._core.lua.LuaScriptWarning", PyExc_UserWarning, nullptr)` and post-GIL `PyErr_WarnEx` emission helper across `bind_lua.cpp` and `bind_ini.cpp`.
- [x] **`_core.lua`, `_core.ini` Bindings & Strict Stubs (`src/bindings/bind_{lua,ini}.cpp`, `src/lotm/_core/`):** Bind `lotm._core.lua` (`LuaError` hierarchy, `LuaScriptWarning`, `LuaDialect` / version registry helpers, `LuaFormatOptions`, `LuaDiagnostic`, `LuaCallSite`, `LuaFunctionInfo`, `LuaDocument`, `LuaFormatResult`, `parse_lua*`, `format_lua`, `validate_lua`, `lint_lua`, `minify_lua`, `rename_string_argument`, `rename_symbol`, `sage_api_functions`) with full GIL release (`nb::gil_scoped_release`). Bind `format_scripts`, `lua_options`, `validate_scripts`, and `LuaScriptWarning` re-export on `_core.ini`, emitting collected warnings after GIL reacquisition. Add `lua.pyi` and update `__init__.pyi` and `ini.pyi`.
- [x] **High-Level `lotm.lua` Package & Umbrella CLI (`src/lotm/lua/`, `src/lotm/ini/`, `src/lotm/cli.py`):** Create `src/lotm/lua/{__init__,parser,formatter,diagnostics,refactor,cli}.py` (`SUPPORTED_EXTENSIONS = (".lua",)`, `parse_lua`, `format_lua`, `check_lua_format`, `validate_lua`, `lint_lua`, `inspect_lua` / `LuaInspectionReport`, `minify_lua`, `rename_string_argument`, `rename_symbol`, `sage_api_functions`, `available_dialects`) with PEP 484 re-exports and encoding preservation via `lotm._io`. Register `lotm lua check/fix/inspect` (with `--lua-version`, help-by-default `fix`, `--minify`, `--to-utf8`, `--allow-ini-comments`) in `src/lotm/cli.py`. Update `lotm.ini` (`__init__.py`, `formatter.py`, `diagnostics.py`, `cli.py`) to re-export `LuaScriptWarning`, add `--format-scripts` (to both `check` and `fix`, included in `--canonical`/`--tidy`), `--skip-scripts` (opt-out on `lotm ini check`), and `--lua-version`.

### 4. Pipeline & Workspace Cross-Referencing (`lotm.pipeline` / `lotm.workspace`)
- [x] **Archive Pipeline Lua Support (`src/lotm/pipeline/`):** Add `_OpenedLuaEntry`, `ArchiveEditor.open_lua()` / `edit_lua()`, `.lua` dispatch in `set_format_options()` / `set_encoding()` / `format_entries()`, `LuaAstStage`, `LuaFormatStage` (supporting optional `minify=True`), and `LuaValidateStage`. Suppress `LuaScriptWarning` during silent `_is_ast_dirty()` BLAKE2b checks so read-only dirty queries never emit spurious warnings.
- [x] **Workspace `.lua` Indexing & Cross-Reference Diagnostics (`src/lotm/workspace/`):** Add `.lua` to `WORKSPACE_EXTENSIONS` in `WorkspaceSource` (keeping `PreprocessorIndex` scoped to INI/INC), index standalone `.lua` documents and `BeginScript` call sites on `WorkspaceIndex`, add typed frozen diagnostic dataclasses (`MissingScriptReference`, `ScriptDiagnostic`) as defaulted fields on `WorkspaceDiagnosticReport` cross-checking `TransitionState`, `AnimationState`/`StateName`, `Upgrade`, and `AudioEvent`/`Multisound` references against INI blocks, and expose extracted `CurDrawableShowSubObject` / `CurDrawableHideSubObject` targets for future `.w3d` verification.

### 5. Tests, CI, Packaging & User Documentation
- [x] **Python & Concurrency Test Suites (`tests/python/`):** Add `tests/python/lua/` and expand `tests/python/{ini,pipeline,workspace}/` (including dialect-compatibility errors, `--skip-scripts`, `pytest.warns(LuaScriptWarning)`, `warnings.simplefilter("error", LuaScriptWarning)`, GIL-release multi-threaded formatting, and CLI tests) maintaining 100% Python coverage and >=95% C++ coverage.
- [x] **CI, Coverage & sdist Packaging (`.github/workflows/ci.yml`, `pyproject.toml`):** Chain `lotm_lua_tests.exe` into the OpenCppCoverage merge step, add `lotm.lua` and `lotm lua {check,fix,inspect} --help` to isolated wheel and Python 3.13/3.14 `abi3` smoke tests, and remove `docs/lua-support.md` from `pyproject.toml` `sdist.exclude` so the user guide ships in source distributions.
- [x] **Documentation & Release Sync (`docs/`, `README.md`, `examples/`):** Add `docs/api/lua.md` and update `docs/ini-parser.md`, `docs/sage-engine.md`, `docs/python-api.md`, `docs/cli.md`, `docs/tools.md`, `docs/api/{ini,pipeline,workspace}.md`, `docs/coverage-log.md`, `docs/CHANGELOG.md`, `README.md`, and `examples/`.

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
