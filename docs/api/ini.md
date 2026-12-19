# Lord-of-the-Mods
# `lotm.ini` — SAGE Configuration API

[← Back to Python API Reference](../python-api.md) | [INI Parser & AST Architecture](../ini-parser.md) | [`lotm.lua`](lua.md) | [`lotm.strings`](strings.md)

The `lotm.ini` package provides a native C++20 AST parser, iterative serialiser, formatter, post-mutation validator, and non-destructive repair engine for SAGE `.ini` and `.inc` files. All public symbols from `lotm.ini.parser`, `lotm.ini.formatter`, and `lotm.ini.diagnostics` are re-exported directly under `lotm.ini`. For `.str` localisation files, see [`lotm.strings`](strings.md).

## Constants, Limits & Exceptions

* **`LEVEL_INDENT`**: Default 4-space block indentation (`"    "`).
* **`DEFAULT_END`**: Canonical block closing keyword (`"End"`).
* **`MAX_INI_DEPTH`**: Maximum allowed nesting depth (`16`).
* **`MAX_INI_FILE_SIZE`**: Maximum allowed input file/buffer size (`64 * 1024 * 1024`, i.e., 64 MiB).
* **`SAGE_MAX_BLOCK_NAME_LEN`**: Legacy 32-bit SAGE block property/delimiter/name byte limit (`256`).
* **`SAGE_MAX_IDENTIFIER_LEN`**: Legacy 32-bit SAGE header argument byte limit (`512`).
* **`SUPPORTED_EXTENSIONS`**: Tuple of supported extensions (`(".ini", ".inc")`).
* **`EncodeResult`** (shared with `lotm`, `lotm.strings`, `lotm.lua`): Immutable result returned by `to_bytes()`, exposing `.data` (`bytes`), `.encoding` (`str`, canonical codec), `.fell_back_to_utf8` (`bool`), and `.warning` (`str | None`, UTF-8 fallback warning when `strict_encoding=False`).
* **`EncodingError`** (`ValueError` subclass, shared with `lotm`, `lotm.strings`, `lotm.lua`): Raised by `to_bytes(..., strict_encoding=True)` when text cannot be represented in the target codec or an unsupported codec name is requested.
* **`LuaScriptWarning`** (`UserWarning` subclass, re-exported from `lotm.lua`): Emitted when `format_scripts=True` encounters a malformed embedded `BeginScript` Lua body and falls back to its verbatim content.
* **Exception Hierarchy** (all inherit from `IniError(ValueError)`):
  * **`IniError`**: Base exception for all `lotm.ini` operations.
  * **`IniParseError`**: Invalid file extension, strict delimiter/nesting/EOF errors, invalid `start_level`/`active_group`, or missing `#include` targets.
  * **`IniIoError`**: Missing, unreadable, or locked files on disk.
  * **`IniSecurityError`**: Files exceeding `MAX_INI_FILE_SIZE`, nesting exceeding `MAX_INI_DEPTH`, headers exceeding legacy 32-bit SAGE buffer limits, or `#include` virtual-root chroot escapes.
  * **`IniAmbiguousMatchError`**: Raised by `find_block()` when a query matches two or more blocks.

---

## Schema, Arity & Formatting Configuration

### `Arity`
Enum encoding expected block-header argument counts compiled from inline delimiter templates (`"ArmorSet"` → `Arity.Zero`, `"Object <arg>"` → `Arity.One`, `"ChildObject <arg> <arg>"` → `Arity.Two`, `"AnimationState = <*>"` / `"<*list>"` / `"<flags*>"` → `Arity.Any`):
* **`Arity.Zero`**, **`Arity.One`**, **`Arity.Two`**, **`Arity.Any`**.

### `DelimiterGroup`
Immutable handle to a pre-compiled schema group of delimiter levels, supporting interior optional wrapper levels and inline `<arg>`/`<*>` arity templates across both built-in `.rodata` tables and user-supplied groups. Built-in groups reference compile-time `.rodata` spans with zero heap allocations; custom groups prevalidate all specifications and optional level indices on construction (`ValueError` on malformed specs, out-of-range indices, or marking level `0` or the final level optional).

* **Constructors & Factories**:
  * `DelimiterGroup()` — creates an empty group.
  * `DelimiterGroup(levels: Sequence[Sequence[str]], optional_levels: Sequence[int] = (), name: str = "")` — validates and compiles custom delimiter levels (including leading-`=` structured-value rules such as `"= FCurve"` and inline arity placeholders such as `"CustomRoot <arg>"` or `"CustomState = <*>"`), optional wrapper level indices, and an optional group name.
  * `DelimiterGroup.from_builtin(group_index: int) -> DelimiterGroup` — zero-copy handle to a built-in INI/INC schema group (`IndexError` if out of range).
  * `DelimiterGroup.builtin_count() -> int` — total number of built-in INI/INC schema groups.
* **Properties, Depth Mapping, Nesting Queries & Sequence Protocol**:
  * `.name` (`str`, canonical PascalCase name such as `"SingleLevel"`, `"Object"`, or `"FXList"`, or `""` for unnamed custom/empty groups), `.is_static`, `.schema_index` (`int | None`), `.optional_levels` (`list[int]`).
  * `.is_optional_level(schema_index: int) -> bool` — returns `True` if `schema_index` is an optional wrapper level.
  * `.mandatory_depth_of(schema_index: int) -> int` — counts mandatory (non-optional) levels strictly before `schema_index`.
  * `.first_schema_index_for_depth(logical_depth: int) -> int` — returns the smallest schema level index mapping to `logical_depth` (or `len(self)` if none).
  * `.can_nest(parent_delimiter: str, child_delimiter: str, *, level: int | None = None) -> bool` — returns `True` if `child_delimiter` may nest directly inside `parent_delimiter` (accounting for optional wrapper fallthrough and non-stackability).
  * `.allowed_children(parent_delimiter: str | None = None, *, level: int | None = None) -> list[str]` — returns raw schema delimiter strings permitted directly inside `parent_delimiter` (or reachable at `level`, defaulting to `L0` when `parent_delimiter` is omitted).
  * `.allowed_child_specs(parent_delimiter: str | None = None, *, level: int | None = None) -> list[ChildDelimiterSpec]` — returns structured `ChildDelimiterSpec` records (`.raw_token`, `.delimiter`, `.expects_equals`, `.is_structured_value`, `.arity`, `.is_optional_wrapper`) for GUI/autocomplete schema inspection.
  * `len(group)`, `group[level]` (`list[str]`), `iter(group)`, `.to_list() -> list[list[str]]`, and structural equality (`==`, comparing compiled rules, arity, and optional-level flags).

```python
from lotm.ini import ConstructFile, DelimiterGroup

custom_group = DelimiterGroup(
    [
        ["CustomRoot <arg>"],
        ["CustomWrap <arg>"],
        ["CustomInner <arg>", "= CustomCurve <arg>"],
        ["CustomLeaf"],
    ],
    optional_levels=[1],
)
assert custom_group.can_nest("CustomRoot", "CustomWrap")
assert custom_group.can_nest("CustomRoot", "CustomInner")
assert not custom_group.can_nest("CustomWrap", "CustomWrap")

doc = ConstructFile(
    name="custom.inc",
    delimiters=[custom_group],
    start_level=1,
    strict=True,
    file_content=(
        "CustomWrap WrapTag\n"
        "    Height = CustomCurve CurveTag\n"
        "        Point = 1\n"
        "    End\n"
        "End\n"
    ),
)
```

### `IniFormatOptions`
Serialisation and style normalisation configuration for `.ini` and `.inc` files (default values guarantee 100% lossless roundtrip output):
* **`indent: str = "    "`** — Indentation unit per nesting level.
* **`enforce_equals: bool = False`** — Emit canonical `=` on delimiters that canonically expect `=`.
* **`normalize_end_tokens: bool = False`** — Normalise closing tokens (`END`, `end`) to `"End"` and script closures to `"EndScript"`.
* **`normalize_header_spacing: bool = False`** — Collapse extra internal whitespace in block and script headers.
* **`normalize_statement_equals: bool = False`** — Normalise spacing around `=` in key-value statements to `Key = Value`.
* **`normalize_comments: bool = False`** — Normalise comment prefixes (`//` or `;`) to canonical `; `.
* **`coalesce_blank_lines: bool = False`** — Collapse runs of multiple consecutive blank lines into a single blank line.
* **`format_scripts: bool = False`** — Opt-in formatting of embedded `BeginScript ... EndScript` Lua bodies via `lotm.lua`. Malformed scripts fall back verbatim and emit `LuaScriptWarning`.
* **`lua_options: LuaFormatOptions | None = None`** — Optional explicit Lua formatter configuration used when `format_scripts=True` (when `None`, inherits `indent`, `normalize_comments`, and `coalesce_blank_lines` from `IniFormatOptions` with `allow_ini_comments=True`).
* **`preserve_trailing_newline: bool = False`** — When `True`, preserves the source document's original trailing newline presence (`ConstructFile.has_trailing_newline`); defaults to `False` on `print()` and `True` inside `to_bytes()`.
* **`IniFormatOptions.canonical(*, indent: str = "    ") -> IniFormatOptions`** — Preset factory enabling all INI/INC style normalisation rules at once (including `format_scripts=True`).

### `IniDiagnostic` & `DiagnosticSeverity`
Structured diagnostic returned by `ConstructFile.validate()`, `ConstructFile.repair()`, `validate_ini()`, and `repair_ini()`:
* **`DiagnosticSeverity`**: `Literal["error", "warning"]` type alias.
* **`IniDiagnostic`**: Read-only object exposing `.message` (`str`), `.severity` (`DiagnosticSeverity`), `.line` (`int`, 1-based or `0` for synthetic nodes), `.column` (`int`), and `.code` (`str`), plus `==` and `repr()`.
* **Diagnostic codes:** `"unclosed-block"`, `"stray-end"`, `"depth-exceeded"`, `"bounds-exceeded"`, `"invalid-nesting"`, `"lua-*"` (embedded `BeginScript` lexical, structural, and dialect-compatibility errors when `validate_scripts=True`) (`"error"`), and `"missing-equals"`, `"unexpected-equals"`, `"arity-mismatch"` (`"warning"`).

---

## High-Level Parsing, Formatting, Validation & Repair

### `parse_ini(file_path, *, strict=False, file_content=None, max_bytes=None) -> ConstructFile`
```python
def parse_ini(
    file_path: str | os.PathLike[str],
    *,
    strict: bool = False,
    file_content: str | Buffer | None = None,
    max_bytes: int | None = None,
) -> ConstructFile
```
Parses a `.ini` or `.inc` file into a root `ConstructFile` AST. When `file_content` is `None`, the file is memory-mapped from disk via Win32 `CreateFileMappingW`. Binary `Buffer` inputs (`bytes`, `bytearray`, `memoryview`) are ingested zero-copy with automatic encoding, BOM, line-ending, and trailing-newline detection (`source_encoding`, `source_line_ending`, `has_bom`, `has_trailing_newline`). Optional `max_bytes` (validated within `[0, MAX_INI_FILE_SIZE]`) enforces a tighter per-call byte ceiling, raising `IniSecurityError` if exceeded.

```python
from lotm.big import BigArchive
from lotm.ini import ConstructLevel, parse_ini

with BigArchive("ini.big") as archive:
    raw_bytes = archive.read_entry("data/ini/weapon.ini")
    doc = parse_ini("data/ini/weapon.ini", strict=True, file_content=raw_bytes)

for item in doc:
    if isinstance(item, ConstructLevel):
        print(f"{item.delimiter} -> {item.args}")
        item.set_value("Damage", "120")
```

### `format_ini(file_path, output_path=None, *, strict=False, file_content=None, options=None, encoding=None, ...) -> str`
```python
def format_ini(
    file_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str] | None = None,
    *,
    strict: bool = False,
    file_content: str | Buffer | None = None,
    options: IniFormatOptions | None = None,
    encoding: str | None = None,
    enforce_equals: bool = False,
    normalize_end_tokens: bool = False,
    normalize_header_spacing: bool = False,
    normalize_statement_equals: bool = False,
    normalize_comments: bool = False,
    coalesce_blank_lines: bool = False,
    format_scripts: bool = False,
    lua_options: LuaFormatOptions | None = None,
) -> str
```
Parses and iteratively serialises a `.ini` or `.inc` file. Individual boolean flags are OR-merged onto `options` when both are provided (`lua_options` overrides `options.lua_options` when given). When `output_path` is specified, writes atomically via a temporary sibling file (`.lotm_tmp`), `os.fsync`, and `os.replace`, preserving the detected `source_encoding` and `source_line_ending` by default (or using `encoding` if provided) and emitting a `UserWarning` before falling back to UTF-8 if characters cannot be encoded in the target legacy codec.

### `check_ini_format(file_path, *, strict=False, file_content=None, options=None, format_scripts=False, lua_options=None, ...) -> tuple[bool, str]`
Checks whether a `.ini` or `.inc` file already matches formatted output without modifying disk, returning `(is_formatted, unified_diff)`.

### `repair_ini(file_path, output_path=None, *, unsafe=False, file_content=None, options=None, encoding=None, format_scripts=False, lua_options=None, ...) -> tuple[str, list[IniDiagnostic]]`
Parses a `.ini` or `.inc` file in lenient mode, applies `ConstructFile.repair(unsafe=unsafe)`, serialises the repaired AST, writes atomically when `output_path` is provided (preserving `source_encoding` and `source_line_ending` unless `encoding` is set), and returns `(repaired_text, applied_repairs)`.

### `validate_ini(file_path, *, file_content=None, validate_scripts=True, lua_dialect="4.0") -> list[IniDiagnostic]`
Parses a `.ini` or `.inc` file in lenient mode and runs iterative AST validation (`ConstructFile.validate(validate_scripts=validate_scripts, lua_dialect=lua_dialect)`), returning all `IniDiagnostic` findings in document order. Embedded `BeginScript` Lua bodies are validated by default under `lua_dialect`; pass `validate_scripts=False` to opt out.

### `scan_ini(target_path, *, strict=False, include_warnings=False, warn_as_error=False) -> dict[Path, list[str]]`
Scans a single file or recursively scans a directory tree for `.ini` and `.inc` structural errors (and optional style warnings when `include_warnings=True`), returning `{file_path: [diagnostic_messages...]}`. Raises `IniIoError` if `target_path` does not exist, `IniError` if `strict=True` encounters errors, or `IniParseError` if `warn_as_error=True` encounters style warnings.

### `inspect_ini(file_path, *, strict=False, warn_as_error=False, file_content=None) -> IniInspectionReport`
Returns an immutable `IniInspectionReport` dataclass exposing `file_path`, `file_type`, `start_level`, `define_count`, `include_count`, `total_top_level_items`, `block_counts`, `errors`, `warnings`, and `schemas` (ordered PascalCase `DelimiterGroup.name` values detected in the document). Raises `IniError` on fatal read/parse/security errors or `IniParseError` if `strict=True` detects structural errors or `warn_as_error=True` detects style warnings.

### `validate_include(node, current_file, virtual_root) -> Path`
Resolves an `IncludeNode` relative to `current_file.parent` first and then `virtual_root`, verifying canonical containment strictly within `virtual_root` to prevent Local File Inclusion (`../`) escapes. Raises `IniSecurityError` on chroot escapes and `IniParseError` if the target does not exist or `virtual_root` is invalid.

```python
from pathlib import Path
from lotm.ini import IncludeNode, IniError, validate_include

node = IncludeNode('"..\\common\\macros.inc"')
try:
    safe_path = validate_include(
        node,
        current_file=Path("mod/data/ini/object/hero.ini"),
        virtual_root=Path("mod/data/ini"),
    )
except IniError as err:
    print(f"Blocked unsafe include: {err}")
```

---

## Low-Level Helpers

* **`recognize_structure(file_path, file_content=None) -> tuple[DelimiterGroup | None, int]`**: Detects the active SAGE `DelimiterGroup` (or `None` if unmatched) and logical starting depth (`0` for `.ini`, or `group.mandatory_depth_of(schema_idx)` for `.inc` so optional wrappers such as `ReplaceModule` and direct modules such as `Draw =` both resolve to `start_level == 1`). Accepts `str` and binary `Buffer` inputs.
* **`load_file(full_path) -> tuple[str, list[DelimiterGroup]]`**: Loads and normalises a `.ini` or `.inc` file via `ConstructFile` (falling back to normalised raw text when empty) or reads a `.txt` file directly, returning all observed `DelimiterGroup`s.
* **`scan_file_for_errors(file_path) -> list[str]`**: Parses a single `.ini` or `.inc` file in non-strict mode and returns structural error strings without raising exceptions.

---

## AST Node Hierarchy & Query / Mutation API

Type alias exported by `lotm.ini`:
* **`AstNode`**: `CommentNode | StatementNode | IncludeNode | DefineNode | ScriptNode | ConstructLevel`

All container nodes (`ConstructFile`, `ConstructLevel`) implement `len()`, indexing (`node[i]`), item assignment (`node[i] = ...`), item deletion (`del node[i]`), iteration (`for child in node:`), `.append(child)`, `.insert(index, child)`, `.pop(index=-1)`, `.move(from_index, to_index)`, `.clear()`, `.clone()`, and `==`. Indexing and iteration return live internal references (`nb::rv_policy::reference_internal`) backed by `StableVector` storage so Python references stay valid across mutations, positional inserts/moves, cross-parent `move_to()`, and re-parses.

> **Memory & Reuse Guidance (`StableVector`):** To guarantee pointer stability for live Python references, replaced, removed, or cleared nodes (from item assignment, `.items = ...`, `del`, `pop()`, `remove_value()`, `remove()`, or repeated `.construct()` calls) are retained internally in `StableVector::retired_` until the owning container (`ConstructFile` or `ConstructLevel`) is garbage-collected. Cross-parent `move_to()` transfers ownership directly via `StableVector::extract_ptr_at()` / `insert_ptr_at()` with zero copies and zero retirement. Prefer positional `insert()` / `move()` / `move_to()` over whole-list `.items = ...` reassignment, and construct a fresh document per file rather than churning many files through a single long-lived `ConstructFile` instance.

### `ConstructFile` & `ConstructLevel` Query / Mutation Methods
* **`clone() -> Self`**: Returns an independent deep copy of the document or block and all nested children.
* **`find_block(delimiter, *args, property=None, recursive=False) -> ConstructLevel | None`**: Matches `delimiter` (case-insensitive `*`/`?` wildcards, ignoring trailing `=`), optional `property` (`*`/`?` wildcards for `StructuredValue` blocks), and `*args` via unordered distinct-element glob subset matching. Raises **`IniAmbiguousMatchError`** if two or more blocks match.
* **`find_all(delimiter, *args, property=None, recursive=False) -> list[ConstructLevel]`**: Returns all matching blocks in document order using the same glob matching semantics.
* **`get_value(key, default=None) -> str | None`** and **`get_all_values(key) -> list[str]`**: Queries statement values (`get_value` uses SAGE last-wins precedence).
* **`set_value(key, value) -> None`**: Updates the last matching statement in-place (preserving spacing and comments) or appends a new statement while validating keys, values, and 32-bit SAGE bounds.
* **`remove_value(key, *, all_occurrences=False) -> bool`**: Removes matching statement(s).
* **`remove(target_or_targets) -> bool | int`**: Removes a single AST node reference (returning `bool`) or a sequence of node references returned by `find_all()` (returning the `int` count removed) by exact C++ pointer identity across the container's subtree. Rejects `str`/`bytes` with `TypeError`.
* **`move_to(node, destination, index=None) -> None`**: Transfers ownership of any `AstNode` from `self`'s subtree into `destination` (`ConstructFile` or `ConstructLevel`) at `index` (default `None` appends at the end; integer indices follow `list.insert()` clamping) without copying or retiring nodes, preserving live Python proxy identity. Raises `ValueError` if `node` does not belong to `self` or if moving a `ConstructLevel` into itself or one of its descendants.

### AST Node Types
* **`ConstructFile`**: Root document container exposing `.name`, `.source_encoding` (read-only detected codec), `.source_line_ending` (`"\r\n"` or `"\n"`), `.has_bom` (`bool`), `.has_trailing_newline` (`bool`), `.delimiters` (`list[DelimiterGroup]`), `.active_group` (`int | None`), `.start_level`, `.strict`, `.file_content`, `.items`, `.current_level`, `.errors`, `.warnings`, `.clone()`, `.construct(preserve_metadata=False)`, `.construct_with_metadata()`, `.validate(validate_scripts=True, lua_dialect="4.0") -> list[IniDiagnostic]`, `.validate_move(source_node, target_parent, target_index=None) -> str | None` (pre-flight cycle/schema/ownership validation returning an error reason or `None`; rejects moving under an invalidly nested parent when schemas are active; `target_index` is reserved for future positional checks and currently ignored), `.repair(unsafe=False) -> list[IniDiagnostic]`, `.print(options=None)`, and `.to_bytes(options=None, *, encoding=None, line_ending=None, strict_encoding=True, preserve_trailing_newline=True) -> EncodeResult` (native C++ serialisation preserving source line endings, BOMs, and trailing newlines unless explicitly overridden; targeting `"utf-8"` suppresses any source BOM). Caller-supplied `DelimiterGroup`s stay isolated from built-in tables during parsing.
* **`ConstructLevel`**: Nested block node (`property`, `delimiter`, `has_equals`, `args`, `comment`, `header_comment`, `end_token`, `end_comment`, `expects_equals`, read-only `expected_arity`, read-only `source_line`, read-only `source_end_line`, `items`) exposing `.clone()`, atomic `.update(*, delimiter=None, args=None, property=None, has_equals=None, expects_equals=None, expected_arity=None, comment=None, header_comment=None, end_token=None, end_comment=None)` (validating all SAGE bounds before committing), and `.print(level=0, file_type=".ini", options=None)`.
* **`ScriptNode`**: Embedded `BeginScript ... EndScript` container (`name`, `identifier`, `comment`, `header_comment`, `end_token`, `end_comment`, `content` with common-prefix dedent preserving relative indentation, read-only `source_line`, read-only `source_end_line`) exposing `.clone()`, atomic `.update(*, name=None, identifier=None, content=None, comment=None, header_comment=None, end_token=None, end_comment=None)`, and `.print(level=0, file_type=".ini", options=None)` (formats Lua bodies when `options.format_scripts=True`, emitting `LuaScriptWarning` on fallback).
* **`IncludeNode`**: Lossless `#include` directive (`raw_path`, `comment`, `.clean_path`, read-only `source_line`, `.clone()`).
* **`DefineNode`**: Preprocessor `#define` macro directive (`text`, `comment`, read-only `source_line`, `.clone()`).
* **`StatementNode`**: Key-value assignment or value line (`text`, `comment`, read-only zero-copy `.key`, `.value`, `.has_equals`, `source_line`, `.clone()`, and `.set_key_value(key, value, *, has_equals=None)` for in-place spacing-preserving mutation enforcing the same `:` rejection and 256/512-byte SAGE bounds as `ConstructLevel.set_value()`).
* **`CommentNode`**: Standalone or block-internal comment (`text`, read-only `source_line`, read-only `source_end_line`, `.clone()`).

```python
from lotm.ini import IniAmbiguousMatchError, parse_ini

doc = parse_ini("object.ini", file_content=(
    "Object GondorSoldier\n"
    "    Draw = W3DHordeModelDraw ModuleTag_01\n"
    "        AnimationState = MOVING ATTACKING\n"
    "        End\n"
    "    End\n"
    "End\n"
))
anim = doc.find_block("AnimationState", "ATTACKING", "MOVING", recursive=True)
assert anim is not None
assert anim.source_line == 3
assert doc.validate() == []
```
