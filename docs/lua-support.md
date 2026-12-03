# Lord-of-the-Mods
# Lua Support Architecture & Implementation Plan

This document captures the architectural analysis, design decisions, and phased implementation plan for introducing first-class SAGE Lua formatting and validation into Lord of the Mods (`lotm`), covering both embedded `BeginScript ... EndScript` blocks inside `.ini`/`.inc` files and standalone `.lua` script files.

---

## 1. Context & Design Decisions

### 1.1 SAGE Engine Lua Dialect
BFME / SAGE games embed **Lua 4.0** in two contexts:
1. **Inline INI scripts (`BeginScript ... EndScript`):** Primarily inside `W3DScriptedModelDraw` (`AnimationState`, `DefaultModelConditionState`, `TransitionState`) blocks, invoking engine hooks such as `CurDrawablePrevAnimationState`, `CurDrawableSetTransitionAnimState`, `CurDrawableShowSubObject`, and `CurDrawableHideSubObject`.
2. **Standalone `.lua` files:** Packed inside `.big` archives (e.g., `data/scripts/scripts.lua`, `lib.lua`, and mod script libraries).

Key dialect quirks that preclude using an off-the-shelf Lua 5.x parser or external runtime dependency:
* **Hybrid INI/Lua comments inside `BeginScript`:** Because the SAGE engine's INI reader strips INI comments before handing the script body to Lua, retail BFME `.ini` files routinely mix Lua comments (`--`, `--[[...]]`) with SAGE INI comments (`;` and `//`, e.g., `; CurDrawableShowSubObject("AXE02")` or `;; Define "Prev"`). Stock Lua parsers treat `;` as an empty statement separator and reject trailing comment text or `//` as syntax errors.
* **Zero-dependency C++20 / `abi3` packaging:** `lotm` ships as a self-contained Windows x64 `abi3` wheel with zero Python runtime dependencies and standalone C++20 static libraries (`lotm_big`, `lotm_ini`) consumed by Catch2 and `tools/ini_validator.cpp`.

### 1.2 Locked-In Design Decisions

| Topic | Decision |
|---|---|
| **Domain Architecture** | Separate first-class domain: `lotm_lua` (C++20 static library) and `lotm.lua` (Python package), with `lotm_ini` delegating `ScriptNode` formatting to `lotm_lua`. |
| **Warning Semantics** | `LuaScriptWarning` is a **non-breaking** Python warning (`UserWarning` subclass) emitted via `PyErr_WarnEx` (CPython `abi3` Limited API). On any lexical or structural error, formatting falls back non-destructively to raw lines. Callers can still promote it to an exception via `warnings.simplefilter("error", LuaScriptWarning)`. |
| **Single-Line Blocks** | Personalisable via `LuaFormatOptions.expand_single_line_blocks`, defaulting to **`True`** (split single-line `if ... then ... end` into multi-line indented blocks). |
| **INI Opt-In & CLI** | Formatting scripts during INI serialization is **opt-in** (`FormatOptions.format_scripts = False` by default to keep lossless roundtrips intact). `lotm ini format` adds `--format-scripts`, and **`--canonical` includes `--format-scripts`**. |
| **Warning Ergonomics** | `LuaScriptWarning` is defined in `lotm._core.lua` / `lotm.lua` and re-exported in `lotm.ini` so INI users do not have to import `lotm.lua` just to filter warnings. |

---

## 2. Dependency Graph & Repository Layout

### 2.1 Acyclic C++ Target Layering
Separating `lotm_lua` mirrors the existing `lotm_big` / `lotm_ini` architecture and keeps dependencies strictly acyclic:

```text
lotm_core (header-only INTERFACE: endian, path_utils, string_utils, [future: file_io / UTF-8])
    ├── lotm_big  (STATIC)
    └── lotm_lua  (STATIC)
            └── lotm_ini  (STATIC, links lotm_core + lotm_lua)
                    └── _core  (nanobind STABLE_ABI .pyd, links lotm_big + lotm_lua + lotm_ini)
```

### 2.2 C++20 Component Breakdown (`lotm_lua`)
Putting lexing, structural validation, and configurable formatting into a single file would create a hard-to-test monolith. `lotm_lua` is split into four focused responsibilities:

| Component | Files | Responsibility |
|---|---|---|
| **Options & Diagnostics** | `include/lua/options.hpp` | `LuaFormatOptions`, `LuaDiagnostic` (1-based `line`, `column`, `message`, optional `context`), `LuaFormatResult` (`formatted_text`, `diagnostics`, `had_errors`), and security limits (`MAX_LUA_DEPTH`, `MAX_LUA_SCRIPT_SIZE`). |
| **Zero-Copy Lexer** | `include/lua/lexer.hpp`, `src/lua/lexer.cpp` | Tokenizes source text into non-owning `std::string_view` tokens with 1-based line/column tracking. Handles Lua 4.0 keywords, identifiers (including `#define` macro symbols), numeric literals, operators, strings (`"..."`, `'...'`, `[[...]]` with escape handling), Lua comments (`--`, `--[[...]]`), and optional SAGE INI comments (`;`, `//` outside quotes, preserving `http://`-style `:` prefixes). Emits lexical diagnostics for unterminated strings, unterminated block comments, and illegal characters. |
| **Structural Validator** | `include/lua/validator.hpp`, `src/lua/validator.cpp` | Iterative stack-based validation (no call-stack recursion) enforcing `MAX_LUA_DEPTH`. Validates balanced block constructs (`if/then/elseif/else/end`, `while/for/do/end`, `repeat/until`, `function/end`), balanced grouping tokens (`()`, `{}`, `[]`), missing `then`/`do`, stray `else`/`elseif`/`end`/`until`, unclosed blocks at EOF, empty conditions (`if then`), and common modding typos (`!=`, `&&`, `||`). Produces token/line-level structural annotations (indent depth, continuation state, single-line block boundaries). |
| **Formatter** | `include/lua/formatter.hpp`, `src/lua/formatter.cpp` | Pure, deterministic, idempotent formatter consuming tokens, structural annotations, and `LuaFormatOptions`. Emits `LuaFormatResult`. If any lexical or structural diagnostic is present, falls back non-destructively to the unformatted raw lines indented at the requested base level. |

### 2.3 Planned Repository Additions & Touchpoints
* **C++ library:**
  * `include/lua/options.hpp`, `include/lua/lexer.hpp`, `include/lua/validator.hpp`, `include/lua/formatter.hpp`
  * `src/lua/CMakeLists.txt`, `src/lua/lexer.cpp`, `src/lua/validator.cpp`, `src/lua/formatter.cpp`
  * Root `CMakeLists.txt`: register `add_subdirectory(src/lua)` before `src/ini` and `src/bindings`.
* **INI integration:**
  * `include/ini/ast.hpp`: add `bool format_scripts{ false }` and `lotm::lua::LuaFormatOptions lua_options{}` to `ini::FormatOptions`.
  * `src/ini/ini_parser.cpp`: preserve relative inner indentation in `ScriptNode::content` (see Section 3.4).
  * `src/ini/serializer.cpp` & `include/ini/parser.hpp`: thread optional `std::vector<std::string>* warnings_out = nullptr` sink through `serialize_iterative` and `.print()` overloads; delegate `ScriptNode` body formatting to `lotm::lua` when `options.format_scripts` is `true`.
  * `src/ini/CMakeLists.txt`: link `lotm_ini` against `lotm_lua`.
* **Python bindings & stubs:**
  * `src/bindings/bind_lua.cpp`: register `lotm._core.lua` submodule, `LuaScriptWarning` (`UserWarning` subclass), `LuaFormatOptions`, `LuaDiagnostic`, `format_lua`, `validate_lua`, and helper `emit_lua_warnings(...)` using `PyErr_WarnEx`.
  * `src/bindings/bind_ini.cpp`: bind `format_scripts` and `lua_options` on `ini.FormatOptions`, re-export `LuaScriptWarning` on `_core.ini`, collect `warnings_out` while GIL is released in `.print()`, and emit warnings once the GIL is reacquired.
  * `src/bindings/CMakeLists.txt`: add `bind_lua.cpp` and link `lotm_lua`.
  * `src/lotm/_core/`: add `lua.pyi`, export `lua` in `__init__.pyi`, and update `ini.pyi` with `FormatOptions` / `LuaScriptWarning` declarations.
* **Python packages & CLI:**
  * `src/lotm/lua/__init__.py`, `src/lotm/lua/formatter.py`, `src/lotm/lua/diagnostics.py`, `src/lotm/lua/cli.py`
  * `src/lotm/__init__.py`: export `lua` in `__all__`.
  * `src/lotm/cli.py`: register `lua_cli.register_subparser(subparsers)` alongside `big` and `ini`.
  * `src/lotm/ini/__init__.py`, `src/lotm/ini/formatter.py`, `src/lotm/ini/cli.py`: expose `LuaScriptWarning`, `format_scripts`, `lua_options`, `--format-scripts`, and include `--format-scripts` in `--canonical`.
  * `src/lotm/pipeline/stages.py`: optionally add `LuaFormatStage` for standalone `.lua` entries (INI `FormatConfigStage` automatically inherits `format_scripts` via `FormatOptions`).
* **Tests, tools & CI:**
  * `tests/cpp/lua/`: `test_lua_lexer.cpp`, `test_lua_validator.cpp`, `test_lua_formatter.cpp` built into `lotm_lua_tests` in `tests/CMakeLists.txt`.
  * `tests/python/lua/`: unit and CLI tests for `lotm.lua`, plus `tests/python/ini/` tests covering `BeginScript` formatting, `pytest.warns(LuaScriptWarning)`, and `warnings.simplefilter("error", LuaScriptWarning)`.
  * `.github/workflows/ci.yml`: add `lotm_lua_tests.exe` to the OpenCppCoverage merge chain and smoke-test `lotm lua --help` and `import lotm.lua`.
  * `tools/ini_validator.cpp`: add `--format-scripts` flag to batch-validate formatting and warning counts against real BFME/BFME2/RotWK `.ini` corpora.

---

## 3. Technical Specification

### 3.1 `LuaFormatOptions` Contract
All options are pure data fields with equality semantics (`operator==` / `__eq__`):

| Field | Type | Default | Description |
|---|---|---|---|
| `indent` | `std::string` / `str` | `"    "` | Indentation unit per nesting level. |
| `expand_single_line_blocks` | `bool` | `true` | Split single-line control blocks (e.g., `if x then y() end`) into multi-line indented blocks. When `false`, preserve valid single-line blocks on one line. |
| `normalize_operator_spacing` | `bool` | `true` | Normalize spacing around binary operators (`==`, `~=`, `<=`, `>=`, `<`, `>`, `=`, `+`, `-`, `*`, `/`, `..`), after commas, and inside parentheses/calls while leaving string literals untouched. |
| `normalize_comments` | `bool` | `false` | When `true`, normalize spacing after comment markers (`--`, `;`, `//`); preserves Lua `--` prefix rather than converting Lua comments to `;`. |
| `coalesce_blank_lines` | `bool` | `false` | Collapse runs of multiple consecutive blank lines inside a script to a single blank line. |
| `allow_ini_comments` | `bool` | `true` (in INI) / `false` (standalone `.lua`) | Treat `;` and `//` outside strings as SAGE INI line comments. |

*Note on `ini::FormatOptions` interaction:* When `ConstructFile.print(opts)` invokes `lotm::lua::format_script` for a `ScriptNode`, `opts.lua_options` is passed through with `indent` defaulting to `opts.indent`, `coalesce_blank_lines` inheriting `opts.coalesce_blank_lines` if not explicitly set, and `allow_ini_comments = true`.

### 3.2 Lexer & Validator Rules
* **Keywords (Lua 4.0):** `and`, `break`, `do`, `else`, `elseif`, `end`, `for`, `function`, `if`, `local`, `nil`, `not`, `or`, `repeat`, `return`, `then`, `until`, `while` (plus `true`/`false` boolean identifiers commonly used in scripts).
* **Block Transitions:**
  * Increase indent after line: `if ... then`, `elseif ... then`, `else`, `for ... do`, `while ... do`, `repeat`, `function(...)`.
  * Dedent current line: `elseif`, `else`, `end`, `until`.
  * Continuation indent (+1 temporary indent): multi-line boolean/expression headers (e.g., `if Prev == "STATE_A" or\n    Prev == "STATE_B" then`) and multi-line parenthesized/braced expressions.
* **Diagnostics Reported (non-exhaustive):**
  * Unterminated double-quoted, single-quoted, or `[[...]]` long string literal.
  * Unterminated `--[[...]]` multi-line comment.
  * Unclosed block at EOF (`if`, `for`, `while`, `function`, `repeat`).
  * Unexpected closing keyword (`end`, `until`, `else`, `elseif`) with no matching opener.
  * Missing `then` after `if`/`elseif` or missing `do` after `for`/`while`.
  * Mismatched or unclosed grouping delimiters (`(`, `)`, `{`, `}`, `[`, `]`).
  * Empty condition (`if then`, `elseif then`, `while do`).
  * Common non-Lua typos (`!=`, `&&`, `||`) outside strings/comments.
  * Nesting depth exceeding `MAX_LUA_DEPTH` (default `32`).

### 3.3 `LuaScriptWarning` Propagation Across the GIL Boundary
To keep `lotm_lua` and `lotm_ini` strictly free of Python headers and safe under `nb::gil_scoped_release`:
1. C++ formatting functions never throw for Lua syntax errors; they populate `std::vector<LuaDiagnostic>` / `std::vector<std::string>* warnings_out` and emit raw fallback lines.
2. Each warning string includes location context when available (e.g., `weapon.ini (BeginScript line 4): unclosed 'if' block before EndScript`).
3. In `src/bindings/bind_lua.cpp` and `src/bindings/bind_ini.cpp`, the GIL is released during parsing/formatting/serialization. After `nb::gil_scoped_release` leaves scope and the GIL is reacquired, the binding iterates over collected warnings and calls:
   * `PyErr_WarnEx(lua_warning_cls, msg.c_str(), 1)` (part of the Python 3.12+ Stable ABI / `abi3`).
   * If `PyErr_WarnEx(...) < 0` (e.g., user configured `warnings.simplefilter("error", LuaScriptWarning)`), immediately `throw nanobind::python_error();` so the configured filter takes effect cleanly.

### 3.4 Preserving Relative Indentation in `ScriptNode` (`src/ini/ini_parser.cpp`)
Currently, `ConstructFile::parse_line` stores each line inside `BeginScript ... EndScript` via `detail::trim_view(raw_line)`, which discards inner Lua indentation at parse time.

Before enabling opt-in Lua formatting:
* Buffer raw lines (right-trimmed of trailing whitespace only) while inside a `ScriptNode`.
* On `EndScript` (or EOF), compute the minimum common leading indentation across all non-empty lines and strip only that shared prefix (dedent).
* Result:
  * Default lossless `.print()` (`format_scripts = false`) preserves relative inner Lua indentation while re-basing the block cleanly to `frame.level + 1`.
  * Opt-in `.print(FormatOptions(format_scripts=True))` re-lexes, validates, and formats the script according to `LuaFormatOptions`.
* Note: verify existing `test_serializer.cpp` and `test_ini_ast.py` expectations when introducing dedent preservation.

### 3.5 Shared Core I/O Consideration
`detail::MMapFile` and `detail::prepare_utf8_view` (UTF-8 BOM stripping + Windows-1252 fallback) currently live in `src/ini/file_io.cpp` and `src/ini/parser_utils.hpp`. When implementing standalone `.lua` disk loading in `lotm_lua`, promote these utilities into `lotm_core` (e.g., `include/core/file_io.hpp` / `src/core/`) so `lotm_ini` and `lotm_lua` share one implementation without code duplication.

---

## 4. Phased Implementation Roadmap

### Phase 1 — Core C++20 `lotm_lua` Engine
1. Create `include/lua/{options,lexer,validator,formatter}.hpp` and `src/lua/{CMakeLists.txt,lexer.cpp,validator.cpp,formatter.cpp}`.
2. Wire `lotm_lua` into root `CMakeLists.txt` and `tests/CMakeLists.txt` (`lotm_lua_tests`).
3. Implement Catch2 suites (`tests/cpp/lua/`) covering:
   * Lua 4.0 keywords, operators, strings, escape sequences, long brackets, `--` and `--[[...]]` comments.
   * SAGE INI `;` and `//` comments (enabled vs. disabled via `allow_ini_comments`), including `http://` preservation.
   * Single-line block expansion (`expand_single_line_blocks = true` vs. `false`), multi-line `if ... or` continuations, nested blocks, idempotency (`format(format(x)) == format(x)`).
   * Every diagnostic category, `MAX_LUA_DEPTH` enforcement, and non-destructive raw fallback.

### Phase 2 — `lotm_ini` Integration & Real-Corpus Validation
1. Update `ScriptNode` parsing in `src/ini/ini_parser.cpp` to preserve relative inner indentation via common-prefix dedenting.
2. Extend `ini::FormatOptions` with `format_scripts` and `lua_options`; wire `warnings_out` into `serialize_iterative` and `.print()`.
3. Link `lotm_ini` against `lotm_lua`.
4. Add `--format-scripts` to `tools/ini_validator.cpp` and run against a real retail BFME / BFME2 / RotWK `data/ini` corpus to confirm zero false-positive `LuaScriptWarning`s and 100% idempotent roundtrips.

### Phase 3 — Python Bindings (`_core.lua`, `_core.ini`), High-Level API, and CLI
1. Add `src/bindings/bind_lua.cpp` exporting `LuaScriptWarning`, `LuaFormatOptions`, `LuaDiagnostic`, `format_lua`, and `validate_lua`.
2. Update `src/bindings/bind_ini.cpp` to bind `format_scripts` / `lua_options`, re-export `LuaScriptWarning`, and emit warnings via `PyErr_WarnEx` after GIL reacquisition.
3. Add `src/lotm/_core/lua.pyi` and update `src/lotm/_core/__init__.pyi` and `src/lotm/_core/ini.pyi` (strict Mypy validation).
4. Create `src/lotm/lua/` (`__init__.py`, `formatter.py`, `diagnostics.py`, `cli.py`) and register `lotm lua` in `src/lotm/cli.py`.
5. Update `src/lotm/ini/` (`__init__.py`, `formatter.py`, `cli.py`) to expose `LuaScriptWarning`, `format_scripts`, `lua_options`, `--format-scripts`, and include `--format-scripts` in `--canonical`.

### Phase 4 — Tests, CI, and Documentation
1. Add `tests/python/lua/` and expand `tests/python/ini/` (including `pytest.warns(LuaScriptWarning)`, `warnings.simplefilter("error", LuaScriptWarning)`, GIL-release multi-threaded formatting, and CLI tests) maintaining 100% Python coverage and >=95% C++ coverage.
2. Update `.github/workflows/ci.yml` to merge `lotm_lua_tests.exe` into OpenCppCoverage and verify `lotm lua --help` and `import lotm.lua` in isolated wheel and Python 3.13/3.14 `abi3` smoke tests.
3. Update `docs/ini-parser.md`, `docs/python-api.md`, `docs/cli.md`, `docs/CHANGELOG.md`, and `README.md`.

---

## 5. Future Lua Capabilities (Post-MVP)

Once `lotm_lua` provides tokenization, structural validation, and formatting, the following BFME modding features can be layered cleanly on top:
* **Archive Pipeline Integration (`lotm.pipeline`):** Add `LuaFormatStage` and `LuaValidateStage` alongside `IniAstStage` / `StrAstStage` to format and lint `data/scripts/*.lua` directly inside `.big` archives and overlays.
* **SAGE API & Lua 4.0 Static Linting:** Check engine calls (`CurDrawablePrevAnimationState`, `CurDrawableSetTransitionAnimState`, `CurDrawableShowSubObject`, `CurDrawableHideSubObject`, `ObjectGrantUpgrade`, `ExecuteAction`) for known names and argument counts, and flag Lua 5.x syntax incompatible with SAGE's Lua 4.0 VM.
* **Cross-Asset Referential Integrity:**
  * Cross-check `CurDrawableSetTransitionAnimState("TRANS_...")` targets against `TransitionState` blocks in the enclosing `Draw` module via `lotm.ini`.
  * Cross-check `CurDrawableShowSubObject` / `CurDrawableHideSubObject` sub-object names against `.w3d` model hierarchies (once `.w3d` support exists).
  * Cross-check `ObjectGrantUpgrade` / script events against `upgrade.ini` and `scriptevents.xml`.
* **Safe Programmatic Refactoring:** Rename animation states, transition states, or sub-objects consistently across both INI block headers and embedded `BeginScript` string arguments when cloning or reskinning units.
* **Optional Release Minification:** Strip comments and non-semantic whitespace when packing release `.big` archives.
