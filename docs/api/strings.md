# Lord-of-the-Mods
# `lotm.strings` — SAGE `.str` Localisation API

[← Back to Python API Reference](../python-api.md) | [`lotm.ini`](ini.md) | [`lotm.pipeline`](pipeline.md) | [`lotm.workspace`](workspace.md)

The `lotm.strings` package provides a native C++20 parser, AST query/mutation API, formatter, format diff checker, and structural validator for SAGE `.str` localisation files. All public symbols from `lotm.strings.parser`, `lotm.strings.formatter`, and `lotm.strings.diagnostics` are re-exported directly under `lotm.strings`. See [CLI Reference](../cli.md#9-checking-localisation-files-lotm-strings-check) for action-first `lotm strings check` (including `--warnings`), `lotm strings fix` (help-by-default with `--format` and `--to-utf8`), and `lotm strings inspect`.

Unlike `lotm.ini`, `lotm.strings` accepts any valid `<Category>:<Identifier>` header without requiring a hardcoded category allowlist or schema recognition step.

## Constants, Limits & Exceptions

* **`LEVEL_INDENT`**: Default 4-space entry body indentation (`"    "`).
* **`DEFAULT_END`**: Canonical entry closing keyword (`"End"`).
* **`MAX_STR_FILE_SIZE`**: Maximum allowed input file/buffer size (`64 * 1024 * 1024`, i.e., 64 MiB).
* **`SAGE_MAX_BLOCK_NAME_LEN`**: Legacy 32-bit SAGE category byte limit (`256`).
* **`SAGE_MAX_IDENTIFIER_LEN`**: Legacy 32-bit SAGE identifier byte limit (`512`).
* **`SUPPORTED_EXTENSIONS`**: Tuple of supported extensions (`(".str",)`).
* **`EncodeResult`** / **`EncodingError`** (shared with `lotm`, `lotm.ini`, `lotm.lua`): Typed byte serialisation result (`data`, `encoding`, `fell_back_to_utf8`, `warning`) and encoding error raised by `StrDocument.to_bytes(..., strict_encoding=True)`.
* **`StrDiagnostic`**: Read-only diagnostic record returned by `StrDocument.validate()`, exposing `.message`, `.severity` (`"error"` | `"warning"`), `.line` (1-based or `0`), `.column`, and `.code`.
* **Exception Hierarchy** (all inherit from `StrError(ValueError)`):
  * **`StrError`**: Base exception for all `lotm.strings` operations.
  * **`StrParseError`**: Invalid file extension or strict syntax/nesting errors (unclosed entries, missing identifiers after `:`, stray `End`, orphaned statements).
  * **`StrIoError`**: Missing, unreadable, or locked files on disk.
  * **`StrSecurityError`**: Files exceeding `MAX_STR_FILE_SIZE` or headers exceeding legacy 32-bit SAGE buffer limits.
  * **`StrAmbiguousMatchError`**: Raised by `StrDocument.find_entry()` when a query matches two or more entries.

---

## Formatting Configuration

### `StrFormatOptions`
Serialisation and style normalisation configuration for `.str` files (default values guarantee 100% lossless roundtrip output):
* **`indent: str = "    "`** — Indentation unit for entry body lines.
* **`normalize_end_tokens: bool = False`** — Normalise entry closing tokens (`END`, `end`) to `"End"`.
* **`normalize_header_spacing: bool = False`** — Collapse extra internal whitespace in entry category and identifier headers.
* **`normalize_comments: bool = False`** — Normalise comment prefixes (`//` or `;`) to canonical `; `.
* **`coalesce_blank_lines: bool = False`** — Collapse runs of multiple consecutive blank lines into a single blank line.
* **`preserve_trailing_newline: bool = False`** — Preserve the document's original trailing newline presence (defaults to `False` on `print()`, `True` in `to_bytes()`).
* **`StrFormatOptions.canonical(*, indent: str = "    ") -> StrFormatOptions`** — Preset factory enabling all `.str` style normalisation rules at once.

---

## High-Level Parsing, Formatting & Diagnostics

### `parse_str(file_path, *, strict=False, file_content=None, max_bytes=None) -> StrDocument`
```python
def parse_str(
    file_path: str | os.PathLike[str],
    *,
    strict: bool = False,
    file_content: str | Buffer | None = None,
    max_bytes: int | None = None,
) -> StrDocument
```
Parses a SAGE `.str` localisation file into a flat `StrDocument` AST. When `file_content` is `None`, the file is memory-mapped from disk via Win32 `CreateFileMappingW`. Binary `Buffer` inputs (`bytes`, `bytearray`, `memoryview`) are ingested zero-copy with automatic encoding, BOM, line-ending, and trailing-newline detection (`source_encoding`, `source_line_ending`, `has_bom`, `has_trailing_newline`). Optional `max_bytes` (within `[0, MAX_STR_FILE_SIZE]`) enforces a tighter per-call byte ceiling, raising `StrSecurityError` if exceeded. Leniently parsed unclosed entries leave `end_token` empty rather than fabricating `"End"` on `print()`.

```python
from lotm.strings import parse_str

doc = parse_str("lang/lotr.str", strict=True)
print(doc.source_encoding)
print(doc.get_text("OBJECT:GondorAragorn"))
doc.set_text("CUSTOM_MOD:HeroTitle", "King Elessar")
```

### `format_str(file_path, output_path=None, *, strict=False, file_content=None, options=None, encoding=None, ...) -> str`
```python
def format_str(
    file_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str] | None = None,
    *,
    strict: bool = False,
    file_content: str | Buffer | None = None,
    options: StrFormatOptions | None = None,
    encoding: str | None = None,
    normalize_end_tokens: bool = False,
    normalize_header_spacing: bool = False,
    normalize_comments: bool = False,
    coalesce_blank_lines: bool = False,
) -> str
```
Parses and serialises a `.str` file. Individual boolean flags are OR-merged onto `options` when both are provided. When `output_path` is specified, writes atomically via a temporary sibling file (`.lotm_tmp`), `os.fsync`, and `os.replace`, preserving the detected `source_encoding` and `source_line_ending` by default (or using `encoding` if provided) and emitting a `UserWarning` before falling back to UTF-8 if characters cannot be represented in the target legacy codec.

### `check_str_format(file_path, *, strict=False, file_content=None, options=None, ...) -> tuple[bool, str]`
```python
def check_str_format(
    file_path: str | os.PathLike[str],
    *,
    strict: bool = False,
    file_content: str | Buffer | None = None,
    options: StrFormatOptions | None = None,
    normalize_end_tokens: bool = False,
    normalize_header_spacing: bool = False,
    normalize_comments: bool = False,
    coalesce_blank_lines: bool = False,
) -> tuple[bool, str]
```
Checks whether a `.str` file already matches formatted output without modifying disk, returning `(is_formatted, unified_diff)`.

### `scan_str(target_path, *, recursive=True, strict=False) -> dict[Path, list[str]]`
Scans a single `.str` file or a directory tree (recursively by default) for structural localisation errors, returning `{file_path: [diagnostic_messages...]}`. Raises `StrIoError` if `target_path` does not exist or `StrParseError` when `strict=True` encounters syntax errors.

### `inspect_str(file_path, *, strict=False, file_content=None) -> StrInspectionReport`
Returns an immutable `StrInspectionReport` dataclass exposing `file_path`, `entry_count`, `total_top_level_items`, `category_counts`, and `errors`.

### Low-Level Helpers
* **`StrParser`**: Native static parser class exposing `StrParser.parse_file(file_path, strict=False, file_content=None, *, max_bytes=None)`.
* **`scan_str_for_errors(file_path) -> list[str]`**: Parses a single `.str` file in non-strict mode and returns structural or fatal diagnostic strings without raising exceptions.

---

## AST Node Hierarchy & Query / Mutation API

Type aliases exported by `lotm.strings`:
* **`StrChildNode`**: `CommentNode | StatementNode`
* **`StrDocEntry`**: `StrEntry | CommentNode | StatementNode`

`StrDocument` and `StrEntry` implement `len()`, indexing (`node[i]`), item assignment (`node[i] = ...`), item deletion (`del node[i]`), iteration (`for child in node:`), `.append(child)`, `.insert(index, child)`, `.pop(index=-1)`, `.move(from_index, to_index)`, `.clear()`, `.clone()`, and `==`. Indexing and iteration return live internal references (`nb::rv_policy::reference_internal`) backed by `StableVector` storage so Python references stay valid across mutations, positional inserts/moves, and removals.

### `StrDocument` Attributes, Query & Mutation Methods
* **`name: str`**, **`source_encoding: str`**, **`source_line_ending: Literal["\r\n", "\n"]`**, **`has_bom: bool`**, **`has_trailing_newline: bool`**, **`entries: list[StrDocEntry]`**, **`errors: list[str]`**.
* **`clone() -> StrDocument`**: Returns an independent deep copy of the document and all entries.
* **`validate() -> list[StrDiagnostic]`**: Validates entries against `StrParser` rules (bounds, missing identifiers, stray `End`, orphaned statements) and invokes `find_duplicates()` to emit `"warning"` diagnostics on case-insensitive duplicate keys.
* **`find_duplicates() -> dict[str, list[int]]`**: Returns a mapping from lowercase canonical `"category:identifier"` keys (appearing two or more times) to their 0-based indices in `StrDocument.entries`.
* **`to_bytes(options=None, *, encoding=None, line_ending=None, strict_encoding=True, preserve_trailing_newline=True) -> EncodeResult`**: Native C++ serialisation preserving source encoding, line endings, BOM, and trailing newline unless explicitly overridden (suppressing BOM when explicitly targeting `"utf-8"`).
* **`find_entry(category_or_key, identifier=None) -> StrEntry | None`**: Returns the unique matching `StrEntry` by `"CATEGORY:Identifier"` key or split `(category, identifier)` arguments, supporting case-insensitive `*` and `?` wildcards (e.g., `"GUI:Start*"`, `"*:GondorArcher"`). Raises **`StrAmbiguousMatchError`** if two or more entries match.
* **`find_all(category_or_key, identifier=None) -> list[StrEntry]`**: Returns all matching `StrEntry` blocks in document order, supporting case-insensitive `*` and `?` wildcards and category-wide queries.
* **`get_text(key, default=None) -> str | None`**: Returns the unquoted localised text (unescaping `\"` while preserving literal `\n` sequences) of the last matching entry using SAGE last-wins override precedence.
* **`set_text(key, text) -> None`**: Updates the last matching entry in-place (preserving comments, escaping `"` as `\"`, and rejecting raw newline characters) or appends a new `StrEntry` while validating `CATEGORY:Identifier` syntax (requiring a non-empty identifier) and 32-bit SAGE category/identifier bounds.
* **`remove(target_or_targets) -> bool | int`**: Removes a single top-level AST node reference (`StrEntry`, `CommentNode`, or `StatementNode`, returning `bool`) or a sequence of node references returned by `find_all()` (returning the `int` count removed) using exact C++ object identity.

### `StrEntry` & Leaf Nodes
* **`StrEntry`**: Localisation entry exposing `category`, `identifier`, `comment`, `header_comment`, `end_token`, `end_comment`, read-only `source_line`, read-only `source_end_line`, `items`, `clone()`, atomic `update(*, category=None, identifier=None, comment=None, header_comment=None, end_token=None, end_comment=None)`, `get_text(default=None)`, `set_text(text)`, and `print(options=None)`.
* **`StatementNode`**: Localised string line or orphaned statement (`text`, `comment`, read-only `source_line`, read-only `source_end_line`, `clone()`).
* **`CommentNode`**: Standalone or entry-internal comment (`text`, read-only `source_line`, read-only `source_end_line`, `clone()`).

```python
from lotm.strings import StrAmbiguousMatchError, parse_str

doc = parse_str("lang/lotr.str", strict=False)
try:
    entry = doc.find_entry("OBJECT:Gondor*")
    if entry is not None:
        doc.remove(entry)
except StrAmbiguousMatchError:
    removed = doc.remove(doc.find_all("OBJECT:Gondor*"))
    print(f"Removed {removed} matching entries.")
```
