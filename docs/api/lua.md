# Lord-of-the-Mods
# `lotm.lua` — SAGE Lua 4.0 & Extensible Dialect API

[← Back to Python API Reference](../python-api.md) | [Lua Support User Guide](../lua-support.md) | [`lotm.ini`](ini.md) | [`lotm.pipeline`](pipeline.md) | [`lotm.workspace`](workspace.md)

The `lotm.lua` package provides a native C++20 lexer, iterative structural parser, strict dialect-compatibility validator, static SAGE API linter, deterministic formatter, minifier, and byte-offset refactoring toolkit for EA SAGE engine `.lua` scripts and embedded INI `BeginScript ... EndScript` blocks. All public symbols from `lotm.lua.parser`, `lotm.lua.formatter`, `lotm.lua.diagnostics`, and `lotm.lua.refactor` are re-exported directly under `lotm.lua`. See [CLI Reference](../cli.md#12-checking-lua-scripts-lotm-lua-check) for `lotm lua check`, `lotm lua fix`, and `lotm lua inspect`.

By default, `lotm.lua` targets **Lua 4.0 (4.0.1)** — the runtime embedded in EA *The Battle for Middle-earth II* and *The Rise of the Witch-king* — through an extensible dialect profile registry (`LuaDialect`, `available_dialects()`, `resolve_dialect()`).

---

## Constants, Limits, Warnings & Exceptions

* **`DEFAULT_LUA_VERSION`**: Default dialect version string (`"4.0"`).
* **`LEVEL_INDENT`**: Default 4-space block indentation (`"    "`).
* **`MAX_LUA_DEPTH`**: Maximum allowed block/expression nesting depth (`32`).
* **`MAX_LUA_SCRIPT_SIZE`**: Maximum allowed input file/buffer size (`64 * 1024 * 1024`, i.e., 64 MiB).
* **`SAGE_API_VARIADIC`**: Sentinel upper arity bound for variadic SAGE API hooks (`ExecuteAction`, `EvaluateCondition`).
* **`SUPPORTED_EXTENSIONS`**: Tuple of supported standalone script extensions (`(".lua",)`).
* **`EncodeResult`** / **`EncodingError`** (shared with `lotm`, `lotm.ini`, `lotm.strings`): Typed byte serialisation result (`data`, `encoding`, `fell_back_to_utf8`, `warning`) and encoding error raised by `LuaDocument.to_bytes(..., strict_encoding=True)`.
* **`LuaScriptWarning`** (`UserWarning` subclass, shared identically with `lotm.ini.LuaScriptWarning`): Emitted when formatting or minifying malformed Lua in non-strict mode falls back to raw source text. Promote to a hard error via `warnings.simplefilter("error", LuaScriptWarning)`.
* **Exception Hierarchy** (all inherit from `LuaError(ValueError)`):
  * **`LuaError`**: Base exception for all `lotm.lua` operations.
  * **`LuaParseError`**: Invalid `.lua` extension, unknown dialect identifier, invalid refactoring identifier, strict lexical/structural/dialect-compatibility errors, or `minify_lua()` on malformed input.
  * **`LuaIoError`**: Missing, unreadable, or locked `.lua` files on disk.
  * **`LuaSecurityError`**: Inputs exceeding `MAX_LUA_SCRIPT_SIZE` (64 MiB) or `MAX_LUA_DEPTH` (32).

---

## Dialect Registry & SAGE API Specs

### `LuaDialect`, `LuaDialectInfo` & `LuaDialectInput`
* **`LuaDialect`**: Enum of registered Lua version profiles (`LuaDialect.Lua40`).
* **`LuaDialectInput`**: `LuaDialect | str` type alias accepted by all dialect-aware APIs.
* **`LuaDialectInfo`**: Read-only profile descriptor exposing `.id` (`LuaDialect`), `.version` (`"4.0"`), `.display_name`, and `.aliases` (`list[str]`).
* **`available_dialects() -> list[LuaDialectInfo]`**: Returns all compiled Lua dialect profiles.
* **`resolve_dialect(version: LuaDialect | str) -> LuaDialect`**: Resolves canonical versions and case-insensitive aliases (`"4.0"`, `"4.0.1"`, `"lua40"`, `"bfme"`, `"bfme2"`, `"rotwk"`); raises `LuaParseError` on unknown identifiers.

### `SageApiParamKind` & `SageApiSpec`
* **`SageApiParamKind`**: Enum describing the semantic category of a SAGE hook's primary string argument (`Any`, `AnimState`, `TransitionState`, `SubObject`, `Upgrade`, `AudioEvent`, `ModelCondition`, `ObjectStatus`, `SpecialPower`, `WeaponName`, `ScriptAction`, `ScriptCondition`, `StringLiteral`).
* **`SageApiSpec`**: Read-only specification exposing `.name`, `.min_args`, `.max_args`, `.primary_param_kind`, `.primary_param_index`, and `.requires_string_arg`.
* **`sage_api_functions() -> list[SageApiSpec]`**: Returns all 25 built-in SAGE engine Lua hook specifications.
* **`find_sage_api_function(name: str) -> SageApiSpec | None`**: Exact case-sensitive lookup in the compile-time `.rodata` registry.

---

## Options & Diagnostic Types

### `LuaFormatOptions`
Formatting configuration for `.lua` scripts and embedded `BeginScript` blocks:
* **`indent: str = "    "`** — Indentation unit per block level.
* **`expand_single_line_blocks: bool = True`** — Expand valid single-line control blocks (`if x then y() end`) across multiple indented lines.
* **`normalize_operator_spacing: bool = True`** — Normalise horizontal spacing around operators and punctuation.
* **`normalize_comments: bool = False`** — Normalise spacing after comment markers (`--`, `;`, `//`).
* **`coalesce_blank_lines: bool = False`** — Collapse consecutive blank lines into a single blank line.
* **`allow_ini_comments: bool = False`** — Treat `;` and `//` outside strings as SAGE INI line comments (preserve `://` URLs).
* **`dialect: LuaDialect = LuaDialect.Lua40`** — Target dialect profile (property setter accepts `LuaDialect | str`).
* **`LuaFormatOptions.canonical(*, indent="    ", allow_ini_comments=False, dialect="4.0") -> LuaFormatOptions`** — Preset enabling all style normalisation rules.

### `LuaFormatResult`
Read-only result returned by `format_lua_text()`:
* **`formatted_text: str`**, **`diagnostics: list[LuaDiagnostic]`**, **`had_errors: bool`**.

### `LuaLintOptions`
Static analysis configuration for `lint_lua()`:
* **`allow_ini_comments: bool = False`**
* **`dialect: LuaDialect = LuaDialect.Lua40`** (setter accepts `LuaDialect | str`)
* **`allowed_globals: list[str] = []`** — Custom global names exempt from `unknown-global` warnings.
* **`check_unused_locals: bool = True`**
* **`check_shadowed_locals: bool = True`**
* **`check_unreachable_code: bool = True`**
* **`check_sage_api: bool = True`**
* **`check_unknown_globals: bool = False`**

### `LuaDiagnostic` & `DiagnosticSeverity`
* **`DiagnosticSeverity`**: `Literal["error", "warning"]` type alias.
* **`LuaDiagnostic`**: Read-only diagnostic exposing `.message`, `.severity`, `.line` (1-based), `.column` (1-based), and `.code`.
  * Strict dialect-compatibility errors under Lua 4.0 include `compat-block-comment`, `compat-long-bracket`, `compat-length-operator`, `compat-modulo-operator`, `compat-vararg-expression`, `compat-generic-for`, `compat-table-for`, `compat-upvalue-percent`, `compat-local-function`, `compat-hex-literal`, `compat-floor-division`, `compat-goto`, and `compat-c-operator`.
  * Static lint warnings include `sage-api-arity`, `sage-api-arg-type`, `unused-local`, `shadowed-local`, `unreachable-code`, and `unknown-global`.

---

## High-Level Parsing & `LuaDocument`

### `parse_lua(file_path, *, strict=False, file_content=None, allow_ini_comments=False, dialect="4.0", max_bytes=None) -> LuaDocument`
Parses a standalone `.lua` script from disk (via Win32 memory mapping), in-memory `str`, or zero-copy Python `Buffer` (`bytes`, `bytearray`, `memoryview`) with automatic encoding, BOM, line-ending, and trailing-newline detection (`source_encoding`, `source_line_ending`, `has_bom`, `has_trailing_newline`). Optional `max_bytes` (within `[0, MAX_LUA_SCRIPT_SIZE]`) enforces a tighter per-call byte ceiling, raising `LuaSecurityError` if exceeded.

### `parse_lua_script(source, *, source_name="<script>", strict=False, allow_ini_comments=True, dialect="4.0") -> LuaDocument`
Parses an inline Lua script string (such as an INI `BeginScript` body), defaulting to `allow_ini_comments=True`.

### `LuaDocument` & Metadata Records
* **`LuaDocument`**: Mutable document exposing `.name`, `.source` (writable — refreshes metadata on assignment), `.source_encoding`, `.source_line_ending`, `.has_bom`, `.has_trailing_newline`, `.allow_ini_comments`, `.dialect`, `.functions: list[LuaFunctionInfo]`, `.calls: list[LuaCallSite]`, `.locals: list[LuaLocalInfo]`, `.globals: list[str]`, `.diagnostics: list[LuaDiagnostic]`, `.has_errors: bool`, `.clone()`, `.set_source(new_source, strict=False)`, `.reparse(strict=False)`, `.print(options=None)`, `.to_bytes(options=None, *, encoding=None, line_ending=None, strict_encoding=True, preserve_trailing_newline=True) -> EncodeResult`, and `==`.
* **`LuaFunctionInfo`**: `.name`, `.params`, `.is_local`, `.is_vararg`, `.start_line`, `.end_line`.
* **`LuaLocalInfo`**: `.name`, `.line`, `.column`, `.scope_depth`, `.is_param`.
* **`LuaCallSite`**: `.callee`, `.arg_count`, `.string_args: list[LuaStringArg]`, `.line`, `.column`, `.byte_offset`, `.byte_length`.
* **`LuaStringArg`**: `.arg_index`, `.value`, `.line`, `.column`, `.byte_offset`, `.byte_length`.
* **`LuaParser`**: Low-level static parser exposing `parse_file(...)` and `parse_string(...)`.

---

## Formatting, Minification, Diagnostics & Refactoring

### `format_lua(file_path, output_path=None, *, strict=False, file_content=None, options=None, encoding=None, ...)`
Formats a `.lua` file and optionally writes atomically to `output_path` preserving `source_encoding` (unless `encoding` is specified). When `strict=False`, malformed scripts fall back verbatim and emit `LuaScriptWarning`.

### `format_lua_text(source, *, options=None, ...) -> LuaFormatResult`
Formats an in-memory Lua string and returns the structured `LuaFormatResult` without raising or warning.

### `check_lua_format(file_path, *, strict=False, file_content=None, options=None, ...) -> tuple[bool, str]`
Read-only format check returning `(is_formatted, unified_diff)`.

### `minify_lua(source, *, allow_ini_comments=False, dialect="4.0") -> str`
Strips comments and non-semantic whitespace for compact release packing. Raises `LuaParseError` if `source` contains lexical, structural, or dialect errors.

### `validate_lua(source, *, allow_ini_comments=False, dialect="4.0") -> list[LuaDiagnostic]`
Runs fast lexical, structural, and strict dialect-compatibility validation.

### `lint_lua(source, *, options=None, ...) -> list[LuaDiagnostic]`
Runs full validation plus static SAGE API, local-scope, unreachable-code, and optional unknown-global checks.

### `inspect_lua(file_path, *, strict=False, warn_as_error=False, file_content=None, allow_ini_comments=False, dialect="4.0") -> LuaInspectionReport`
Returns an immutable `LuaInspectionReport` (`file_path`, `source_encoding`, `dialect`, `functions`, `call_count`, `sage_api_calls`, `globals`, `errors`, `warnings`).

### `rename_string_argument(source, function_names, old_value, new_value, *, allow_ini_comments=False, dialect="4.0") -> str`
Byte-offset-accurate string literal replacement inside targeted function calls (accepts a single function name or sequence of names), preserving quote delimiters (`"..."`, `'...'`, `[[...]]`), comments, and unrelated strings.

### `rename_symbol(source, old_name, new_name, *, allow_ini_comments=False, dialect="4.0") -> str`
Byte-offset-accurate identifier renaming preserving comments, strings, field/method names (`.old`, `:old`), and table keys (`{ old = 1 }`). Raises `LuaParseError` if `old_name` or `new_name` is not a valid non-keyword identifier for the active dialect.

```python
from lotm.lua import (
    LuaFormatOptions,
    format_lua_text,
    lint_lua,
    rename_string_argument,
)

raw = 'if Prev == "STATE_Idle" then CurDrawableShowSubObject("OLD_BLADE") end\n'
updated = rename_string_argument(
    raw, "CurDrawableShowSubObject", "OLD_BLADE", "FORGED_BLADE"
)
result = format_lua_text(updated, options=LuaFormatOptions.canonical())
diags = lint_lua(result.formatted_text)
print(result.formatted_text)
print(f"Diagnostics: {len(diags)}")
```

