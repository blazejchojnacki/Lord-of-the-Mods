# Lord-of-the-Mods
# lotm Python API

The `lotm` project provides programmatic access to its core operations, allowing integration into custom UI applications, modding tools, and automation scripts.

## Installation

Install the pre-compiled library via pip:

```cmd
pip install lord-of-the-mods
```

## Virtual Path & PathLike Conventions

* **Filesystem paths (`str | os.PathLike[str]`)**: Used for on-disk archives, source/output directories, and configuration files.
* **Virtual archive entry paths (`str`)**: Internal `.big` entry paths use `str` (case-insensitive lookup in `BigArchive` / `BigOverlay` / `ArchiveEditor`; EA BIG4 serializes `\` separators via `_to_big_path`).

## `lotm.big.pack`

### `pack(source_dir: str | os.PathLike[str], output_file: str | os.PathLike[str], progress_callback: Callable[[ProgressReport], bool | None] | None = None) -> None`
Packs a directory structure into an EA BIG4 standard archive atomically via a temporary sibling file. Raises `FileNotFoundError` if the target output directory does not exist.

* **`source_dir`**: `str | os.PathLike[str]` pointing to the directory to compress.
* **`output_file`**: `str | os.PathLike[str]` indicating the target `.big` destination file.
* **`progress_callback`**: Optional callable receiving a `ProgressReport` instance. Returning `False` cancels the operation and triggers cleanup.
* **Exceptions**:
  * `NotADirectoryError`: Raised if the source directory does not exist or is not a directory.
  * `ValueError`: Raised if the output file path resolves inside the source directory (self-inclusion) or contains duplicate case-insensitive entry paths.
  * `lotm.big.BigFormatError` (Native): Raised if an individual file or cumulative archive size exceeds the 4GB (32-bit) format boundary.
  * `lotm.big.BigArchiveError` (Native): Raised if an I/O read/write error occurs during packing or the operation is cancelled.

**Usage Example:**
```python
from pathlib import Path
from lotm.big import pack, BigFormatError, BigArchiveError

try:
    pack(Path("mod_workspace/data"), Path("build/my_mod.big"))
    print("Archive packed successfully.")
except ValueError as err:
    print(f"Configuration Error: {err}")
except (BigFormatError, BigArchiveError) as err:
    print(f"Native serialization failed: {err}")
```

### `pack_to_memory(source, progress_callback: Callable[[ProgressReport], bool | None] | None = None) -> bytes`
Packs a directory or an in-memory collection of paths and payloads into a contiguous BIG4 byte buffer without touching the disk.

* **`source`**: A directory path `str | os.PathLike[str]`, a `Mapping[str, Buffer]`, or an `Iterable[tuple[str, Buffer]]`.
* **`progress_callback`**: Optional callable receiving a `ProgressReport` instance. Returning `False` cancels the operation.
* **Returns**: A `bytes` object representing the fully compliant archive.

```python
from lotm.big import pack_to_memory

virtual_mod = {
    "data/weapon.ini": b"Damage=50",
    "readme.txt": b"Mod v1.0",
}
archive_bytes = pack_to_memory(virtual_mod)
```

---

## `lotm.big.unpack`

### `unpack(big_path: str | os.PathLike[str], output_dir: str | os.PathLike[str], filter_pattern: str | None = None, progress_callback: Callable[[ProgressReport], bool | None] | None = None, create_directories: bool = True) -> list[lotm.big.BigEntry]`
Extracts the contents of a BIG4 archive into a designated folder. Exposed directly from `lotm.big` (implemented in `lotm.big.unpacker`).

* **`big_path`**: `str | os.PathLike[str]` pointing to the source `.big` archive to read.
* **`output_dir`**: `str | os.PathLike[str]` indicating the target extraction directory.
* **`filter_pattern`**: Optional glob string (e.g. `"data/ini/*.ini"`) to extract only matching files.
* **`progress_callback`**: Optional callable receiving a `ProgressReport` instance. Returning `False` cancels the operation and triggers cleanup of partial extractions.
* **`create_directories`**: If `True`, automatically creates the output directory tree. If `False`, raises `FileNotFoundError` if `output_dir` does not exist prior to extraction.
* **Returns**: A list of `BigEntry` objects containing `name`, `size`, and `offset` metadata for each extracted entry.
* **Exceptions**:
  * `FileNotFoundError`: Raised if the source `.big` file cannot be found, or if the target output directory cannot be found when `create_directories` is `False`.
  * `lotm.big.BigFormatError` (Native): Raised if the BIG4 magic header is missing, corrupted, or if physical archive bounds are breached.
  * `lotm.big.BigSecurityError` (Native): Raised if the archive contains directory traversals (Zip-Slip), Windows DOS device names, Alternate Data Streams (`:`), directory symlinks, or amplification (Zip-Bomb) structures.
  * `lotm.big.BigArchiveError` (Native): Raised if standard OS file stream operations fail or the operation is cancelled.

**Usage Example:**
```python
from pathlib import Path
from lotm.big import unpack, BigSecurityError, BigFormatError

try:
    entries = unpack(Path("downloaded_mod.big"), Path("extracted/"), filter_pattern="*.ini")
    print(f"Extracted {len(entries)} ini files successfully.")
except BigSecurityError as err:
    print(f"Security violation aborted extraction: {err}")
except BigFormatError as err:
    print(f"Corrupted or invalid BIG4 archive: {err}")
```

---

## `lotm.big.BigArchive`

For advanced use cases, the native `BigArchive` class provides object-oriented access to the archive, including $O(1)$ metadata resolution, in-memory single-file extraction, and context management.

### Context Manager & Lifecycle
`BigArchive` implements the Python context manager protocol, ensuring that memory structures and the parsed index are deterministically released when the block exits.

```python
from lotm.big import BigArchive

with BigArchive("my_mod.big") as arc:
    print(f"Archive is bound to {arc.file_path}")
    entries = arc.get_entries("*.dds")
    print(f"Archive contains {len(entries)} texture files.")
# arc is now closed, memory is freed, and further calls will raise BigArchiveError.
```

### `resolve(entry_name: str) -> BigEntry`
Resolves the `BigEntry` metadata record (`name`, `offset`, `size`) for a specific internal virtual path in $O(1)$ time (matched case-insensitively with slash normalization).

* **`entry_name`**: Internal virtual path string inside the archive (e.g., `"data/ini/weapon.ini"`).
* **Returns**: The matching `BigEntry` metadata record.
* **Exceptions**:
  * `lotm.big.BigArchiveError` (Native): Raised if the archive is closed or the requested entry does not exist.

### `read_entry(entry: str | BigEntry) -> bytes`
Reads a single archive entry directly into memory as a `bytes` object (fully supporting the Python Buffer Protocol) without unpacking the entire archive to disk. The GIL is safely released during physical I/O.

* **`entry`**: A virtual path string (matched case-insensitively using standard SAGE rules) or a `BigEntry` object obtained from `resolve()` / `get_entries()`.
* **Returns**: A `bytes` object containing the binary file payload.
* **Exceptions**:
  * `lotm.big.BigArchiveError` (Native): Raised if the archive is closed, the file is unreadable, or the requested entry does not exist.
  * `lotm.big.BigFormatError` (Native): Raised if the physical bounds of the archive are breached during the read.

### `stream_entry(entry: str | BigEntry, chunk_callback: Callable[[memoryview], bool | None]) -> None`
Streams an entry payload strictly from the source archive through reusable buffers without materializing the entire file in RAM. Recommended for large assets (`.vp6`, `.map`, `.w3d`).

* **`entry`**: A virtual path string or a `BigEntry` object.
* **`chunk_callback`**: Callable invoked sequentially with each memoryview chunk (up to 1MB). Return `False` to abort streaming.

**Usage Example:**
```python
from lotm.big import BigArchive, BigArchiveError

try:
    with BigArchive("downloaded_mod.big") as arc:
        # Zero-copy streaming for large video assets
        def _process_video(chunk: memoryview) -> bool:
            # Send chunk bytes to decoder or disk sink
            return True

        arc.stream_entry("data/movies/intro.vp6", _process_video)

except BigArchiveError as err:
    print(f"Failed to stream entry: {err}")
```

---

## `lotm.big.diff` & `create_patch`

The `BigDiff` engine compares two archives structurally and byte-by-byte.

### `diff(base_archive: str | os.PathLike[str] | BigArchive, target_archive: str | os.PathLike[str] | BigArchive, filter_pattern: str | None = None) -> BigDiffResult`
Outputs a `BigDiffResult` categorizing files into `added`, `removed`, `modified`, and `unchanged`.

### `create_patch(base_archive: str | os.PathLike[str] | BigArchive, target_archive: str | os.PathLike[str] | BigArchive, output_file: str | os.PathLike[str], filter_pattern: str | None = None, progress_callback: Callable[[ProgressReport], bool | None] | None = None) -> None`
Automatically packs only the added and modified entries into a minimal, standalone patch archive. An in-memory variant (`create_patch_to_memory`) is also available.

---

## `lotm.big.load_overlay`

Simulates the SAGE engine's load-order to resolve the effective virtual file tree across multiple `.big` files.

### `load_overlay(source: str | os.PathLike[str] | Iterable[str | os.PathLike[str]]) -> BigOverlay`
`BigOverlay` exposes `resolve(entry_name: str)`, `read_entry(entry_name: str)`, and `stream_entry(entry_name: str, chunk_callback)` matching `BigArchive` semantics. It also supports context managers to release memory deterministically.

```python
from lotm.big import load_overlay

# Pass a directory to load all enclosed archives alphabetically, or pass a specific sequence list.
with load_overlay(["base.big", "patch.big", "mod.big"]) as overlay:
    # Resolve the winning payload after all overrides are calculated
    resolved = overlay.resolve("data/weapon.ini")
    print(f"Weapon stats sourced from: {resolved.source_archive.name}")

    weapon_bytes = overlay.read_entry("data/weapon.ini")
```

---

## `lotm.ini` — SAGE Configuration & Localization API

The `lotm.ini` package provides a native C++20 AST parser, iterative serializer, and validator for SAGE `.ini`, `.inc`, and `.str` files. It is organized across `lotm.ini.parser`, `lotm.ini.formatter`, and `lotm.ini.diagnostics`, with all public symbols re-exported directly under `lotm.ini`.

### Constants & Limits (`lotm.ini`)
* **`LEVEL_INDENT`**: Default 4-space block indentation (`"    "`).
* **`DEFAULT_END`**: Canonical block and entry closing keyword (`"End"`).
* **`MAX_INI_DEPTH`**: Maximum allowed nesting depth (`16`).
* **`MAX_INI_FILE_SIZE`**: Maximum allowed input file/buffer size (`64 * 1024 * 1024`, i.e., 64 MiB).
* **`SAGE_MAX_BLOCK_NAME_LEN`**: Legacy 32-bit SAGE block class/name byte limit (`256`).
* **`SAGE_MAX_IDENTIFIER_LEN`**: Legacy 32-bit SAGE identifier byte limit (`512`).
* **`SUPPORTED_EXTENSIONS`**: Tuple of supported configuration extensions (`(".ini", ".inc", ".str")`).

### `DelimiterGroup`
Immutable handle to a pre-compiled schema group of delimiter levels, supporting interior optional wrapper levels across both built-in `.rodata` tables and user-supplied groups. Built-in groups reference compile-time `.rodata` tables directly with zero heap allocations, while user-supplied groups prevalidate all specifications and optional level indices on construction (`ValueError` on malformed specs, out-of-range indices, or marking level `0` or the final level optional).

* **Constructors & Factories**:
  * `DelimiterGroup()` — creates an empty group.
  * `DelimiterGroup(levels: Sequence[Sequence[str]], optional_levels: Sequence[int] = ())` — validates and compiles custom delimiter levels (including leading-`=` structured-value rules such as `"= FCurve"`) and optional wrapper level indices.
  * `DelimiterGroup.from_builtin(group_index: int) -> DelimiterGroup` — zero-copy handle to a built-in INI/INC schema group (`IndexError` if out of range).
  * `DelimiterGroup.from_str_schema() -> DelimiterGroup` — zero-copy handle to the built-in `.str` schema.
  * `DelimiterGroup.builtin_count() -> int` — total number of built-in INI/INC schema groups.
* **Properties, Depth Mapping & Sequence Protocol**:
  * `.is_static`, `.is_str_schema`, `.schema_index` (`int | None`), `.optional_levels` (`list[int]`)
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
Dataclass/binding object controlling serialization and formatting behavior (`indent`, `enforce_equals`, `normalize_end_tokens`, `normalize_header_spacing`, `normalize_statement_equals`, `normalize_comments`, `coalesce_blank_lines`).

### `parse_ini(file_path: str | os.PathLike[str], *, strict: bool = False, file_content: str | Buffer | None = None) -> ConstructFile`
Parses a `.ini`, `.inc`, or `.str` file into a root `ConstructFile` AST object. When `file_content` is `None`, the file is memory-mapped directly from disk via Win32 `CreateFileMappingW`. When a `bytes`, `bytearray`, or `memoryview` buffer is supplied (such as from `BigArchive.read_entry`), it is ingested zero-copy without intermediate Python string decoding.

* **`file_path`**: Path to the configuration file (used for extension recognition and error reporting, or disk reading when `file_content` is `None`).
* **`strict`**: If `True`, raises `IniParseError` immediately on negative nesting levels or unclosed blocks at EOF. If `False`, records diagnostics in `ConstructFile.errors`.
* **`file_content`**: Optional `str` or binary `Buffer` (`bytes`, `bytearray`, `memoryview`).
* **Exceptions**:
  * `lotm.ini.IniParseError`: Raised on invalid file paths/extensions, strict delimiter mismatches, exceeding `MAX_INI_DEPTH` (16), exceeding `MAX_INI_FILE_SIZE` (64 MiB), or exceeding legacy 32-bit SAGE buffer limits (256-byte block classes/names or 512-byte identifiers).

**Zero-Copy BIG-to-INI Pipeline & Fluent AST Query/Mutation Example:**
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

### `parse_str(file_path: str | os.PathLike[str], *, strict: bool = False, file_content: str | Buffer | None = None) -> StrDocument`
Parses a SAGE `.str` localization dictionary into a `StrDocument` containing `StrEntry` blocks, standalone comments, and diagnostic errors.

### `format_ini(file_path: str | os.PathLike[str], output_path: str | os.PathLike[str] | None = None, *, strict: bool = False, file_content: str | Buffer | None = None, options: FormatOptions | None = None, enforce_equals: bool = False, normalize_end_tokens: bool = False, normalize_header_spacing: bool = False, normalize_statement_equals: bool = False, normalize_comments: bool = False, coalesce_blank_lines: bool = False) -> str`
Parses and iteratively serializes a `.ini`, `.inc`, or `.str` file with consistent 4-space indentation and optional normalization toggles (which can be passed individually or via `FormatOptions`). When `output_path` is provided, the formatted output is written atomically via a temporary sibling file (`.lotm_tmp`) and `os.replace`.

### `scan_ini(target_path: str | os.PathLike[str], *, strict: bool = False) -> dict[Path, list[str]]`
Scans a single file or recursively scans a directory tree for `.ini`, `.inc`, and `.str` structural errors, returning a dictionary mapping each `Path` to its list of diagnostic messages.

### `inspect_ini(file_path: str | os.PathLike[str], *, strict: bool = False, file_content: str | Buffer | None = None) -> IniInspectionReport`
Returns an immutable `IniInspectionReport` dataclass summarizing `file_path`, `file_type`, `start_level`, `define_count`, `include_count`, `total_top_level_items`, `block_counts`, and `errors`.

### `validate_include(node: IncludeNode, current_file: str | os.PathLike[str], virtual_root: str | os.PathLike[str]) -> Path`
Resolves a `#include` directive (`IncludeNode`) relative to `current_file.parent` or `virtual_root` and verifies that the canonical target path remains strictly confined inside `virtual_root` (blocking `../` Local File Inclusion escapes).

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

### Low-Level Helper Functions (`lotm.ini`)
* **`recognize_structure(file_path: str | os.PathLike[str], file_content: str | Buffer | None = None) -> tuple[DelimiterGroup | None, int]`**: Detects the active SAGE `DelimiterGroup` (or `None` if no schema matched) and logical starting depth (`0` for `.ini`/`.str`, or `group.mandatory_depth_of(schema_idx)` for `.inc` so optional wrappers like `ReplaceModule` and direct modules like `Draw =` both resolve to `start_level == 1`), accepting both `str` and binary `Buffer` inputs.
* **`load_file(full_path: str | os.PathLike[str]) -> tuple[str, list[DelimiterGroup]]`**: Loads and normalizes a `.ini`, `.inc`, or `.str` file via `ConstructFile` (falling back to raw UTF-8/Windows-1252 text on empty or unparseable files) or reads a `.txt` file directly, returning all observed `DelimiterGroup`s.
* **`scan_file_for_errors(file_path: str | os.PathLike[str]) -> list[str]`**: Parses a single file in non-strict mode and returns any delimiter or nesting level mismatch messages without raising exceptions.

### AST Node Hierarchy & Query/Mutation API (`lotm.ini`)
All container nodes (`ConstructFile`, `ConstructLevel`, `StrDocument`, `StrEntry`) implement `len()`, indexing (`node[i]`), item assignment (`node[i] = ...`), iteration (`for child in node:`), `.append(child)`, and `==`. Indexing and iteration return internal references (`nb::rv_policy::reference_internal`), backed by `StableVector` storage so references remain valid across mutations and re-parses.

`ConstructFile` and `ConstructLevel` also provide fluent block search and property query/mutation methods:
* **`find_block(block_class, name=None, identifier=None, *, recursive=False) -> ConstructLevel | None`**: Returns the first matching child or descendant block.
* **`find_all(block_class, name=None, identifier=None, *, recursive=False) -> list[ConstructLevel]`**: Returns all matching blocks.
* **`get_value(key, default=None) -> str | None`** and **`get_all_values(key) -> list[str]`**: Queries statement values (with `get_value` returning the last matching value per SAGE override precedence).
* **`set_value(key, value) -> None`**: Updates the last matching statement in-place (preserving formatting and comments) or appends a new statement, validating keys, values, and 32-bit SAGE bounds.
* **`remove_value(key, *, all_occurrences=False) -> bool`** and **`remove_block(block_class, name=None, identifier=None) -> bool`**: Removes matching statements or direct child blocks.

`StrDocument` and `StrEntry` provide matching fluent localization query and mutation methods:
* **`StrDocument.find_entry(category_or_key, identifier=None) -> StrEntry | None`** and **`StrDocument.find_all(category, identifier=None) -> list[StrEntry]`**: Locate the first or all matching `StrEntry` blocks using either a combined `"CATEGORY:Identifier"` key or split `(category, identifier)` arguments, returning live internal references.
* **`StrDocument.get_text(key, default=None) -> str | None`** and **`StrEntry.get_text(default=None) -> str | None`**: Return the unquoted localized text (unescaping `\"` while preserving literal `\n` sequences) using SAGE last-wins override precedence.
* **`StrDocument.set_text(key, text) -> None`** and **`StrEntry.set_text(text) -> None`**: Update the last matching entry/statement in-place (preserving inline and block comments, escaping `"` as `\"`, and rejecting raw newline characters) or append a new entry/statement while validating 32-bit SAGE category/identifier bounds.
* **`StrDocument.remove_entry(category_or_key, identifier=None, *, all_occurrences=False) -> bool`**: Remove the first or all matching `StrEntry` blocks.

Node types:
* **`ConstructFile`**: Root document container exposing `.name`, `.delimiters` (`list[DelimiterGroup]`), `.active_group` (`int | None`), `.start_level`, `.strict`, `.items`, `.errors`, `.warnings`, `.construct(preserve_metadata=False)`, `.construct_with_metadata()`, and `.print(options=None)`. When caller-supplied `DelimiterGroup`s are passed via metadata, parsing switches strictly among those groups without falling back to built-in tables.
* **`ConstructLevel`**: Nested block node (`_class`, `name`, `identifier`, `comment`, `header_comment`, `end_token`, `end_comment`, `canonical_class`, `missing_equals`, `items`) exposing `.print(level=0, file_type=".ini", options=None)`.
* **`ScriptNode`**: Opaque `BeginScript ... EndScript` container preserving raw Lua lines (`content`) so inner Lua `end` tokens never collide with INI block closures.
* **`IncludeNode`**: Lossless `#include` node exposing `raw_path`, `comment`, and the normalized `.clean_path` property.
* **`DefineNode`**: Preprocessor `#define` macro node exposing `text` and `comment`.
* **`StatementNode` & `CommentNode`**: Leaf AST nodes representing key-value assignments and standalone/inline comments.
* **`StrEntry` & `StrDocument`**: Localization container structures for `.str` files.

---

## `lotm.pipeline` — Zero-Copy Archive-to-AST Pipeline

The `lotm.pipeline` package bridges `lotm.big` and `lotm.ini` so `.ini`, `.inc`, and `.str` entries can be parsed zero-copy from a `BigArchive` or `BigOverlay`, mutated or formatted in AST form, and serialized to memory, disk, or a standalone delta patch `.big`.

Note that `ArchiveEditor.to_memory()`, `ArchiveEditor.save()`, and `transform_archive()` materialize the merged archive payload in memory before packing.

### `ArchiveEditor`
Session class supporting `with ArchiveEditor(source) as editor:` or explicit `.close()` / `.closed`:
* **`open_ini(entry_name, *, strict=False) -> ConstructFile`** and **`open_str(entry_name, *, strict=False) -> StrDocument`**: Zero-copy parse and cache ASTs per case-insensitive entry path.
* **`edit_ini(entry_name, mutator, *, strict=False, format_options=None) -> ConstructFile`** and **`edit_str(entry_name, mutator, *, strict=False, format_options=None) -> StrDocument`**: Run an in-place mutator callback on a cached AST and record optional `FormatOptions`.
* **`format_entries(filter_pattern="*", *, strict=False, options=None) -> list[str]`**: Load and apply `FormatOptions` to matching `.ini`, `.inc`, and `.str` entries.
* **`apply_stage(stage, *, filter_pattern="*", strict=False) -> list[str]`**: Apply an `EntryStage` implementation to matching entries.
* **`put_bytes(entry_name, data) -> None`** and **`remove(entry_name) -> bool`**: Stage raw binary/text overrides/additions or mark entries for removal.
* **`to_memory(progress_callback=None) -> bytes`**, **`save(output_file, progress_callback=None) -> TransformResult`**, **`to_patch_memory(progress_callback=None) -> bytes`**, and **`save_patch(output_file, progress_callback=None) -> TransformResult`**: Serialize the merged archive or standalone delta patch to memory or atomically to disk.

### Stages & `transform_archive`
* **`EntryStage`**: Runtime-checkable protocol (`matches(entry_name) -> bool`, `apply(entry_name, payload, *, strict=False) -> bytes`).
* **`IniAstStage`**, **`StrAstStage`**, and **`FormatConfigStage`**: Built-in frozen dataclasses implementing `EntryStage` for `.ini`/`.inc` mutations, `.str` mutations, and `FormatOptions` formatting.
* **`TransformResult`**: Dataclass holding `modified_entries`, `added_entries`, `removed_entries`, `output_bytes`, and `output_path`.
* **`transform_archive(source, output_file=None, *, transforms=None, stages=None, filter_pattern=None, format_options=None, strict=False, patch_only=False, progress_callback=None) -> TransformResult`**: One-shot pipeline runner over a file path, `BigArchive`, or `BigOverlay`.

---

## `lotm.workspace` — Cross-File Indexing, Tracing & Diagnostics

The `lotm.workspace` package indexes disk mod workspaces, `.big` archives, and `BigOverlay` load-order stacks once (zero-copy memory-mapped on disk, Buffer Protocol on archives) to support preprocessor graph queries, construct/`.str` usage tracing, and cross-file diagnostics.

### `WorkspaceSource` & `WorkspaceEntry`
* **`WorkspaceSource(source, *, virtual_root=None)`**: Read-only context-managed adapter accepting a disk directory, single `.big` file path, open `BigArchive`, open `BigOverlay`, or ordered sequence of `.big` paths (`WorkspaceInput`). Exposes `.entries`, `.virtual_root`, `.is_archive`, `.closed`, `.close()`, `.list_entries(extensions=..., filter_pattern="*")`, `.resolve_entry_path(target)`, `.read_bytes(entry)`, `.parse_ini(entry, *, strict=False)`, `.parse_str(entry, *, strict=False)`, and `.resolve_include(node, current_entry)` (delegating to `lotm.ini.validate_include` on disk and enforcing equivalent virtual-chroot rules on archives).
* **`WorkspaceEntry`**: Immutable file descriptor exposing `key`, `path`, `extension`, `disk_path`, `source_archive`, and `override_count`.

### Preprocessor Indexing (`PreprocessorIndex`)
* **`index_preprocessor(source, *, virtual_root=None, strict=False, filter_pattern="*") -> PreprocessorIndex`**: Parses matching `.ini` and `.inc` files once into a handle-free index exposing `.entries`, `.documents`, `.includes` (`IncludeReference`), `.defines` (`DefineDefinition`), and `.parse_errors` (`FileIndexError`).
* **`PreprocessorIndex.find_include_references(target_inc, *, transitive=False) -> list[IncludeReference]`** and **`get_includes_for(source_file, *, transitive=False) -> list[IncludeReference]`**: Cycle-safe reverse and forward `#include` dependency queries.
* **`PreprocessorIndex.get_unresolved_includes() -> list[IncludeReference]`**: Returns missing or virtual-root-escaping `#include` directives (`IncludeStatus`).
* **`PreprocessorIndex.find_define_definitions(symbol, *, case_sensitive=False) -> list[DefineDefinition]`** and **`find_define_references(symbol, *, case_sensitive=False, include_scripts=True) -> list[DefineReference]`**: Whole-token `#define` declaration and usage lookups across statements, block headers, `#define` RHS values, and scripts (ignoring comments and quoted strings).
* One-shot convenience helpers: **`find_include_references(...)`** and **`find_define_references(...)`**.

### `WorkspaceIndex` & `index_workspace`
* **`index_workspace(source, *, virtual_root=None, strict=False, filter_pattern="*") -> WorkspaceIndex`**: Parses all matching `.ini`, `.inc`, and `.str` files once via `WorkspaceSource` into a reusable handle-free index exposing `.entries`, `.preprocessor`, `.ini_documents`, `.str_documents`, `.constructs`, `.str_definitions`, `.parse_errors`, and `.known_str_categories`.
* **`WorkspaceIndex.get_entry(key) -> WorkspaceEntry | None`**: Looks up a `WorkspaceEntry` by normalized path key.
* **`WorkspaceIndex.find_construct_definitions(name, *, block_class=None, top_level_only=True, case_sensitive=False) -> list[ConstructDefinition]`**: Locates INI/INC block definitions by symbol name and optional block class.
* **`WorkspaceIndex.find_constructs_by_class(block_class, *, top_level_only=True) -> list[ConstructDefinition]`**: Lists all indexed block definitions belonging to a given construct class (e.g. `"Weapon"`, `"Object"`, `"FXList"`).
* **`WorkspaceIndex.find_str_definitions(category_or_key, identifier=None, *, case_sensitive=False) -> list[StrDefinition]`**: Locates `.str` localization definitions by `"CATEGORY:Identifier"`, split `(category, identifier)`, or category name.

### Construct & `.str` Usage Tracers
* **`trace_construct_usage(source_or_index, name, *, block_class=None, case_sensitive=False, include_scripts=True, virtual_root=None, strict=False, filter_pattern="*") -> ConstructTraceResult`**: Returns matching `ConstructDefinition`s and all `ConstructReference` sites across `"statement"`, `"block_header"` (including `ChildObject` / `ObjectReskin` inheritance), `"define_value"`, and `"script"` contexts while excluding comments and false-positive property keys.
* **`trace_str_usage(source_or_index, key, identifier=None, *, case_sensitive=False, include_scripts=True, virtual_root=None, strict=False, filter_pattern="*") -> StrTraceResult`**: Returns matching `StrDefinition`s and all `StrReference` sites for a `"CATEGORY:Identifier"` key or category while ignoring URL schemes such as `URL://`.
* **`collect_all_str_references(index, *, include_scripts=True) -> list[StrReference]`**: Scans an existing `WorkspaceIndex` once to collect every `CATEGORY:Identifier` reference across indexed `.ini` and `.inc` files.

```python
from lotm.workspace import index_workspace, trace_construct_usage, trace_str_usage

ws_idx = index_workspace(["01_base.big", "02_mod.big"])

sword_trace = trace_construct_usage(ws_idx, "GondorSword", block_class="Weapon")
for ref in sword_trace.references:
    print(f"{ref.source_entry.path} ({ref.enclosing_construct}): {ref.text}")

name_trace = trace_str_usage(ws_idx, "OBJECT:GondorAragorn")
for ref in name_trace.references:
    print(f"{ref.source_entry.path} [{ref.context}]: {ref.text}")
```

### Workspace Diagnostics (`analyze_workspace`)
* **`analyze_workspace(source_or_index, *, orphan_construct_classes=None, exclude_construct_classes=(), reference_properties=None, include_scripts=True, virtual_root=None, strict=False, filter_pattern="*") -> WorkspaceDiagnosticReport`**: Runs cross-file orphan, missing-reference, patch-aware duplicate, and overlay shadowing diagnostics over a pre-built `WorkspaceIndex` or any `WorkspaceSource` input.
* **Construct Operational Roles**:
  * **`classify_construct_role(block_class) -> ConstructRole`**: Classifies any top-level (`L0`) INI block class as `"referenceable"`, `"external_entrypoint"`, or `"engine_root"`.
  * **`REFERENCEABLE_CONSTRUCT_CLASSES`**: Default classes checked for orphaned constructs (`Weapon`, `Armor`, `Upgrade`, `FXList`, `FXParticleSystem`, `ParticleSystem`, `ObjectCreationList`, `CommandSet`, `CommandButton`, `Locomotor`, `SpecialPower`, `Science`, `ModifierList`, `DamageFX`, `EmotionNugget`, `CrowdResponse`).
  * **`EXTERNAL_ENTRYPOINT_CLASSES`**: Map, script, UI, and audio entry points excluded from default orphan checks unless explicitly passed via `orphan_construct_classes` (`Object`, `ChildObject`, `ObjectReskin`, `AudioEvent`, `MappedImage`, etc.).
  * **`ENGINE_ROOT_CLASSES`**: Built-in engine-loaded singletons and global registries (computed dynamically from built-in `DelimiterGroup` `L0` schemas).
  * **`OBJECT_TEMPLATE_CLASSES`** & **`CONSTRUCT_REFERENCE_PROPERTIES`**: Shared object template namespace (`Object`, `ChildObject`, `ObjectReskin`) and the default single-target property-to-construct map used for missing-reference detection.
* **`WorkspaceDiagnosticReport`**:
  * Exposes `parse_errors`, `unresolved_includes`, `orphan_includes`, `orphan_constructs`, `orphan_str_definitions`, `missing_construct_references` (`MissingConstructReference`), `missing_str_references`, `duplicate_constructs`, `duplicate_defines` (`DuplicateDefineDiagnostic`), `duplicate_str_definitions` (`DuplicateStrDiagnostic`), and `shadowed_entries` (`OverlayShadowDiagnostic`), plus summary properties `.has_errors`, `.has_issues`, and `.total_issues`.
  * **`DuplicateConstructDiagnostic`** models SAGE incremental merge-on-redeclaration semantics (reading `data/ini/default/` before alphabetical paths, sharing the `"Object"` namespace across `Object`/`ChildObject`/`ObjectReskin`, and keeping separate registries like `Weapon` distinct): exposes `declarations`, `same_file`, `cross_file`, `effective_properties`, `overridden_properties` (`PropertyOverride`), `added_properties` (`PatchedProperty`), and `patched_child_blocks` (`PatchedChildBlock`). See `docs/sage-engine.md` for SAGE patching rules.

```python
from lotm.workspace import analyze_workspace

report = analyze_workspace(["01_base.big", "02_mod.big"])

for dup in report.duplicate_constructs:
    print(f"{dup.namespace} {dup.name} -> effective: {dict(dup.effective_properties)}")
    for ov in dup.overridden_properties:
        print(
            f"  {ov.key}: {ov.previous_value} ({ov.previous_source.path})"
            f" -> {ov.new_value} ({ov.new_source.path})"
        )

for missing in report.missing_construct_references:
    print(
        f"Missing {missing.expected_class} '{missing.target_name}'"
        f" in {missing.source_entry.path}"
    )
```
