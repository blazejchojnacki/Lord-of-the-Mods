# Lord-of-the-Mods
# SAGE Engine Lua Support Guide

Lord of the Mods (`lotm.lua`) provides a zero-dependency C++20 engine and Python API for parsing, validating, linting, formatting, refactoring, and minifying SAGE engine Lua scripts—covering both embedded `BeginScript ... EndScript` blocks inside `.ini`/`.inc` files and standalone `.lua` script libraries (`data/scripts/*.lua`).

---

## 1. SAGE Engine Lua Dialect & Version Support

### 1.1 Default Target: EA BFME2 / RotWK (Lua 4.0 / 4.0.1)
Electronic Arts' SAGE engine across *The Battle for Middle-earth*, *The Battle for Middle-earth II* (*BFME2*), and *The Rise of the Witch-king* (*RotWK*) embeds **Lua 4.0 (4.0.1)** in two contexts:

1. **Inline INI scripts (`BeginScript ... EndScript`):** Embedded primarily inside `W3DScriptedModelDraw` (`AnimationState`, `DefaultModelConditionState`, `TransitionState`) blocks, invoking engine hooks such as `CurDrawablePrevAnimationState`, `CurDrawableSetTransitionAnimState`, `CurDrawableShowSubObject`, and `CurDrawableHideSubObject`.
2. **Standalone `.lua` files:** Packed inside `.big` archives (such as `data/scripts/scripts.lua`, `lib.lua`, and mod script libraries).

Because the SAGE runtime differs sharply from modern Lua 5.x, `lotm.lua` defaults strictly to the **Lua 4.0 (`"4.0"`)** dialect profile and treats SAGE's embedded scripting quirks natively:

* **Hybrid INI/Lua Comments inside `BeginScript`:** Because SAGE's INI reader strips INI comments before handing a `BeginScript` body to the Lua VM, retail `.ini` scripts routinely mix Lua `--` comments with SAGE INI comments (`;` and `//`, e.g., `; CurDrawableShowSubObject("AXE02")`). When `allow_ini_comments=True` (the default for embedded INI scripts), `lotm.lua` recognises `;` and `//` outside string literals while preserving URLs such as `http://`.
* **`EndScript` Line-Level Precedence:** SAGE's INI parser terminates `BeginScript` blocks on any line whose first token is `EndScript` (case-insensitively) before Lua parses the body, so `EndScript` always closes the enclosing `ScriptNode`.

### 1.2 Strict Dialect Compatibility Rules (Lua 4.0)
Any syntax or construct unsupported by the active Lua version raises a **compatibility error** (`severity="error"`), preventing scripts that would fail to load in the game engine from silently passing validation.

| Construct | Lua 4.0 (`"4.0"`, default) Behaviour |
|---|---|
| `%ident` upvalues inside nested functions (`return %x`) | **Valid** Lua 4.0 upvalue syntax |
| Vararg parameter lists (`function f(a, ...)`) | **Valid** Lua 4.0 syntax (binds implicit local `arg` table) |
| Table traversal loop (`for k, v in tbl do ... end`) | **Valid** Lua 4.0 two-variable table `for` loop |
| Nested long strings (`[[ outer [[ inner ]] outer ]]`) | **Valid** Lua 4.0 nested long-bracket string literal |
| `true` / `false` identifiers | **Valid** (treated as standard identifiers/constants, not reserved keywords, matching Lua 4.0 where only `nil` is falsy) |
| Block comments (`--[[...]]`) | **Compatibility Error** (introduced in Lua 5.0) |
| Equal-sign long brackets (`[=[...]=]`) | **Compatibility Error** (introduced in Lua 5.1) |
| Length operator (`#t`) | **Compatibility Error** (introduced in Lua 5.1) |
| Binary modulo operator (`a % b`) | **Compatibility Error** (introduced in Lua 5.1; distinct from Lua 4.0 unary `%ident` upvalues) |
| Vararg expression in function body (`return ...`, `g(...)`) | **Compatibility Error** (introduced in Lua 5.1) |
| Generic iterator `for` (`for k, v in pairs(t)`, `ipairs(t)`, or 3+ loop vars) | **Compatibility Error** (introduced in Lua 5.0) |
| `goto` / `::label::` statements | **Compatibility Error** (introduced in Lua 5.2) |
| Non-Lua C-style operators (`!=`, `&&`, `||`) | **Compatibility Error** (use `~=`, `and`, `or`) |

### 1.3 Selecting & Extending Lua Dialect Versions
While `lotm.lua` pins its default to **`"4.0"`** for EA BFME2 / RotWK, dialect rules are decoupled behind an extensible version profile system so future engine targets or total-conversion forks (for example, an older Lua 3.x engine or a custom Lua 5.x runtime) can be supported cleanly:

* **CLI Selection:** Pass `--lua-version <version>` (default: `4.0`) to `lotm lua check`, `lotm lua fix`, `lotm lua inspect`, `lotm ini check`, or `lotm ini fix`.
* **Python API Selection:** Pass `dialect` (or `LuaDialect`) to `parse_lua()`, `validate_lua()`, `lint_lua()`, `format_lua()`, `ConstructFile.validate()`, or `LuaFormatOptions`.
* **Developer Extensibility:** Each Lua dialect is defined as a self-contained, compile-time `.rodata` feature profile under `include/lua/dialects/` (declaring keyword tables, comment syntax, long-bracket rules, operator support, `for`-loop forms, and upvalue/vararg rules) and registered in `include/lua/dialect.hpp`. Adding support for another Lua version requires adding a new dialect profile file and registering its identifier—without rewriting the lexer, parser, or formatter core.

---

## 2. Embedded `BeginScript` Integration in `.ini` / `.inc`

### 2.1 Automatic Script Validation (Opt-Out via `--skip-scripts`)
Because broken Lua inside `BeginScript` blocks silently breaks unit animations and scripted behaviours in-game, `lotm.ini` validates embedded Lua scripts **together with INI structure by default**:

* `ConstructFile.validate()` and `validate_ini()` validate every `ScriptNode` using the active Lua dialect (`4.0` by default) and report Lua lexical, structural, and compatibility diagnostics with adjusted `.ini` line numbers.
* To skip Lua validation during pure INI structural checks, pass `validate_scripts=False` in Python or `--skip-scripts` on the CLI:

```powershell
lotm ini check "mod_workspace/data/ini"
lotm ini check "mod_workspace/data/ini" --skip-scripts
lotm ini check "mod_workspace/data/ini" --lua-version 4.0
```

### 2.2 Relative Indentation Preservation & Opt-In Script Formatting
* **Lossless Default (`format_scripts=False`):** Parsing `BeginScript ... EndScript` preserves relative inner Lua indentation by stripping only the shared leading whitespace prefix across non-empty lines. Default `.print()` re-bases the script cleanly at the enclosing block's indentation level without modifying Lua tokens.
* **Opt-In Formatting (`format_scripts=True`):** Set `IniFormatOptions(format_scripts=True)` (or use `IniFormatOptions.canonical()`, `lotm ini fix --format-scripts`, `lotm ini check --format-scripts`, or `--canonical` / `--tidy`) to re-lex, validate, and format embedded Lua scripts deterministically.
* **`lua_options` Inheritance:** When `IniFormatOptions.lua_options` is `None` (default), embedded script formatting automatically inherits `indent`, `normalize_comments`, and `coalesce_blank_lines` from `IniFormatOptions` with `allow_ini_comments=True`. Supplying an explicit `LuaFormatOptions` overrides those settings directly.

### 2.3 Non-Destructive Fallback & `LuaScriptWarning`
When `format_scripts=True` encounters a lexical, structural, or dialect-compatibility error inside a `BeginScript` block:

1. Formatting **never corrupts or discards code**—it falls back non-destructively to the original dedented script lines re-indented at the block's base level.
2. Python emits a non-breaking **`LuaScriptWarning`** (`UserWarning` subclass) carrying file and line context (for example, `weapon.ini (BeginScript line 4): unclosed 'if' block before EndScript`).
3. `LuaScriptWarning` is exported from both `lotm.lua` and `lotm.ini` so INI callers can filter or escalate it directly without importing `lotm.lua`:

```python
import warnings
from lotm.ini import IniFormatOptions, LuaScriptWarning, format_ini

with warnings.catch_warnings():
    warnings.simplefilter("error", LuaScriptWarning)
    formatted = format_ini("weapon.ini", options=IniFormatOptions.canonical())
```

---

## 3. Formatting Rules & `LuaFormatOptions`

`LuaFormatOptions` is a pure value type supporting equality comparisons and a `.canonical()` preset:

| Field | Type | Default | Behaviour |
|---|---|---|---|
| `indent` | `str` | `"    "` | Indentation unit per nesting level. |
| `expand_single_line_blocks` | `bool` | `True` | Split single-line control blocks (e.g. `if x then y() end`) into multi-line indented blocks. When `False`, preserve valid single-line blocks on one line. |
| `normalize_operator_spacing` | `bool` | `True` | Normalise spacing around binary operators (`==`, `~=`, `<=`, `>=`, `<`, `>`, `=`, `+`, `-`, `*`, `/`, `..`), after commas, and inside parentheses/calls while leaving string literals untouched. |
| `normalize_comments` | `bool` | `False` | Normalise spacing after comment markers (`--`, `;`, `//`); preserves `--` Lua comment prefixes rather than converting them to `;`. |
| `coalesce_blank_lines` | `bool` | `False` | Collapse runs of multiple consecutive blank lines inside a script to a single blank line. |
| `allow_ini_comments` | `bool` | `True` (in INI) / `False` (standalone `.lua`) | Treat `;` and `//` outside strings as SAGE INI line comments. |
| `dialect` | `LuaDialect` / `str` | `"4.0"` | Target Lua version profile governing syntax and compatibility checks. |

**Indentation & Idempotency Rules:**
* **Increase indent after line:** `if ... then`, `elseif ... then`, `else`, `for ... do`, `while ... do`, `repeat`, `function(...)`.
* **Dedent current line:** `elseif`, `else`, `end`, `until`.
* **Continuation indent (+1 temporary level):** Multi-line boolean/expression headers (e.g. `if Prev == "STATE_A" or\n    Prev == "STATE_B" then`) and multi-line parenthesised or braced expressions.
* **Idempotency & Encoding Preservation:** Formatting is deterministic and idempotent (`format(format(x)) == format(x)`), and file-level helpers (`format_lua`, `lotm lua fix`) preserve each file's detected `source_encoding` (`utf-8`, `utf-8-sig`, `cp1252`, `utf-16-le`, `utf-16-be`) unless `--to-utf8` / an explicit `encoding` is requested.

---

## 4. Diagnostics, Exceptions & SAGE Engine Linting

### 4.1 Exception Hierarchy & `LuaDiagnostic`
`lotm.lua` mirrors `lotm.ini` and `lotm.strings`:

* **`LuaError(ValueError)`**: Base exception for Lua domain failures.
  * **`LuaParseError`**: Invalid `.lua` extension or strict lexical, structural, or dialect-compatibility errors.
  * **`LuaIoError`**: Missing, unreadable, or locked `.lua` files on disk.
  * **`LuaSecurityError`**: Inputs exceeding `MAX_LUA_SCRIPT_SIZE` (64 MiB) or `MAX_LUA_DEPTH` (32).
* **`LuaDiagnostic`**: Structured diagnostic record exposing `message`, `severity` (`"error"` \| `"warning"`), 1-based `line`, `column`, and machine-readable `code`.

### 4.2 Diagnostic Categories
* **Lexical & Structural (`"error"`):** Unterminated `"..."`, `'...'`, or `[[...]]` string literals; unclosed blocks at EOF (`if`, `for`, `while`, `function`, `repeat`); unexpected closing keywords (`end`, `until`, `else`, `elseif`); missing `then` after `if`/`elseif` or missing `do` after `for`/`while`; mismatched or unclosed `()`, `{}`, `[]`; empty conditions (`if then`, `while do`); nesting depth exceeding `MAX_LUA_DEPTH`.
* **Dialect Compatibility (`"error"`):** Any construct forbidden by the active Lua dialect profile (Section 1.2).
* **Static Analysis & SAGE Engine API (`"warning"`):**
  * Argument arity and parameter-kind validation against a built-in SAGE API registry (`CurDrawablePrevAnimationState`, `CurDrawableSetTransitionAnimState`, `CurDrawableShowSubObject`, `CurDrawableHideSubObject`, `CurDrawablePlaySound`, `CurDrawableAllowToContinue`, `ObjectGrantUpgrade`, `ObjectRemoveUpgrade`, `ObjectHasUpgrade`, `ObjectTestModelCondition`, `ExecuteAction`, `EvaluateCondition`).
  * Unused or shadowed `local` declarations and unreachable statements following `return` or `break`.
  * Extensible custom global allowlists for mod-defined helper functions (e.g. functions declared in `data/scripts/*.lua`).

---

## 5. Safe Refactoring & Release Minification

* **Byte-Offset-Accurate Refactoring (`lotm.lua`):**
  * `rename_string_argument(source, function_names, old_value, new_value)` renames matching string arguments passed to specific SAGE hooks (such as renaming an `AnimationState`, `TransitionState`, `Upgrade`, or `AudioEvent` reference).
  * `rename_symbol(source, old_name, new_name)` renames identifier tokens cleanly.
  * Both operations operate on exact lexer byte offsets and never alter comments or unrelated string literals.
* **Optional Release Minification (`minify_lua`):**
  * Strips Lua/INI comments and non-semantic whitespace for compact release `.big` packing while preserving required keyword separators and string literals verbatim. Available via `minify_lua()`, `lotm lua fix --minify`, and `LuaFormatStage(minify=True)`.

---

## 6. Archive Pipeline, Workspace Cross-Referencing & CLI

### 6.1 `lotm.pipeline` Integration
* **`ArchiveEditor.open_lua()` / `edit_lua()`:** Open and mutate `.lua` archive entries zero-copy with BLAKE2b dirty tracking, `source_encoding` preservation, `set_format_options()`, `set_encoding()`, and constant-memory streaming `save()` / `save_patch()`.
* **Composable Stages:** `LuaAstStage` (in-place `LuaDocument` mutation), `LuaFormatStage` (formatting or release minification via `minify=True`), and `LuaValidateStage` (zero-copy validation/linting reporting diagnostics or failing in `strict=True` mode). `FormatConfigStage` automatically inherits `format_scripts` through `IniFormatOptions`.

### 6.2 `lotm.workspace` Cross-Reference Analysis
`WorkspaceSource` discovers `.lua` files alongside `.ini`, `.inc`, and `.str` files across disk directories and `BigOverlay` stacks. `WorkspaceIndex` and `analyze_workspace()` cross-check Lua call sites against indexed INI definitions:

* `CurDrawableSetTransitionAnimState("TRANS_...")` -> verifies matching `TransitionState` blocks in the enclosing `Draw` module.
* `CurDrawablePrevAnimationState() == "STATE_..."` -> verifies matching `StateName` properties in sibling `AnimationState` / `IdleAnimationState` blocks.
* `ObjectGrantUpgrade` / `ObjectRemoveUpgrade` / `ObjectHasUpgrade` -> verifies indexed `Upgrade` blocks.
* `CurDrawablePlaySound` / `ObjectPlaySound` -> verifies indexed `AudioEvent` / `Multisound` blocks.
* `CurDrawableShowSubObject` / `CurDrawableHideSubObject` -> records referenced sub-object names on `WorkspaceIndex` for future `.w3d` mesh hierarchy verification.

### 6.3 CLI Quick Reference (`lotm lua` & `lotm ini`)
`lotm lua` follows the same action-first symmetry as `lotm ini` and `lotm strings` (`check` is strictly read-only; `fix` prints help when invoked without action flags):

```powershell
# Check standalone .lua files (syntax, Lua 4.0 compatibility, linting, formatting)
lotm lua check "mod_workspace/data/scripts" --syntax --lint --format --diff

# Format, minify, or normalise encoding atomically
lotm lua fix "mod_workspace/data/scripts" --canonical --dry-run --diff
lotm lua fix "mod_workspace/data/scripts/lib.lua" -o "release/lib.lua" --minify

# Inspect functions, call sites, SAGE API usage, and diagnostics
lotm lua inspect "mod_workspace/data/scripts/scripts.lua" --show-warnings

# Validate INI + embedded BeginScript blocks together (default), or opt out
lotm ini check "mod_workspace/data/ini"
lotm ini check "mod_workspace/data/ini" --skip-scripts

# Format INI including embedded BeginScript blocks
lotm ini fix "mod_workspace/data/ini" --format-scripts --dry-run --diff
lotm ini fix "mod_workspace/data/ini" --canonical
```

---

## 7. Security & Performance Guarantees

* **Iterative Execution (`MAX_LUA_DEPTH = 32`):** All lexing, structural parsing, linting, and formatting execute iteratively without call-stack recursion, preventing stack-overflow crashes on deeply nested or adversarial scripts.
* **File-Size Guard (`MAX_LUA_SCRIPT_SIZE = 64 MiB`):** Rejects oversized on-disk files and memory buffers before parsing (`LuaSecurityError`).
* **Zero-Copy & Concurrency:** Parses directly over Win32 memory-mapped pages (`MMapFile`) and Python Buffer Protocol spans (`bytes`, `bytearray`, `memoryview`). Native parsing, linting, formatting, and minification are lock-free and release the Python GIL (`nb::gil_scoped_release`) for multi-threaded batch processing.
