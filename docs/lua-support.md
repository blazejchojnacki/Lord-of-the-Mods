# Lord-of-the-Mods
# Lua Support Architecture & Implementation Plan

This document captures the architectural analysis, design decisions, and phased implementation plan for introducing first-class SAGE Lua formatting, validation, static linting, refactoring, and minification into Lord of the Mods (`lotm`), covering both embedded `BeginScript ... EndScript` blocks inside `.ini`/`.inc` files and standalone `.lua` script files.

---

## 1. Context & Design Decisions

### 1.1 SAGE Engine Lua Dialect
BFME / SAGE games embed **Lua 4.0** in two contexts:
1. **Inline INI scripts (`BeginScript ... EndScript`):** Primarily inside `W3DScriptedModelDraw` (`AnimationState`, `DefaultModelConditionState`, `TransitionState`) blocks, invoking engine hooks such as `CurDrawablePrevAnimationState`, `CurDrawableSetTransitionAnimState`, `CurDrawableShowSubObject`, and `CurDrawableHideSubObject`.
2. **Standalone `.lua` files:** Packed inside `.big` archives (e.g., `data/scripts/scripts.lua`, `lib.lua`, and mod script libraries).

Key dialect quirks that preclude using an off-the-shelf Lua 5.x parser or external runtime dependency:
* **Hybrid INI/Lua comments inside `BeginScript`:** Because the SAGE engine's INI reader strips INI comments before handing the script body to Lua, retail BFME `.ini` files routinely mix Lua comments (`--`, `--[[...]]`) with SAGE INI comments (`;` and `//`, e.g., `; CurDrawableShowSubObject("AXE02")` or `;; Define "Prev"`). Stock Lua parsers treat `;` as an empty statement separator and reject trailing comment text or `//` as syntax errors.
* **Lua 4.0 syntax divergence from Lua 5.x:** Modern Lua 5.x syntax (`#t`, `%`, `...`, `for k, v in pairs(t)`, `goto`) and C-style operators (`!=`, `&&`, `||`) are rejected by BFME's Lua 4.0 VM.
* **Zero-dependency C++20 / `abi3` packaging:** `lotm` ships as a self-contained Windows x64 `abi3` wheel with zero Python runtime dependencies and standalone C++20 static libraries (`lotm_core`, `lotm_big`, `lotm_strings`, `lotm_lua`, `lotm_ini`) consumed by Catch2 and `tools/ini_validator.cpp`.

### 1.2 Locked-In Design Decisions

| Topic | Decision |
|---|---|
| **Domain Architecture** | Separate first-class domain: `lotm_lua` (C++20 static library) and `lotm.lua` (Python package), with `lotm_ini` delegating `ScriptNode` formatting to `lotm_lua`. |
| **Exceptions & Diagnostics** | Mirror `lotm.ini` and `lotm.strings`: `LuaError(ValueError)` -> `LuaParseError`, `LuaIoError`, `LuaSecurityError`; `LuaDiagnostic` exposes `message`, `severity` (`"error"` \| `"warning"`), 1-based `line`, `column`, and `code`. |
| **Warning Semantics** | `LuaScriptWarning` is a **non-breaking** Python warning (`UserWarning` subclass) emitted via `PyErr_WarnEx` (CPython `abi3` Limited API). On any lexical or structural error, formatting falls back non-destructively to raw lines. Callers can still promote it to an exception via `warnings.simplefilter("error", LuaScriptWarning)`. |
| **Single-Line Blocks** | Personalisable via `LuaFormatOptions.expand_single_line_blocks`, defaulting to **`True`** (split single-line `if ... then ... end` into multi-line indented blocks). |
| **INI Opt-In & CLI** | Formatting scripts during INI serialization is **opt-in** (`IniFormatOptions.format_scripts = False` by default to keep lossless roundtrips intact). `lotm ini fix` adds `--format-scripts`, and **`--canonical` includes `--format-scripts`**. `lotm lua` follows action-first symmetry (`check`, help-by-default `fix`, `inspect`). |
| **Warning Ergonomics** | `LuaScriptWarning` is defined in `lotm._core.lua` / `lotm.lua` and re-exported in `lotm.ini` so INI users do not have to import `lotm.lua` just to filter warnings. |

---

## 2. Dependency Graph & Repository Layout

### 2.1 Acyclic C++ Target Layering
Separating `lotm_lua` mirrors the existing `lotm_big` / `lotm_strings` / `lotm_ini` architecture and keeps dependencies strictly acyclic, reusing `lotm_core`'s `MMapFile`, `prepare_utf8_view`, `TextEncoding`, and `text_utils` directly:

```text
lotm_core (STATIC: endian, path_utils, string_utils, text_utils, exceptions, stable_vector, sage_limits, encoding, mmap_file)
    ├── lotm_big      (STATIC)
    ├── lotm_strings  (STATIC)
    └── lotm_lua      (STATIC)
            └── lotm_ini  (STATIC, links lotm_core + lotm_lua)
                    └── _core  (nanobind STABLE_ABI .pyd, links lotm_big + lotm_strings + lotm_lua + lotm_ini)
```

### 2.2 C++20 Component Breakdown (`lotm_lua`)
Putting lexing, structural AST extraction, linting, formatting, minification, and refactoring into a single file would create a hard-to-test monolith. `lotm_lua` is split into focused responsibilities:

| Component | Files | Responsibility |
|---|---|---|
| **Exceptions, Options & Diagnostics** | `include/lua/exceptions.hpp`, `include/lua/options.hpp` | `LuaError` (`LuaParseError`, `LuaIoError`, `LuaSecurityError`), `LuaFormatOptions` (+ `.canonical()`), `LuaDiagnostic` (`message`, `severity`, 1-based `line`, `column`, `code`), `LuaFormatResult` (`formatted_text`, `diagnostics`, `had_errors`), and security limits (`MAX_LUA_DEPTH`, `MAX_LUA_SCRIPT_SIZE`). |
| **Zero-Copy Lexer** | `include/lua/lexer.hpp`, `src/lua/lexer.cpp` | Tokenizes source text into non-owning `std::string_view` tokens with 1-based line/column and exact byte-offset tracking. Handles Lua 4.0 keywords, identifiers (including `#define` macro symbols), numeric literals, operators, strings (`"..."`, `'...'`, `[[...]]` with escape handling), Lua comments (`--`, `--[[...]]`), and optional SAGE INI comments (`;`, `//` outside quotes, preserving `http://`-style `:` prefixes). Emits lexical diagnostics for unterminated strings, unterminated block comments, and illegal characters. |
| **Iterative Structural AST & Validator** | `include/lua/ast.hpp`, `src/lua/parser.cpp` | Iterative stack-based parser (no call-stack recursion) enforcing `MAX_LUA_DEPTH`. Validates balanced block constructs (`if/then/elseif/else/end`, `while/for/do/end`, `repeat/until`, `function/end`), balanced grouping tokens (`()`, `{}`, `[]`), missing `then`/`do`, stray `else`/`elseif`/`end`/`until`, unclosed blocks at EOF, and empty conditions (`if then`). Extracts a lightweight `LuaDocument` (`source_encoding`, `functions`, `calls`, `locals`, `globals`, `diagnostics`) and line-level formatting annotations from a single pass. |
| **Lua 4.0 & SAGE API Linter** | `include/lua/sage_api.hpp`, `include/lua/linter.hpp`, `src/lua/linter.cpp` | Compile-time `.rodata` SAGE Lua API registry (expected arity bounds and parameter kinds: `AnimState`, `TransitionState`, `SubObject`, `Upgrade`, `AudioEvent`, `ModelCondition`). Flags Lua 5.x incompatibilities (`#t`, `%`, `...`, `for k, v in pairs(t)`, `goto`) and non-Lua operators (`!=`, `&&`, `||`), unused/shadowed locals, unreachable code, and SAGE API call arity mismatches, with extensible custom global allowlists (e.g., functions from `data/scripts/*.lua`). |
| **Formatter, Minifier & Refactoring** | `include/lua/formatter.hpp`, `src/lua/formatter.cpp`, `src/lua/refactor.cpp` | Pure, deterministic, idempotent formatter consuming tokens, structural annotations, and `LuaFormatOptions`. Emits `LuaFormatResult`, falling back non-destructively to raw lines indented at the requested base level on lexical or structural errors. Also provides `minify_lua()` (comment/whitespace stripping for release `.big` packing) and byte-offset-accurate `rename_string_argument()` / `rename_symbol()`. |

### 2.3 Planned Repository Additions & Touchpoints
* **C++ library:**
  * `include/lua/{exceptions,options,lexer,ast,sage_api,linter,formatter}.hpp`
  * `src/lua/{CMakeLists.txt,lexer.cpp,parser.cpp,linter.cpp,formatter.cpp,refactor.cpp}`
  * Root `CMakeLists.txt`: register `add_subdirectory(src/lua)` before `src/ini` and `src/bindings`.
* **INI integration:**
  * `include/ini/ast.hpp`: add `bool format_scripts{ false }` and `lotm::lua::LuaFormatOptions lua_options{}` to `ini::IniFormatOptions` (enabled in `IniFormatOptions::canonical()`).
  * `src/ini/ini_parser.cpp`: preserve relative inner indentation in `ScriptNode::content` (see Section 3.4).
  * `src/ini/serializer.cpp` & `include/ini/parser.hpp`: thread optional `std::vector<std::string>* warnings_out = nullptr` sink through `serialize_iterative` and `.print()` overloads; delegate `ScriptNode` body formatting to `lotm::lua` when `options.format_scripts` is `true`.
  * `src/ini/CMakeLists.txt`: link `lotm_ini` against `lotm_lua`.
* **Python bindings & stubs:**
  * `src/bindings/bind_lua.cpp`: register `lotm._core.lua` submodule (`LuaError` hierarchy, `LuaScriptWarning`, `LuaFormatOptions`, `LuaDiagnostic`, `LuaDocument`, `LuaCallSite`, `LuaFunctionInfo`, `parse_lua*`, `format_lua`, `validate_lua`, `lint_lua`, `minify_lua`, `rename_string_argument`, `rename_symbol`, `sage_api_functions`) and helper `emit_lua_warnings(...)` using `PyErr_WarnEx`.
  * `src/bindings/bind_ini.cpp`: bind `format_scripts` and `lua_options` on `ini.IniFormatOptions`, re-export `LuaScriptWarning` on `_core.ini`, collect `warnings_out` while GIL is released in `.print()`, and emit warnings once the GIL is reacquired.
  * `src/bindings/CMakeLists.txt`: add `bind_lua.cpp` and link `lotm_lua`.
  * `src/lotm/_core/`: add `lua.pyi`, export `lua` in `__init__.pyi`, and update `ini.pyi` with `IniFormatOptions` / `LuaScriptWarning` declarations.
* **Python packages, Pipeline, Workspace & CLI:**
  * `src/lotm/lua/`: `__init__.py`, `parser.py`, `formatter.py`, `diagnostics.py`, `refactor.py`, `cli.py`.
  * `src/lotm/__init__.py`: export `lua` in `__all__`.
  * `src/lotm/cli.py`: register `lua_cli.register_subparser(subparsers)` alongside `big`, `ini`, and `strings`.
  * `src/lotm/ini/`: expose `LuaScriptWarning`, `format_scripts`, `lua_options`, `--format-scripts`, and include `--format-scripts` in `--canonical`.
  * `src/lotm/pipeline/`: add `ArchiveEditor.open_lua()` / `edit_lua()`, `LuaFormatStage`, and `LuaValidateStage` (INI `FormatConfigStage` automatically inherits `format_scripts` via `IniFormatOptions`).
  * `src/lotm/workspace/`: discover `.lua` files in `WorkspaceSource`, index `.lua` and `BeginScript` call sites in `WorkspaceIndex`, and add cross-reference script diagnostics in `diagnostics.py`.
* **Tests, tools & CI:**
  * `tests/cpp/lua/`: `test_lua_lexer.cpp`, `test_lua_parser.cpp`, `test_lua_linter.cpp`, `test_lua_formatter.cpp`, `test_lua_refactor.cpp` built into `lotm_lua_tests` in `tests/CMakeLists.txt`.
  * `tests/python/lua/`, plus expanded `tests/python/{ini,pipeline,workspace}/` tests covering `BeginScript` formatting, `pytest.warns(LuaScriptWarning)`, `warnings.simplefilter("error", LuaScriptWarning)`, pipeline stages, and workspace cross-checks.
  * `.github/workflows/ci.yml`: add `lotm_lua_tests.exe` to the OpenCppCoverage merge chain and smoke-test `lotm lua check/fix/inspect --help` and `import lotm.lua`.
  * `tools/ini_validator.cpp`: add `--format-scripts` and `--validate-scripts` flags to batch-validate formatting and diagnostics against real BFME/BFME2/RotWK `.ini` corpora.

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

*Note on `IniFormatOptions` interaction:* When `ConstructFile.print(opts)` invokes `lotm::lua::format_script` for a `ScriptNode`, `opts.lua_options` is passed through with `indent` defaulting to `opts.indent`, `coalesce_blank_lines` inheriting `opts.coalesce_blank_lines` if not explicitly set, and `allow_ini_comments = true`.

### 3.2 Lexer, Validator & Lua 4.0 Linter Rules
* **Keywords (Lua 4.0):** `and`, `break`, `do`, `else`, `elseif`, `end`, `for`, `function`, `if`, `local`, `nil`, `not`, `or`, `repeat`, `return`, `then`, `until`, `while` (plus `true`/`false` boolean identifiers commonly used in scripts).
* **Block Transitions:**
  * Increase indent after line: `if ... then`, `elseif ... then`, `else`, `for ... do`, `while ... do`, `repeat`, `function(...)`.
  * Dedent current line: `elseif`, `else`, `end`, `until`.
  * Continuation indent (+1 temporary indent): multi-line boolean/expression headers (e.g., `if Prev == "STATE_A" or\n    Prev == "STATE_B" then`) and multi-line parenthesized/braced expressions.
* **Diagnostics Reported (non-exhaustive):**
  * **Lexical & Structural (`"error"`):** Unterminated `"..."`, `'...'`, or `[[...]]` string literal; unterminated `--[[...]]` multi-line comment; unclosed block at EOF (`if`, `for`, `while`, `function`, `repeat`); unexpected closing keyword (`end`, `until`, `else`, `elseif`); missing `then` after `if`/`elseif` or missing `do` after `for`/`while`; mismatched or unclosed grouping delimiters (`()`, `{}`, `[]`); empty condition (`if then`, `elseif then`, `while do`); nesting depth exceeding `MAX_LUA_DEPTH` (default `32`).
  * **Lua 4.0 Compatibility (`"error"`):** Lua 5.x syntax incompatible with SAGE's Lua 4.0 VM (`#t`, `%`, `...`, `for k, v in pairs(t)`, `goto` / `::label::`) and common non-Lua typos (`!=`, `&&`, `||`) outside strings/comments.
  * **Static Linting & SAGE API (`"warning"`):** Known engine hook arity/argument checks (`CurDrawablePrevAnimationState`, `CurDrawableSetTransitionAnimState`, `CurDrawableShowSubObject`, `CurDrawableHideSubObject`, `CurDrawablePlaySound`, `CurDrawableAllowToContinue`, `ObjectGrantUpgrade`, `ObjectRemoveUpgrade`, `ObjectHasUpgrade`, `ObjectTestModelCondition`, `ExecuteAction`, `EvaluateCondition`), unused or shadowed locals, and unreachable statements after `return`/`break`.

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
  * Opt-in `.print(IniFormatOptions(format_scripts=True))` re-lexes, validates, and formats the script according to `LuaFormatOptions`.
* Note: verify existing `test_serializer.cpp` and `test_ini_ast.py` expectations when introducing dedent preservation.

### 3.5 Workspace Cross-Reference Checks, Safe Refactoring & Minification
* **Workspace Cross-Referencing (`lotm.workspace`):**
  * Cross-check `CurDrawableSetTransitionAnimState("TRANS_...")` targets against `TransitionState` blocks in the enclosing `Draw` module.
  * Cross-check `CurDrawablePrevAnimationState() == "STATE_..."` values against `StateName` properties in sibling `AnimationState` / `IdleAnimationState` blocks.
  * Cross-check `ObjectGrantUpgrade` / `ObjectRemoveUpgrade` / `ObjectHasUpgrade` against indexed `Upgrade` blocks and `CurDrawablePlaySound` / `ObjectPlaySound` against indexed `AudioEvent` / `Multisound` blocks.
  * Expose extracted `CurDrawableShowSubObject` / `CurDrawableHideSubObject` targets on `WorkspaceIndex` for future `.w3d` verification.
* **Safe Programmatic Refactoring (`lotm.lua`):**
  * `rename_string_argument(source, function_names, old_value, new_value)` and `rename_symbol(source, old_name, new_name)` apply exact lexer byte-offset replacements without touching comments or unrelated string literals.
* **Optional Release Minification (`minify_lua`):**
  * Strips Lua/INI comments and non-semantic whitespace when packing release `.big` archives while preserving required keyword separators and string literals verbatim.

---

## 4. Phased Implementation Roadmap

### Phase 1 — Core C++20 `lotm_lua` Engine
1. Create `include/lua/{exceptions,options,lexer,ast,sage_api,linter,formatter}.hpp` and `src/lua/{CMakeLists.txt,lexer.cpp,parser.cpp,linter.cpp,formatter.cpp,refactor.cpp}` reusing `lotm_core` (`MMapFile`, `prepare_utf8_view`, `TextEncoding`, `text_utils`).
2. Wire `lotm_lua` into root `CMakeLists.txt` and `tests/CMakeLists.txt` (`lotm_lua_tests`).
3. Implement Catch2 suites (`tests/cpp/lua/`) covering:
   * Lua 4.0 keywords, operators, strings, escape sequences, long brackets, `--` and `--[[...]]` comments.
   * SAGE INI `;` and `//` comments (enabled vs. disabled via `allow_ini_comments`), including `http://` preservation.
   * Structural AST/call-site extraction, Lua 5.x compatibility errors, SAGE API arity checks, unused/shadowed locals, and unreachable code.
   * Single-line block expansion (`expand_single_line_blocks = true` vs. `false`), multi-line `if ... or` continuations, nested blocks, idempotency (`format(format(x)) == format(x)`), minification, and byte-offset renames.
   * Every diagnostic category, `MAX_LUA_DEPTH` enforcement, and non-destructive raw fallback.

### Phase 2 — `lotm_ini` Integration & Real-Corpus Validation
1. Update `ScriptNode` parsing in `src/ini/ini_parser.cpp` to preserve relative inner indentation via common-prefix dedenting.
2. Extend `ini::IniFormatOptions` with `format_scripts` and `lua_options`; wire `warnings_out` into `serialize_iterative` and `.print()`.
3. Link `lotm_ini` against `lotm_lua`.
4. Add `--format-scripts` and `--validate-scripts` to `tools/ini_validator.cpp` and run against a real retail BFME / BFME2 / RotWK `data/ini` and `data/scripts` corpus to confirm zero false-positive `LuaScriptWarning`s and 100% idempotent roundtrips.

### Phase 3 — Python Bindings (`_core.lua`, `_core.ini`), High-Level API, Pipeline & CLI
1. Add `src/bindings/bind_lua.cpp` exporting the `LuaError` hierarchy, `LuaScriptWarning`, `LuaFormatOptions`, `LuaDiagnostic`, `LuaDocument`, `LuaCallSite`, `LuaFunctionInfo`, `parse_lua*`, `format_lua`, `validate_lua`, `lint_lua`, `minify_lua`, `rename_string_argument`, `rename_symbol`, and `sage_api_functions`.
2. Update `src/bindings/bind_ini.cpp` to bind `format_scripts` / `lua_options`, re-export `LuaScriptWarning`, and emit warnings via `PyErr_WarnEx` after GIL reacquisition.
3. Add `src/lotm/_core/lua.pyi` and update `src/lotm/_core/__init__.pyi` and `src/lotm/_core/ini.pyi` (strict Mypy validation).
4. Create `src/lotm/lua/` (`__init__.py`, `parser.py`, `formatter.py`, `diagnostics.py`, `refactor.py`, `cli.py`) and register `lotm lua` (`check`, help-by-default `fix`, `inspect`) in `src/lotm/cli.py`.
5. Update `src/lotm/ini/` (`__init__.py`, `formatter.py`, `cli.py`) to expose `LuaScriptWarning`, `format_scripts`, `lua_options`, `--format-scripts`, and include `--format-scripts` in `--canonical`.
6. Add `ArchiveEditor.open_lua()` / `edit_lua()`, `LuaFormatStage`, and `LuaValidateStage` to `src/lotm/pipeline/`.

### Phase 4 — Workspace Cross-Referencing, Tests, CI & Documentation
1. Extend `lotm.workspace` to discover `.lua` files, index `BeginScript` and `.lua` call sites, and cross-check transition states, animation states, upgrades, and audio events against INI blocks.
2. Add `tests/python/lua/` and expand `tests/python/{ini,pipeline,workspace}/` (including `pytest.warns(LuaScriptWarning)`, `warnings.simplefilter("error", LuaScriptWarning)`, GIL-release multi-threaded formatting, and CLI tests) maintaining 100% Python coverage and >=95% C++ coverage.
3. Update `.github/workflows/ci.yml` to merge `lotm_lua_tests.exe` into OpenCppCoverage and verify `lotm lua check/fix/inspect --help` and `import lotm.lua` in isolated wheel and Python 3.13/3.14 `abi3` smoke tests.
4. Add `docs/api/lua.md` and update `docs/ini-parser.md`, `docs/python-api.md`, `docs/cli.md`, `docs/CHANGELOG.md`, and `README.md`.

---

## 5. Deferred External-Asset Hooks

Once `lotm_lua` and `lotm.workspace` integration are complete, the only remaining cross-asset Lua checks depend on future binary asset parsers:
* **`.w3d` Sub-Object Verification:** Cross-check `CurDrawableShowSubObject` / `CurDrawableHideSubObject` sub-object names against parsed `.w3d` model hierarchies once `.w3d` support exists.
* **`scriptevents.xml` & `.map` Trigger Verification:** Cross-check script event hooks against `scriptevents.xml` and `.map` triggers once `.map` / XML parsers exist.
