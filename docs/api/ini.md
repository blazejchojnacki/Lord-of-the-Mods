# Lord-of-the-Mods
# `lotm.ini` — SAGE Configuration & Localization API

[← Back to Python API Reference](../python-api.md) | [INI Parser & AST Architecture](../ini-parser.md)

The `lotm.ini` package provides a native C++20 AST parser, iterative serializer, formatter, and validator for SAGE `.ini`, `.inc`, and `.str` files. All public symbols from `lotm.ini.parser`, `lotm.ini.formatter`, and `lotm.ini.diagnostics` are re-exported directly under `lotm.ini`.

## Constants, Limits & Exceptions

* **`LEVEL_INDENT`**: Default 4-space block indentation (`"    "`).
* **`DEFAULT_END`**: Canonical block and entry closing keyword (`"End"`).
* **`MAX_INI_DEPTH`**: Maximum allowed nesting depth (`16`).
* **`MAX_INI_FILE_SIZE`**: Maximum allowed input file/buffer size (`64 * 1024 * 1024`, i.e., 64 MiB).
* **`SAGE_MAX_BLOCK_NAME_LEN`**: Legacy 32-bit SAGE block class/name byte limit (`256`).
* **`SAGE_MAX_IDENTIFIER_LEN`**: Legacy 32-bit SAGE identifier byte limit (`512`).
* **`SUPPORTED_EXTENSIONS`**: Tuple of supported extensions (`(".ini", ".inc", ".str")`).
* **`IniParseError`**: `ValueError` subclass raised on invalid extensions/paths, strict structural mismatches, depth/size/buffer limit violations, and `#include` chroot escapes.

---

## Schema & Formatting Configuration

### `DelimiterGroup`
Immutable handle to a pre-compiled schema group of delimiter levels, supporting interior optional wrapper levels across both built-in `.rodata` tables and user-supplied groups. Built-in groups reference compile-time `.rodata` spans with zero heap allocations; custom groups prevalidate all specifications and optional level indices on construction (`ValueError` on malformed specs, out-of-range indices, or marking level `0` or the final level optional).

* **Constructors & Factories**:
  * `DelimiterGroup()` — creates an empty group.
  * `DelimiterGroup(levels: Sequence[Sequence[str]], optional_levels: Sequence[int] = (), name: str = "")` — validates and compiles custom delimiter levels (including leading-`=` structured-value rules such as `"= FCurve"`), optional wrapper level indices, and an optional group name.
  * `DelimiterGroup.from_builtin(group_index: int) -> DelimiterGroup` — zero-copy handle to a built-in INI/INC schema group (`IndexError` if out of range).
  * `DelimiterGroup.from_str_schema() -> DelimiterGroup` — zero-copy handle to the built-in `.str` schema.
  * `DelimiterGroup.builtin_count() -> int` — total number of built-in INI/INC schema groups.
* **Properties, Depth Mapping & Sequence Protocol**:
  * `.name` (`str`, canonical PascalCase name such as `"SingleLevel"`, `"Object"`, `"FXList"`, or `"StrSchema"`, or `""` for unnamed custom/empty groups),
  * `.is_static`, `.is_str_schema`, `.schema_index` (`int | None`), `.optional_levels` (`list[int]`).
  * `.is_optional_level(schema_index: int) -> bool` — returns `True` if `schema_index` is an optional wrapper level.
  * `.mandatory_depth_of(schema_index: int) -> int` — counts mandatory (non-optional) levels strictly before `schema_index`.
  * `.first_schema_index_for_depth(logical_depth: int) -> int` — returns the smallest schema level index mapping to `logical_depth` (or `len(self)` if none).
  * `len(group)`, `group[level]` (`list[str]`), `iter(group)`, `.to_list() -> list[list[str]]`, and structural equality (`==`, comparing both compiled rules and optional-level flags).

```python
from lotm.ini import ConstructFile, DelimiterGroup

custom_group = DelimiterGroup(
    [
        ["CustomRoot"],
        ["CustomWrap"],
        ["CustomInner", "= CustomCurve"],
        ["CustomLeaf"],
    ],
    optional_levels=[1],
)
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

### `FormatOptions`
Serialization and style normalization configuration (default values guarantee 100% lossless roundtrip output):
* **`indent: str = "    "`** — Indentation unit per nesting level.
* **`enforce_equals: bool = False`** — Emit canonical `=` on delimiters that canonically expect `=`.
* **`normalize_end_tokens: bool = False`** — Normalize closing tokens (`END`, `end`) to `"End"` and script closures to `"EndScript"`.
* **`normalize_header_spacing: bool = False`** — Collapse extra internal whitespace in block and script headers.
* **`normalize_statement_equals: bool = False`** — Normalize spacing around `=` in key-value statements to `Key = Value`.
* **`normalize_comments: bool = False`** — Normalize comment prefixes (`//` or `;`) to canonical `; `.
* **`coalesce_blank_lines: bool = False`** — Collapse runs of multiple consecutive blank lines into a single blank line.

---

## High-Level Parsing, Formatting & Diagnostics

### `parse_ini(file_path, *, strict=False, file_content=None) -> ConstructFile`
```python
def parse_ini(
    file_path: str | os.PathLike[str],
    *,
    strict: bool = False,
    file_content: str | Buffer | None = None,
) -> ConstructFile
```
Parses a `.ini`, `.inc`, or `.str` file into a root `ConstructFile` AST. When `file_content` is `None`, the file is memory-mapped from disk via Win32 `CreateFileMappingW`. Binary `Buffer` inputs (`bytes`, `bytearray`, `memoryview`) are ingested zero-copy with automatic UTF-8 BOM stripping and Windows-1252 fallback.

```python
from lotm.big import BigArchive
from lotm.ini import ConstructLevel, parse_ini

with BigArchive("ini.big") as archive:
    raw_bytes = archive.read_entry("data/ini/weapon.ini")
    doc = parse_ini("data/ini/weapon.ini", strict=True, file_content=raw_bytes)

for item in doc:
    if isinstance(item, ConstructLevel):
        print(f"{item._class} -> {item.name}")
        item.set_value("Damage", "120")
```

### `parse_str(file_path, *, strict=False, file_content=None) -> StrDocument`
```python
def parse_str(
    file_path: str | os.PathLike[str],
    *,
    strict: bool = False,
    file_content: str | Buffer | None = None,
) -> StrDocument
```
Parses a SAGE `.str` localization dictionary into a dedicated `StrDocument` AST containing `StrEntry` blocks, standalone comments, and non-strict error diagnostics.

### `format_ini(file_path, output_path=None, *, strict=False, file_content=None, options=None, ...) -> str`
```python
def format_ini(
    file_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str] | None = None,
    *,
    strict: bool = False,
    file_content: str | Buffer | None = None,
    options: FormatOptions | None = None,
    enforce_equals: bool = False,
    normalize_end_tokens: bool = False,
    normalize_header_spacing: bool = False,
    normalize_statement_equals: bool = False,
    normalize_comments: bool = False,
    coalesce_blank_lines: bool = False,
) -> str
```
Parses and iteratively serializes a `.ini`, `.inc`, or `.str` file. Individual boolean flags are OR-merged onto `options` when both are provided. When `output_path` is specified, writes atomically via a temporary sibling file (`.lotm_tmp`), `os.fsync`, and `os.replace`.

### `scan_ini(target_path, *, strict=False, include_warnings=False, warn_as_error=False) -> dict[Path, list[str]]`
Scans a single file or recursively scans a directory tree for `.ini`, `.inc`, and `.str` structural errors (and optional style warnings when `include_warnings=True`), returning `{file_path: [diagnostic_messages...]}`. Raises `IniParseError` if `target_path` does not exist, if `strict=True` encounters a structural error, or if `warn_as_error=True` encounters a style warning.

### `inspect_ini(file_path, *, strict=False, warn_as_error=False, file_content=None) -> IniInspectionReport`
Returns an immutable `IniInspectionReport` dataclass exposing `file_path`, `file_type`, `start_level`, `define_count`, `include_count`, `total_top_level_items`, `block_counts`, `errors`, `warnings`, and `schemas` (ordered PascalCase `DelimiterGroup.name` values detected in the document). Raises `IniParseError` if `strict=True` detects structural errors or `warn_as_error=True` detects style warnings.

### `validate_include(node, current_file, virtual_root) -> Path`
Resolves an `IncludeNode` relative to `current_file.parent` first and then `virtual_root`, verifying canonical containment strictly within `virtual_root` to prevent Local File Inclusion (`../`) escapes.

```python
from pathlib import Path
from lotm.ini import IncludeNode, validate_include, IniParseError

node = IncludeNode('"..\\common\\macros.inc"')
try:
    safe_path = validate_include(
        node,
        current_file=Path("mod/data/ini/object/hero.ini"),
        virtual_root=Path("mod/data/ini"),
    )
except IniParseError as err:
    print(f"Blocked unsafe include: {err}")
```

---

## Low-Level Helpers

* **`recognize_structure(file_path, file_content=None) -> tuple[DelimiterGroup | None, int]`**: Detects the active SAGE `DelimiterGroup` (or `None` if unmatched) and logical starting depth (`0` for `.ini`/`.str`, or `group.mandatory_depth_of(schema_idx)` for `.inc` so optional wrappers such as `ReplaceModule` and direct modules such as `Draw =` both resolve to `start_level == 1`). Accepts `str` and binary `Buffer` inputs.
* **`load_file(full_path) -> tuple[str, list[DelimiterGroup]]`**: Loads and normalizes a `.ini`, `.inc`, or `.str` file via `ConstructFile` (falling back to normalized raw text when empty) or reads a `.txt` file directly, returning all observed `DelimiterGroup`s.
* **`scan_file_for_errors(file_path) -> list[str]`**: Parses a single file in non-strict mode and returns structural error strings without raising exceptions.
* **`StrParser`**: Native static parser class exposing `StrParser.parse_file(file_path, strict=False, file_content=None)`.

---

## AST Node Hierarchy & Query / Mutation API

Type aliases exported by `lotm.ini`:
* **`AstNode`**: `CommentNode | StatementNode | IncludeNode | DefineNode | ScriptNode | ConstructLevel`
* **`RootItem`**: `AstNode | StrEntry`

All container nodes (`ConstructFile`, `ConstructLevel`, `StrDocument`, `StrEntry`) implement `len()`, indexing (`node[i]`), item assignment (`node[i] = ...`), iteration (`for child in node:`), `.append(child)`, and `==`. Indexing and iteration return live internal references (`nb::rv_policy::reference_internal`) backed by `StableVector` storage so Python references stay valid across mutations and re-parses.

> **Memory & Reuse Guidance (`StableVector`):** To guarantee pointer stability for live Python references, replaced, removed, or cleared nodes (from item assignment, `.items = ...`, `remove_value()`, `remove_block()`, `remove_entry()`, or repeated `.construct()` calls) are retained internally in `StableVector::retired_` until the owning container (`ConstructFile`, `ConstructLevel`, `StrDocument`, or `StrEntry`) is garbage-collected. Avoid reusing a single long-lived `ConstructFile` or `StrDocument` instance to repeatedly re-parse or churn many files in a loop; construct a fresh document per file so retired nodes are reclaimed when each document goes out of scope.

### `ConstructFile` & `ConstructLevel` Query / Mutation Methods
* **`find_block(block_class, name=None, identifier=None, *, recursive=False) -> ConstructLevel | None`**: Returns the first matching child or descendant block.
* **`find_all(block_class, name=None, identifier=None, *, recursive=False) -> list[ConstructLevel]`**: Returns all matching blocks.
* **`get_value(key, default=None) -> str | None`** and **`get_all_values(key) -> list[str]`**: Queries statement values (`get_value` uses SAGE last-wins precedence).
* **`set_value(key, value) -> None`**: Updates the last matching statement in-place (preserving spacing and comments) or appends a new statement while validating keys, values, and 32-bit SAGE bounds.
* **`remove_value(key, *, all_occurrences=False) -> bool`** and **`remove_block(block_class, name=None, identifier=None) -> bool`**: Removes matching statements or direct child blocks.

### `StrDocument` & `StrEntry` Query / Mutation Methods
* **`StrDocument.find_entry(category_or_key, identifier=None) -> StrEntry | None`** and **`StrDocument.find_all(category, identifier=None) -> list[StrEntry]`**: Locate the first or all matching `StrEntry` blocks by `"CATEGORY:Identifier"` key or split `(category, identifier)` arguments.
* **`StrDocument.get_text(key, default=None) -> str | None`** and **`StrEntry.get_text(default=None) -> str | None`**: Return the unquoted localized text (unescaping `\"` while preserving literal `\n` sequences) using SAGE last-wins override precedence.
* **`StrDocument.set_text(key, text) -> None`** and **`StrEntry.set_text(text) -> None`**: Update the last matching entry/statement in-place (preserving comments, escaping `"` as `\"`, and rejecting raw newline characters) or append a new entry/statement while validating `CATEGORY:Identifier` syntax (requiring a non-empty identifier) and 32-bit SAGE category/identifier bounds.
* **`StrDocument.remove_entry(category_or_key, identifier=None, *, all_occurrences=False) -> bool`**: Remove the first or all matching `StrEntry` blocks.

### AST Node Types
* **`ConstructFile`**: Root document container exposing `.name`, `.delimiters` (`list[DelimiterGroup]`), `.active_group` (`int | None`), `.start_level`, `.strict`, `.file_content`, `.items`, `.current_level`, `.errors`, `.warnings`, `.construct(preserve_metadata=False)`, `.construct_with_metadata()`, and `.print(options=None)`. Caller-supplied `DelimiterGroup`s stay isolated from built-in tables during parsing.
* **`ConstructLevel`**: Nested block node (`_class`, `name`, `identifier`, `comment`, `header_comment`, `end_token`, `end_comment`, `canonical_class`, `missing_equals`, `items`) exposing `.print(level=0, file_type=".ini", options=None)`.
* **`ScriptNode`**: Opaque `BeginScript ... EndScript` container (`name`, `identifier`, `comment`, `header_comment`, `end_token`, `end_comment`, `content`) exposing `.print(level=0, file_type=".ini", options=None)`.
* **`IncludeNode`**: Lossless `#include` directive (`raw_path`, `comment`, `.clean_path`).
* **`DefineNode`**: Preprocessor `#define` macro directive (`text`, `comment`).
* **`StatementNode`**: Key-value assignment or value line (`text`, `comment`).
* **`CommentNode`**: Standalone or block-internal comment (`text`).
* **`StrEntry` & `StrDocument`**: Localization entry (`category`, `identifier`, `comment`, `header_comment`, `end_token`, `end_comment`, `items`) and root localization document (`name`, `entries`, `errors`), both exposing `.print(options=None)`.
